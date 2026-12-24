"""What the application keeps about one interview, and the rules for changing it.

    created -> in_progress -> finished (with a reason), abandoned or failed

`finished` can also follow `created`, if a limit is reached at once. Only
`candidate_stopped`, `abandoned` and `failed` can be resumed, because the
candidate may not have intended them. A resume is one more entry in the history.
It goes back to the status before the end: `created` if no question was asked yet.
"""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, Field, model_validator

from voice_interviewer.base import ACTIONS, DomainModel, Id, duplicates, raise_problems
from voice_interviewer.interviewer import LimitReason, Limits, ModelEndReason, Progress
from voice_interviewer.model.interface import CallMetadata
from voice_interviewer.plan import ApprovedPlan, require_approved
from voice_interviewer.session import Evidence, Session, Turn

Status = Literal["created", "in_progress", "finished", "abandoned", "failed"]
EndReason = ModelEndReason | LimitReason
_ENDED = ("finished", "abandoned", "failed")


class SessionStateError(ValueError):
    """The session does not allow this now, or ever. Nothing was changed."""


class StatusChange(DomainModel):
    """One entry in a session's history. `end_reason` is set exactly when the status is finished."""

    status: Status
    end_reason: EndReason | None
    at: AwareDatetime

    @model_validator(mode="after")
    def _only_finished_has_a_reason(self) -> Self:
        if (self.status == "finished") != (self.end_reason is not None):
            raise ValueError("end_reason must be set exactly when the status is finished")
        return self


class Step(DomainModel):
    """One request: the candidate's answer, if any, and the interviewer's reply once there is one.

    `answer_read` says whether the model read the answer for evidence. It stays
    False if a limit ended the interview, or if the answer was too long or was
    left unread because no reply to it could be had. `action` and `competency_id` are the
    interviewer's judgement of the answer, as in `Move`.
    """

    request_id: Id
    answer_turn: Id | None  # None for the opening.
    answer_read: bool
    reply_turn: Id | None  # None while the step waits for a reply. Only the last step can.
    action: Literal[ACTIONS] | None
    competency_id: Id | None

    @model_validator(mode="after")
    def _parts_fit(self) -> Self:
        problems = []
        if self.answer_read and (self.answer_turn is None or self.reply_turn is None):
            problems.append("only an answer that has a reply can have been read")
        if self.action and not self.answer_read:
            problems.append("an action needs an answer that was read")
        if (self.action is None) != (self.competency_id is None):
            problems.append("action and competency_id must both be set or both be null")
        raise_problems(problems)
        return self


class CallRecord(DomainModel):
    """One model call, for metrics. It holds nothing that was sent or said.

    `error` is the type of the error, such as `ModelTimeoutError`, or None if the
    model gave a valid move, even one that came too late to be stored.
    """

    request_id: Id
    prompt_version: Id
    error: Id | None
    metadata: CallMetadata


class SessionRecord(DomainModel):
    """One immutable version of everything kept about an interview."""

    owner_id: Id
    version: Annotated[int, Field(ge=1)]
    session: Session
    history: Annotated[tuple[StatusChange, ...], Field(min_length=1)]
    steps: tuple[Step, ...]
    calls: tuple[CallRecord, ...]
    limits: Limits  # What this interview was started with. They stay the same.

    @model_validator(mode="after")
    def _is_consistent(self) -> Self:
        turns = {turn.id: turn.speaker for turn in self.session.turns}
        competencies = {item.id for item in self.session.approved_plan.plan.competencies}
        requests = [step.request_id for step in self.steps]
        problems = [
            f"cannot go from {before.status if before else 'nothing'} to {after.status}"
            for number, (before, after) in enumerate(zip((None, *self.history), self.history))
            if not _can_follow(self.history[:number], after.status)
        ]
        if self.status == "created" and turns:
            problems.append("a session that has turns is not just created")
        if self.status == "in_progress" and not turns:
            problems.append("a session in progress needs a first question")
        problems += [f"duplicate request id {id!r}" for id in duplicates(requests)]
        if any(step.reply_turn is None for step in self.steps[:-1]):
            problems.append("only the last step can wait for a reply")
        used = [id for step in self.steps for id in (step.answer_turn, step.reply_turn) if id is not None]
        if used != list(turns):
            problems.append("the steps do not match the turns")
        for step in self.steps:
            for id, speaker in ((step.answer_turn, "candidate"), (step.reply_turn, "interviewer")):
                if turns.get(id, speaker) != speaker:
                    problems.append(f"turn {id!r} is not a {speaker} turn")
            if step.competency_id is not None and step.competency_id not in competencies:
                problems.append(f"step {step.request_id!r}: unknown competency {step.competency_id!r}")
        unknown = dict.fromkeys(call.request_id for call in self.calls if call.request_id not in requests)
        problems += [f"a call names unknown request {id!r}" for id in unknown]
        raise_problems(problems)
        return self

    @property
    def status(self) -> Status:
        return self.history[-1].status

    @property
    def end_reason(self) -> EndReason | None:
        """Why the interview finished. None if it has not, or if it was abandoned or failed."""
        return self.history[-1].end_reason

    @property
    def ended(self) -> bool:
        return self.status in _ENDED

    def step(self, request_id: str) -> Step | None:
        return next((step for step in self.steps if step.request_id == request_id), None)

    def turn(self, turn_id: str | None) -> Turn | None:
        return next((turn for turn in self.session.turns if turn.id == turn_id), None)

    def waiting(self) -> Step | None:
        """The step that has no reply yet, because the call is running or did not succeed."""
        return self.steps[-1] if self.steps and self.steps[-1].reply_turn is None else None

    def unread_answers(self) -> tuple[str, ...]:
        """Candidate turns that no model has read for evidence, so a correction in them was not applied."""
        return tuple(step.answer_turn for step in self.steps if step.answer_turn is not None and not step.answer_read)

    def set_aside(self) -> tuple[str, ...]:
        """Unread answers that the interview went on without. An answer that still waits for a reply is not one."""
        waiting = self.waiting()
        return tuple(id for id in self.unread_answers() if waiting is None or id != waiting.answer_turn)

    def gaps(self) -> dict[str, str]:
        """Competencies the interviewer left because the candidate had nothing to offer, and the latest such answer.

        This is the interviewer's reading, not a finding. A competency with
        current evidence is not included. One that was asked about and is not
        here either was not answered or got an answer that settled nothing.
        """
        found = {item.competency_id for item in self.session.active_evidence()}
        return {
            step.competency_id: step.answer_turn
            for step in self.steps
            if step.action == "no_evidence" and step.competency_id not in found
        }

    def progress(self, now: datetime) -> Progress:
        """Time and calls used so far.

        Time runs from the first question until the interview ends, including the
        candidate's silences, model calls and failures. The time between an end
        and a resume does not count.
        """
        ends = [change.at for change in self.history[1:]] + [now]
        seconds = sum(
            max(0.0, (end - change.at).total_seconds())  # A computer's clock can be set back.
            for change, end in zip(self.history, ends)
            if change.status == "in_progress"
        )
        return Progress(elapsed_seconds=seconds, model_calls=len(self.calls))

    def changed(self, **fields: object) -> Self:
        """The next version, with these changes."""
        return self.model_copy(update={**fields, "version": self.version + 1})

    def moved_to(self, status: Status, at: datetime, end_reason: EndReason | None = None) -> tuple[StatusChange, ...]:
        """The history with one more change, or `SessionStateError` if it is not allowed."""
        if not _can_follow(self.history, status):
            raise SessionStateError(f"the session cannot go from {self.status} to {status}")
        return (*self.history, StatusChange(status=status, end_reason=end_reason, at=at))

    def check_follows(self, before: Self) -> None:
        """Raise `SessionStateError` if this version changes anything that was already recorded.

        Every store calls this before it replaces `before`.
        """
        old, new = before.session, self.session
        problems = []
        if self.owner_id != before.owner_id:
            problems.append("the owner cannot change")
        if new.id != old.id or new.approved_plan != old.approved_plan:
            problems.append("the session id and approved plan cannot change")
        if self.limits != before.limits:
            problems.append("the limits cannot change")
        for name, was, now in (
            ("turns", old.turns, new.turns),
            ("history", before.history, self.history),
            ("calls", before.calls, self.calls),
        ):
            if now[: len(was)] != was:
                problems.append(f"recorded {name} cannot change")
        if len(new.evidence) < len(old.evidence) or not all(map(_same_or_corrected, old.evidence, new.evidence)):
            problems.append("recorded evidence cannot change, except to be corrected once")
        if len(self.steps) < len(before.steps) or not all(map(_same_or_replied, before.steps, self.steps)):
            problems.append("recorded steps cannot change, except to get their reply")
        if before.ended and (new != old or self.steps != before.steps):
            problems.append("the session has ended")
        if problems:
            raise SessionStateError("; ".join(problems))


def new_record(
    *, session_id: str, owner_id: str, approved_plan: ApprovedPlan, at: datetime, limits: Limits = Limits()
) -> SessionRecord:
    """Version 1 of a session. Raises `PlanNotApprovedError` if the plan is not approved."""
    return SessionRecord(
        owner_id=owner_id,
        version=1,
        session=Session(id=session_id, approved_plan=require_approved(approved_plan), turns=(), evidence=()),
        history=(StatusChange(status="created", end_reason=None, at=at),),
        steps=(),
        calls=(),
        limits=limits,
    )


def _can_follow(history: tuple[StatusChange, ...], status: Status) -> bool:
    if not history:
        return status == "created"
    last = history[-1]
    if last.status in _ENDED:
        if len(history) < 2:  # Only in a damaged file: a history starts with created.
            return False
        return last.end_reason in (None, "candidate_stopped") and status == history[-2].status
    return status in _ENDED or (last.status == "created" and status == "in_progress")


def _same_or_corrected(before: Evidence, after: Evidence) -> bool:
    if before.superseded_by_turn is not None:
        return after == before
    return after.model_copy(update={"superseded_by_turn": None}) == before


def _same_or_replied(before: Step, after: Step) -> bool:
    if before.reply_turn is not None:
        return after == before
    return (after.request_id, after.answer_turn) == (before.request_id, before.answer_turn)
