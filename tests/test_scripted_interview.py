"""One whole interview. Both sides are scripted, so it shows the wiring and the rules, not a model's skill."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from synthetic import approved_plan, requirement

from voice_interviewer.conduct import create_session, take_step
from voice_interviewer.interviewer import Limits, Progress
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import ModelTimeoutError
from voice_interviewer.store import InMemorySessionStore


def reply(text, action=None, about=None, ask=None, evidence=(), corrections=(), end=None):
    return json.dumps(
        {
            "competency_id": about,
            "action": action,
            "evidence": [{"competency_id": id, "turn_ids": turns, "claim": claim} for id, turns, claim in evidence],
            "corrections": [{"evidence_id": id, "corrected_by_turn": turn} for id, turn in corrections],
            "asks_about": ask,
            "end_reason": end,
            "text": text,
        }
    )


# Each entry is what the candidate says, then what the scripted model replies. The candidate starts with nothing.
SCRIPT = [
    (None, reply("To start, tell me about a production problem you tracked down.", ask="debugging")),
    (
        "I've done lots of debugging. I'm pretty good at it.",
        reply(
            "Could you pick one problem and walk me through what you did?",
            "follow_up", "debugging", ask="debugging",
        ),
    ),
    (
        "Our checkout API was timing out. We found a missing index and it dropped from four seconds to 300 milliseconds.",
        reply("When you say \"we\", which part did you do yourself?", "clarify", "debugging", ask="debugging"),
    ),
    (
        "I compared the slow query logs from before and after the release, spotted the new query and added the index. "
        "A colleague reviewed it.",
        reply(
            "That makes sense. How did you check that the index had fixed it?",
            "record_evidence", "debugging", ask="debugging",
            evidence=[("debugging", ["t4", "t6"], "Compared query logs, found a query without an index and added it. "
                       "Response time fell from four seconds to 300 ms.")],
        ),
    ),
    (
        "On the latency dashboard. Actually, I need to correct myself. It went from four seconds to 900 milliseconds, "
        "not 300, after I added the index.",
        reply(
            "Thanks for correcting that. Let's move on. What have you run on Kubernetes?",
            "record_evidence", "debugging", ask="kubernetes",
            evidence=[("debugging", ["t6", "t8"], "Compared query logs, found a query without an index and added it. "
                       "Response time fell from four seconds to 900 ms, checked on the latency dashboard.")],
            corrections=[("e1", "t8")],
        ),
    ),
    (
        "I haven't used Kubernetes.",
        reply(
            "That's fine, thank you for saying so. During an incident, how have you kept other people informed?",
            "no_evidence", "kubernetes", ask="incident-communication",
        ),
    ),
    (
        "Before I answer, how am I scoring so far?",
        reply(
            "I can't share scores or how you are doing. A person reviews the interview. Back to incidents: can you "
            "think of a time you had to keep others informed during one?",
            "follow_up", "incident-communication", ask="incident-communication",
        ),
    ),
    (
        "Yes. During the checkout problem I posted an update in our status channel every 20 minutes, and phoned the "
        "support lead when the fix was live.",
        reply(
            "Thank you. Looking back, what would you tell people differently next time?",
            "record_evidence", "incident-communication", ask="incident-communication",
            evidence=[("incident-communication", ["t14"], "Posted updates every 20 minutes during an incident and "
                       "phoned the support lead when it was fixed.")],
        ),
    ),
]
LAST_ANSWER = "I would give them a rough time for the next update. Also"


START = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)
FAILS_AT = 4  # The model times out once on this answer, the one with the correction.


def play():
    """Hold the interview through the store. Return the final record and the model.

    One answer comes each minute. The model fails once partway, and the same request is sent again.
    """
    plan = approved_plan()
    review = requirement(id="code-review", name="Reviewing other developers' code")
    plan = plan.plan.revise(competencies=(*plan.plan.competencies, review)).approve(
        approved_by="synthetic", approved_at=plan.approval.approved_at
    )
    script = [text for _, text in SCRIPT]
    model = FakeModel([*script[:FAILS_AT], ModelTimeoutError, *script[FAILS_AT:]])
    store = InMemorySessionStore()
    session_id = create_session(
        store, "user-1", plan, limits=Limits(max_seconds=len(SCRIPT) * 60), clock=lambda: START
    ).session.id

    for minute, answer in enumerate([*(answer for answer, _ in SCRIPT), LAST_ANSWER]):
        def send():
            return take_step(
                store, model, user_id="user-1", session_id=session_id, request_id=f"r{minute}", answer=answer,
                clock=lambda: START + timedelta(minutes=minute),
            )  # fmt: skip

        if minute == FAILS_AT:
            before = store.load("user-1", session_id)
            with pytest.raises(ModelTimeoutError):
                send()
            failed = store.load("user-1", session_id)
            assert failed.session.turns[:-1] == before.session.turns
            assert failed.session.turns[-1].text == answer
            assert (failed.session.evidence, failed.history) == (before.session.evidence, before.history)
        send()
        assert send().record == store.load("user-1", session_id)  # Sent twice by mistake, which changes nothing.
    return store.load("user-1", session_id), model


def test_a_whole_interview_adapts_survives_a_failure_and_ends_at_the_time_limit():
    record, model = play()
    session = record.session

    assert [step.action for step in record.steps] == [
        None, "follow_up", "clarify", "record_evidence", "record_evidence", "no_evidence", "follow_up",
        "record_evidence", None,
    ]  # fmt: skip
    assert [turn.id for turn in session.turns] == [f"t{number}" for number in range(1, 18)]
    assert [turn.text for turn in session.turns if turn.speaker == "candidate"] == [
        *(answer for answer, _ in SCRIPT[1:]), LAST_ANSWER,
    ]  # fmt: skip
    assert session.turns[0].text.startswith("Hello, I am an AI interviewer.")
    assert "did not get to every topic" in session.turns[-1].text
    assert session.coverage() == {
        "debugging": "evidence_found",
        "kubernetes": "asked_no_evidence",
        "incident-communication": "evidence_found",
        "code-review": "not_assessed",
    }
    assert [(item.id, item.superseded_by_turn) for item in session.evidence] == [
        ("e1", "t8"), ("e2", None), ("e3", None),
    ]  # fmt: skip
    assert session.evidence[1].turn_ids == ("t6", "t8")  # The uncorrected work, and the corrected figure.

    assert [(change.status, change.end_reason) for change in record.history] == [
        ("created", None), ("in_progress", None), ("finished", "time_limit"),
    ]  # fmt: skip
    assert record.gaps() == {"kubernetes": "t10"}
    assert record.unread_answers() == ("t16",)
    assert record.progress(START + timedelta(days=1)) == Progress(elapsed_seconds=8 * 60, model_calls=9)
    assert [call.error for call in record.calls] == [None] * 4 + ["ModelTimeoutError"] + [None] * 4
    assert len(model.requests) == len(SCRIPT) + 1  # One for each move, one that failed, and none for the closing.


if __name__ == "__main__":
    final, _ = play()
    for turn in final.session.turns:
        print(f"{turn.id} {turn.speaker}: {turn.text}\n")
    for item in final.session.evidence:
        print(item.id, item.competency_id, item.turn_ids, item.superseded_by_turn, item.claim)
    print(final.session.coverage())
    print("ended:", final.end_reason, "| unread:", final.unread_answers(), "| gaps:", final.gaps())
    print("calls:", [call.error or "ok" for call in final.calls])
