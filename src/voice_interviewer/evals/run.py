"""Run a subject against an evaluation dataset.

Outcomes per case:
- pass: the output meets every expectation of the case.
- fail: the subject answered, but wrongly or with malformed output. This includes
  `InvalidOutputError`, which means the model replied with something unusable.
- error: the subject raised anything else or tried to exit, so the case says nothing about its quality.

Usage:
    python -m voice_interviewer.evals.run --dataset evals/interview-core.json \
        --subject always-follow-up [--report report.json] [--show-output]
    python -m voice_interviewer.evals.run --dataset evals/interview-moves.json --subject interviewer
    python -m voice_interviewer.evals.run --dataset evals/plan-preparation.json --subject prepare-plan
    python -m voice_interviewer.evals.run --dataset evals/interview-drafts.json --subject draft-writer

`--subject` is a built-in name or `module:function`. A subject is a callable.
For an interview_step dataset it takes a `CaseInput` and returns
{"next_action": str, "evidence_turns": [str]}. For an interview_move dataset it
takes a `Session` and returns a `Move`. For a plan_preparation dataset it takes a
`PlanCaseInput` and returns an `InterviewPlan`. For an interview_draft dataset it
takes a `SessionRecord` and returns a `Draft`. `interviewer` works on both
interview tasks. It, `prepare-plan` and `draft-writer` call the configured model,
which may cost money. An end_to_end dataset needs `voice_interviewer.evals.end_to_end`.
`--show-output` prints what the subject said, for a person to read.
Exit code: 0 all passed, 1 any failure, 2 any error, broken setup or
unwritable report.
"""

import argparse
import importlib
import json
import os
import platform
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import cache
from importlib.metadata import version
from pathlib import Path
from typing import Any

from voice_interviewer.config import load_model_settings
from voice_interviewer.draft import Analysis, Draft, draft_with_analysis
from voice_interviewer.evals.dataset import (
    ACTIONS,
    Case,
    CaseInput,
    Dataset,
    DatasetError,
    DraftExpected,
    Expected,
    MoveExpected,
    PlanCaseInput,
    PlanExpected,
    load_dataset,
)
from voice_interviewer.evals.draft_check import check_draft
from voice_interviewer.evals.move_check import answer_case, check_move
from voice_interviewer.evals.plan_check import check_plan
from voice_interviewer.interviewer import Move
from voice_interviewer.model.interface import InvalidOutputError, TextModel, create_model
from voice_interviewer.plan import InterviewPlan
from voice_interviewer.planning import one_line, prepare_plan
from voice_interviewer.record import SessionRecord
from voice_interviewer.session import Session

Subject = Callable[[Any], Any]


def always_follow_up(case_input: CaseInput) -> dict:
    """Naive baseline: always asks a follow-up and cites nothing."""
    return {"next_action": "follow_up", "evidence_turns": []}


@cache
def _configured_model() -> TextModel:
    return create_model(load_model_settings(os.environ))


def prepare_plan_with_configured_model(case_input: PlanCaseInput) -> InterviewPlan:
    return prepare_plan(case_input.job_text, case_input.mode, _configured_model()).plan


def interview_with_configured_model(case_input: CaseInput | Session) -> dict | Move:
    return answer_case(case_input, _configured_model())


def draft_with_configured_model(case_input: SessionRecord) -> Draft:
    return draft_with_analysis(case_input, _configured_model())


BUILTIN_SUBJECTS: dict[str, Subject] = {
    "always-follow-up": always_follow_up,
    "draft-writer": draft_with_configured_model,
    "interviewer": interview_with_configured_model,
    "prepare-plan": prepare_plan_with_configured_model,
}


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


def run(
    dataset: Dataset, subject: Subject, subject_name: str, on_output: Callable[[Case, Any], None] | None = None
) -> Report:
    started_at = now()
    results = []
    for case in dataset.cases:
        try:
            output = subject(case.input)
        except InvalidOutputError as error:
            reasons = [f"{type(error).__name__}: {error}"]
        except (Exception, SystemExit) as error:  # Any subject failure is recorded, never hidden.
            results.append(CaseResult(case.id, case.behavior, "error", [f"{type(error).__name__}: {error}"]))
            continue
        else:
            if on_output:
                on_output(case, output)
            reasons = check(case.expected, output)
        results.append(CaseResult(case.id, case.behavior, "fail" if reasons else "pass", reasons))

    counts = {outcome: sum(r.outcome == outcome for r in results) for outcome in ("pass", "fail", "error")}
    return Report(run_metadata(dataset, subject_name, started_at), counts, results)


def run_metadata(dataset: Dataset, subject_name: str, started_at: str) -> dict[str, Any]:
    """What a run that ends now was made with."""
    return {
        "dataset": dataset.name,
        "dataset_version": dataset.version,
        "dataset_split": dataset.split,
        "subject": subject_name,
        "app_version": version("voice-interviewer"),
        "python_version": platform.python_version(),
        "started_at": started_at,
        "finished_at": now(),
    }


def check(expected: Expected | MoveExpected | PlanExpected | DraftExpected, output: Any) -> list[str]:
    """Return the reasons the output does not match; empty means it passes."""
    if isinstance(expected, MoveExpected):
        return check_move(expected, output)
    if isinstance(expected, PlanExpected):
        return check_plan(expected, output)
    if isinstance(expected, DraftExpected):
        return check_draft(expected, output)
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
    parser.add_argument("--show-output", action="store_true", help="print what the subject returned for each case")
    args = parser.parse_args(argv)

    try:
        dataset = load_dataset(args.dataset)
        if dataset.task == "end_to_end":
            raise DatasetError("run this dataset with voice_interviewer.evals.end_to_end")
        subject = load_subject(args.subject)
    except (DatasetError, SubjectError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    report = run(dataset, subject, args.subject, show_output if args.show_output else None)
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


def show_output(case: Case, output: Any) -> None:
    """Print one output, and for a move or draft what a person should look for in its words."""
    if isinstance(output, Draft) and isinstance(output.analysis, Analysis):
        words = "".join(
            f"\n  {where}: {one_line(item.text)}" + "".join(f"\n    ! CHECK: {doubt}" for doubt in output.doubts(item))
            for where, item in output.analysis.statements()
        )
    else:
        words = " ".join(output.text.split()) if isinstance(output, Move) else repr(output)
    print_safe(f"OUTPUT {case.id}  {words}")
    if isinstance(case.expected, (MoveExpected, DraftExpected)):
        print_safe(f"  READ FOR: {case.expected.read_for}")


def print_safe(text: str) -> None:
    """Print, escaping characters the output encoding lacks (redirected Windows output is often cp1252)."""
    encoding = sys.stdout.encoding or "utf-8"
    print(text.encode(encoding, "backslashreplace").decode(encoding))


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


if __name__ == "__main__":
    sys.exit(main())
