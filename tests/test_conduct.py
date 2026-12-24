"""Running an interview through the store. The model is scripted, so this shows the rules, not a model's skill."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event, Semaphore

import pytest
from pydantic import ValidationError
from synthetic import approved_plan, plan
from test_scripted_interview import reply

from voice_interviewer.conduct import (
    RequestMismatchError,
    close_session,
    create_session,
    resume_session,
    skip_answer,
    take_step,
)
from voice_interviewer.interviewer import PROMPT_VERSION, Limits
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import ContentFilterError, InvalidOutputError, ModelTimeoutError
from voice_interviewer.record import SessionStateError
from voice_interviewer.store import InMemorySessionStore, SessionNotFoundError

OPENING = reply("What have you debugged?", ask="debugging")
FOLLOW_UP = reply("What did you do yourself?", "follow_up", "debugging", ask="debugging")
RECORD = reply(
    "Have you used Kubernetes?", "record_evidence", "debugging", ask="kubernetes",
    evidence=[("debugging", ["t2"], "Added an index.")],
)  # fmt: skip
GAP = reply("And incidents?", "no_evidence", "kubernetes", ask="incident-communication")
STOP = reply("Thank you. A person will review this.", end="candidate_stopped")
INVALID = reply("Hm.", "follow_up", "cooking", ask="cooking")


class Interview:
    """One session of `user-1`, with a clock that moves only when told to."""

    def __init__(self, *script, limits=Limits(), model=None):
        self.store = InMemorySessionStore()
        self.model = model or FakeModel(script)
        self.now = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
        self.id = create_session(self.store, "user-1", approved_plan(), limits=limits, clock=self.clock).session.id

    def clock(self):
        return self.now

    def wait(self, **time):
        self.now += timedelta(**time)

    def step(self, request_id, answer=None, *, user="user-1", session_id=None, model=None):
        return take_step(
            self.store, model or self.model, user_id=user, session_id=session_id or self.id, request_id=request_id,
            answer=answer, clock=self.clock,
        )  # fmt: skip

    def close(self, how, user="user-1"):
        return close_session(self.store, user, self.id, how, clock=self.clock)

    def resume(self, user="user-1"):
        return resume_session(self.store, user, self.id, clock=self.clock)

    @property
    def record(self):
        return self.store.load("user-1", self.id)

    @property
    def said(self):
        return [turn.text for turn in self.record.session.turns[1:]]


# One step


def test_a_new_session_waits_to_be_opened():
    interview = Interview()

    assert (interview.record.status, interview.record.steps, interview.record.calls) == ("created", (), ())
    assert interview.record.owner_id == "user-1"


def test_a_session_needs_an_approved_plan():
    with pytest.raises(ValueError, match="ApprovedPlan is required"):
        create_session(InMemorySessionStore(), "user-1", plan())


def test_a_step_stores_the_answer_the_reply_and_its_evidence():
    interview = Interview(OPENING, RECORD)

    opening = interview.step("r1")
    assert (opening.turn.id, opening.turn.asks_about) == ("t1", ("debugging",))
    assert opening.record.status == "in_progress"

    result = interview.step("r2", "I added an index.")
    assert (result.turn.text, result.turn.asks_about) == ("Have you used Kubernetes?", ("kubernetes",))
    assert result.record == interview.record
    assert [turn.speaker for turn in result.record.session.turns] == ["interviewer", "candidate", "interviewer"]
    assert [item.turn_ids for item in result.record.session.evidence] == [("t2",)]
    assert result.record.unread_answers() == ()


@pytest.mark.parametrize(
    ("steps", "answer", "problem"),
    [(0, "Hello?", "opened"), (1, None, "answer"), (1, " ", "text")],
    ids=["answer before the opening", "no answer", "blank answer"],
)
def test_an_answer_that_is_missing_or_not_expected_changes_nothing(steps, answer, problem):
    interview = Interview(OPENING)
    for number in range(steps):
        interview.step(f"r{number}")
    before = interview.record

    with pytest.raises(ValueError, match=problem):
        interview.step("next", answer)
    assert interview.record == before


# Failure and repetition


def test_after_a_model_failure_the_answer_is_kept_and_the_step_can_be_repeated():
    interview = Interview(OPENING, ModelTimeoutError, RECORD)
    interview.step("r1")
    before = interview.record

    with pytest.raises(ModelTimeoutError):
        interview.step("r2", "I added an index.")
    failed = interview.record
    assert [turn.text for turn in failed.session.turns[1:]] == ["I added an index."]
    assert (failed.session.evidence, failed.history) == ((), before.history)
    assert failed.unread_answers() == ("t2",)
    assert (failed.waiting().request_id, failed.waiting().answer_turn) == ("r2", "t2")

    interview.step("r2", "I added an index.")
    assert interview.said == ["I added an index.", "Have you used Kubernetes?"]
    assert interview.record.unread_answers() == ()
    assert [call.error for call in interview.record.calls] == [None, "ModelTimeoutError", None]


def test_a_failed_opening_does_not_start_the_clock():
    interview = Interview(ModelTimeoutError, OPENING)
    with pytest.raises(ModelTimeoutError):
        interview.step("r1")
    assert interview.record.status == "created"

    interview.wait(hours=2)
    interview.step("r1")
    interview.wait(minutes=1)
    assert interview.record.progress(interview.now).elapsed_seconds == 60


def test_a_repeated_request_gives_the_same_reply_without_a_call():
    interview = Interview(OPENING, FOLLOW_UP, STOP)
    first = [interview.step("r1"), interview.step("r2", "I fixed it."), interview.step("r3", "Please stop.")]
    finished = interview.record

    again = [interview.step("r1"), interview.step("r2", "I fixed it."), interview.step("r3", "Please stop.")]
    assert [result.turn for result in again] == [result.turn for result in first]
    assert interview.record == finished
    assert len(interview.model.requests) == 3


@pytest.mark.parametrize("fails", [False, True])
def test_a_request_id_cannot_be_used_for_another_answer(fails):
    interview = Interview(OPENING, ModelTimeoutError if fails else FOLLOW_UP)
    interview.step("r1")
    if fails:
        with pytest.raises(ModelTimeoutError):
            interview.step("r2", "SECRET one.")
    else:
        interview.step("r2", "SECRET one.")
    before = interview.record

    for request_id, answer in (("r2", "SECRET two."), ("r2", None), ("r1", "SECRET one.")):
        with pytest.raises(RequestMismatchError) as raised:
            interview.step(request_id, answer)
        assert "SECRET" not in str(raised.value)
    assert interview.record == before


def test_another_answer_has_to_wait_for_the_reply():
    interview = Interview(OPENING, ModelTimeoutError)
    interview.step("r1")
    with pytest.raises(ModelTimeoutError):
        interview.step("r2", "I fixed it.")
    before = interview.record

    with pytest.raises(SessionStateError, match="repeat request 'r2'"):
        interview.step("r3", "And another thing.")
    assert interview.record == before


def test_an_earlier_request_can_be_repeated_while_a_newer_one_waits():
    interview = Interview(OPENING, ModelTimeoutError)
    first = interview.step("r1")
    with pytest.raises(ModelTimeoutError):
        interview.step("r2", "I fixed it.")
    before = interview.record

    assert interview.step("r1").turn == first.turn
    assert interview.record == before


def test_an_error_that_is_not_the_models_also_keeps_the_answer():
    interview = Interview(OPENING)
    interview.step("r1")
    with pytest.raises(AssertionError, match="script ran out"):
        interview.step("r2", "I fixed it.")

    assert interview.record.waiting().request_id == "r2"


def test_the_same_evidence_is_stored_once():
    repeated = reply(
        "Go on.", "record_evidence", "debugging", ask="debugging",
        evidence=[("debugging", ["t2"], "Added an index."), ("debugging", ["t2"], "Another claim.")],
    )  # fmt: skip
    interview = Interview(OPENING, RECORD, repeated)
    interview.step("r1")
    interview.step("r2", "I added an index.")
    interview.step("r3", "As I said.")

    assert [item.claim for item in interview.record.session.evidence] == ["Added an index.", "Another claim."]


def test_a_corrected_claim_can_be_recorded_again():
    again = reply(
        "Go on.", "record_evidence", "debugging", ask="debugging",
        evidence=[("debugging", ["t2"], "Added an index.")], corrections=[("e1", "t4")],
    )  # fmt: skip
    interview = Interview(OPENING, RECORD, again)
    interview.step("r1")
    interview.step("r2", "I added an index.")
    interview.step("r3", "No, wait. Yes, I did.")

    assert [item.superseded_by_turn for item in interview.record.session.evidence] == ["t4", None]


# Calls and time


def test_every_call_is_recorded_without_what_was_said():
    interview = Interview(OPENING, INVALID, FOLLOW_UP, INVALID, INVALID)
    interview.step("r1")
    interview.step("r2", "SECRET answer.")
    with pytest.raises(InvalidOutputError):
        interview.step("r3", "SECRET again.")

    calls = interview.record.calls
    assert [(call.request_id, call.error) for call in calls] == [
        ("r1", None),
        ("r2", "InvalidOutputError"),
        ("r2", None),
        ("r3", "InvalidOutputError"),
        ("r3", "InvalidOutputError"),
    ]
    assert {(call.prompt_version, call.metadata.deployment, call.metadata.attempts) for call in calls} == {
        (PROMPT_VERSION, "fake", 1)
    }
    assert interview.record.progress(interview.now).model_calls == 5
    stored = json.dumps([call.model_dump(mode="json") for call in calls])
    for private in ("SECRET", "cooking", "debugged"):
        assert private not in stored


def test_a_limit_reached_at_once_ends_the_session_without_a_call():
    interview = Interview(limits=Limits(max_context_chars=1))

    assert interview.step("r1").turn.text.startswith("Hello, I am an AI interviewer.")
    assert [change.status for change in interview.record.history] == ["created", "finished"]
    assert (interview.record.unread_answers(), interview.record.calls) == ((), ())


def test_failed_calls_count_towards_the_call_limit():
    interview = Interview(OPENING, ModelTimeoutError, ModelTimeoutError, limits=Limits(max_model_calls=3))
    interview.step("r1")
    for _ in range(2):
        with pytest.raises(ModelTimeoutError):
            interview.step("r2", "I fixed it.")

    assert "length limit" in interview.step("r2", "I fixed it.").turn.text
    assert (interview.record.status, interview.record.end_reason) == ("finished", "call_limit")


def test_silence_counts_as_interview_time():
    interview = Interview(OPENING)
    interview.step("r1")
    interview.wait(minutes=45)
    interview.step("r2", "Sorry, I was away.")

    assert interview.record.end_reason == "time_limit"


# Ending


def test_at_a_limit_the_unread_answer_is_named():
    interview = Interview(OPENING, RECORD)
    interview.step("r1")
    interview.step("r2", "I added an index.")
    interview.wait(hours=1)
    interview.step("r3", "Actually, a colleague added it.")
    record = interview.record

    assert record.unread_answers() == ("t4",)
    assert len(record.session.active_evidence()) == 1  # The withdrawal was not applied, and the record says so.
    assert record.end_reason == "time_limit"


@pytest.mark.parametrize("how", ["candidate_stopped", "abandoned", "failed"])
def test_an_ended_session_takes_no_more_answers_until_it_is_resumed(how):
    interview = Interview(OPENING, FOLLOW_UP)
    interview.step("r1")
    interview.wait(minutes=5)
    ended = interview.close(how)
    assert (ended.status, ended.end_reason) == (
        ("finished", "candidate_stopped") if how == "candidate_stopped" else (how, None)
    )
    with pytest.raises(SessionStateError, match="ended"):
        interview.step("r2", "One more thing.")
    with pytest.raises(SessionStateError, match=f"from {ended.status} to abandoned"):
        interview.close("abandoned")
    assert interview.record == ended

    interview.wait(hours=3)
    interview.resume()
    interview.wait(minutes=1)
    interview.step("r2", "One more thing.")
    assert interview.said == ["One more thing.", "What did you do yourself?"]
    assert [change.status for change in interview.record.history] == [
        "created", "in_progress", ended.status, "in_progress",
    ]  # fmt: skip
    assert interview.record.progress(interview.now).elapsed_seconds == 6 * 60


@pytest.mark.parametrize("how", ["in_progress", "finished", "all_covered", None])
def test_a_session_cannot_be_closed_in_another_way(how):
    interview = Interview()
    before = interview.record

    with pytest.raises(ValueError, match="can only be closed as"):
        interview.close(how)
    assert interview.record == before


def test_a_stop_the_model_misread_can_be_resumed():
    interview = Interview(OPENING, STOP, FOLLOW_UP)
    interview.step("r1")
    interview.step("r2", "Let's stop talking about that one.")
    assert interview.record.end_reason == "candidate_stopped"

    interview.resume()
    interview.step("r3", "I only meant that topic.")
    assert (interview.record.status, interview.record.end_reason) == ("in_progress", None)
    assert len(interview.record.session.turns) == 5


def test_an_unanswered_step_continues_after_a_resume():
    interview = Interview(OPENING, ModelTimeoutError, FOLLOW_UP)
    interview.step("r1")
    with pytest.raises(ModelTimeoutError):
        interview.step("r2", "I fixed it.")
    interview.close("failed")
    assert interview.record.unread_answers() == ("t2",)
    with pytest.raises(SessionStateError, match="ended"):
        interview.step("r2", "I fixed it.")

    interview.resume()
    interview.step("r2", "I fixed it.")
    assert interview.said == ["I fixed it.", "What did you do yourself?"]
    assert interview.record.unread_answers() == ()


@pytest.mark.parametrize("how", ["candidate_stopped", "abandoned", "failed"])
@pytest.mark.parametrize("tried", [True, False], ids=["opening failed", "never opened"])
def test_a_session_that_ended_before_its_first_question_opens_normally_after_a_resume(how, tried):
    interview = Interview(*([ModelTimeoutError] if tried else []), OPENING, FOLLOW_UP)
    if tried:
        with pytest.raises(ModelTimeoutError):
            interview.step("r1")
    interview.close(how)
    interview.wait(minutes=5)
    assert interview.resume().status == "created"

    interview.wait(minutes=46)
    opening = interview.step("r1")
    assert opening.turn.asks_about == ("debugging",)
    assert opening.record.status == "in_progress"
    assert opening.record.progress(interview.now).elapsed_seconds == 0

    interview.wait(minutes=1)
    assert interview.step("r2", "I fixed it.").record.progress(interview.now).elapsed_seconds == 60


@pytest.mark.parametrize("how", ["candidate_stopped", "abandoned", "failed"])
def test_a_blocked_answer_stays_unread_when_the_interview_ends(how):
    interview = Interview(OPENING, ContentFilterError, ContentFilterError)
    interview.step("r1")
    for _ in range(2):
        with pytest.raises(ContentFilterError):
            interview.step("r2", "A blocked answer.")
    with pytest.raises(SessionStateError, match="repeat request 'r2'"):
        interview.step("r3", "The same in other words.")

    ended = interview.close(how)
    assert ended.ended
    assert ended.unread_answers() == ("t2",)
    assert interview.said == ["A blocked answer."]
    assert [call.error for call in ended.calls] == [None, "ContentFilterError", "ContentFilterError"]


def test_a_blocked_answer_can_be_skipped_and_is_never_sent_again_or_judged():
    interview = Interview(OPENING, ContentFilterError, FOLLOW_UP)
    interview.step("r1")
    with pytest.raises(ContentFilterError):
        interview.step("r2", "A blocked answer.")

    skipped = skip_answer(interview.store, "user-1", interview.id, clock=interview.clock)
    assert "could not read" in skipped.turn.text and skipped.turn.asks_about == ("debugging",)
    interview.step("r3", "The same in other words.")

    record = interview.record
    assert "A blocked answer." not in interview.model.requests[-1].messages[1].content
    assert "The same in other words." in interview.model.requests[-1].messages[1].content
    assert interview.said[0] == "A blocked answer."
    assert record.unread_answers() == record.set_aside() == ("t2",)
    assert (record.steps[1].action, record.gaps(), record.session.evidence) == (None, {}, ())
    assert len(record.calls) == 3  # Skipping made no call.


def test_an_answer_that_was_skipped_cannot_be_cited():
    interview = Interview(OPENING, ContentFilterError, RECORD, RECORD)  # Both cite t2.
    interview.step("r1")
    with pytest.raises(ContentFilterError):
        interview.step("r2", "A blocked answer.")
    skip_answer(interview.store, "user-1", interview.id)

    with pytest.raises(InvalidOutputError, match="answer 't2' was never read"):
        interview.step("r3", "Other words.")


def test_only_an_answer_that_waits_can_be_skipped():
    interview = Interview(ModelTimeoutError, OPENING)
    with pytest.raises(ModelTimeoutError):
        interview.step("r1")
    for _ in range(2):
        with pytest.raises(SessionStateError, match="no answer is waiting"):
            skip_answer(interview.store, "user-1", interview.id)
        interview.step("r1")


def test_an_answer_that_is_too_long_is_kept_and_a_shorter_one_is_asked_for():
    interview = Interview(OPENING, FOLLOW_UP, limits=Limits(max_answer_chars=20))
    interview.step("r1")

    assert "longer than 20 characters" in interview.step("r2", "x" * 21).turn.text
    assert interview.record.unread_answers() == ("t2",)
    interview.step("r3", "y" * 20)
    assert "x" * 21 not in interview.model.requests[-1].messages[1].content
    assert interview.said[0] == "x" * 21
    assert interview.record.limits == Limits(max_answer_chars=20)


def test_a_completed_interview_cannot_be_resumed():
    asked = [
        reply("Kubernetes?", "no_evidence", "debugging", ask="kubernetes"),
        reply("Incidents?", "no_evidence", "kubernetes", ask="incident-communication"),
        reply("Thank you.", "no_evidence", "incident-communication", end="all_covered"),
    ]
    interview = Interview(OPENING, *asked)
    interview.step("r0")
    for number in range(1, 4):
        interview.step(f"r{number}", "No.")
    assert interview.record.end_reason == "all_covered"

    with pytest.raises(SessionStateError, match="from finished to in_progress"):
        interview.resume()


def test_a_session_that_is_running_or_not_opened_cannot_be_resumed():
    interview = Interview(OPENING)
    with pytest.raises(SessionStateError, match="has not ended"):
        interview.resume()
    interview.step("r1")
    with pytest.raises(SessionStateError, match="has not ended"):
        interview.resume()


# Gaps


def test_a_gap_is_kept_with_its_answer_and_apart_from_an_open_question():
    interview = Interview(OPENING, RECORD, GAP)
    interview.step("r1")
    interview.step("r2", "I added an index.")
    assert interview.record.session.coverage()["kubernetes"] == "asked_no_evidence"
    assert interview.record.gaps() == {}

    interview.step("r3", "I haven't used it.")
    assert interview.record.session.coverage() == {
        "debugging": "evidence_found",
        "kubernetes": "asked_no_evidence",
        "incident-communication": "asked_no_evidence",
    }
    assert interview.record.gaps() == {"kubernetes": "t4"}


def test_having_nothing_more_to_add_is_not_a_gap():
    nothing_more = reply("Kubernetes?", "no_evidence", "debugging", ask="kubernetes")
    interview = Interview(OPENING, RECORD, nothing_more)
    interview.step("r1")
    interview.step("r2", "I added an index.")
    interview.step("r3", "That's all about that.")

    assert interview.record.gaps() == {}


# Ownership


def test_another_user_cannot_tell_that_the_session_exists():
    interview = Interview(OPENING)
    interview.step("r1")
    before = interview.record

    errors = []
    for action in (
        lambda: interview.step("r1", user="user-2"),
        lambda: interview.step("r2", " ", user="user-2"),
        lambda: interview.step("r2", "Hello.", session_id="nothing"),
        lambda: interview.close("abandoned", user="user-2"),
        lambda: interview.resume(user="user-2"),
    ):
        with pytest.raises(SessionNotFoundError) as raised:
            action()
        errors.append(str(raised.value))
    assert len(set(errors)) == 1
    assert interview.record == before


# Several requests at the same time


class SlowModel(FakeModel):
    """Calls `during` before each scripted entry after the opening, while the caller waits."""

    def __init__(self, script, during):
        super().__init__(script)
        self.during = during

    def generate(self, messages, output_type=str):
        if self.requests:
            self.during()
        return super().generate(messages, output_type)


def test_the_same_request_twice_at_once_is_stored_once_and_both_calls_are_counted():
    both = Barrier(2)
    interview = Interview(model=SlowModel([OPENING, RECORD, RECORD], lambda: both.wait(5)))
    interview.step("r1")

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: interview.step("r2", "I added an index."), range(2)))
    assert results[0].turn == results[1].turn
    assert interview.said == ["I added an index.", "Have you used Kubernetes?"]
    assert len(interview.record.session.evidence) == 1
    assert len(interview.record.calls) == 3


def test_a_failure_does_not_hide_the_reply_another_request_stored():
    interview = Interview(
        model=SlowModel(
            [OPENING, ModelTimeoutError], lambda: interview.step("r2", "I did.", model=FakeModel([FOLLOW_UP]))
        )
    )
    interview.step("r1")

    assert interview.step("r2", "I did.").turn.text == "What did you do yourself?"
    assert [call.error for call in interview.record.calls] == [None, None, "ModelTimeoutError"]


def test_a_late_reply_is_not_attached_to_a_newer_answer():
    def overtake():
        other = FakeModel([FOLLOW_UP, ModelTimeoutError])
        interview.step("r2", "I did.", model=other)
        with pytest.raises(ModelTimeoutError):
            interview.step("r3", "I fixed it.", model=other)

    interview = Interview(model=SlowModel([OPENING, RECORD], overtake))
    interview.step("r1")

    assert interview.step("r2", "I did.").turn.text == "What did you do yourself?"
    assert interview.said == ["I did.", "What did you do yourself?", "I fixed it."]
    assert interview.record.waiting().request_id == "r3"
    assert (interview.record.session.evidence, len(interview.record.calls)) == ((), 4)


def test_of_different_answers_at_once_only_one_is_taken():
    refused = Semaphore(0)
    interview = Interview(
        model=SlowModel([OPENING, FOLLOW_UP], lambda: [refused.acquire(timeout=5) for _ in range(5)])
    )
    interview.step("r1")

    def answer(number):
        try:
            return interview.step(f"a{number}", f"Answer {number}.").turn.text
        except SessionStateError:
            refused.release()  # The model replies only after all the others were refused.
            return None

    with ThreadPoolExecutor(6) as pool:
        replies = [text for text in pool.map(answer, range(6)) if text]
    assert replies == ["What did you do yourself?"]
    assert len(interview.record.session.turns) == 3


def test_a_waiting_model_call_does_not_hold_up_another_session():
    waiting, release = Event(), Event()

    def during():
        waiting.set()
        assert release.wait(5)

    interview = Interview(model=SlowModel([OPENING, FOLLOW_UP], during))
    interview.step("r1")
    with ThreadPoolExecutor(1) as pool:
        slow = pool.submit(interview.step, "r2", "I fixed it.")
        assert waiting.wait(5)
        other = create_session(interview.store, "user-2", approved_plan())
        done = take_step(
            interview.store, FakeModel([OPENING]), user_id="user-2", session_id=other.session.id, request_id="r1"
        )
        assert (done.record.status, slow.done()) == ("in_progress", False)
        release.set()
        assert slow.result(5).turn.text == "What did you do yourself?"


def test_a_reply_that_comes_after_the_session_ended_is_not_stored():
    interview = Interview(model=SlowModel([OPENING, RECORD], lambda: interview.close("abandoned")))
    interview.step("r1")

    with pytest.raises(SessionStateError, match="ended"):
        interview.step("r2", "I added an index.")
    assert interview.said == ["I added an index."]
    assert interview.record.unread_answers() == ("t2",)
    assert (interview.record.session.evidence, len(interview.record.calls)) == ((), 2)


def test_a_change_that_got_in_first_is_not_lost():
    class BusyStore(InMemorySessionStore):
        """Before every other save, another request adds a call record."""

        busy = False

        def save(self, user_id, record):
            self.busy = not self.busy
            if self.busy:
                latest = self.load(user_id, record.session.id)
                super().save(user_id, latest.changed(calls=(*latest.calls, latest.calls[0])))
            super().save(user_id, record)

    interview = Interview(OPENING, RECORD)
    interview.step("r1")
    interview.store.__class__ = BusyStore
    interview.step("r2", "I added an index.")

    assert interview.said == ["I added an index.", "Have you used Kubernetes?"]
    assert len(interview.record.calls) == 2 + 2  # The two real calls, and one added before each of the two saves.


def test_an_unusable_request_id_is_refused():
    interview = Interview(OPENING)
    with pytest.raises(ValidationError):
        interview.step("not an id")
    assert interview.record.steps == ()
