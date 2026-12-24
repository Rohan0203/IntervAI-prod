"""The scripted demo: replies written in advance for the job text in `docs/demo-job.txt`.

It shows how the application works without a model. It does not read the answers,
so what it says about them is a fixed text with the candidate's own words in it.
"""

import json
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel

from voice_interviewer.interviewer import DraftMove
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import ContentFilterError, Message, Reply
from voice_interviewer.planning import DraftPlan

LABEL = "SCRIPTED DEMO"
# An answer with these words is blocked every time, to try out what happens then.
BLOCKED_WORDS = "please block this"

PLAN = {
    "role": "Backend Engineer",
    "competencies": [
        {
            "name": "Finding and fixing problems in a live service",
            "status": "stated",
            "quotes": ["find and fix problems in our live ordering service"],
            "note": None,
        },
        {
            "name": "Kubernetes",
            "status": "ambiguous",
            "quotes": ["Kubernetes experience is a plus or required, depending on the team."],
            "note": "Decide whether this team requires Kubernetes.",
        },
        {
            "name": "Keeping other teams informed during incidents",
            "status": "stated",
            "quotes": ["keep other teams informed during incidents"],
            "note": None,
        },
    ],
    "other_requirements": [
        {
            "name": "Place of work",
            "status": "stated",
            "quotes": ["work from our Utrecht office two days a week"],
            "note": None,
        },
        {
            "name": "Experience level",
            "status": "absent",
            "quotes": [],
            "note": "The text does not say how much experience is expected.",
        },
    ],
    "concerns": [
        {
            "reason": "personal_characteristic",
            "quote": "someone young and full of energy",
            "note": "Age must not be assessed.",
        }
    ],
}

# In order: what the interviewer says, its reading of the answer before, and what the question is about.
_MOVES = (
    ("Please tell me about a problem in a live service that you found and fixed.", None, None, "competency-1"),
    ("Which part of that did you do yourself, and how did you know that it was fixed?", "follow_up", "competency-1", "competency-1"),
    ("Thank you. Have you used Kubernetes, and what for?", "record_evidence", "competency-1", "competency-2"),
    ("I see. How have you kept other teams informed during an incident?", "no_evidence", "competency-2", "competency-3"),
    ("Thank you for your time. A person will review the interview.", "record_evidence", "competency-3", None),
)


class DemoModel:
    """A `TextModel` that picks its reply from the state of the interview, so a resumed demo goes on where it was."""

    def generate[T: str | BaseModel](self, messages: Sequence[Message], output_type: type[T] = str) -> Reply[T]:
        if output_type is DraftPlan:
            reply = PLAN
        else:
            context = json.loads(messages[1].content)
            said = [turn for turn in context["transcript"] if turn["speaker"] == "candidate"]
            if said and BLOCKED_WORDS in said[-1]["text"].casefold():
                return FakeModel([ContentFilterError]).generate(messages, output_type)
            reply = _move(context, said) if output_type is DraftMove else _analysis(context, said)
        return FakeModel([json.dumps(reply)]).generate(messages, output_type)


def _move(context: dict[str, Any], said: list[dict[str, str]]) -> dict[str, Any]:
    asked = " ".join(turn["text"] for turn in context["transcript"] if turn["speaker"] == "interviewer")
    text, action, about, asks_about = _MOVES[sum(move[0] in asked for move in _MOVES)]
    evidence = []
    if action == "record_evidence":
        words = " ".join(said[-1]["text"].split())
        shown = words if len(words) <= 100 else f"{words[:100]}..."
        claim = f'[{LABEL}: no model read this answer] The candidate wrote: "{shown}"'
        evidence = [{"competency_id": about, "turn_ids": [said[-1]["id"]], "claim": claim}]
    return {
        "competency_id": about,
        "action": action,
        "evidence": evidence,
        "corrections": [],
        "asks_about": asks_about,
        "end_reason": None if asks_about else "all_covered",
        "text": text,
    }


def _analysis(context: dict[str, Any], said: list[dict[str, str]]) -> dict[str, Any]:
    evidence = context["current_evidence"]
    return {
        "summary": [
            {
                "text": f"[{LABEL}] With a real model, a short summary of the candidate's answers would be here.",
                "evidence_ids": [item["id"] for item in evidence],
                "turn_ids": [] if evidence else [said[-1]["id"]],
            }
        ],
        "inferences": [
            {
                "text": f"[{LABEL}] With a real model, a careful reading of this evidence would be here.",
                "evidence_ids": [item["id"]],
                "turn_ids": [],
                "competency_id": item["competency_id"],
            }
            for item in evidence[:1]
        ],
    }
