"""Compare saved reports of the same cases, for example of two deployments or two prompt versions.

Usage:
    python -m voice_interviewer.evals.compare first.json second.json [third.json ...]

The reports come from `evals.run` or `evals.end_to_end` with `--report`. This
needs no extra package, reads only figures and names, and sends nothing.

Reports of different datasets, dataset versions or cases are refused, also if the
cases were changed without a new version, because
their results cannot be compared. Everything else that could mislead is a `!` line
at the top. It shows differences and never says which run is better.

Exit code: 0 compared, 2 a report is not usable or the runs cannot be compared.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from itertools import combinations
from pathlib import Path
from string import ascii_uppercase

from voice_interviewer.evals.report import (
    REPLIES,
    ReportError,
    SavedReport,
    describe_code,
    describe_rate,
    load_report,
    outcome_warnings,
)
from voice_interviewer.evals.run import print_safe
from voice_interviewer.metrics import CallSummary, describe_latency, describe_tokens


def compare(runs: Sequence[SavedReport]) -> list[str]:
    """The comparison as lines of text. Raises `ReportError` if the runs do not have the same cases."""
    if not 2 <= len(runs) <= len(ascii_uppercase):
        raise ReportError(f"compare needs from 2 to {len(ascii_uppercase)} reports")
    _require_same_cases(runs)
    named = list(zip(ascii_uppercase, runs))
    about = runs[0].metadata
    lines = [
        f"COMPARISON OF {len(runs)} RUNS: {about.dataset} v{about.dataset_version}, {about.dataset_split}, {runs[0].metrics.outcomes.cases} cases",
        *(f"! {warning}" for warning in _warnings(named)),
        "",
        *_table([("", [name for name, _ in named]), *_rows(runs)]),
        "",
        *_changed_cases(named),
    ]
    return lines


def _require_same_cases(runs: Sequence[SavedReport]) -> None:
    for name, of in (
        ("datasets", lambda run: run.metadata.dataset),
        ("dataset versions", lambda run: run.metadata.dataset_version),
        ("dataset splits", lambda run: run.metadata.dataset_split),
    ):
        found = list(dict.fromkeys(str(of(run)) for run in runs))
        if len(found) > 1:
            raise ReportError(f"these runs cannot be compared: they used different {name}: {', '.join(found)}")
    if len({run.metadata.dataset_hash for run in runs} - {None}) > 1:
        raise ReportError("these runs cannot be compared: the cases were changed without a new dataset version")
    if len({frozenset((case.case_id, case.behavior) for case in run.results) for run in runs}) > 1:
        raise ReportError("these runs cannot be compared: they have the same dataset version but different cases")


def _warnings(named: list[tuple[str, SavedReport]]) -> list[str]:
    runs = [run for _, run in named]
    found = [f"{name}: replies came from {REPLIES[run.metrics.replies]}." for name, run in named if not _real(run)]
    if len({run.metrics.replies for run in runs}) > 1:
        found.append("The replies came from different kinds of source. DO NOT compare their results or times.")

    differs = [name for name, of in _SETUP if len({of(run) for run in runs}) > 1]
    if len(differs) > 1:
        found.append(f"More than one thing differs ({', '.join(differs)}), so no difference can be put down to one of them.")
    elif not differs:
        found.append(_no_difference(runs))
    if unhashed := [name for name, run in named if run.metadata.dataset_hash is None]:
        found.append(f"{', '.join(unhashed)}: the content of the dataset was not recorded, so its cases may differ.")
    unclear = [name for name, run in named if run.metadata.commit is None or run.metadata.uncommitted_changes]
    if unclear:
        found.append(f"{', '.join(unclear)}: the exact code is not known (no commit, or uncommitted changes).")

    for name, run in named:
        found += [f"{name}: {warning}" for warning in outcome_warnings(run.metrics.outcomes, _real(run))]
    rated = [(name, run.metrics.outcomes) for name, run in named if _real(run) and run.metrics.outcomes.judged]
    if overlaps := [f"{a} and {b}" for (a, x), (b, y) in combinations(rated, 2) if x.low <= y.high and y.low <= x.high]:
        found.append(f"The accuracy intervals of {', '.join(overlaps)} overlap, so a difference in accuracy may be chance.")
    return found


def _no_difference(runs: Sequence[SavedReport]) -> str:
    """What can be said if nothing recorded differs. A model or its provider can still give another result."""
    unknown = [name for name, of in _SETUP if any(of(run) in ("not recorded", "not reported") for run in runs)]
    if any(run.metadata.commit is None or run.metadata.uncommitted_changes for run in runs):
        unknown.append("exact code")
    if any(run.metadata.dataset_hash is None for run in runs):
        unknown.append("dataset content")
    if unknown:
        return f"No difference in the setup was recorded, but it can differ in what is not known: {', '.join(unknown)}."
    return (
        "No recorded part of the setup differs. Results can still differ through the model's own variation, "
        "a change at the provider or anything that is not recorded."
    )


def _real(run: SavedReport) -> bool:
    return run.metrics.replies == "model"


def _model(run: SavedReport) -> str:
    return ", ".join(run.metrics.calls.models) if run.metrics.calls and run.metrics.calls.calls else "not recorded"


def _reported_model(run: SavedReport) -> str:
    calls = run.metrics.calls
    return ", ".join(calls.reported_models) or "not reported" if calls else "not recorded"


def _prompts(run: SavedReport) -> str:
    return ", ".join(run.metadata.prompt_versions.values()) or "not recorded"


def _settings(run: SavedReport) -> str:
    settings = run.metadata.model_settings
    if settings is None:
        return "not recorded"
    return ", ".join(f"{name}={'not sent' if value is None else value}" for name, value in settings.items())


def _code(run: SavedReport) -> str:
    return describe_code(run.metadata.commit, run.metadata.uncommitted_changes)


# What can explain a difference in the results.
_SETUP: tuple[tuple[str, Callable[[SavedReport], str]], ...] = (
    ("subject", lambda run: run.metadata.subject),
    ("model", _model),
    ("reported model", _reported_model),
    ("prompts", _prompts),
    ("settings", _settings),
    ("app version", lambda run: run.metadata.app_version),
    ("code", _code),
)


def _rows(runs: Sequence[SavedReport]) -> list[tuple[str, list[str]]]:
    def row(name: str, of: Callable[[SavedReport], object]) -> tuple[str, list[str]]:
        return name, [str(of(run)) for run in runs]

    def calls(of: Callable[[CallSummary], object]) -> Callable[[SavedReport], object]:
        return lambda run: of(run.metrics.calls) if run.metrics.calls else "not recorded"

    judged = set.intersection(*({case.case_id for case in run.results if case.outcome != "error"} for run in runs))
    return [
        row("replies from", lambda run: run.metrics.replies.replace("_", " ").upper() if not _real(run) else "model"),
        row("started", lambda run: run.metadata.started_at),
        *(row(name, of) for name, of in _SETUP),
        row("pass / fail / error", lambda run: "{0.passed} / {0.failed} / {0.errors}".format(run.metrics.outcomes)),
        row("accuracy" if all(map(_real, runs)) else "checks passed", lambda run: describe_rate(run.metrics.outcomes, _real(run))),
        row(
            f"on the {len(judged)} cases judged in every run",
            lambda run: f"{sum(case.case_id in judged and case.outcome == 'pass' for case in run.results)} passed",
        ),
        *(
            row(f"  {name}", lambda run, name=name: describe_rate(run.metrics.behaviors[name], real=False))
            for name in runs[0].metrics.behaviors
        ),
        *(
            row(f"stage {name}", lambda run, name=name: _counts(run.metrics.stages.get(name, {})))
            for name in dict.fromkeys(name for run in runs for name in run.metrics.stages)
        ),
        row("model calls", calls(lambda all: f"{all.calls}, {all.failed} failed, {all.retries} retries")),
        row("call errors", calls(lambda all: _counts(all.errors))),
        row("latency", calls(lambda all: describe_latency(all.latency))),
        row("latency, failed calls", calls(lambda all: describe_latency(all.failed_latency))),
        *(
            row(f"{kind} tokens", calls(lambda all, kind=kind: describe_tokens(all.tokens[kind])))
            for kind in ("input", "output", "cached", "reasoning")
        ),
    ]


def _counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{name} {count}" for name, count in counts.items()) or "none"


def _table(rows: list[tuple[str, list[str]]]) -> list[str]:
    """Short values as columns. A row with a long value is a list, so that nothing is cut off."""
    names = rows[0][1]
    first = max(len(name) for name, _ in rows)
    limit = 34
    lines = []
    for title, values in rows:
        if max(map(len, values)) <= limit:
            lines.append(f"{title:{first}}  " + "  ".join(f"{value:{limit}}" for value in values).rstrip())
        elif len(set(values)) == 1:
            lines.append(f"{title:{first}}  all: {values[0]}")
        else:
            lines += [f"{title if name == names[0] else '':{first}}  {name}: {value}" for name, value in zip(names, values)]
    return lines


def _changed_cases(named: list[tuple[str, SavedReport]]) -> list[str]:
    outcomes = [{case.case_id: case.outcome for case in run.results} for _, run in named]
    changed = [id for id in outcomes[0] if len({run[id] for run in outcomes}) > 1]
    lines = [f"CASES WITH A DIFFERENT RESULT: {len(changed)} of {len(outcomes[0])}"]
    for id in changed:
        lines.append(f"  {id}: " + ", ".join(f"{name} {run[id]}" for (name, _), run in zip(named, outcomes)))
    return lines


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare saved evaluation reports of the same cases.")
    parser.add_argument("reports", nargs="+", type=Path)
    args = parser.parse_args(argv)
    try:
        lines = compare([load_report(path) for path in args.reports])
    except ReportError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    for name, path in zip(ascii_uppercase, args.reports):
        print_safe(f"{name}: {path}")
    for line in lines:
        print_safe(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
