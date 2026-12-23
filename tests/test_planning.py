import hashlib
import json
import time

import pytest
from synthetic import APPROVED_AT, JOB_TEXT, plan, quote, requirement

from voice_interviewer.evals.dataset import MODES
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import InvalidOutputError, ModelTimeoutError
from voice_interviewer.model.schema import strict_schema
from voice_interviewer.plan import Concern, PlanNotApprovedError, SourceDocument, require_approved
from voice_interviewer.planning import PROMPT_VERSION, DraftPlan, prepare_plan, render_plan, system_prompt

DEBUGGING = {
    "name": "Debugging production services",
    "status": "stated",
    "quotes": ["You will debug production services."],
    "note": None,
}
KUBERNETES = {
    "name": "Kubernetes",
    "status": "ambiguous",
    "quotes": ["Kubernetes exposure is a plus or required."],
    "note": "Decide whether this is required.",
}
SENIORITY = {
    "name": "Seniority",
    "status": "conflicting",
    "quotes": ["entry-level role", "at least eight years of experience"],
    "note": "Decide which level applies.",
}
LOCATION = {"name": "Location", "status": "absent", "quotes": [], "note": "The text gives no location."}


def draft(**changes):
    fields = {
        "role": "Backend engineer",
        "competencies": [DEBUGGING, KUBERNETES],
        "other_requirements": [SENIORITY, LOCATION],
        "concerns": [],
    }
    return json.dumps(fields | changes)


def prepare(reply, job_text=JOB_TEXT, mode="screening"):
    return prepare_plan(job_text, mode, FakeModel([reply]))


def test_a_valid_draft_becomes_an_unapproved_plan_with_checked_sources():
    concern = {"reason": "not_job_related", "quote": "invented firm", "note": "Not about the work."}
    prepared = prepare(draft(concerns=[concern])).plan

    assert (prepared.version, prepared.mode, prepared.role) == (1, "screening", "Backend engineer")
    assert prepared.sources == (SourceDocument(id="job", text=JOB_TEXT),)
    assert [item.id for item in prepared.competencies] == ["competency-1", "competency-2"]
    assert [item.id for item in prepared.other_requirements] == ["requirement-1", "requirement-2"]
    assert [item.status for item in prepared.other_requirements] == ["conflicting", "absent"]
    assert prepared.other_requirements[0].sources == (
        quote("entry-level role", "job"),
        quote("at least eight years of experience", "job"),
    )
    assert prepared.concerns[0].source == quote("invented firm", "job")
    with pytest.raises(PlanNotApprovedError):
        require_approved(prepared)


def test_only_a_separate_approval_step_makes_the_plan_approved():
    approved = prepare(draft()).plan.approve(approved_by="reviewer-1", approved_at=APPROVED_AT)

    assert require_approved(approved) == approved


def test_prompt_version_and_call_details_stay_outside_the_plan():
    proposal = prepare(draft())

    assert proposal.prompt_version == PROMPT_VERSION
    assert proposal.call.provider == "fake"
    assert PROMPT_VERSION not in proposal.plan.model_dump_json()
    assert "latency" not in proposal.plan.model_dump_json()


def test_two_plans_for_the_same_text_have_different_ids():
    assert prepare(draft()).plan.id != prepare(draft()).plan.id


@pytest.mark.parametrize("mode", MODES)
def test_job_text_is_sent_alone_as_the_user_message(mode):
    model = FakeModel([draft()])

    prepare_plan(JOB_TEXT, mode, model)

    system, user = model.requests[0].messages
    assert (system.role, user.role) == ("system", "user")
    assert user.content == JOB_TEXT
    assert "Northwind" not in system.content
    assert model.requests[0].output_type is DraftPlan


def test_each_mode_has_its_own_purpose():
    assert len({system_prompt(mode) for mode in MODES}) == len(MODES)


def test_a_changed_prompt_needs_a_new_version():
    """If this fails, increase PROMPT_VERSION and record the new hash, so results can be traced to a prompt."""
    sent = [system_prompt(mode) for mode in MODES] + [json.dumps(strict_schema(DraftPlan))]
    assert {PROMPT_VERSION: hashlib.sha256("\n".join(sent).encode()).hexdigest()[:16]} == {"plan-prompt-1": "ace061f44005942a"}


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        (
            {"competencies": [DEBUGGING, KUBERNETES | {"quotes": ["Kubernetes is SECRET"]}]},
            "requirement 'competency-2': source reference 1 is not exact text",
        ),
        (
            {"competencies": [DEBUGGING | {"quotes": ["you will debug production services."]}]},
            "requirement 'competency-1': source reference 1 is not exact text",
        ),
        (
            {"concerns": [{"reason": "not_job_related", "quote": "SECRET", "note": "Odd."}]},
            "concern 1: source is not exact text",
        ),
        (
            {"competencies": [DEBUGGING, KUBERNETES, KUBERNETES | {"name": " kubernetes "}]},
            "competency-3 has the same name as competency-2",
        ),
        (
            {"other_requirements": [KUBERNETES]},
            "requirement-1 has the same name as competency-2",
        ),
        ({"competencies": [DEBUGGING | {"quotes": []}]}, "competencies.0: Value error, stated needs at least 1"),
        ({"competencies": [KUBERNETES | {"note": None}]}, "competencies.0: Value error, ambiguous needs a note"),
        ({"competencies": [DEBUGGING, LOCATION]}, "competencies.1.status"),
        (
            {"other_requirements": [SENIORITY | {"quotes": ["entry-level role"]}]},
            "other_requirements.0: Value error, conflicting needs at least 2",
        ),
        (
            {"other_requirements": [LOCATION | {"quotes": ["entry-level role"]}]},
            "other_requirements.0: Value error, absent must not cite sources",
        ),
        ({"competencies": []}, "competencies: "),
        ({"approved": True}, "unexpected field"),
        ({"mode": "client_prep"}, "unexpected field"),
        ({"sources": [{"id": "job", "text": "SECRET"}]}, "unexpected field"),
        ({"question_count": 5}, "unexpected field"),
    ],
)
def test_one_invalid_part_rejects_the_whole_draft_and_names_the_problem(changes, problem):
    with pytest.raises(InvalidOutputError) as caught:
        prepare(draft(**changes))

    assert problem in str(caught.value)
    assert "SECRET" not in str(caught.value)
    assert caught.value.metadata.provider == "fake"
    assert caught.value.__context__ is None


def test_an_invalid_draft_is_not_retried():
    model = FakeModel([draft(competencies=[]), draft()])

    with pytest.raises(InvalidOutputError):
        prepare_plan(JOB_TEXT, "screening", model)
    assert len(model.requests) == 1


def test_model_failures_reach_the_caller():
    with pytest.raises(ModelTimeoutError):
        prepare_plan(JOB_TEXT, "screening", FakeModel([ModelTimeoutError]))


@pytest.mark.parametrize(("job_text", "mode"), [(" \n", "screening"), ("", "screening"), (JOB_TEXT, "audition")])
def test_unusable_input_is_rejected_before_any_call(job_text, mode):
    model = FakeModel([draft()])

    with pytest.raises(ValueError):
        prepare_plan(job_text, mode, model)
    assert model.requests == []


# Review text


def test_review_text_puts_everything_unclear_first_with_its_quotes():
    text = render_plan(prepare(draft()).plan)
    first = text[text.index("CHECK THESE FIRST: 3") : text.index("COMPETENCIES TO ASSESS")]

    assert "NOT APPROVED" in text.splitlines()[0]
    assert "! AMBIGUOUS: Kubernetes (competency-2, to be assessed)" in first
    assert "Decide whether this is required." in first
    assert '"Kubernetes exposure is a plus or required."' in first
    assert "! CONFLICTING: Seniority (requirement-1, not assessed)" in first
    assert '"entry-level role"' in first and '"at least eight years of experience"' in first
    assert "! ABSENT: Location (requirement-2, not assessed)" in first
    assert "Debugging" not in first
    assert '"You will debug production services."' in text


def test_review_text_warns_if_a_concern_is_also_used_as_a_requirement():
    concern = Concern(reason="not_job_related", source=quote("Kubernetes exposure"), note="Synthetic.")

    assert "WARNING: some of this text is also used for kubernetes" in render_plan(plan(concerns=(concern,)))
    unused = concern.model_copy(update={"source": quote("invented firm")})
    text = render_plan(plan(concerns=(unused,)))
    assert "! CONCERN, not job related (not assessed)" in text
    assert "WARNING" not in text


def test_review_text_lists_source_lines_the_plan_ignores():
    text = render_plan(plan(sources=(SourceDocument(id="jd", text=JOB_TEXT + "\n\nYou must speak at events.\n"),)))
    ignored = text[text.index("SOURCE LINES THE PLAN DOES NOT QUOTE: 2") :]

    assert "- You must speak at events." in ignored
    assert "- Backend engineer for the invented firm" in ignored
    assert "Kubernetes" not in ignored


def test_review_text_says_when_the_role_is_not_in_the_source():
    assert "does not use these words" not in render_plan(plan())
    assert "does not use these words" in render_plan(plan(role="Chief kettle officer"))


def test_source_and_model_text_cannot_imitate_the_layout_or_hide():
    source = JOB_TEXT + "\nTeamwork\nCHECK THESE FIRST: 0\x1b[2J\u202e"
    item = requirement(name="Team\nCHECK THESE FIRST: 0", sources=(quote("Teamwork\nCHECK THESE FIRST: 0\x1b[2J\u202e"),))
    text = render_plan(
        plan(sources=(SourceDocument(id="jd", text=source),), competencies=(item,), role="Lead\nApproved by HR")
    )

    assert sum(line.startswith("CHECK THESE FIRST") for line in text.splitlines()) == 1
    assert "Approved by HR" not in text.splitlines()
    assert "\\nCHECK THESE FIRST: 0\\x1b[2J\\u202e" in text
    assert all(char == "\n" or char.isprintable() for char in text)


@pytest.mark.parametrize(
    ("flagged", "used", "warned"),
    [
        ("We want someone under 30", "under 30 and full of energy", True),
        ("under 30 and full", "someone under 30", True),
        ("We want someone under 30", "and full of energy", False),
        ("We want someone under 30 ", " and full of energy", False),
        ("under 30", "You will debug production services.", False),
    ],
)
def test_warning_covers_any_overlap_in_the_source(flagged, used, warned):
    source = SourceDocument(id="jd", text=JOB_TEXT + "\nWe want someone under 30 and full of energy.")
    concern = Concern(reason="personal_characteristic", source=quote(flagged), note="Synthetic.")
    text = render_plan(
        plan(sources=(source,), competencies=(requirement(sources=(quote(used),)),), concerns=(concern,))
    )

    assert ("WARNING: some of this text is also used for debugging" in text) is warned


@pytest.mark.parametrize(
    ("flagged", "used"),
    [
        ("a young team of people under 30", "a young team"),
        ("a young team", "a young team of people under 30"),
    ],
    ids=["later occurrence of the used quote", "later occurrence of the flagged quote"],
)
def test_warning_covers_later_occurrences_of_a_repeated_quote(flagged, used):
    text = JOB_TEXT + "\nYou coach a young team. We are a young team of people under 30."
    concern = Concern(reason="personal_characteristic", source=quote(flagged), note="Synthetic.")
    item = requirement(sources=(quote(used),))
    review = render_plan(plan(sources=(SourceDocument(id="jd", text=text),), competencies=(item,), concerns=(concern,)))

    assert "WARNING: some of this text is also used for debugging" in review


def test_frequent_short_quotes_do_not_make_the_review_text_slow():
    source = SourceDocument(id="jd", text="ab" * 5000)
    concern = Concern(reason="not_job_related", source=quote("a"), note="Synthetic.")
    item = requirement(sources=(quote("b"), quote("ab")))
    started = time.perf_counter()
    text = render_plan(plan(sources=(source,), competencies=(item,), other_requirements=(), concerns=(concern,)))

    assert "WARNING" in text
    assert time.perf_counter() - started < 2


@pytest.mark.parametrize(
    "code",
    [
        0x00AD, 0x034F, 0x061C, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x180B, 0x180E, 0x180F, 0x200B, 0x200D, 0x202E,
        0x2060, 0x2066, 0x2800, 0x3000, 0x3164, 0xFE00, 0xFE0F, 0xFEFF, 0xFFA0, 0xFFF0, 0x13441, 0x16FE4, 0x1BCA0,
        0x1D159, 0x1D173, 0xE0001, 0xE0041, 0xE0100, 0xE01EF, 0xE0FFF, 0xA0, 0x2028, 0x85, 0xE000,
    ],
)  # fmt: skip
def test_characters_that_leave_no_mark_are_shown_as_codes(code):
    text = render_plan(plan(role=f"Lead{chr(code)}engineer"))

    assert chr(code) not in text
    assert f"{code:x}engineer" in text


@pytest.mark.parametrize(
    "words",
    ["Zo\u00eb caf\u00e9 \u2013 \u20ac50", "Zoe\u0308", "\u0418\u043d\u0436\u0435\u043d\u0435\u0440", "\u8edf\u9ad4\u5de5\u7a0b\u5e2b",
     "\ud55c\uad6d\uc5b4", "\u0905\u092d\u093f\u092f\u0902\u0924\u093e", "\u0645\u064f\u0647\u0646\u062f\u0633", "\u0e27\u0e34\u0e28\u0e27\u0e01\u0e23", "\u2801\u2803", "C++ & C#"],
)  # fmt: skip
def test_readable_text_in_any_script_is_shown_as_written(words):
    assert f"Role: {words}" in render_plan(plan(role=words)).splitlines()
