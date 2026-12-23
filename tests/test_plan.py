import json
from datetime import datetime

import pytest
from pydantic import ValidationError

from synthetic import APPROVED_AT, JOB_TEXT, approved_plan, plan, quote, requirement
from voice_interviewer.evals.dataset import MODES
from voice_interviewer.plan import (
    ApprovedPlan,
    Concern,
    InterviewPlan,
    PlanNotApprovedError,
    SourceDocument,
    require_approved,
)


def as_json(model, change=None):
    raw = json.loads(model.model_dump_json())
    if change:
        change(raw)
    return json.dumps(raw)


def test_plan_round_trips_through_json():
    original = plan()

    assert InterviewPlan.model_validate_json(original.model_dump_json()) == original


def test_approved_plan_round_trips_and_keeps_who_and_when():
    loaded = ApprovedPlan.model_validate_json(approved_plan().model_dump_json())

    assert loaded == approved_plan()
    assert (loaded.approval.approved_by, loaded.approval.approved_at) == ("reviewer-1", APPROVED_AT)


@pytest.mark.parametrize("mode", MODES)
def test_accepts_every_dataset_mode(mode):
    assert plan(mode=mode).mode == mode


# Source references


def test_quote_must_be_exact_text_of_its_source():
    with pytest.raises(ValidationError, match="'debugging': source reference 1 .* not exact text of source 'jd'"):
        plan(competencies=(requirement(sources=(quote("you will debug production services"),)),))


def test_reference_must_name_a_supplied_source():
    with pytest.raises(ValidationError, match="'debugging': .*unknown source 'other'"):
        plan(competencies=(requirement(sources=(quote("You will debug", source_id="other"),)),))


def test_other_requirements_are_checked_like_competencies():
    with pytest.raises(ValidationError, match="'location': .* not exact text"):
        plan(other_requirements=(requirement(id="location", sources=(quote("Remote"),)),))


def test_reports_every_reference_problem_at_once():
    with pytest.raises(ValidationError) as raised:
        plan(
            competencies=(
                requirement(id="a", sources=(quote("nowhere"),)),
                requirement(id="b", sources=(quote("x", source_id="other"),)),
            )
        )

    assert "'a'" in str(raised.value) and "'b'" in str(raised.value)


# Requirement status


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({"status": "stated", "sources": ()}, "stated needs at least 1 source"),
        ({"status": "ambiguous", "sources": (), "note": "Unclear."}, "ambiguous needs at least 1 source"),
        ({"status": "conflicting", "note": "Clash."}, "conflicting needs at least 2 source"),
        ({"status": "absent", "note": "Not mentioned."}, "absent must not cite sources"),
        ({"status": "ambiguous", "note": None}, "ambiguous needs a note"),
        ({"status": "absent", "sources": (), "note": None}, "absent needs a note"),
        ({"sources": (quote("debug"), quote("debug"))}, "duplicate source reference"),
        ({"status": "unknown"}, "status"),
        ({"note": ""}, "note"),
        ({"name": " \n"}, "name"),
    ],
)
def test_requirement_status_must_match_its_sources_and_note(fields, problem):
    with pytest.raises(ValidationError, match=problem):
        requirement(**fields)


# Plan shape


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({"version": 0}, "version"),
        ({"mode": "panel"}, "mode"),
        ({"sources": ()}, "sources"),
        ({"competencies": ()}, "competencies"),
        ({"sources": (SourceDocument(id="jd", text=JOB_TEXT),) * 2}, "duplicate source id 'jd'"),
        ({"competencies": (requirement(), requirement())}, "duplicate requirement id 'debugging'"),
        ({"other_requirements": (requirement(),)}, "duplicate requirement id 'debugging'"),
    ],
)
def test_rejects_invalid_plan(fields, problem):
    with pytest.raises(ValidationError, match=problem):
        plan(**fields)


@pytest.mark.parametrize(
    "change",
    [
        lambda raw: raw.update(version="1"),
        lambda raw: raw.update(version=True),
        lambda raw: raw.update(role=7),
        lambda raw: raw.update(competencies="debugging"),
        lambda raw: raw.update(sources=[None]),
        lambda raw: raw.update(question_count=5),
        lambda raw: raw["competencies"][0].update(score=4),
        lambda raw: raw.pop("other_requirements"),
        lambda raw: raw["competencies"][0].pop("note"),
    ],
)
def test_rejects_wrong_types_unknown_fields_and_omissions(change):
    with pytest.raises(ValidationError):
        InterviewPlan.model_validate_json(as_json(plan(), change))


@pytest.mark.parametrize(
    "data",
    [
        b"\xff\xfe{}",
        b'{"id": "caf\xe9"}',
        b"",
        b"null",
        b"[]",
        b"{",
        b"[" * 100_000,
        b'{"version": ' + b"9" * 10_000 + b"}",
        b'{"role": "\\ud800"}',
    ],
)
def test_unreadable_json_is_a_validation_error_not_a_crash(data):
    with pytest.raises(ValidationError):
        InterviewPlan.model_validate_json(data)


def test_errors_do_not_echo_the_source_text_or_quote():
    with pytest.raises(ValidationError) as raised:
        plan(competencies=(requirement(sources=(quote("PRIVATE words"),)),))
    assert "PRIVATE" not in str(raised.value)

    with pytest.raises(ValidationError) as raised:
        InterviewPlan.model_validate_json(as_json(plan(), lambda raw: raw.update(version=JOB_TEXT)))
    assert "version" in str(raised.value)
    assert "Northwind" not in str(raised.value)


# Approval


def test_unreviewed_plan_is_refused_where_approval_is_required():
    with pytest.raises(PlanNotApprovedError, match="InterviewPlan"):
        require_approved(plan())


def test_approved_plan_is_accepted_where_approval_is_required():
    assert require_approved(approved_plan()) == approved_plan()


def test_flagged_requirements_stay_flagged_after_approval():
    statuses = [item.status for item in approved_plan().plan.competencies]

    assert statuses == ["stated", "ambiguous", "absent"]


def test_revising_gives_a_new_unapproved_version():
    revised = approved_plan().plan.revise(role="Platform engineer")

    assert (revised.version, revised.role) == (2, "Platform engineer")
    with pytest.raises(PlanNotApprovedError):
        require_approved(revised)


def test_revising_is_validated():
    with pytest.raises(ValidationError, match="competencies"):
        plan().revise(competencies=())


@pytest.mark.parametrize(
    "change",
    [
        lambda raw: raw["plan"].update(role="Platform engineer"),
        lambda raw: raw["plan"].update(version=2),
        lambda raw: raw["plan"].update(mode="resume_practice"),
        lambda raw: raw["plan"]["competencies"].pop(),
        lambda raw: raw["plan"]["competencies"].reverse(),
        lambda raw: raw["plan"]["sources"][0].update(text=JOB_TEXT + " Edited."),
    ],
)
def test_approval_does_not_survive_an_edit_to_the_stored_plan(change):
    with pytest.raises(ValidationError, match="approval does not match this plan"):
        ApprovedPlan.model_validate_json(as_json(approved_plan(), change))


def test_approval_cannot_be_moved_to_another_plan():
    with pytest.raises(ValidationError, match="approval does not match"):
        approved_plan().model_copy(update={"plan": plan(role="Platform engineer")})


def test_validation_bypass_is_caught_where_approval_is_required():
    forged = ApprovedPlan.model_construct(plan=plan(version=9), approval=approved_plan().approval)

    with pytest.raises(PlanNotApprovedError, match="approval does not match"):
        require_approved(forged)


def test_plan_built_without_validation_cannot_be_approved():
    unchecked = InterviewPlan.model_construct(**dict(plan()) | {"version": 0})

    with pytest.raises(ValidationError, match="version"):
        unchecked.approve(approved_by="reviewer-1", approved_at=APPROVED_AT)


def test_plans_cannot_be_changed_in_place():
    with pytest.raises(ValidationError, match="frozen"):
        approved_plan().plan.role = "Platform engineer"


@pytest.mark.parametrize(
    ("approved_by", "approved_at"),
    [("", APPROVED_AT), (" ", APPROVED_AT), ("reviewer-1", datetime(2026, 12, 23)), ("reviewer-1", None)],
)
def test_approval_needs_a_name_and_a_time_with_a_timezone(approved_by, approved_at):
    with pytest.raises(ValidationError):
        plan().approve(approved_by=approved_by, approved_at=approved_at)


def test_json_schema_is_available_and_requires_every_field():
    schema = InterviewPlan.model_json_schema()

    assert set(schema["required"]) == set(schema["properties"])
    assert schema["additionalProperties"] is False


def test_a_concern_must_quote_a_source_exactly_and_is_part_of_the_approved_content():
    concern = Concern(reason="not_job_related", source=quote("invented firm"), note="Synthetic.")

    assert plan(concerns=(concern,)).digest() != plan().digest()
    for source, problem in (
        (quote("Invented firm"), "concern 1: source is not exact text of source 'jd'"),
        (quote("invented firm", "other"), "concern 1: source names unknown source 'other'"),
    ):
        with pytest.raises(ValidationError, match=problem):
            plan(concerns=(concern.model_copy(update={"source": source}),))
