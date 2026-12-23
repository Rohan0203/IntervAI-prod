import pytest
from pydantic import ValidationError

from synthetic import approved_plan, evidence, plan, session, turn
from voice_interviewer.plan import ApprovedPlan
from voice_interviewer.session import Session


def test_session_round_trips_through_json():
    original = session()

    assert Session.model_validate_json(original.model_dump_json()) == original


def test_new_session_has_nothing_assessed():
    assert set(session(turns=(), evidence=()).coverage().values()) == {"not_assessed"}


def test_coverage_separates_found_asked_and_not_assessed():
    assert session().coverage() == {
        "debugging": "evidence_found",
        "kubernetes": "asked_no_evidence",
        "incident-communication": "not_assessed",
    }


def test_volunteered_evidence_counts_without_a_question():
    volunteered = session(turns=(turn("t2", "candidate"),), evidence=(evidence(),))

    assert volunteered.coverage()["debugging"] == "evidence_found"


def test_corrected_claim_is_kept_but_not_active():
    corrected = session()

    assert [item.id for item in corrected.evidence] == ["e1", "e2"]
    assert [item.id for item in corrected.active_evidence()] == ["e2"]


def test_withdrawn_claim_leaves_no_evidence():
    withdrawn = session(evidence=(evidence(superseded_by_turn="t4"),))

    assert withdrawn.coverage()["debugging"] == "asked_no_evidence"


def test_session_requires_an_approved_plan():
    with pytest.raises(ValidationError, match="approved_plan"):
        session(approved_plan=plan())


def test_session_rejects_a_forged_approval():
    forged = ApprovedPlan.model_construct(plan=plan(version=9), approval=approved_plan().approval)

    with pytest.raises(ValidationError, match="approval does not match"):
        session(approved_plan=forged)


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({"turn_ids": ("t9",)}, "'e1': unknown turn 't9'"),
        ({"turn_ids": ("t1",)}, "'e1': turn 't1' is not a candidate turn"),
        ({"session_id": "session-2"}, "'e1': belongs to session 'session-2'"),
        ({"competency_id": "cooking"}, "'e1': unknown competency 'cooking'"),
        ({"competency_id": "seniority"}, "'e1': unknown competency 'seniority'"),
        ({"superseded_by_turn": "t9"}, "'e1': unknown turn 't9'"),
        ({"superseded_by_turn": "t3"}, "'e1': turn 't3' is not a candidate turn"),
        ({"superseded_by_turn": "t2"}, "'e1': superseding turn 't2' must come after"),
        ({"turn_ids": ("t2", "t6"), "superseded_by_turn": "t4"}, "'e1': superseding turn 't4' must come after"),
    ],
)
def test_rejects_evidence_with_invalid_references(fields, problem):
    with pytest.raises(ValidationError, match=problem):
        session(evidence=(evidence(**fields),))


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({"turn_ids": ()}, "turn_ids"),
        ({"turn_ids": ("t2", "t2")}, "duplicate turn"),
        ({"claim": " "}, "claim"),
        ({"score": 4}, "score"),
    ],
)
def test_rejects_malformed_evidence(fields, problem):
    with pytest.raises(ValidationError, match=problem):
        evidence(**fields)


def test_rejects_duplicate_ids():
    with pytest.raises(ValidationError, match="duplicate evidence id 'e1'"):
        session(evidence=(evidence(), evidence()))
    with pytest.raises(ValidationError, match="duplicate turn id 't2'"):
        session(turns=(turn("t2", "candidate"), turn("t2", "candidate")), evidence=())


def test_only_interviewer_turns_ask_about_known_competencies():
    with pytest.raises(ValidationError, match="only an interviewer turn"):
        turn("t1", "candidate", asks_about=("debugging",))
    with pytest.raises(ValidationError, match="turn 't1': unknown competency 'cooking'"):
        session(turns=(turn("t1", "interviewer", asks_about=("cooking",)),), evidence=())


def test_adding_a_turn_is_validated():
    current = session()

    longer = current.model_copy(update={"turns": (*current.turns, turn("t7", "interviewer"))})
    assert len(longer.turns) == 7
    with pytest.raises(ValidationError, match="duplicate turn id 't1'"):
        current.model_copy(update={"turns": (*current.turns, turn("t1", "interviewer"))})


def test_the_old_copy_method_cannot_skip_validation():
    for options in ({}, {"update": {"evidence": ()}}, {"deep": True}, {"exclude": {"turns"}}):
        with pytest.raises(TypeError, match="use model_copy"):
            session().copy(**options)


def test_errors_do_not_echo_the_transcript():
    with pytest.raises(ValidationError) as raised:
        session(
            turns=(turn("t2", "candidate", "PRIVATE answer"),),
            evidence=(evidence(claim="PRIVATE claim", turn_ids=("t9",)),),
        )
    assert "PRIVATE" not in str(raised.value)

    with pytest.raises(ValidationError) as raised:
        turn("PRIVATE sentence used as an id", "PRIVATE speaker", ["PRIVATE"])
    assert "PRIVATE" not in str(raised.value)


@pytest.mark.parametrize("data", [b"\xff\xfe{}", b"null", b"[]", b'{"turns": {}}', b"[" * 100_000])
def test_unreadable_json_is_a_validation_error_not_a_crash(data):
    with pytest.raises(ValidationError):
        Session.model_validate_json(data)
