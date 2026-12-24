"""Hold an interview: take an answer, get the interviewer's reply and store both.

    record = create_session(store, "user-1", approved_plan)
    result = take_step(store, model, user_id="user-1", session_id=record.session.id, request_id="r1")
    result.turn.text     # the first question
    result = take_step(..., request_id="r2", answer="I fixed a slow query.")
    result.record.ended  # True once the interview is over

The answer is stored before the model is called. If the call fails, repeat the
same request: the answer is not added again. If it can never get a reply, for
example because the provider's filter blocks it, `skip_answer` goes on without it.
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

from voice_interviewer.interviewer import PROMPT_VERSION, Limits, Move, ask_again, next_move
from voice_interviewer.model.interface import CallMetadata, InvalidOutputError, ModelError, TextModel
from voice_interviewer.plan import ApprovedPlan
from voice_interviewer.record import CallRecord, SessionRecord, SessionStateError, Step, new_record
from voice_interviewer.session import Evidence, Turn
from voice_interviewer.store import SessionConflictError, SessionStore

Clock = Callable[[], datetime]


class RequestMismatchError(ValueError):
    """The request id was already used with a different answer."""


@dataclass(frozen=True)
class StepResult:
    turn: Turn  # What the interviewer said in reply to this request.
    record: SessionRecord  # The session as it is now.


def _utc_now() -> datetime:
    return datetime.now(UTC)


def create_session(
    store: SessionStore,
    user_id: str,
    approved_plan: ApprovedPlan,
    *,
    limits: Limits = Limits(),
    session_id: str | None = None,
    clock: Clock = _utc_now,
) -> SessionRecord:
    """Start a record for one interview. The plan and the limits stay the same for the whole session.

    Leave `session_id` out where several people share a store. A random id
    cannot reveal someone else's session by being taken.
    """
    record = new_record(
        session_id=session_id or uuid4().hex, owner_id=user_id, approved_plan=approved_plan, at=clock(), limits=limits
    )
    store.create(user_id, record)
    return record


def take_step(
    store: SessionStore,
    model: TextModel,
    *,
    user_id: str,
    session_id: str,
    request_id: str,
    answer: str | None = None,
    clock: Clock = _utc_now,
) -> StepResult:
    """Store the candidate's answer, get the interviewer's reply and store that with its evidence.

    Leave `answer` out to open the interview. The caller chooses a new
    `request_id` for each answer. Repeating a request returns the stored reply,
    or tries again if there is none yet. An answer over the length limit is
    kept, but the reply asks for a shorter one and no model reads it.

    Raises `SessionNotFoundError`, `RequestMismatchError`, `SessionStateError` if
    the session has ended or waits for another request, `ValueError` for an
    answer that is blank, missing or not expected, and `ModelError` if the model
    gives no usable reply. After a `ModelError` only the answer and the calls
    have been stored.
    """
    record = _update(store, user_id, session_id, lambda record: _with_answer(record, request_id, answer))
    if record.step(request_id).reply_turn is None:
        move = failure = None
        try:
            # No lock is held here. While this step waits, no other can add turns or evidence.
            move = next_move(record.session, record.progress(clock()), model, record.limits, record.set_aside())
            calls = _call_records(request_id, move.calls[:-1], move.calls[-1:], error=None)
        except ModelError as error:
            failure = error
            calls = _call_records(request_id, error.earlier_calls, [error.metadata], error=type(error).__name__)
        record = _update(
            store, user_id, session_id, lambda record: _with_reply(record, request_id, move, calls, clock())
        )
        if record.step(request_id).reply_turn is None:
            raise failure or SessionStateError("the session has ended, so the reply was not stored")
    return StepResult(record.turn(record.step(request_id).reply_turn), record)


def keep_answer(store: SessionStore, user_id: str, session_id: str, request_id: str, answer: str) -> SessionRecord:
    """Store an answer without asking for a reply, for a candidate who is leaving. It waits like after a failed call."""
    return _update(store, user_id, session_id, lambda record: _with_answer(record, request_id, answer))


def skip_answer(store: SessionStore, user_id: str, session_id: str, *, clock: Clock = _utc_now) -> StepResult:
    """Go on without the answer that waits for a reply. No model is called.

    The answer stays in the record as unread, and no later request contains it.
    The reply asks the candidate to say it in other words or to move on. Raises
    `SessionStateError` if no answer is waiting.
    """

    def skip(record: SessionRecord) -> SessionRecord:
        waiting = record.waiting()
        if record.ended or waiting is None or waiting.answer_turn is None:
            raise SessionStateError("no answer is waiting for a reply")
        return _with_reply(record, waiting.request_id, ask_again(record.session), (), clock())

    record = _update(store, user_id, session_id, skip)
    return StepResult(record.session.turns[-1], record)


def close_session(
    store: SessionStore,
    user_id: str,
    session_id: str,
    how: Literal["candidate_stopped", "abandoned", "failed"],
    *,
    clock: Clock = _utc_now,
) -> SessionRecord:
    """End the interview without a reply: the candidate chose to stop, went away, or it cannot go on."""

    if how not in ("candidate_stopped", "abandoned", "failed"):
        raise ValueError("a session can only be closed as candidate_stopped, abandoned or failed")

    def close(record: SessionRecord) -> SessionRecord:
        if how == "candidate_stopped":
            return record.changed(history=record.moved_to("finished", clock(), how))
        return record.changed(history=record.moved_to(how, clock()))

    return _update(store, user_id, session_id, close)


def resume_session(store: SessionStore, user_id: str, session_id: str, *, clock: Clock = _utc_now) -> SessionRecord:
    """Go on after a stop the candidate may not have intended. Completed interviews and limits are final.

    The status becomes what it was before the end, so the clock of an interview
    that was never opened still starts at its first question.
    """

    def resume(record: SessionRecord) -> SessionRecord:
        if not record.ended:
            raise SessionStateError("the session has not ended")
        return record.changed(history=record.moved_to(record.history[-2].status, clock()))

    return _update(store, user_id, session_id, resume)


def _update(
    store: SessionStore, user_id: str, session_id: str, change: Callable[[SessionRecord], SessionRecord]
) -> SessionRecord:
    """Apply the change to the latest version. If another request got in first, apply it to the new latest one."""
    while True:
        before = store.load(user_id, session_id)
        after = change(before)
        if after is before:
            return before
        try:
            store.save(user_id, after)
        except SessionConflictError:
            continue
        return after


def _with_answer(record: SessionRecord, request_id: str, answer: str | None) -> SessionRecord:
    """The record with a step for this request, unless it has one already."""
    step = record.step(request_id)
    if step:
        turn = record.turn(step.answer_turn)
        if answer != (turn.text if turn else None):
            raise RequestMismatchError(f"request {request_id!r} was already used with a different answer")
        if step.reply_turn is not None:
            return record
    if record.ended:
        raise SessionStateError("the session has ended")
    if step:
        return record
    if waiting := record.waiting():
        raise SessionStateError(f"an earlier request has no reply yet; repeat request {waiting.request_id!r} first")

    turns = record.session.turns
    if answer is None and turns:
        raise ValueError("an answer is needed")
    if answer is not None and not turns:
        raise ValueError("the interview must be opened first, without an answer")
    if answer is not None:
        turns += (Turn(id=f"t{len(turns) + 1}", speaker="candidate", text=answer, asks_about=()),)
    step = Step(
        request_id=request_id,
        answer_turn=turns[-1].id if turns else None,
        answer_read=False,
        reply_turn=None,
        action=None,
        competency_id=None,
    )
    return record.changed(session=record.session.model_copy(update={"turns": turns}), steps=(*record.steps, step))


def _with_reply(
    record: SessionRecord, request_id: str, move: Move | None, calls: tuple[CallRecord, ...], now: datetime
) -> SessionRecord:
    """The record with these calls, and with the move if there is one and its step still waits for it."""
    calls = record.calls + calls
    step = record.step(request_id)
    if move is None or step.reply_turn is not None or record.ended:
        return record.changed(calls=calls)

    session = record.session
    reply = Turn(
        id=f"t{len(session.turns) + 1}",
        speaker="interviewer",
        text=move.text,
        asks_about=(move.asks_about,) if move.asks_about else (),
    )
    corrected = {item.id: item for item in move.corrected_evidence}
    evidence = tuple(corrected.get(item.id, item) for item in session.evidence)
    evidence += _without_repeats(move.evidence, evidence)
    step = step.model_copy(
        update={
            "reply_turn": reply.id,
            "answer_read": step.answer_turn is not None and bool(move.calls),
            "action": move.action,
            "competency_id": move.competency_id,
        }
    )
    history = record.history
    if move.end_reason:
        history = record.moved_to("finished", now, move.end_reason)
    elif record.status == "created":
        history = record.moved_to("in_progress", now)
    return record.changed(
        session=session.model_copy(update={"turns": (*session.turns, reply), "evidence": evidence}),
        history=history,
        steps=(*record.steps[:-1], step),
        calls=calls,
    )


def _call_records(
    request_id: str, rejected: Sequence[CallMetadata], last: Sequence[CallMetadata], error: str | None
) -> tuple[CallRecord, ...]:
    """Records of the calls of one attempt. Only an invalid reply is followed by another call."""
    outcomes = [(call, InvalidOutputError.__name__) for call in rejected] + [(call, error) for call in last]
    return tuple(
        CallRecord(request_id=request_id, prompt_version=PROMPT_VERSION, error=error, metadata=call)
        for call, error in outcomes
    )


def _without_repeats(new: Iterable[Evidence], current: Iterable[Evidence]) -> tuple[Evidence, ...]:
    """Leave out claims that repeat a current one exactly: same competency, turns and words."""
    seen = {_claim(item) for item in current if item.superseded_by_turn is None}
    kept = []
    for item in new:
        if _claim(item) not in seen:
            seen.add(_claim(item))
            kept.append(item)
    return tuple(kept)


def _claim(item: Evidence) -> tuple[str, frozenset[str], str]:
    return item.competency_id, frozenset(item.turn_ids), item.claim
