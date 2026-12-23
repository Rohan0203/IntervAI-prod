"""Run a subject against an evaluation dataset.

Outcomes per case:
- pass: the output matches the expected action and evidence turns.
- fail: the subject answered, but wrongly or with malformed output.
- error: the subject raised or tried to exit, so the case says nothing about its quality.

Usage:
    python -m voice_interviewer.evals.run --dataset evals/interview-core.json \
        --subject always-follow-up [--report report.json]

`--subject` is a built-in name or `module:function`. A subject is a callable
taking a `CaseInput` and returning {"next_action": str, "evidence_turns": [str]}.
Exit code: 0 all passed, 1 any failure, 2 any error, broken setup or
unwritable report.
"""

import argparse
import importlib
import json
import platform
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

from voice_interviewer.evals.dataset import ACTIONS, CaseInput, Dataset, DatasetError, Expected, load_dataset

Subject = Callable[[CaseInput], Any]


def always_follow_up(case_input: CaseInput) -> dict:
    """Naive baseline: always asks a follow-up and cites nothing."""
    return {"next_action": "follow_up", "evidence_turns": []}


BUILTIN_SUBJECTS: dict[str, Subject] = {"always-follow-up": always_follow_up}


class SubjectError(ValueError):
    """Raised when a subject cannot be loaded."""


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    behavior: str
    outcome: str
    reasons: list[str]


@dataclass(frozen=True)
class Report:
    metadata: dict[str, Any]
    counts: dict[str, int]
    results: list[CaseResult]


def run(dataset: Dataset, subject: Subject, subject_name: str) -> Report:
    started_at = _now()
    results = []
    for case in dataset.cases:
        try:
            output = subject(case.input)
        except (Exception, SystemExit) as error:  # Any subject failure is recorded, never hidden.
            results.append(CaseResult(case.id, case.behavior, "error", [f"{type(error).__name__}: {error}"]))
            continue
        reasons = check(case.expected, output)
        results.append(CaseResult(case.id, case.behavior, "fail" if reasons else "pass", reasons))

    counts = {outcome: sum(r.outcome == outcome for r in results) for outcome in ("pass", "fail", "error")}
    metadata = {
        "dataset": dataset.name,
        "dataset_version": dataset.version,
        "dataset_split": dataset.split,
        "subject": subject_name,
        "app_version": version("voice-interviewer"),
        "python_version": platform.python_version(),
        "started_at": started_at,
        "finished_at": _now(),
    }
    return Report(metadata, counts, results)


def check(expected: Expected, output: Any) -> list[str]:
    """Return the reasons the output does not match; empty means it passes."""
    if not isinstance(output, dict):
        return ["output must be an object"]
    action = output.get("next_action")
    evidence = output.get("evidence_turns")
    reasons = []
    if action not in ACTIONS:
        reasons.append(f"next_action must be one of {ACTIONS}, got {action!r}")
    elif action != expected.next_action:
        reasons.append(f"expected next_action {expected.next_action!r}, got {action!r}")
    if not isinstance(evidence, list) or not all(isinstance(turn, str) for turn in evidence):
        reasons.append("evidence_turns must be a list of turn ids")
    elif sorted(set(evidence)) != sorted(expected.evidence_turns):
        reasons.append(f"expected evidence turns {sorted(expected.evidence_turns)}, got {sorted(set(evidence))}")
    return reasons


def load_subject(spec: str) -> Subject:
    if spec in BUILTIN_SUBJECTS:
        return BUILTIN_SUBJECTS[spec]
    module_name, _, function_name = spec.partition(":")
    if not function_name:
        raise SubjectError(f"unknown subject {spec!r}; use one of {sorted(BUILTIN_SUBJECTS)} or module:function")
    try:
        subject = getattr(importlib.import_module(module_name), function_name)
    except (Exception, SystemExit) as error:  # Importing runs the module's code, so anything can be raised.
        raise SubjectError(f"cannot load subject {spec!r}: {type(error).__name__}: {error}") from error
    if not callable(subject):
        raise SubjectError(f"subject {spec!r} is not callable")
    return subject


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run an evaluation dataset against a subject.")
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--subject", required=True)
    parser.add_argument("--report", type=Path, help="write the full JSON report to this path")
    args = parser.parse_args(argv)

    try:
        dataset = load_dataset(args.dataset)
        subject = load_subject(args.subject)
    except (DatasetError, SubjectError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    report = run(dataset, subject, subject_name=args.subject)
    for result in report.results:
        detail = "; ".join(result.reasons)
        print_safe(f"{result.outcome.upper():5} {result.case_id}" + (f"  {detail}" if detail else ""))
    print_safe(f"{report.counts} dataset={dataset.name} v{dataset.version} split={dataset.split} subject={args.subject}")
    if args.report:
        try:
            args.report.write_text(json.dumps(asdict(report), indent=2), encoding="utf-8")
        except OSError as error:
            print(f"error: cannot write report {args.report}: {error}", file=sys.stderr)
            return 2

    if report.counts["error"]:
        return 2
    return 1 if report.counts["fail"] else 0


def print_safe(text: str) -> None:
    """Print, escaping characters the output encoding lacks (redirected Windows output is often cp1252)."""
    encoding = sys.stdout.encoding or "utf-8"
    print(text.encode(encoding, "backslashreplace").decode(encoding))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


if __name__ == "__main__":
    sys.exit(main())
