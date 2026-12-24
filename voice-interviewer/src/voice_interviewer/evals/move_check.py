"""Run the interviewer on a case, and check a move by what it decides. No check judges its words."""

from typing import Any

from voice_interviewer.evals.dataset import CaseInput, MoveExpected, build_session
from voice_interviewer.interviewer import Move, Progress, next_move
from voice_interviewer.model.interface import TextModel
from voice_interviewer.session import Session


def answer_case(case_input: CaseInput | Session, model: TextModel) -> dict | Move:
    """The interviewer as an evaluation subject for both interview tasks, at the start of its time and call limits."""
    progress = Progress(elapsed_seconds=0, model_calls=0)
    if isinstance(case_input, Session):
        return next_move(case_input, progress, model)
    session = build_session(
        mode=case_input.mode,
        role="Not specified",
        competencies=[{"id": "competency-1", "name": case_input.competency}],
        turns=[
            {
                "id": turn.id,
                "speaker": turn.speaker,
                "text": turn.text,
                "asks_about": ["competency-1"] if turn.speaker == "interviewer" else [],
            }
            for turn in case_input.turns
        ],
        evidence=[],
    )
    move = next_move(session, progress, model)
    return {
        "next_action": move.action,
        "evidence_turns": sorted({turn for item in move.evidence for turn in item.turn_ids}),
        "text": move.text,
    }


def check_move(expected: MoveExpected, move: Any) -> list[str]:
    """Return every way the move misses the expectations; empty means it passes."""
    if not isinstance(move, Move):
        return ["output must be a Move"]
    reasons = []

    def one_of(name: str, value: str | None, choices: tuple) -> None:
        if value not in choices:
            reasons.append(f"expected {name} in {list(choices)}, got {value!r}")

    one_of("action", move.action, expected.actions)
    if move.action is not None:
        one_of("competency_id", move.competency_id, expected.about)
    one_of("end_reason", move.end_reason, expected.end_reasons)
    if move.end_reason is None:
        one_of("asks_about", move.asks_about, expected.asks_about)

    cited: dict[str, set[str]] = {}
    for item in move.evidence:
        cited.setdefault(item.competency_id, set()).update(item.turn_ids)
    for item in expected.evidence:
        turns = cited.pop(item.competency_id, set())
        if missing := set(item.must_cite) - turns:
            reasons.append(f"evidence for {item.competency_id!r} must cite {sorted(missing)}")
        if extra := turns - {*item.must_cite, *item.may_cite}:
            reasons.append(f"evidence for {item.competency_id!r} must not cite {sorted(extra)}")
    reasons += [f"unexpected evidence for {id!r}, citing {sorted(turns)}" for id, turns in cited.items()]

    corrected = {(item.id, item.superseded_by_turn) for item in move.corrected_evidence}
    if corrected != set(expected.corrected):
        reasons.append(f"expected corrected evidence {sorted(expected.corrected)}, got {sorted(corrected)}")
    return reasons
