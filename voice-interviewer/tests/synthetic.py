"""Invented plan and session content shared by the model tests."""

from datetime import UTC, datetime

from voice_interviewer.plan import InterviewPlan, Requirement, SourceDocument, SourceReference
from voice_interviewer.session import Evidence, Session, Turn

JOB_TEXT = (
    "Backend engineer for the invented firm Northwind Kettles.\n"
    "You will debug production services. Kubernetes exposure is a plus or required.\n"
    "This is an entry-level role. You have at least eight years of experience."
)
APPROVED_AT = datetime(2026, 12, 23, 9, 30, tzinfo=UTC)


def quote(text, source_id="jd"):
    return SourceReference(source_id=source_id, quote=text)


def requirement(**overrides):
    fields = {
        "id": "debugging",
        "name": "Debugging production services",
        "status": "stated",
        "sources": (quote("You will debug production services."),),
        "note": None,
    }
    return Requirement(**fields | overrides)


def plan(**overrides):
    fields = {
        "id": "backend-plan",
        "version": 1,
        "mode": "screening",
        "role": "Backend engineer",
        "sources": (SourceDocument(id="jd", text=JOB_TEXT),),
        "competencies": (
            requirement(),
            requirement(
                id="kubernetes",
                name="Kubernetes",
                status="ambiguous",
                sources=(quote("Kubernetes exposure is a plus or required."),),
                note="Unclear whether this is required.",
            ),
            requirement(
                id="incident-communication",
                name="Communicating during incidents",
                status="absent",
                sources=(),
                note="Suggested by the planner; the job text does not mention it.",
            ),
        ),
        "other_requirements": (
            requirement(
                id="seniority",
                name="Seniority",
                status="conflicting",
                sources=(quote("entry-level role"), quote("at least eight years of experience")),
                note="Entry level and eight years of experience do not fit together.",
            ),
        ),
        "concerns": (),
    }
    return InterviewPlan(**fields | overrides)


def approved_plan(**overrides):
    return plan(**overrides).approve(approved_by="reviewer-1", approved_at=APPROVED_AT)


def turn(id, speaker, text="Synthetic words.", asks_about=()):
    return Turn(id=id, speaker=speaker, text=text, asks_about=asks_about)


def evidence(**overrides):
    fields = {
        "id": "e1",
        "session_id": "session-1",
        "competency_id": "debugging",
        "turn_ids": ("t2",),
        "claim": "Cut p95 latency to 300 ms by adding an index.",
        "superseded_by_turn": None,
    }
    return Evidence(**fields | overrides)


def session(**overrides):
    """Debugging was answered then corrected, Kubernetes was asked about, the third topic never came up."""
    fields = {
        "id": "session-1",
        "approved_plan": approved_plan(),
        "turns": (
            turn("t1", "interviewer", "Tell me about a production issue.", ("debugging",)),
            turn("t2", "candidate", "I added an index and p95 fell to 300 ms."),
            turn("t3", "interviewer", "How did you measure that?", ("debugging",)),
            turn("t4", "candidate", "Correction: it fell to 900 ms, from the dashboard."),
            turn("t5", "interviewer", "Have you used Kubernetes?", ("kubernetes",)),
            turn("t6", "candidate", "I'd rather talk about something else. Zoë agrees."),
        ),
        "evidence": (
            evidence(superseded_by_turn="t4"),
            evidence(id="e2", turn_ids=("t4",), claim="Cut p95 latency to 900 ms, per the dashboard."),
        ),
    }
    return Session(**fields | overrides)
