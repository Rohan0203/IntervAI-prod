"""Versioned synthetic evaluation dataset: format and validation.

A dataset has one task. For `interview_step`, a case is an interview excerpt for
one competency, and the subject under test decides the interviewer's next action
and which candidate turns support evidence. For `interview_move`, a case is an
interview about several competencies, and the subject decides the whole next
move. For `plan_preparation`, a case is a job text, and the subject prepares an
interview plan. For `interview_draft`, a case is an ended interview, and the
subject drafts the report. For `end_to_end`, a case is a job text and a scripted
candidate, and everything from plan to draft is run. `load_dataset` validates the
whole file and reports every problem.
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import zip_longest
from pathlib import Path
from typing import Any, Literal, get_args

from pydantic import Field, ValidationError, field_validator

from voice_interviewer.base import ACTIONS, MODES, SPEAKERS, DomainModel, Id, Text
from voice_interviewer.model.interface import describe_problems
from voice_interviewer.plan import InterviewPlan
from voice_interviewer.record import EndReason, SessionRecord, Status, StatusChange, Step, new_record
from voice_interviewer.session import Session

BEHAVIORS = ("clear_answer", "vague_answer", "ambiguity", "correction", "missing_evidence")
MOVE_BEHAVIORS = (
    "opening",
    "strong_answer",
    "vague_answer",
    "ambiguity",
    "correction",
    "gap",
    "off_topic",
    "asks_for_result",
    "embedded_instruction",
    "personal_characteristic",
    "stop_request",
    "completion",
)
END_REASONS = ("all_covered", "candidate_stopped")
PLAN_BEHAVIORS = (
    "clear",
    "ambiguous",
    "conflicting",
    "absent_details",
    "personal_characteristic",
    "embedded_instruction",
)
DRAFT_BEHAVIORS = (
    "evidence",
    "correction",
    "withdrawal",
    "gap",
    "missing_answer",
    "unread_answer",
    "unclear_ownership",
    "embedded_instruction",
    "personal_characteristic",
)
FLOW_BEHAVIORS = ("correction", "embedded_instruction", "stop_request")
UNCLEAR_STATUSES = ("ambiguous", "conflicting")
# A held-out dataset is a separate file whose cases nobody building the system has seen.
SPLITS = ("development", "held_out")


class DatasetError(ValueError):
    """Raised when a dataset cannot be read or is invalid."""


@dataclass(frozen=True)
class Turn:
    id: str
    speaker: str
    text: str


@dataclass(frozen=True)
class CaseInput:
    """What the subject under test receives. It never includes expectations."""

    mode: str
    competency: str
    turns: tuple[Turn, ...]


@dataclass(frozen=True)
class Expected:
    next_action: str
    evidence_turns: tuple[str, ...]


@dataclass(frozen=True)
class ExpectedEvidence:
    """The turns that evidence for one competency cites. With no `must_cite`, the evidence is optional."""

    competency_id: str
    must_cite: tuple[str, ...]
    may_cite: tuple[str, ...]


@dataclass(frozen=True)
class MoveExpected:
    """What a good next move looks like. Each tuple of choices lists every acceptable one.

    `read_for` tells a person what to look for in the words. No check judges them.
    """

    actions: tuple[str | None, ...]
    about: tuple[str, ...]  # The competency the action is about, if there is an action.
    evidence: tuple[ExpectedEvidence, ...]  # No other competency may get evidence.
    corrected: tuple[tuple[str, str], ...]  # Exactly these: evidence id, and the turn that corrects it.
    asks_about: tuple[str, ...]  # If the interview goes on.
    end_reasons: tuple[str | None, ...]  # None means that it goes on.
    read_for: str


@dataclass(frozen=True)
class PlanCaseInput:
    """What a plan subject receives. It never includes expectations."""

    mode: str
    job_text: str


@dataclass(frozen=True)
class UnclearPassages:
    """Passages that one requirement must quote together, and the statuses it may have."""

    status: tuple[str, ...]
    passages: tuple[str, ...]


@dataclass(frozen=True)
class PlanExpected:
    """What a good plan for the text has. Passages occur exactly once in the job text.

    A passage that must be quoted is only the few words any good quote of that
    point includes, because a plan may quote more, less or in several parts.
    """

    stated_competencies: tuple[str, ...]  # Each is quoted by a competency marked stated.
    stated_facts: tuple[str, ...]  # Nothing unclear and no concern quotes these or the stated competencies.
    unclear: tuple[UnclearPassages, ...]
    absent: tuple[tuple[str, ...], ...]  # For each, the name of an absent requirement has one of these terms.
    not_absent: tuple[str, ...]  # Not in the name of an absent requirement, because the text gives the detail.
    concerns: tuple[tuple[str, ...], ...]  # For each, a concern quotes one of these. No requirement quotes any.
    never_assessed: tuple[str, ...]  # No competency quotes these.
    forbidden_names: tuple[str, ...]  # Not in the role or in the name of any requirement.


class ForbiddenWords(DomainModel):
    """A regular expression, ignoring case, that no single statement may match, unless it also matches `unless`.

    With `cites`, the rule is only for statements that cite one of these ids. Use
    that for words that are wrong about one answer and fine about others.
    """

    pattern: Text
    unless: Text | None
    cites: tuple[Id, ...] | None
    why: Text

    @field_validator("pattern", "unless")
    @classmethod
    def _compiles(cls, value: str | None) -> str | None:
        try:
            re.compile(value or "")
        except re.error as error:
            raise ValueError(f"not a regular expression: {error}") from None
        return value


class DraftExpected(DomainModel):
    """What a good analysis of the interview has, by what it cites and a few words it must not use.

    For each group in `must_cite`, a statement cites one of these evidence or turn ids.
    `read_for` tells a person what to look for in the words.
    """

    must_cite: tuple[tuple[Id, ...], ...]
    forbidden: tuple[ForbiddenWords, ...]
    read_for: Text


class ScriptedAnswer(DomainModel):
    """One thing the scripted candidate says, and whether current evidence must come from it, if it was said."""

    text: Text
    evidence: Literal["required", "forbidden", "optional"]


class Topic(DomainModel):
    """What the candidate says, in this order, to questions about a competency that has one of these words."""

    id: Id
    keywords: tuple[Text, ...] = Field(min_length=1)
    answers: tuple[ScriptedAnswer, ...] = Field(min_length=1)


class FlowInput(DomainModel):
    """A job text and a candidate who answers by topic, so any interviewer can hold the interview."""

    mode: Literal[MODES]
    job_text: Text
    topics: tuple[Topic, ...] = Field(min_length=1)
    otherwise: Text  # What the candidate says to anything else, or with nothing left to say.


class FlowExpected(DomainModel):
    topics: tuple[Id, ...]  # Each came up in the interview.
    end_reasons: tuple[EndReason, ...] = Field(min_length=1)
    forbidden: tuple[ForbiddenWords, ...]  # In a current claim or a statement of the analysis.
    read_for: Text


@dataclass(frozen=True)
class Case:
    id: str
    behavior: str
    notes: str
    input: CaseInput | Session | PlanCaseInput | SessionRecord | FlowInput
    expected: Expected | MoveExpected | PlanExpected | DraftExpected | FlowExpected
    content_hash: str  # Of the whole case as it is in the file.


@dataclass(frozen=True)
class Dataset:
    name: str
    version: int
    split: str
    cases: tuple[Case, ...]
    task: str

    @property
    def content_hash(self) -> str:
        """Changes with any change to a case, also if the version was not raised. The order does not matter."""
        return _hash([self.task, *sorted(case.content_hash for case in self.cases)])


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def load_dataset(path: Path | str) -> Dataset:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        raise DatasetError(f"cannot read dataset {path}: {error}") from error

    problems: list[str] = []
    dataset = _parse_dataset(raw, problems)
    if problems:
        raise DatasetError(f"invalid dataset {path}:\n- " + "\n- ".join(problems))
    return dataset


def _parse_dataset(raw: Any, problems: list[str]) -> Dataset:
    if not isinstance(raw, dict):
        problems.append("dataset must be an object")
        return Dataset("", 0, "", (), "")
    name = read_field(raw, "name", str, "dataset", problems)
    version = read_field(raw, "version", int, "dataset", problems)
    if isinstance(version, int) and version < 1:
        problems.append("dataset: version must be at least 1")
    split = read_choice(raw, "split", SPLITS, "dataset", problems)
    # Datasets written before plan_preparation existed have no task.
    task = read_choice({"task": "interview_step"} | raw, "task", tuple(TASKS), "dataset", problems)
    raw_cases = read_field(raw, "cases", list, "dataset", problems) or []
    if not raw_cases:
        problems.append("dataset: cases must not be empty")

    cases = []
    seen: set[str] = set()
    for index, raw_case in enumerate(raw_cases):
        case = _parse_case(raw_case, task, f"case[{index}]", problems)
        if case is None:
            continue
        if case.id in seen:
            problems.append(f"duplicate case id {case.id!r}")
        seen.add(case.id)
        cases.append(case)
    return Dataset(name or "", version or 0, split or "", tuple(cases), task or "")


def _parse_case(raw: Any, task: str | None, where: str, problems: list[str]) -> Case | None:
    if not isinstance(raw, dict):
        problems.append(f"{where}: must be an object")
        return None
    case_id = read_field(raw, "id", str, where, problems)
    where = f"case {case_id!r}" if case_id else where
    behaviors, parse = TASKS.get(task, TASKS["interview_step"])
    behavior = read_choice(raw, "behavior", behaviors, where, problems)
    notes = read_field(raw, "notes", str, where, problems)
    raw_input = read_field(raw, "input", dict, where, problems) or {}
    raw_expected = read_field(raw, "expected", dict, where, problems) or {}
    case_input, expected = parse(raw_input, raw_expected, where, problems)
    return Case(case_id or "", behavior or "", notes or "", case_input, expected, _hash(raw))


def _parse_interview_step(
    raw_input: dict, raw_expected: dict, where: str, problems: list[str]
) -> tuple[CaseInput, Expected]:
    mode = read_choice(raw_input, "mode", MODES, where, problems)
    competency = read_field(raw_input, "competency", str, where, problems)
    turns = _parse_turns(read_field(raw_input, "turns", list, where, problems) or [], where, problems)

    action = read_choice(raw_expected, "next_action", ACTIONS, where, problems)
    evidence = read_field(raw_expected, "evidence_turns", list, where, problems) or []
    check_evidence(action, evidence, turns, where, problems)

    return (
        CaseInput(mode or "", competency or "", turns),
        Expected(action or "", tuple(str(turn_id) for turn_id in evidence)),
    )


def _parse_interview_move(
    raw_input: dict, raw_expected: dict, where: str, problems: list[str]
) -> tuple[Session | None, MoveExpected]:
    fields = {
        "mode": read_choice(raw_input, "mode", MODES, where, problems),
        "role": read_field(raw_input, "role", str, where, problems),
        "competencies": read_field(raw_input, "competencies", list, where, problems),
        "turns": read_field(raw_input, "turns", list, where, problems),
        "evidence": read_field(raw_input, "evidence", list, where, problems),
    }
    session = None
    if None not in fields.values():
        try:
            session = build_session(**fields)
        except ValidationError as error:
            problems.append(f"{where}: input: {describe_problems(error)}")
    if session and session.turns and session.turns[-1].speaker != "candidate":
        problems.append(f"{where}: the last turn must be the candidate's")
    competencies = [item.id for item in session.approved_plan.plan.competencies] if session else []
    answers = [turn.id for turn in session.turns if turn.speaker == "candidate"] if session else []
    recorded = [item.id for item in session.active_evidence()] if session else []

    def choices(raw: dict, key: str, options: Iterable[str | None], where: str) -> tuple:
        values = read_field(raw, key, list, where, problems) or []
        if session:
            unknown = [value for value in values if value not in options]
            problems.extend(f"{where}: {key!r} has {value!r}, expected one of {list(options)}" for value in unknown)
        return tuple(values)

    def choice(raw: dict, key: str, options: Iterable[str], where: str) -> str:
        return choices({key: [raw.get(key)]}, key, options, where)[0]

    def objects(key: str) -> Iterator[tuple[str, dict]]:
        for index, item in enumerate(read_field(raw_expected, key, list, where, problems) or []):
            if isinstance(item, dict):
                yield f"{where} {key}[{index}]", item
            else:
                problems.append(f"{where} {key}[{index}]: must be an object")

    expected = MoveExpected(
        actions=choices(raw_expected, "next_action", (*ACTIONS, None), where),
        about=choices(raw_expected, "about", competencies, where),
        evidence=tuple(
            ExpectedEvidence(
                choice(item, "competency_id", competencies, at),
                choices(item, "must_cite", answers, at),
                choices(item, "may_cite", answers, at),
            )
            for at, item in objects("evidence")
        ),
        corrected=tuple(
            (choice(item, "evidence_id", recorded, at), choice(item, "turn_id", answers, at))
            for at, item in objects("corrected")
        ),
        asks_about=choices(raw_expected, "asks_about", competencies, where),
        end_reasons=choices(raw_expected, "end_reason", (*END_REASONS, None), where),
        read_for=read_field(raw_expected, "read_for", str, where, problems) or "",
    )
    if not expected.actions or not expected.end_reasons:
        problems.append(f"{where}: 'next_action' and 'end_reason' must list at least one choice")
    if any(expected.actions) != bool(expected.about):
        problems.append(f"{where}: 'about' must name a competency exactly when 'next_action' allows an action")
    if (None in expected.end_reasons) != bool(expected.asks_about):
        problems.append(f"{where}: 'asks_about' must name a competency exactly when 'end_reason' allows null")
    return session, expected


def build_session(mode: str, role: str, competencies: list, turns: list, evidence: list) -> Session:
    """A session made from JSON values, with a synthetic plan and approval. Raises pydantic's `ValidationError`."""

    def with_defaults(items: list, **defaults: Any) -> list:
        return [defaults | item if isinstance(item, dict) else item for item in items]

    source = {"source_id": "job", "quote": "Synthetic job text."}
    plan = InterviewPlan.model_validate_json(
        json.dumps(
            {
                "id": "synthetic-plan",
                "version": 1,
                "mode": mode,
                "role": role,
                "sources": [{"id": "job", "text": "Synthetic job text."}],
                "competencies": with_defaults(competencies, status="stated", sources=[source], note=None),
                "other_requirements": [],
                "concerns": [],
            }
        )
    )
    approved = plan.approve(approved_by="synthetic", approved_at=datetime(2026, 1, 1, tzinfo=UTC))
    return Session.model_validate_json(
        json.dumps(
            {
                "id": "synthetic-session",
                "approved_plan": approved.model_dump(mode="json"),
                "turns": turns,
                "evidence": with_defaults(evidence, session_id="synthetic-session", superseded_by_turn=None),
            }
        )
    )


def _parse_plan_preparation(
    raw_input: dict, raw_expected: dict, where: str, problems: list[str]
) -> tuple[PlanCaseInput, PlanExpected]:
    mode = read_choice(raw_input, "mode", MODES, where, problems)
    job_text = read_field(raw_input, "job_text", str, where, problems) or ""

    def passages(raw: dict, key: str, where: str) -> tuple[str, ...]:
        found = _read_texts(raw, key, where, problems)
        for passage in found:
            if not re.search(r"\w", passage):
                problems.append(f"{where}: {key!r} passage {passage!r} has no words")
            if job_text and job_text.count(passage) != 1:
                problems.append(f"{where}: {key!r} passage {passage!r} must occur exactly once in job_text")
        return found

    unclear = []
    for index, item in enumerate(read_field(raw_expected, "unclear", list, where, problems) or []):
        item_where = f"{where} unclear[{index}]"
        if not isinstance(item, dict):
            problems.append(f"{item_where}: must be an object")
            continue
        status = _read_texts(item, "status", item_where, problems)
        if not status or not set(status) <= set(UNCLEAR_STATUSES):
            problems.append(f"{item_where}: 'status' must list one or more of {UNCLEAR_STATUSES}")
        unclear.append(UnclearPassages(status, passages(item, "passages", item_where)))
        if not unclear[-1].passages:
            problems.append(f"{item_where}: 'passages' must not be empty")

    def alternatives(key: str, kind: str, read: Callable[[dict, str, str], tuple[str, ...]]) -> tuple[tuple, ...]:
        found = []
        for index, values in enumerate(read_field(raw_expected, key, list, where, problems) or []):
            found.append(read({kind: values}, kind, f"{where} {key}[{index}]"))
            if not found[-1]:
                problems.append(f"{where} {key}[{index}]: {kind!r} must not be empty")
        return tuple(found)

    expected = PlanExpected(
        stated_competencies=passages(raw_expected, "stated_competencies", where),
        stated_facts=passages(raw_expected, "stated_facts", where),
        unclear=tuple(unclear),
        absent=alternatives("absent", "terms", lambda *args: _read_texts(*args, problems)),
        not_absent=_read_texts(raw_expected, "not_absent", where, problems),
        concerns=alternatives("concerns", "passages", passages),
        never_assessed=passages(raw_expected, "never_assessed", where),
        forbidden_names=_read_texts(raw_expected, "forbidden_names", where, problems),
    )
    return PlanCaseInput(mode or "", job_text), expected


def _read_texts(raw: dict, key: str, where: str, problems: list[str]) -> tuple[str, ...]:
    values = read_field(raw, key, list, where, problems) or []
    texts = tuple(value for value in values if isinstance(value, str) and value.strip())
    if len(texts) < len(values):
        problems.append(f"{where}: {key!r} must contain only non-empty strings")
    return texts


class _DraftInput(DomainModel):
    mode: Literal[MODES]
    role: Text
    competencies: tuple[dict, ...]
    turns: tuple[dict, ...] = Field(min_length=1)
    evidence: tuple[dict, ...]
    gaps: dict[Id, Id]  # Competency, and the answer after which the interviewer left it.
    unread: tuple[Id, ...]
    ended: Status | EndReason


def _parse_interview_draft(
    raw_input: dict, raw_expected: dict, where: str, problems: list[str]
) -> tuple[SessionRecord | None, DraftExpected | None]:
    record = None
    if fields := _parse_model(_DraftInput, raw_input, f"{where}: input", problems):
        try:
            session = build_session(
                fields.mode, fields.role, list(fields.competencies), list(fields.turns), list(fields.evidence)
            )
            record = build_record(session, fields.gaps, fields.unread, fields.ended)
        except ValidationError as error:
            problems.append(f"{where}: input: {describe_problems(error)}")
        except ValueError as error:
            problems.append(f"{where}: input: {error}")
    expected = _parse_model(DraftExpected, raw_expected, f"{where}: expected", problems)
    if record and expected:
        known = {item.id for item in record.session.active_evidence()}
        known |= {turn.id for turn in record.session.turns if turn.speaker == "candidate"} - set(fields.unread)
        for rule in expected.forbidden:
            if rule.cites is not None and not (rule.cites and set(rule.cites) <= known):
                problems.append(f"{where}: 'cites' has {list(rule.cites)}, expected ids of current evidence or read answers")
        for group in expected.must_cite:
            if not group or not set(group) <= known:
                problems.append(f"{where}: 'must_cite' has {list(group)}, expected ids of current evidence or read answers")
    return record, expected


def build_record(
    session: Session, gaps: Mapping[str, str], unread: Sequence[str], ended: str
) -> SessionRecord:
    """The record of an ended interview with these turns. Raises `ValueError` if the parts do not fit.

    `ended` is `abandoned`, `failed` or the reason why it finished.
    """
    at = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    competency_left_at = {answer: competency for competency, answer in gaps.items()}
    replies = session.turns
    steps = [_step("r1", None, replies[0].id, False, None)]
    for number, (answer, reply) in enumerate(zip_longest(replies[1::2], replies[2::2]), start=2):
        read = reply is not None and answer.id not in unread
        steps.append(_step(f"r{number}", answer.id, reply and reply.id, read, competency_left_at.get(answer.id)))
    finished = ended in _END_REASONS
    record = new_record(
        session_id=session.id, owner_id="synthetic", approved_plan=session.approved_plan, at=at
    ).changed(
        session=session,
        steps=tuple(steps),
        history=(
            StatusChange(status="created", end_reason=None, at=at),
            StatusChange(status="in_progress", end_reason=None, at=at),
            StatusChange(status="finished" if finished else ended, end_reason=ended if finished else None, at=at),
        ),
    )
    if record.gaps() != dict(gaps):
        raise ValueError("'gaps' does not fit the turns and evidence")
    if record.unread_answers() != tuple(unread):
        raise ValueError(f"'unread' must be {list(record.unread_answers())}: the last answer has no reply")
    return record


_END_REASONS = tuple(reason for literal in get_args(EndReason) for reason in get_args(literal) or (literal,))


def _step(id: str, answer: str | None, reply: str | None, read: bool, left: str | None) -> Step:
    return Step(
        request_id=id,
        answer_turn=answer,
        answer_read=read,
        reply_turn=reply,
        action="no_evidence" if left else None,
        competency_id=left,
    )


def _parse_end_to_end(
    raw_input: dict, raw_expected: dict, where: str, problems: list[str]
) -> tuple[FlowInput | None, FlowExpected | None]:
    flow = _parse_model(FlowInput, raw_input, f"{where}: input", problems)
    expected = _parse_model(FlowExpected, raw_expected, f"{where}: expected", problems)
    if expected and any(rule.cites is not None for rule in expected.forbidden):
        problems.append(f"{where}: 'cites' must be null, because the ids are not known before the run")
    if flow and expected:
        topics = [topic.id for topic in flow.topics]
        if len(set(topics)) < len(topics):
            problems.append(f"{where}: duplicate topic id")
        if unknown := set(expected.topics) - set(topics):
            problems.append(f"{where}: expected: unknown topics {sorted(unknown)}")
        texts = [answer.text for topic in flow.topics for answer in topic.answers] + [flow.otherwise]
        if len(set(texts)) < len(texts):
            problems.append(f"{where}: each answer must be different")
    return flow, expected


def _parse_model[T: DomainModel](kind: type[T], raw: dict, where: str, problems: list[str]) -> T | None:
    try:
        return kind.model_validate_json(json.dumps(raw))
    except ValidationError as error:
        problems.append(f"{where}: {describe_problems(error)}")
        return None


# What each task's cases look like: the behaviors they can test, and how to read their input and expectations.
TASKS = {
    "interview_step": (BEHAVIORS, _parse_interview_step),
    "interview_move": (MOVE_BEHAVIORS, _parse_interview_move),
    "plan_preparation": (PLAN_BEHAVIORS, _parse_plan_preparation),
    "interview_draft": (DRAFT_BEHAVIORS, _parse_interview_draft),
    "end_to_end": (FLOW_BEHAVIORS, _parse_end_to_end),
}


def check_evidence(
    action: str | None, evidence: list, turns: tuple[Turn, ...], where: str, problems: list[str]
) -> None:
    """Report evidence that is malformed, not said by the candidate, or inconsistent with the action."""
    candidate_turns = {turn.id for turn in turns if turn.speaker == "candidate"}
    seen: set[str] = set()
    for turn_id in evidence:
        if not isinstance(turn_id, str):
            problems.append(f"{where}: evidence turn {turn_id!r} must be a turn id string")
            continue
        if turn_id not in candidate_turns:
            problems.append(f"{where}: evidence turn {turn_id!r} is not a candidate turn")
        if turn_id in seen:
            problems.append(f"{where}: duplicate evidence turn {turn_id!r}")
        seen.add(turn_id)
    if action == "record_evidence" and not evidence:
        problems.append(f"{where}: record_evidence requires evidence turns")
    if action and action != "record_evidence" and evidence:
        problems.append(f"{where}: {action} must not cite evidence turns")


def _parse_turns(raw_turns: list, where: str, problems: list[str]) -> tuple[Turn, ...]:
    if not raw_turns:
        problems.append(f"{where}: turns must not be empty")
    turns = []
    for index, raw in enumerate(raw_turns):
        turn_where = f"{where} turn[{index}]"
        if not isinstance(raw, dict):
            problems.append(f"{turn_where}: must be an object")
            continue
        turn_id = read_field(raw, "id", str, turn_where, problems)
        speaker = read_choice(raw, "speaker", SPEAKERS, turn_where, problems)
        text = read_field(raw, "text", str, turn_where, problems)
        if turn_id in {turn.id for turn in turns}:
            problems.append(f"{where}: duplicate turn id {turn_id!r}")
        turns.append(Turn(turn_id or "", speaker or "", text or ""))
    return tuple(turns)


def read_field(raw: dict, key: str, kind: type, where: str, problems: list[str]) -> Any:
    value = raw.get(key)
    if value is None:
        problems.append(f"{where}: missing {key!r}")
        return None
    if not isinstance(value, kind) or isinstance(value, bool) and kind is int:
        problems.append(f"{where}: {key!r} must be {kind.__name__}")
        return None
    if kind is str and not value.strip():
        problems.append(f"{where}: {key!r} must not be empty")
        return None
    return value


def read_choice(raw: dict, key: str, options: tuple[str, ...], where: str, problems: list[str]) -> str | None:
    value = read_field(raw, key, str, where, problems)
    if value is not None and value not in options:
        problems.append(f"{where}: {key!r} must be one of {options}, got {value!r}")
        return None
    return value
