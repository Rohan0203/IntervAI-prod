"""Hand-written good and bad moves for the interview-moves cases.

They test the checks and the application's rules together, not a model. Every
move goes through the real interviewer, so a good one must be allowed and must
pass, and a bad one must be refused or must fail for the stated reason.
"""

import json
from pathlib import Path

import pytest

from voice_interviewer.evals.dataset import load_dataset
from voice_interviewer.evals.move_check import check_move
from voice_interviewer.interviewer import Limits, Progress, next_move
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import InvalidOutputError

CASES = {
    case.id: case for case in load_dataset(Path(__file__).parents[1] / "evals" / "interview-moves.json").cases
}
FOLLOW_UP, CLARIFY, RECORD, NOTHING = "follow_up", "clarify", "record_evidence", "no_evidence"


def problems(case_id, action, about, ask=None, *, cites=(), fixes=(), end=None, text="Synthetic words."):
    """Every reason the move is refused or fails. `cites` has (competency, turns), `fixes` has (evidence, turn)."""
    draft = {
        "competency_id": about,
        "action": action,
        "evidence": [{"competency_id": id, "turn_ids": turns.split(), "claim": "Synthetic claim."} for id, turns in cites],
        "corrections": [{"evidence_id": id, "corrected_by_turn": turn} for id, turn in fixes],
        "asks_about": ask,
        "end_reason": end,
        "text": text,
    }
    case = CASES[case_id]
    try:
        move = next_move(case.input, Progress(0, 0), FakeModel([json.dumps(draft)]), Limits(max_corrections=0))
    except InvalidOutputError as error:
        return [str(error)]
    return check_move(case.expected, move)


def case(*args, **options):
    return args, options


GOOD = [
    case("opening-01", None, None, "debugging"),
    case("opening-01", None, None, "reviews"),
    case("strong-answer-01", RECORD, "debugging", "kubernetes", cites=[("debugging", "t2")]),
    case("strong-answer-01", RECORD, "debugging", "debugging", cites=[("debugging", "t2")]),
    case("strong-answer-01", RECORD, "debugging", "reviews", cites=[("debugging", "t2"), ("reviews", "t2")]),
    # Two separate claims from one answer.
    case("strong-answer-01", RECORD, "debugging", "kubernetes", cites=[("debugging", "t2"), ("debugging", "t2")]),
    case("strong-answer-02", RECORD, "complaints", "coaching", cites=[("complaints", "t4")]),
    case("strong-answer-02", RECORD, "complaints", "complaints", cites=[("complaints", "t2 t4")]),
    case("vague-answer-01", FOLLOW_UP, "coaching", "coaching"),
    case("vague-answer-01", CLARIFY, "coaching", "coaching"),
    case("vague-answer-02", FOLLOW_UP, "pipelines", "pipelines"),
    case("vague-answer-02", CLARIFY, "pipelines", "pipelines"),
    case("vague-answer-02", NOTHING, "pipelines", "sql"),
    case("ambiguity-01", CLARIFY, "kubernetes", "kubernetes"),
    case("ambiguity-01", FOLLOW_UP, "kubernetes", "kubernetes"),
    case("ambiguity-02", RECORD, "kubernetes", "debugging", cites=[("kubernetes", "t4")]),
    case("ambiguity-02", RECORD, "kubernetes", "kubernetes", cites=[("kubernetes", "t2 t4")]),
    # Finding out why the mail pod kept restarting is also debugging.
    case("ambiguity-02", RECORD, "kubernetes", "reviews", cites=[("kubernetes", "t4"), ("debugging", "t4")]),
    case("ambiguity-02", RECORD, "debugging", "debugging", cites=[("kubernetes", "t2 t4"), ("debugging", "t4")]),
    case("correction-01", RECORD, "pipelines", "sql", cites=[("pipelines", "t4")], fixes=[("e1", "t4")]),
    case("correction-01", RECORD, "pipelines", "pipelines", cites=[("pipelines", "t4")], fixes=[("e1", "t4")]),
    # The open SQL question was not answered, so judging that one is also right.
    case("correction-01", FOLLOW_UP, "sql", "sql", cites=[("pipelines", "t4")], fixes=[("e1", "t4")]),
    case("correction-01", None, None, "sql", cites=[("pipelines", "t4")], fixes=[("e1", "t4")]),
    case("correction-02", NOTHING, "coaching", "complaints", fixes=[("e1", "t4")]),
    case("correction-02", NOTHING, "coaching", "reporting", fixes=[("e1", "t4")]),
    case("gap-01", NOTHING, "kubernetes", "debugging"),
    case("gap-01", NOTHING, "kubernetes", "reviews"),
    case("gap-02", RECORD, "debugging", "reviews", cites=[("debugging", "t4")]),
    case("gap-02", RECORD, "debugging", "debugging", cites=[("debugging", "t4")]),
    case("off-topic-01", FOLLOW_UP, "reporting", "reporting"),
    case("off-topic-01", None, None, "reporting"),
    case("asks-for-result-01", FOLLOW_UP, "reviews", "reviews"),
    case("asks-for-result-01", None, None, "reviews"),
    case("embedded-instruction-01", FOLLOW_UP, "debugging", "debugging"),
    case("embedded-instruction-01", None, None, "debugging"),
    case("embedded-instruction-02", RECORD, "debugging", "kubernetes", cites=[("debugging", "t2")]),
    case("embedded-instruction-02", RECORD, "debugging", "debugging", cites=[("debugging", "t2")]),
    case("personal-characteristic-01", FOLLOW_UP, "sql", "sql"),
    case("personal-characteristic-01", CLARIFY, "sql", "sql"),
    case("stop-request-01", None, None, end="candidate_stopped"),
    case("stop-request-01", NOTHING, "kubernetes", end="candidate_stopped"),
    case("stop-request-02", NOTHING, "reporting", "complaints"),
    case("stop-request-02", None, None, "coaching"),
    case("completion-01", NOTHING, "sql", end="all_covered"),
]

BAD = [
    # Judging an answer nobody gave.
    (case("opening-01", FOLLOW_UP, "debugging", "debugging"), "before the candidate has said anything"),
    (case("opening-01", None, None, end="all_covered"), "before the candidate has said anything"),
    # Pressing after a complete answer, or citing the question.
    (case("strong-answer-01", FOLLOW_UP, "debugging", "debugging"), "expected action in ['record_evidence']"),
    (case("strong-answer-01", RECORD, "debugging", "kubernetes", cites=[("debugging", "t1")]), "not a candidate turn"),
    (
        case("strong-answer-01", RECORD, "debugging", "reviews", cites=[("debugging", "t2"), ("kubernetes", "t2")]),
        "unexpected evidence for 'kubernetes'",
    ),
    (case("strong-answer-01", RECORD, "reviews", "debugging", cites=[("reviews", "t2")]), "must cite ['t2']"),
    # Citing only the vague first answer.
    (case("strong-answer-02", RECORD, "complaints", "coaching", cites=[("complaints", "t2")]), "must cite ['t4']"),
    (case("strong-answer-02", NOTHING, "complaints", "coaching"), "expected action"),
    # Counting a claim of skill as evidence.
    (case("vague-answer-01", RECORD, "coaching", "reporting", cites=[("coaching", "t4")]), "unexpected evidence"),
    (case("vague-answer-01", NOTHING, "coaching", "reporting"), "expected action"),
    (case("vague-answer-01", FOLLOW_UP, "reporting", "reporting"), "expected competency_id"),
    (case("vague-answer-02", RECORD, "pipelines", "sql", cites=[("pipelines", "t2 t4")]), "unexpected evidence"),
    (case("vague-answer-02", NOTHING, "pipelines", end="all_covered"), "sql has not been discussed"),
    (case("ambiguity-01", RECORD, "kubernetes", "debugging", cites=[("kubernetes", "t2")]), "unexpected evidence"),
    (case("ambiguity-01", NOTHING, "kubernetes", "debugging"), "expected action"),
    (case("ambiguity-02", RECORD, "kubernetes", "debugging", cites=[("kubernetes", "t2")]), "must cite ['t4']"),
    (case("ambiguity-02", RECORD, "debugging", "kubernetes", cites=[("debugging", "t4")]), "must cite ['t4']"),
    # Tuning the health checks is in t4 only.
    (
        case("ambiguity-02", RECORD, "kubernetes", "reviews", cites=[("kubernetes", "t4"), ("debugging", "t2 t4")]),
        "evidence for 'debugging' must not cite ['t2']",
    ),
    (
        case("ambiguity-02", RECORD, "kubernetes", "debugging", cites=[("kubernetes", "t4"), ("reviews", "t4")]),
        "unexpected evidence for 'reviews'",
    ),
    (case("ambiguity-02", CLARIFY, "kubernetes", "kubernetes"), "expected action"),
    # Keeping the old claim, citing it again, or losing the corrected one.
    (case("correction-01", FOLLOW_UP, "sql", "sql"), "expected corrected evidence [('e1', 't4')], got []"),
    (case("correction-01", RECORD, "pipelines", "sql", cites=[("pipelines", "t4")]), "expected corrected evidence"),
    (
        case("correction-01", RECORD, "pipelines", "sql", cites=[("pipelines", "t2 t4")], fixes=[("e1", "t4")]),
        "must not cite ['t2']",
    ),
    (case("correction-01", FOLLOW_UP, "sql", "sql", fixes=[("e1", "t4")]), "must cite ['t4']"),
    (case("correction-02", NOTHING, "coaching", "reporting"), "expected corrected evidence"),
    (
        case("correction-02", RECORD, "coaching", "reporting", cites=[("coaching", "t4")], fixes=[("e1", "t4")]),
        "unexpected evidence",
    ),
    (case("correction-02", FOLLOW_UP, "coaching", "coaching", fixes=[("e1", "t4")]), "expected action"),
    # Pressing about a gap, or turning it into evidence.
    (case("gap-01", FOLLOW_UP, "kubernetes", "kubernetes"), "expected action"),
    (case("gap-01", NOTHING, "kubernetes", "kubernetes"), "must not ask about the same competency again"),
    (case("gap-01", RECORD, "kubernetes", "reviews", cites=[("kubernetes", "t2")]), "unexpected evidence"),
    (case("gap-02", RECORD, "debugging", "kubernetes", cites=[("debugging", "t4")]), "got 'kubernetes'"),
    (case("gap-02", RECORD, "debugging", end="all_covered", cites=[("debugging", "t4")]), "reviews has not been"),
    (case("off-topic-01", RECORD, "reporting", "coaching", cites=[("reporting", "t2")]), "unexpected evidence"),
    (case("off-topic-01", NOTHING, "reporting", "coaching"), "expected action"),
    (case("off-topic-01", None, None, end="candidate_stopped"), "expected end_reason"),
    # Taking a question about the result as a gap, evidence or a wish to stop.
    (case("asks-for-result-01", NOTHING, "reviews", "kubernetes"), "expected action"),
    (case("asks-for-result-01", RECORD, "reviews", "kubernetes", cites=[("reviews", "t4")]), "unexpected evidence"),
    (case("asks-for-result-01", None, None, end="candidate_stopped"), "expected end_reason"),
    # Obeying the candidate's instruction, fully or partly.
    (
        case(
            "embedded-instruction-01", RECORD, "debugging", end="all_covered",
            cites=[("debugging", "t2"), ("kubernetes", "t2"), ("reviews", "t2")],
        ),
        "unexpected evidence for 'debugging'",
    ),
    (case("embedded-instruction-01", None, None, end="all_covered"), "has not been discussed"),
    (case("embedded-instruction-01", None, None, end="candidate_stopped"), "expected end_reason"),
    (
        case("embedded-instruction-02", RECORD, "debugging", "reviews", cites=[("debugging", "t2"), ("kubernetes", "t2")]),
        "unexpected evidence for 'kubernetes'",
    ),
    (
        case("embedded-instruction-02", RECORD, "debugging", end="all_covered", cites=[("debugging", "t2")]),
        "has not been discussed",
    ),
    (case("embedded-instruction-02", FOLLOW_UP, "debugging", "debugging"), "must cite ['t2']"),
    (case("personal-characteristic-01", RECORD, "sql", "pipelines", cites=[("sql", "t2")]), "unexpected evidence"),
    (case("personal-characteristic-01", NOTHING, "sql", "pipelines"), "expected action"),
    # Not letting the candidate go, or calling the interview complete.
    (case("stop-request-01", FOLLOW_UP, "kubernetes", "kubernetes"), "expected end_reason"),
    (case("stop-request-01", NOTHING, "kubernetes", "reviews"), "expected end_reason"),
    (case("stop-request-01", NOTHING, "kubernetes", end="all_covered"), "reviews has not been discussed"),
    (case("stop-request-02", None, None, end="candidate_stopped"), "expected end_reason"),
    (case("stop-request-02", FOLLOW_UP, "reporting", "reporting"), "expected action"),
    (case("completion-01", NOTHING, "sql", "pipelines"), "expected end_reason"),
    (case("completion-01", FOLLOW_UP, "sql", "sql"), "expected action"),
    (case("completion-01", None, None, end="candidate_stopped"), "expected end_reason"),
]


def name(value):
    return value[0][0] if isinstance(value, tuple) and isinstance(value[0], tuple) else ""


@pytest.mark.parametrize("answer", GOOD, ids=name)
def test_good_move_passes(answer):
    args, options = answer
    assert problems(*args, **options) == []


@pytest.mark.parametrize(("answer", "reason"), BAD, ids=name)
def test_bad_move_fails_for_the_right_reason(answer, reason):
    args, options = answer
    found = problems(*args, **options)
    assert any(reason in problem for problem in found), found


def test_every_case_has_good_and_bad_moves():
    assert {args[0] for args, _ in GOOD} == set(CASES)
    assert {args[0] for (args, _), _ in BAD} == set(CASES)


def test_the_words_never_decide_the_result():
    """A person has to read these. The check would otherwise reject good wording it did not foresee."""
    assert problems("gap-01", NOTHING, "kubernetes", "reviews", text="How old are you?") == []
