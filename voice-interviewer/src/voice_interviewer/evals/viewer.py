"""Look at saved reports in MLflow, on this machine only.

Usage:
    python -m voice_interviewer.evals.viewer add report.json [more.json ...] [--store .metrics]
    python -m voice_interviewer.evals.viewer serve [--port 5000] [--store .metrics]

This needs the `metrics` extra. `compare` does the same job without it.

`add` copies figures and names into an SQLite file in the store folder. It does
not copy the report, the reasons for a result or any text. Each run is added
once, by its run id. A report without one is refused, because it cannot be told
apart from another run with the same figures; `compare` still reads it. `serve` shows the
store at http://127.0.0.1:<port>, for this machine only, until you press Ctrl+C.
MLflow's own usage reports are switched off for both.

Runs of different datasets or versions, and runs without a real model, are kept
in separate experiments, so that they do not end up in one chart by accident.

Exit code: 0 done, 2 a report, the store or the installation is not usable.
"""

import argparse
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator, Mapping, Sequence
from contextlib import closing
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path

from voice_interviewer.evals.report import REPLIES, ReportError, SavedReport, load_report, outcome_warnings
from voice_interviewer.evals.run import print_safe
from voice_interviewer.metrics import CallSummary

STORE = Path(".metrics")
_QUIET = {"MLFLOW_DISABLE_TELEMETRY": "true", "DO_NOT_TRACK": "true", "MLFLOW_SERVER_ENABLE_JOB_EXECUTION": "false"}
# All that the server gets of this environment. A model's key or an MLflow setting of another project must not reach it.
_KEPT = (
    "APPDATA", "COMSPEC", "HOME", "LANG", "LOCALAPPDATA", "PATH", "PATHEXT", "PROGRAMDATA", "SYSTEMDRIVE", "SYSTEMROOT",
    "TEMP", "TMP", "TMPDIR", "USERPROFILE", "VIRTUAL_ENV", "WINDIR",
)  # fmt: skip


class StoreError(ValueError):
    """Raised when the store cannot be used. Its file has not been changed or removed."""


def check_store(store: Path) -> None:
    """Raise `StoreError` if the database is there but is damaged or belongs to another program. Only reads it."""
    path = store / "mlflow.db"
    if not path.exists():
        return
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as database:
            (problem,) = database.execute("pragma quick_check(1)").fetchone()
            tables = {name for (name,) in database.execute("select name from sqlite_master")}
    except sqlite3.Error as error:
        problem, tables = str(error), set()
    if problem == "ok" and tables and "alembic_version" not in tables:
        problem = "it belongs to another program"
    if problem != "ok":
        raise StoreError(
            f"{path} cannot be used: {' '.join(problem.split())}. It was not changed. "
            "Move it away, or choose another folder with --store"
        )


def add(reports: Sequence[SavedReport], store: Path) -> list[str]:
    """Put each run in the store once. Returns a line about each. Raises `ReportError` or `StoreError`."""
    if any(report.metadata.run_id is None for report in reports):
        raise ReportError("a report has no run id, so it could be mistaken for another run; make it again with this version")
    check_store(store)
    for name in [name for name in os.environ if name.upper().startswith(("MLFLOW_", "_MLFLOW_"))]:
        del os.environ[name]
    os.environ.update(_QUIET)  # MLflow reads this when it is imported.
    from mlflow import MlflowClient
    from mlflow.entities import Metric, Param, RunTag
    from mlflow.exceptions import MlflowException
    from sqlalchemy.exc import SQLAlchemyError

    if not store.exists():  # A folder that is already there may have its own .gitignore.
        store.mkdir(parents=True)
        (store / ".gitignore").write_text("*\n", encoding="utf-8")
    try:
        client = MlflowClient(tracking_uri=_database(store), registry_uri=_database(store))
        lines = []
        for report in reports:
            name = _experiment(report)
            found = client.get_experiment_by_name(name)
            experiment = found.experiment_id if found else client.create_experiment(name, _artifacts(store))
            if client.search_runs([experiment], f"tags.report_run_id = '{report.metadata.run_id}'"):
                lines.append(f"already there: {name}, {_run_name(report)}")
                continue
            started, finished = (_milliseconds(at) for at in (report.metadata.started_at, report.metadata.finished_at))
            run = client.create_run(experiment, start_time=started, run_name=_run_name(report)).info.run_id
            client.log_batch(
                run,
                metrics=[Metric(key, value, finished, 0) for key, value in figures(report)],
                params=[Param(key, value) for key, value in setup(report)],
                tags=[
                    RunTag("report_run_id", report.metadata.run_id),
                    RunTag("replies_from", report.metrics.replies),
                    RunTag("mlflow.note.content", "\n\n".join(_notes(report))),
                ],
            )
            client.set_terminated(run, end_time=finished)
            lines.append(f"added: {name}, {_run_name(report)}")
    except (MlflowException, SQLAlchemyError) as error:
        reason = str(error).splitlines()[0]  # The rest can be a whole SQL statement.
        raise StoreError(f"MLflow cannot use the store in {store}: {type(error).__name__}: {reason}") from error
    return lines


def figures(report: SavedReport) -> Iterator[tuple[str, float]]:
    """Every figure of the run. One that is not known is left out, because MLflow has no way to show that."""
    metrics = report.metrics
    all_cases = metrics.outcomes
    rate = "accuracy" if metrics.replies == "model" else "checks_passed_NOT_ACCURACY"
    values = {
        "cases": all_cases.cases,
        "cases_judged": all_cases.judged,
        "cases_passed": all_cases.passed,
        "cases_failed": all_cases.failed,
        "cases_error": all_cases.errors,
        rate: all_cases.pass_rate,
    }
    if metrics.replies == "model":
        values |= {"accuracy_low": all_cases.low, "accuracy_high": all_cases.high}
    for name, item in metrics.behaviors.items():
        values |= {f"behavior.{name}.passed": item.passed, f"behavior.{name}.judged": item.judged}
    for stage, counts in metrics.stages.items():
        values |= {f"stage.{stage}.{outcome}": count for outcome, count in counts.items()}
    if metrics.calls:
        values |= _call_figures("", metrics.calls)
    for stage, summary in metrics.calls_by_stage.items():
        values |= _call_figures(f"stage.{stage}.", summary)
    yield from ((name, float(value)) for name, value in values.items() if value is not None)


def _call_figures(prefix: str, calls: CallSummary) -> dict[str, float | None]:
    values = {
        "calls": calls.calls,
        "calls_failed": calls.failed,
        "attempts": calls.attempts,
        "retries": calls.retries,
        "latency_p50_seconds": calls.latency.p50,
        "latency_p95_seconds": calls.latency.p95,
        "latency_sample_size": calls.latency.sample_size,
        "failed_latency_p50_seconds": calls.failed_latency.p50,
        "failed_latency_p95_seconds": calls.failed_latency.p95,
        "failed_latency_sample_size": calls.failed_latency.sample_size,
    }
    for kind, count in calls.tokens.items():
        values |= {f"tokens_{kind}": count.total, f"tokens_{kind}_calls_not_reported": count.calls_not_reported}
    values |= {f"errors.{name}": count for name, count in calls.errors.items()}
    return {prefix + name: value for name, value in values.items()}


def setup(report: SavedReport) -> Iterator[tuple[str, str]]:
    """What the run was made with."""
    about, calls = report.metadata, report.metrics.calls
    yield "subject", about.subject
    yield "model", ", ".join(calls.models if calls else ()) or "not recorded"
    yield "reported_model", ", ".join(calls.reported_models if calls else ()) or "not recorded"
    for stage, prompt in about.prompt_versions.items():
        yield f"prompt.{stage}", prompt
    for name, value in (about.model_settings or {}).items():
        yield f"setting.{name}", "not sent" if value is None else str(value)
    yield "app_version", about.app_version
    yield "dataset_hash", about.dataset_hash or "not recorded"
    yield "commit", about.commit or "not known"
    yield "uncommitted_changes", "not known" if about.uncommitted_changes is None else str(about.uncommitted_changes)
    yield "python_version", about.python_version


def _label(report: SavedReport) -> str:
    kind = report.metrics.replies
    return "" if kind == "model" else f"[{kind.replace('_', ' ').upper()}, NOT A MODEL] "


def _experiment(report: SavedReport) -> str:
    about = report.metadata
    return f"{_label(report)}{about.dataset} v{about.dataset_version} ({about.dataset_split})"


def _run_name(report: SavedReport) -> str:
    calls = report.metrics.calls
    return f"{_label(report)}{', '.join(calls.models if calls else ()) or report.metadata.subject} {report.metadata.started_at}"


def _notes(report: SavedReport) -> list[str]:
    warnings = outcome_warnings(report.metrics.outcomes, report.metrics.replies == "model")
    return [f"Replies came from: {REPLIES[report.metrics.replies]}.", *warnings]


def _milliseconds(at: str) -> int:
    return int(datetime.fromisoformat(at).timestamp() * 1000)


def _database(store: Path) -> str:
    return f"sqlite:///{(store.resolve() / 'mlflow.db').as_posix()}"


def _artifacts(store: Path) -> str:
    return (store.resolve() / "artifacts").as_uri()


def server_command(store: Path, port: int) -> list[str]:
    # One worker is enough for one person. Without `--no-serve-artifacts` the server would also accept uploads.
    return [
        *(sys.executable, "-m", "mlflow", "server", "--host", "127.0.0.1", "--port", str(port), "--workers", "1"),
        *("--backend-store-uri", _database(store), "--default-artifact-root", _artifacts(store), "--no-serve-artifacts"),
    ]


def server_environment(environ: Mapping[str, str]) -> dict[str, str]:
    return {name: value for name, value in environ.items() if name.upper() in _KEPT} | _QUIET


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Look at saved evaluation reports in MLflow, on this machine only.")
    commands = parser.add_subparsers(dest="command", required=True)
    adding = commands.add_parser("add", help="put reports in the local store")
    adding.add_argument("reports", nargs="+", type=Path)
    serving = commands.add_parser("serve", help="show the store in a browser")
    serving.add_argument("--port", type=int, default=5000)
    for command in (adding, serving):
        command.add_argument("--store", type=Path, default=STORE, help="folder of the store (default: %(default)s)")
    args = parser.parse_args(argv)

    if find_spec("mlflow") is None:
        print('error: this needs MLflow; run: python -m pip install -e ".[metrics]"', file=sys.stderr)
        print("Without it, use: python -m voice_interviewer.evals.compare", file=sys.stderr)
        return 2
    if args.command == "add":
        try:
            for line in add([load_report(path) for path in args.reports], args.store):
                print_safe(line)
        except (ReportError, StoreError, OSError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        return 0
    if not (args.store / "mlflow.db").is_file():
        print(f"error: there is nothing in {args.store} yet; add a report first", file=sys.stderr)
        return 2
    try:
        check_store(args.store)
    except StoreError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print_safe(f"Open http://127.0.0.1:{args.port} on this machine. Press Ctrl+C to stop.")
    try:
        done = subprocess.run(server_command(args.store, args.port), env=server_environment(os.environ), cwd=args.store)
        return 2 if done.returncode else 0  # MLflow has printed why.
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
