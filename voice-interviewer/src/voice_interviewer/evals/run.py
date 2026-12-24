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
The run ends with its metrics, which `--report` saves too. `compare` and `viewer`
read them. Calls to the model are measured for these three subjects only.
Exit code: 0 all passed, 1 any failure, 2 any error, broken setup or
unwritable report.
"""

import argparse
import importlib
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from voice_interviewer.config import ConfigError, ModelSettings, load_model_settings
from voice_interviewer.draft import PROMPT_VERSION as DRAFT_PROMPT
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
    PlanExpected,
    load_dataset,
)
from voice_interviewer.evals.draft_check import check_draft
from voice_interviewer.evals.move_check import answer_case, check_move
from voice_interviewer.evals.plan_check import check_plan
from voice_interviewer.evals.report import RunMetrics, describe_metrics, measure, now, run_metadata, write_report
from voice_interviewer.interviewer import PROMPT_VERSION as INTERVIEW_PROMPT
from voice_interviewer.interviewer import Move
from voice_interviewer.metrics import CaseCall
from voice_interviewer.model.interface import (
    CallMetadata,
    InvalidOutputError,
    Message,
    ModelError,
    Reply,
    TextModel,
    create_model,
)
from voice_interviewer.planning import PROMPT_VERSION as PLAN_PROMPT
from voice_interviewer.planning import one_line, prepare_plan

Subject = Callable[[Any], Any]


def always_follow_up(case_input: CaseInput) -> dict:
    """Naive baseline: always asks a follow-up and cites nothing."""
    return {"next_action": "follow_up", "evidence_turns": []}


@cache
def _configured_model() -> TextModel:
    return create_model(load_model_settings(os.environ))


class CallLog:
    """Keeps the metadata of the calls that a subject makes for one case. It keeps nothing that was sent or said."""

    def __init__(self, stage: str, prompt_version: str):
        self.stage, self.prompt_version = stage, prompt_version
        self._seen: list[tuple[CallMetadata, str | None]] = []

    def watch(self, model: TextModel) -> TextModel:
        return _WatchedModel(model, self._seen)

    def take(self, error: BaseException | None) -> list[CaseCall]:
        """The calls since the last `take`, given the error that the subject ended with.

        A check can refuse a reply after the call. Only a refused reply is
        followed by another call, so all but the last were refused.
        """
        refused = InvalidOutputError.__name__
        last = type(error).__name__ if isinstance(error, ModelError) else None
        errors = [name or refused for _, name in self._seen[:-1]] + [name or last for _, name in self._seen[-1:]]
        calls = [
            CaseCall(stage=self.stage, prompt_version=self.prompt_version, error=name, metadata=metadata)
            for (metadata, _), name in zip(self._seen, errors)
        ]
        self._seen.clear()
        return calls


class _WatchedModel:
    def __init__(self, model: TextModel, seen: list[tuple[CallMetadata, str | None]]):
        self._model, self._seen = model, seen

    def generate[T: str | BaseModel](self, messages: Sequence[Message], output_type: type[T] = str) -> Reply[T]:
        try:
            reply = self._model.generate(messages, output_type)
        except ModelError as error:
            self._seen.append((error.metadata, type(error).__name__))
            raise
        self._seen.append((reply.metadata, None))
        return reply


@dataclass(frozen=True)
class ModelSubject:
    answer: Callable[[Any, TextModel], Any]
    stage: str
    prompt_version: str


BUILTIN_SUBJECTS: dict[str, Subject | ModelSubject] = {
    "always-follow-up": always_follow_up,
    "draft-writer": ModelSubject(draft_with_analysis, "draft", DRAFT_PROMPT),
    "interviewer": ModelSubject(answer_case, "interview", INTERVIEW_PROMPT),
    "prepare-plan": ModelSubject(
        lambda case_input, model: prepare_plan(case_input.job_text, case_input.mode, model).plan, "plan", PLAN_PROMPT
    ),
}


class SubjectError(ValueError):
    """Raised when a subject cannot be loaded."""


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    behavior: str
    outcome: str
    reasons: list[str]
    call_details: list[CaseCall] | None  # None if calls were not recorded, which is not the same as none.


@dataclass(frozen=True)
class Report:
    metadata: dict[str, Any]
    counts: dict[str, int]
    metrics: RunMetrics
    results: list[CaseResult]


def run(
    dataset: Dataset,
    subject: Subject | ModelSubject,
    subject_name: str,
    on_output: Callable[[Case, Any], None] | None = None,
    model_for: Callable[[], TextModel] | None = None,
    settings: ModelSettings | None = None,
) -> Report:
    """Run every case. A `ModelSubject` needs `model_for`, which gives its model. `settings` are recorded, not used."""
    log = CallLog(subject.stage, subject.prompt_version) if isinstance(subject, ModelSubject) else None
    metadata = run_metadata(dataset, subject_name, {log.stage: log.prompt_version} if log else {}, settings)

    results = []
    for case in dataset.cases:
        failure = None
        try:
            output = subject.answer(case.input, log.watch(model_for())) if log else subject(case.input)
        except (Exception, SystemExit) as error:  # Any subject failure is recorded, never hidden.
            failure = error
            outcome = "fail" if isinstance(error, InvalidOutputError) else "error"
            reasons = [f"{type(error).__name__}: {error}"]
        else:
            if on_output:
                on_output(case, output)
            reasons = check(case.expected, output)
            outcome = "fail" if reasons else "pass"
        results.append(CaseResult(case.id, case.behavior, outcome, reasons, log.take(failure) if log else None))

    counts = {outcome: sum(r.outcome == outcome for r in results) for outcome in ("pass", "fail", "error")}
    calls = [call for result in results for call in result.call_details] if log else None
    metrics = measure([(result.behavior, result.outcome) for result in results], calls)
    return Report(metadata | {"finished_at": now()}, counts, metrics, results)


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


def load_subject(spec: str) -> Subject | ModelSubject:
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

    settings = None
    if isinstance(subject, ModelSubject):
        try:
            settings = load_model_settings(os.environ)
        except ConfigError:
            pass  # Each case reports it.
    report = run(dataset, subject, args.subject, show_output if args.show_output else None, _configured_model, settings)
    for result in report.results:
        detail = "; ".join(result.reasons)
        print_safe(f"{result.outcome.upper():5} {result.case_id}" + (f"  {detail}" if detail else ""))
    print_safe(f"{report.counts} dataset={dataset.name} v{dataset.version} split={dataset.split} subject={args.subject}")
    for line in describe_metrics(report.metrics):
        print_safe(line)
    if args.report:
        try:
            write_report(args.report, report)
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


if __name__ == "__main__":
    sys.exit(main())
