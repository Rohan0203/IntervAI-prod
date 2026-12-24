"""Run synthetic cases from a job text to a draft report, and report what happened at each stage.

    job text -> plan -> automated approval -> interview with a scripted candidate -> draft -> checks

Usage:
    python -m voice_interviewer.evals.end_to_end --dataset evals/end-to-end.json \
        (--fake-replies evals/end-to-end-fake-replies.json | --configured-model) [--show-output] \
        [--report report.json [--include-text]]

With `--fake-replies` every model reply comes from that file, and the output says
so. The results then show only that the parts work together. With
`--configured-model` the same cases use the configured model, which may cost
money: up to 40 calls for each interview, and one each for its plan and draft.

No person approves these plans. The approval names an automated approver, and
the plan, draft and report say so.

The report leaves out what was said. `--include-text` adds the plans,
conversations and drafts to it, for a person to read.

Exit code: 0 all passed, 1 any failure, 2 any error, broken setup or unwritable report.
"""

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from voice_interviewer.base import DomainModel, Id, Text
from voice_interviewer.conduct import close_session, create_session, take_step
from voice_interviewer.config import ConfigError, ModelSettings, load_model_settings
from voice_interviewer.draft import PROMPT_VERSION as DRAFT_PROMPT
from voice_interviewer.draft import Draft, NoAnalysis, prepare_draft, render_draft
from voice_interviewer.evals.dataset import Case, Dataset, DatasetError, FlowInput, ScriptedAnswer, load_dataset
from voice_interviewer.evals.draft_check import check_words, citation_doubts, statement_texts
from voice_interviewer.evals.report import RunMetrics, describe_metrics, measure, now, run_metadata, write_report
from voice_interviewer.evals.run import print_safe
from voice_interviewer.interviewer import PROMPT_VERSION as INTERVIEW_PROMPT
from voice_interviewer.interviewer import Limits
from voice_interviewer.metrics import CaseCall
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import (
    CallMetadata,
    InvalidOutputError,
    ModelError,
    TextModel,
    create_model,
    describe_problems,
)
from voice_interviewer.plan import ApprovedPlan, InterviewPlan
from voice_interviewer.planning import PROMPT_VERSION as PLAN_PROMPT
from voice_interviewer.planning import one_line, prepare_plan, render_plan
from voice_interviewer.record import SessionRecord
from voice_interviewer.session import Turn
from voice_interviewer.store import InMemorySessionStore

AUTOMATED_APPROVER = "AUTOMATED APPROVER OF A SYNTHETIC TEST RUN - NO PERSON HAS READ THIS PLAN"
STAGES = ("plan", "approval", "interview", "draft", "checks")
PROMPTS = {"plan": PLAN_PROMPT, "interview": INTERVIEW_PROMPT, "draft": DRAFT_PROMPT}
LIMITS = Limits(max_model_calls=40)
_USER = "synthetic-run"
_TEXT_NOTE = "This contains what was said in the interviews. Treat it like a transcript, and do not commit or share it."


@dataclass(frozen=True)
class FlowResult:
    """What happened in one case. It holds nothing that was said.

    Each stage is ok, fail, error or not_run, and approval is `automated` instead
    of ok. `draft` is also not_run if there was no answer for a model to analyse.
    """

    case_id: str
    behavior: str
    outcome: str  # pass, fail or error, as in `run`.
    stages: dict[str, str]
    reasons: list[str]
    scripted_fake: bool  # Whether the fake was chosen as the source of replies, even if it gave none.
    models: list[str]
    calls: dict[str, dict[str, int]]  # For each stage, its model calls and how many of them failed.
    call_details: list[CaseCall]
    answers: int
    end_reason: str | None
    coverage: dict[str, str]


@dataclass(frozen=True)
class FlowReport:
    metadata: dict[str, Any]
    counts: dict[str, int]
    stage_counts: dict[str, dict[str, int]]
    metrics: RunMetrics
    results: list[FlowResult]


class ScriptedCandidate:
    """Answers by what the question is about: the competency's name first, then the words of the question."""

    def __init__(self, flow: FlowInput):
        self._flow = flow
        self._left = {topic.id: list(topic.answers) for topic in flow.topics}
        self.reached: set[str] = set()
        self.said: list[ScriptedAnswer] = []

    def answer(self, question: Turn, names: Mapping[str, str]) -> str:
        for text in (" ".join(names[id] for id in question.asks_about), question.text):
            for topic in self._flow.topics:
                if any(word.casefold() in text.casefold() for word in topic.keywords):
                    self.reached.add(topic.id)
                    if not self._left[topic.id]:
                        return self._flow.otherwise
                    self.said.append(self._left[topic.id].pop(0))
                    return self.said[-1].text
        return self._flow.otherwise


def approve_automatically(plan: InterviewPlan) -> ApprovedPlan:
    """Approve a plan made from a synthetic job text. It takes no name, so it cannot pass for a person."""
    return plan.approve(approved_by=AUTOMATED_APPROVER, approved_at=datetime.now(UTC))


def run_case(case: Case, model: TextModel, *, scripted: bool) -> tuple[FlowResult, SessionRecord | None, Draft | None]:
    """Run one case as far as it gets. A failed interview still gets a draft from what was recorded."""
    stages = dict.fromkeys(STAGES, "not_run")
    reasons: list[str] = []
    calls: list[CaseCall] = []
    record = draft = None

    def called(stage: str, metadata: CallMetadata, error: str | None) -> None:
        calls.append(CaseCall(stage=stage, prompt_version=PROMPTS[stage], error=error, metadata=metadata))

    def failed(stage: str, error: BaseException) -> None:
        stages[stage] = "fail" if isinstance(error, InvalidOutputError) else "error"
        reasons.append(f"{stage}: {type(error).__name__}: {error}")

    try:
        proposal = prepare_plan(case.input.job_text, case.input.mode, model)
        stages["plan"] = "ok"
        called("plan", proposal.call, None)
    except Exception as error:  # Any failure is recorded, never hidden.
        failed("plan", error)
        if isinstance(error, ModelError):
            called("plan", error.metadata, type(error).__name__)
    else:
        approved = approve_automatically(proposal.plan)
        stages["approval"] = "automated"
        candidate = ScriptedCandidate(case.input)
        record, error = _hold_interview(approved, candidate, model)
        for call in record.calls:
            called("interview", call.metadata, call.error)
        stages["interview"] = "ok"
        if error:
            failed("interview", error)
        try:
            draft = prepare_draft(record, model)
        except Exception as error:
            failed("draft", error)
        else:
            missing = draft.analysis if isinstance(draft.analysis, NoAnalysis) else None
            if missing is None:
                stages["draft"] = "ok"
            elif missing.error:  # Without an error no model was asked, because there was no answer to analyse.
                stages["draft"] = "fail" if missing.error == InvalidOutputError.__name__ else "error"
                reasons.append(f"draft: {missing.error}: {missing.detail}")
            if draft.call:
                called("draft", draft.call, missing.error if missing else None)
            if stages["interview"] == "ok":
                problems = _check(case, candidate, record, draft)
                stages["checks"] = "fail" if problems else "ok"
                reasons += [f"checks: {problem}" for problem in problems]

    outcome = next((outcome for outcome in ("error", "fail") if outcome in stages.values()), "pass")
    result = FlowResult(
        case_id=case.id,
        behavior=case.behavior,
        outcome=outcome,
        stages=stages,
        reasons=reasons,
        scripted_fake=scripted,
        models=sorted({f"{call.metadata.provider} / {call.metadata.deployment}" for call in calls}),
        calls={
            stage: {
                "calls": sum(call.stage == stage for call in calls),
                "failed": sum(call.stage == stage and call.error is not None for call in calls),
            }
            for stage in PROMPTS
        },
        call_details=calls,
        answers=len(draft.answers) if draft else 0,
        end_reason=(record.end_reason or record.status) if record else None,
        coverage=record.session.coverage() if record else {},
    )
    return result, record, draft


def _hold_interview(
    approved: ApprovedPlan, candidate: ScriptedCandidate, model: TextModel
) -> tuple[SessionRecord, Exception | None]:
    """The record of the ended interview, and the error if it could not go on. The call limit makes sure it ends."""
    store = InMemorySessionStore()
    session_id = create_session(store, _USER, approved).session.id
    names = {item.id: item.name for item in approved.plan.competencies}
    answer, number = None, 1
    try:
        while True:
            step = take_step(
                store, model, user_id=_USER, session_id=session_id, request_id=f"r{number}", answer=answer, limits=LIMITS
            )
            if step.record.ended:
                return step.record, None
            answer, number = candidate.answer(step.turn, names), number + 1
    except Exception as error:
        return close_session(store, _USER, session_id, "failed"), error


def _check(case: Case, candidate: ScriptedCandidate, record: SessionRecord, draft: Draft) -> list[str]:
    """What is wrong with a run that got to the end, as far as code can tell."""
    expected = case.expected
    problems = []
    if record.end_reason not in expected.end_reasons:
        problems.append(f"expected end_reason in {list(expected.end_reasons)}, got {record.end_reason!r}")
    problems += [f"topic {id!r} never came up" for id in expected.topics if id not in candidate.reached]

    turn_of = {answer.text: answer.id for answer in draft.answers}
    cited = {id for item in draft.evidence for id in item.turn_ids}
    for answer in candidate.said:
        turn = turn_of[answer.text]
        if answer.evidence == "required" and turn not in cited:
            problems.append(f"no current evidence cites {turn}, which has a specific example")
        if answer.evidence == "forbidden" and turn in cited:
            problems.append(f"current evidence cites {turn}, which has none")

    texts = [(f"evidence {item.id}", item.claim, item.turn_ids) for item in draft.evidence]
    if not isinstance(draft.analysis, NoAnalysis):
        texts += statement_texts(draft)
        problems += citation_doubts(draft)
    return problems + check_words(expected.forbidden, texts)


def run_flow(
    dataset: Dataset,
    model_for: Callable[[Case], TextModel],
    source: str,
    *,
    scripted: bool,
    settings: ModelSettings | None = None,
    on_result: Callable[[Case, FlowResult, SessionRecord | None, Draft | None], None] | None = None,
) -> FlowReport:
    """Run every case. `source` says where the replies come from, and `scripted` whether that is the fake."""
    metadata = run_metadata(dataset, "end-to-end", PROMPTS, settings)
    results = []
    for case in dataset.cases:
        result, record, draft = run_case(case, model_for(case), scripted=scripted)
        results.append(result)
        if on_result:
            on_result(case, result, record, draft)
    outcomes = Counter(result.outcome for result in results)
    stage_counts = {stage: dict(Counter(result.stages[stage] for result in results)) for stage in STAGES}
    return FlowReport(
        metadata=metadata
        | {
            "finished_at": now(),
            "replies_from": source,
            "scripted_fake": scripted,
            "plan_approval": {"approved_by": AUTOMATED_APPROVER, "by_a_person": False},
            "limits": asdict(LIMITS),
        },
        counts={outcome: outcomes[outcome] for outcome in ("pass", "fail", "error")},
        stage_counts=stage_counts,
        metrics=measure(
            [(result.behavior, result.outcome) for result in results],
            [call for result in results for call in result.call_details],
            scripted=scripted,
            stages=stage_counts,
        ),
        results=results,
    )


class ReplyScript(DomainModel):
    """The raw replies for each case, in order: plan, moves, draft. `{"error": "ModelTimeoutError"}` is a failed call."""

    name: Id
    description: Text
    replies: dict[Id, tuple[dict, ...]]


def load_fake_replies(path: Path, dataset: Dataset) -> Callable[[Case], FakeModel]:
    """A fake model for each case. Raises `DatasetError` if the file is not usable."""
    try:
        script = ReplyScript.model_validate_json(path.read_bytes())
    except OSError as error:
        raise DatasetError(f"cannot read fake replies {path}: {error}") from error
    except ValidationError as error:
        raise DatasetError(f"invalid fake replies {path}: {describe_problems(error)}") from error
    if missing := [case.id for case in dataset.cases if case.id not in script.replies]:
        raise DatasetError(f"no fake replies for {', '.join(missing)}")

    errors = {kind.__name__: kind for kind in ModelError.__subclasses__()}

    def entry(raw: dict) -> str | type[ModelError]:
        if raw.keys() != {"error"}:
            return json.dumps(raw)
        if raw["error"] not in errors:
            raise DatasetError(f"unknown error in fake replies: {raw['error']!r}")
        return errors[raw["error"]]

    entries = {id: [entry(raw) for raw in replies] for id, replies in script.replies.items()}
    return lambda case: FakeModel(entries[case.id])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run synthetic cases from a job text to a draft report.")
    parser.add_argument("--dataset", required=True, type=Path)
    replies = parser.add_mutually_exclusive_group(required=True)
    replies.add_argument("--fake-replies", type=Path, help="take every model reply from this file")
    replies.add_argument("--configured-model", action="store_true", help="call the configured model; may cost money")
    parser.add_argument("--report", type=Path, help="write the full JSON report to this path")
    parser.add_argument("--show-output", action="store_true", help="print each plan, conversation and draft")
    parser.add_argument("--include-text", action="store_true", help="add what was said to the report, for a person to read")
    args = parser.parse_args(argv)
    if args.include_text and not args.report:
        parser.error("--include-text needs --report")

    settings = None
    try:
        dataset = load_dataset(args.dataset)
        if dataset.task != "end_to_end":
            raise DatasetError(f"this command needs an end_to_end dataset, not {dataset.task}")
        if args.fake_replies:
            model_for = load_fake_replies(args.fake_replies, dataset)
            source = f"SCRIPTED FAKE: {args.fake_replies.name}"
        else:
            settings = load_model_settings(os.environ)
            configured = create_model(settings)
            model_for, source = lambda case: configured, "configured model"
    except (DatasetError, ConfigError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    print_safe(f"SYNTHETIC END-TO-END RUN. Plans are approved by: {AUTOMATED_APPROVER}")
    print_safe(f"Replies from: {source}")
    scripted = bool(args.fake_replies)
    texts: dict[str, str] = {}

    def keep(case: Case, *outcome: Any) -> None:
        texts[case.id] = describe_run(case, *outcome)
        if args.show_output:
            print_safe(texts[case.id])

    report = run_flow(dataset, model_for, source, scripted=scripted, settings=settings, on_result=keep)
    fake = "[SCRIPTED FAKE] " if scripted else ""
    for result in report.results:
        stages = ", ".join(f"{stage} {outcome}" for stage, outcome in result.stages.items())
        print_safe(f"{result.outcome.upper():5} {fake}{result.case_id}  {stages}")
        for reason in result.reasons:
            print_safe(f"      {one_line(reason)}")
    for stage, counts in report.stage_counts.items():
        print_safe(f"stage {stage}: {counts}")
    print_safe(f"{fake}{report.counts} dataset={dataset.name} v{dataset.version} split={dataset.split}")
    for line in describe_metrics(report.metrics):
        print_safe(line)
    if fake:
        print_safe("Scripted replies show that the parts work together. They say nothing about a model's quality.")
    if args.report:
        extra = {}
        if args.include_text:
            extra["interview_text"] = {"note": _TEXT_NOTE, "cases": {id: text.split("\n") for id, text in texts.items()}}
        try:
            write_report(args.report, report, **extra)
        except OSError as error:
            print(f"error: cannot write report {args.report}: {error}", file=sys.stderr)
            return 2
    if report.counts["error"]:
        return 2
    return 1 if report.counts["fail"] else 0


def describe_run(case: Case, result: FlowResult, record: SessionRecord | None, draft: Draft | None) -> str:
    """The plan, conversation and draft of one case, with what a person should look for."""
    title = f"===== {case.id}{' [SCRIPTED FAKE]' if result.scripted_fake else ''}"
    lines = []
    if record:
        lines += [f"\n{title}: plan, as given to the automated approver =====", render_plan(record.session.approved_plan.plan)]
    lines.append(f"\n{title}: conversation with a scripted candidate =====")
    lines += [f"{turn.id} {turn.speaker}: {one_line(turn.text)}" for turn in (record.session.turns if record else ())]
    lines += [f"\n{title}: draft =====", render_draft(draft) if draft else "There is no draft."]
    return "\n".join([*lines, f"\nREAD FOR: {case.expected.read_for}\n"])


if __name__ == "__main__":
    sys.exit(main())
