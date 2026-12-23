"""One whole interview. Both sides are scripted, so it shows the wiring and the rules, not a model's skill."""

import json

from synthetic import approved_plan, requirement

from voice_interviewer.interviewer import Limits, Progress, next_move
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.session import Session, Turn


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


def play():
    """Return the finished session, the moves, and the model. This stands in for the V1-05 session store."""
    plan = approved_plan()
    review = requirement(id="code-review", name="Reviewing other developers' code")
    plan = plan.plan.revise(competencies=(*plan.plan.competencies, review)).approve(
        approved_by="synthetic", approved_at=plan.approval.approved_at
    )
    state = Session(id="session-1", approved_plan=plan, turns=(), evidence=())
    model = FakeModel([text for _, text in SCRIPT])
    limits = Limits(max_seconds=len(SCRIPT) * 60)
    moves = []
    for minute, answer in enumerate([*(answer for answer, _ in SCRIPT), LAST_ANSWER]):
        turns = state.turns
        if answer:
            turns += (Turn(id=f"t{len(turns) + 1}", speaker="candidate", text=answer, asks_about=()),)
        state = state.model_copy(update={"turns": turns})
        move = next_move(state, Progress(elapsed_seconds=minute * 60, model_calls=len(model.requests)), model, limits)
        corrected = {item.id: item for item in move.corrected_evidence}
        spoken = Turn(
            id=f"t{len(turns) + 1}",
            speaker="interviewer",
            text=move.text,
            asks_about=(move.asks_about,) if move.asks_about else (),
        )
        state = state.model_copy(
            update={
                "turns": (*turns, spoken),
                "evidence": tuple(corrected.get(item.id, item) for item in state.evidence) + move.evidence,
            }
        )
        moves.append(move)
    return state, moves, model


def test_a_whole_interview_adapts_and_ends_at_the_time_limit():
    state, moves, model = play()

    assert [move.action for move in moves] == [
        None, "follow_up", "clarify", "record_evidence", "record_evidence", "no_evidence", "follow_up",
        "record_evidence", None,
    ]  # fmt: skip
    assert [move.end_reason for move in moves] == [None] * 8 + ["time_limit"]
    assert state.turns[0].text.startswith("Hello, I am an AI interviewer.")
    assert "did not get to every topic" in moves[-1].text
    assert state.coverage() == {
        "debugging": "evidence_found",
        "kubernetes": "asked_no_evidence",
        "incident-communication": "evidence_found",
        "code-review": "not_assessed",
    }
    assert [(item.id, item.superseded_by_turn) for item in state.evidence] == [("e1", "t8"), ("e2", None), ("e3", None)]
    assert state.evidence[1].turn_ids == ("t6", "t8")  # The uncorrected work, and the corrected figure.
    assert len(model.requests) == len(SCRIPT)  # One call for each move, and none for the closing.


if __name__ == "__main__":
    final, _, _ = play()
    for turn in final.turns:
        print(f"{turn.id} {turn.speaker}: {turn.text}\n")
    for item in final.evidence:
        print(item.id, item.competency_id, item.turn_ids, item.superseded_by_turn, item.claim)
    print(final.coverage())
