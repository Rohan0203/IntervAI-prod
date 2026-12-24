"""What every session store must do. A durable store (V3-02) can be added to `STORES` and must pass the same tests."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError
from synthetic import approved_plan, evidence, plan, turn

from voice_interviewer.files import DataFolder, FileSessionStore
from voice_interviewer.interviewer import Limits
from voice_interviewer.model.interface import CallMetadata, Usage
from voice_interviewer.record import CallRecord, SessionRecord, SessionStateError, StatusChange, Step, new_record
from voice_interviewer.store import InMemorySessionStore, SessionConflictError, SessionNotFoundError

STORES = [lambda path: InMemorySessionStore(), lambda path: FileSessionStore(DataFolder(path))]
NOW = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
CALL = CallRecord(
    request_id="r1",
    prompt_version="p1",
    error=None,
    metadata=CallMetadata("fake", "fake", 0.5, 1, "fake-1", Usage(input_tokens=10)),
)


@pytest.fixture(params=STORES, ids=["memory", "files"])
def store(request, tmp_path):
    return request.param(tmp_path / "data")


def status(name, minute=0, end_reason=None):
    return StatusChange(status=name, end_reason=end_reason, at=NOW + timedelta(minutes=minute))


def step(request_id="r1", answer=None, reply=None, read=False, action=None, about=None):
    return Step(
        request_id=request_id,
        answer_turn=answer,
        answer_read=read,
        reply_turn=reply,
        action=action,
        competency_id=about,
    )


def created(session_id="session-1", owner="user-1"):
    return new_record(session_id=session_id, owner_id=owner, approved_plan=approved_plan(), at=NOW)


def started(record=None):
    """The next version: a question, an answer and a closing reply that recorded evidence."""
    record = record or created()
    turns = (turn("t1", "interviewer", asks_about=("debugging",)), turn("t2", "candidate"), turn("t3", "interviewer"))
    return record.changed(
        session=record.session.model_copy(
            update={"turns": turns, "evidence": (evidence(session_id=record.session.id),)}
        ),
        history=(*record.history, status("in_progress")),
        steps=(step(reply="t1"), step("r2", "t2", "t3", True, "record_evidence", "debugging")),
        calls=(CALL,),
    )


def with_session(record, **changes):
    return record.changed(session=record.session.model_copy(update=changes))


def saved(store, record=None):
    """The stored version 2 of the session."""
    store.create("user-1", created())
    store.save("user-1", record or started())
    return store.load("user-1", "session-1")


# Storage


def test_what_was_saved_can_be_loaded(store):
    store.create("user-1", created())
    assert store.load("user-1", "session-1") == created()

    store.save("user-1", started())
    assert store.load("user-1", "session-1") == started()


def test_callers_do_not_share_objects_with_the_store(store):
    record = created()
    store.create("user-1", record)

    assert store.load("user-1", "session-1") is not record
    assert store.load("user-1", "session-1").session is not store.load("user-1", "session-1").session


def test_an_id_can_only_be_created_once(store):
    store.create("user-1", created())
    for owner in ("user-1", "user-2"):
        with pytest.raises(SessionConflictError):
            store.create(owner, created(owner=owner))
    assert store.load("user-1", "session-1") == created()


def test_only_a_new_session_of_the_acting_user_can_be_created(store):
    with pytest.raises(SessionStateError, match="acting user"):
        store.create("user-2", created())
    with pytest.raises(SessionStateError, match="new session"):
        store.create("user-1", started())


# Ownership


def test_a_missing_session_and_someone_elses_look_the_same(store):
    saved(store)
    errors = []
    for user, id in (("user-2", "session-1"), ("user-1", "nothing"), ("", "session-1"), (None, "session-1")):
        with pytest.raises(SessionNotFoundError) as raised:
            store.load(user, id)
        errors.append(str(raised.value))
    for record in (started(), started(created("nothing"))):  # The first is also out of date, which must not show.
        with pytest.raises(SessionNotFoundError) as raised:
            store.save("user-2", record)
        errors.append(str(raised.value))
    assert len(set(errors)) == 1


def test_one_session_cannot_be_written_over_another(store):
    saved(store)
    store.create("user-1", created("session-2"))
    other = store.load("user-1", "session-2")

    with pytest.raises(ValidationError, match="belongs to session 'session-1', not 'session-2'"):
        with_session(other, turns=started().session.turns, evidence=started().session.evidence)
    with pytest.raises(ValidationError, match="belongs to session"):
        other.session.model_copy(update={"id": "session-3", "evidence": started().session.evidence})


# Lost updates


def test_a_save_based_on_an_old_version_is_refused(store):
    current = saved(store)
    store.save("user-1", current.changed(calls=(CALL, CALL)))

    with pytest.raises(SessionConflictError):
        store.save("user-1", current.changed(calls=(CALL, CALL, CALL)))
    assert len(store.load("user-1", "session-1").calls) == 2


def test_of_many_simultaneous_saves_only_one_wins(store):
    current = saved(store)

    def save(number):
        try:
            store.save("user-1", current.changed(calls=(CALL,) * (number + 2)))
        except SessionConflictError:
            return None
        return number + 2

    with ThreadPoolExecutor(8) as pool:
        winners = [count for count in pool.map(save, range(16)) if count]
    assert len(winners) == 1
    assert len(store.load("user-1", "session-1").calls) == winners[0]


# What a save may change

OTHER_PLAN = plan(role="Platform engineer").approve(approved_by="reviewer-1", approved_at=NOW)
LATER_APPROVAL = plan().approve(approved_by="someone-else", approved_at=NOW)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda old: with_session(old, approved_plan=OTHER_PLAN), "approved plan"),
        (lambda old: with_session(old, approved_plan=LATER_APPROVAL), "approved plan"),
        (lambda old: old.changed(owner_id="user-2"), "owner"),
        (lambda old: old.changed(limits=Limits(max_model_calls=999)), "limits"),
        (lambda old: with_session(old, turns=(turn("t1", "interviewer"), *old.session.turns[1:])), "turns"),
        (lambda old: with_session(old, evidence=()), "evidence"),
        (lambda old: with_session(old, evidence=(evidence(claim="Another claim."),)), "evidence"),
        (lambda old: old.changed(calls=()), "calls"),
        (lambda old: old.changed(history=(old.history[0], status("in_progress", 5))), "history"),
        (
            lambda old: old.changed(steps=(old.steps[0], step("r9", "t2", "t3", True, "record_evidence", "debugging"))),
            "steps",
        ),
        (
            lambda old: old.changed(steps=(old.steps[0], step("r2", "t2", "t3", True, "no_evidence", "debugging"))),
            "steps",
        ),
    ],
    ids=["plan", "approval", "owner", "limits", "turn", "evidence lost", "claim", "calls", "history", "step", "action"],
)
def test_what_was_recorded_cannot_be_replaced(store, change, problem):
    current = saved(store)

    with pytest.raises(SessionStateError, match=problem):
        store.save("user-1", change(current))
    assert store.load("user-1", "session-1") == current


def test_evidence_can_be_corrected_once(store):
    current = saved(store)
    turns = (*current.session.turns, turn("t4", "candidate"))
    corrected = current.changed(
        session=current.session.model_copy(
            update={"turns": turns, "evidence": (evidence(superseded_by_turn="t4"),)}
        ),
        steps=(*current.steps, step("r3", "t4")),
    )
    store.save("user-1", corrected)
    assert store.load("user-1", "session-1").session.active_evidence() == ()

    with pytest.raises(SessionStateError, match="evidence"):
        store.save("user-1", with_session(corrected, evidence=(evidence(),)))


@pytest.mark.parametrize(
    "ending",
    [status("finished", 9, "all_covered"), status("finished", 9, "candidate_stopped"), status("abandoned", 9)],
    ids=["finished", "stopped", "abandoned"],
)
def test_an_ended_session_takes_no_turns_or_evidence(store, ending):
    current = saved(store)
    ended = current.changed(history=(*current.history, ending))
    store.save("user-1", ended)

    more = ended.session.model_copy(update={"turns": (*ended.session.turns, turn("t4", "candidate"))})
    with pytest.raises(SessionStateError, match="ended"):
        store.save("user-1", ended.changed(session=more, steps=(*ended.steps, step("r3", "t4"))))
    with pytest.raises(SessionStateError, match="ended"):
        store.save("user-1", with_session(ended, evidence=(evidence(), evidence(id="e2"))))
    store.save("user-1", ended.changed(calls=(CALL, CALL)))  # A call that was still running is counted.


def test_a_record_that_skipped_validation_is_refused(store):
    current = saved(store)
    session = current.session.model_construct(**dict(current.session) | {"evidence": (evidence(turn_ids=("t9",)),)})
    forged = SessionRecord.model_construct(**dict(current) | {"session": session, "version": current.version + 1})

    with pytest.raises(ValidationError, match="unknown turn 't9'"):
        store.save("user-1", forged)


# The record itself


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"history": ()}, "history"),
        ({"history": (status("in_progress"),)}, "from nothing to in_progress"),
        ({"history": (status("abandoned"), status("in_progress"))}, "from nothing to abandoned"),
        ({"history": (status("created"),)}, "has turns"),
        ({"history": (status("created"), status("created"))}, "from created to created"),
        ({"history": (status("created"), status("in_progress"), status("created"))}, "from in_progress to created"),
        *(
            (
                {
                    "history": (
                        status("created"),
                        status("in_progress"),
                        status("finished", 1, reason),
                        status("in_progress"),
                    )
                },
                "from finished to in_progress",
            )
            for reason in ("all_covered", "time_limit", "call_limit", "context_limit")
        ),
        ({"history": (status("created"), status("failed"), status("abandoned"))}, "from failed to abandoned"),
        # A resume goes back to where the session was.
        ({"history": (status("created"), status("failed"), status("in_progress"))}, "from failed to in_progress"),
        (
            {"history": (status("created"), status("in_progress"), status("failed"), status("created"))},
            "from failed to created",
        ),
        ({"steps": (step(reply="t1"),)}, "steps do not match the turns"),
        ({"steps": (step(reply="t1"), step("r2", "t2"))}, "steps do not match the turns"),
        ({"steps": (step(answer="t1"), step("r2", "t2", "t3", True))}, "'t1' is not a candidate turn"),
        ({"steps": (step(reply="t1"), step("r1", "t2", "t3", True))}, "duplicate request id 'r1'"),
        (
            {"steps": (step(reply="t1"), step("r2", "t2", "t3", True, "no_evidence", "cooking"))},
            "unknown competency 'cooking'",
        ),
        ({"calls": (CALL.model_copy(update={"request_id": "r9"}),)}, "unknown request 'r9'"),
    ],
)
def test_a_record_that_contradicts_itself_is_refused(changes, problem):
    with pytest.raises(ValidationError, match=problem):
        started().model_copy(update=changes)


def test_only_the_last_step_can_wait_for_a_reply():
    turns = (turn("t1", "candidate"), turn("t2", "candidate"))
    record = started()

    with pytest.raises(ValidationError, match="only the last step"):
        record.model_copy(
            update={
                "session": record.session.model_copy(update={"turns": turns, "evidence": ()}),
                "steps": (step(answer="t1"), step("r2", "t2")),
            }
        )


@pytest.mark.parametrize(
    "fields",
    [
        {"reply": "t1", "read": True},  # Nothing was said, so nothing was read.
        {"answer": "t2", "read": True},  # Not replied to yet.
        {"answer": "t2", "reply": "t3", "action": "no_evidence", "about": "debugging"},  # Judged without reading.
        {"answer": "t2", "reply": "t3", "read": True, "action": "no_evidence"},
    ],
)
def test_a_step_that_contradicts_itself_is_refused(fields):
    with pytest.raises(ValidationError):
        step(**fields)


@pytest.mark.parametrize("change", [("finished", None), ("abandoned", "all_covered"), ("in_progress", "time_limit")])
def test_only_a_finished_session_has_an_end_reason(change):
    with pytest.raises(ValidationError, match="end_reason"):
        status(change[0], end_reason=change[1])


def test_time_counts_only_while_the_interview_is_in_progress():
    record = started().changed(
        history=(
            status("created", 0),
            status("in_progress", 10),
            status("abandoned", 15),
            status("in_progress", 60),
        )
    )

    assert record.progress(NOW + timedelta(minutes=62)).elapsed_seconds == 7 * 60
    ended = record.changed(history=(*record.history, status("finished", 63, "time_limit")))
    assert ended.progress(NOW + timedelta(days=1)).elapsed_seconds == 8 * 60
    assert created().progress(NOW + timedelta(days=1)).elapsed_seconds == 0


def test_a_session_without_a_question_is_not_in_progress():
    with pytest.raises(ValidationError, match="needs a first question"):
        created().changed(history=(status("created"), status("in_progress")))


def test_a_clock_that_went_back_does_not_give_negative_time():
    assert started().progress(NOW - timedelta(minutes=1)).elapsed_seconds == 0
