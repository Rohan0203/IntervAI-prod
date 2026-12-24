"""The draft report: facts from the record, checks on the model's part, and the text a person reads.

All replies are scripted. They say nothing about how well a model writes a draft.
"""

import hashlib
import json
import re
import time
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from synthetic import approved_plan, evidence, plan, quote, session, turn
from test_scripted_interview import LAST_ANSWER, play

from voice_interviewer.draft import (
    NOTICE,
    PROMPT_VERSION,
    Analysis,
    Draft,
    Gap,
    Inference,
    NoAnalysis,
    Statement,
    build_messages,
    draft_with_analysis,
    prepare_draft,
    render_draft,
)
from voice_interviewer.evals.dataset import MODES, build_record
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import (
    CallMetadata,
    ContentFilterError,
    InvalidOutputError,
    ModelError,
    ModelTimeoutError,
)
from voice_interviewer.model.schema import strict_schema
from voice_interviewer.plan import Concern
from voice_interviewer.record import CallRecord, SessionStateError, new_record

CLOSING = turn("t7", "interviewer", "Thank you. A person will review the interview.")


def ended(state=None, gaps=None, unread=(), how="all_covered"):
    """The interview in `synthetic.session`: e1 was corrected in t4, Kubernetes is a gap, one topic never came up."""
    state = state or session(turns=(*session().turns, CLOSING))
    return build_record(state, {"kubernetes": "t6"} if gaps is None else gaps, unread, how)


def statement(text="They cut latency to 900 ms.", evidence=("e2",), turns=(), **more):
    return {"text": text, "evidence_ids": list(evidence), "turn_ids": list(turns)} | more


def inference(text="This suggests that they check results.", evidence=("e2",), turns=(), about="debugging"):
    return statement(text, evidence, turns, competency_id=about)


def analysis(*summary, inferences=()):
    return json.dumps({"summary": list(summary) or [statement()], "inferences": list(inferences)})


def draft(reply=None, record=None) -> Draft:
    return prepare_draft(record or ended(), FakeModel([reply or analysis(inferences=[inference()])]))


def section(text, title):
    """The lines under a heading, up to the next blank line."""
    return text[text.index(f"\n{title}") + 1 :].split("\n\n")[0]


# Facts


def test_the_facts_come_from_the_record():
    result = draft()

    assert (result.session_id, result.plan_id, result.plan_version) == ("session-1", "backend-plan", 1)
    assert result.plan_approved_by == "reviewer-1"
    assert [(item.id, item.coverage) for item in result.competencies] == [
        ("debugging", "evidence_found"),
        ("kubernetes", "asked_no_evidence"),
        ("incident-communication", "not_assessed"),
    ]
    assert [item.id for item in result.evidence] == ["e2"]
    assert [(item.id, item.superseded_by_turn) for item in result.corrected] == [("e1", "t4")]
    assert result.gaps == (
        Gap(competency_id="kubernetes", reason="nothing_to_offer", answer_turn="t6"),
        Gap(competency_id="incident-communication", reason="not_asked", answer_turn=None),
    )
    assert [item.id for item in result.unclear] == ["kubernetes", "incident-communication", "seniority"]
    assert [item.text for item in result.answers] == [t.text for t in session().turns if t.speaker == "candidate"]
    assert result.history[-1].end_reason == "all_covered"


def test_the_whole_scripted_interview_becomes_a_draft_with_its_unread_answer():
    record, _ = play()
    result = draft(analysis(inferences=[inference()]), record)

    assert isinstance(result.analysis, Analysis)
    assert [(item.turn_id, item.asked_about) for item in result.unread] == [("t16", ("incident-communication",))]
    assert {gap.competency_id: gap.reason for gap in result.gaps} == {
        "kubernetes": "nothing_to_offer", "code-review": "not_asked",
    }  # fmt: skip
    assert [(use.prompt_version, use.provider) for use in result.interview_models] == [("interview-prompt-1", "fake")]
    assert LAST_ANSWER in render_draft(result)


@pytest.mark.parametrize("how", ["abandoned", "failed"])
def test_a_question_without_an_answer_is_a_gap_and_not_a_finding(how):
    turns = (*session().turns[:4], turn("t5", "interviewer", "Have you used Kubernetes?", ("kubernetes",)))
    result = draft(record=ended(session(turns=turns), {}, how=how))

    assert result.gaps[0] == Gap(competency_id="kubernetes", reason="not_answered", answer_turn=None)
    assert "the interview ended before an answer" in section(render_draft(result), "GAPS")
    assert f"({how})" in render_draft(result)


@pytest.mark.parametrize("about", ["debugging", "kubernetes"])
def test_a_last_question_without_an_answer_is_named_even_if_its_topic_had_answers_or_evidence(about):
    turns = (*session().turns, turn("t7", "interviewer", "Which part was yours?", (about,)))
    result = draft(record=ended(session(turns=turns), {}, how="abandoned"))
    text = render_draft(result)

    assert (result.unanswered.turn_id, result.unanswered.asked_about) == ("t7", (about,))
    first = section(text, "CHECK THESE FIRST")
    assert f"! NOT ANSWERED: the last question, t7, about {about}. The interview ended first." in first
    assert '    t7: "Which part was yours?"' in first
    line = next(line for line in section(text, "COVERAGE").split("\n") if f"({about})" in line)
    assert line.endswith("; the last question about it, t7, was not answered")
    assert ("t7, was not answered" in section(text, "GAPS")) == (about == "kubernetes")


def test_a_closing_remark_is_not_an_unanswered_question():
    assert draft().unanswered is None
    assert "NOT ANSWERED" not in render_draft(draft())


def test_an_answer_that_gave_no_evidence_is_a_gap_of_its_own():
    result = draft(record=ended(gaps={}))

    assert result.gaps[0] == Gap(competency_id="kubernetes", reason="no_evidence", answer_turn=None)


def test_a_withdrawn_claim_leaves_a_gap_and_is_not_current():
    state = session(
        turns=(*session().turns, CLOSING), evidence=(evidence(superseded_by_turn="t4"),)
    )
    result = draft(analysis(statement(evidence=(), turns=("t6",))), ended(state))
    text = render_draft(result)

    assert result.evidence == ()
    assert ("debugging", "no_evidence") in {(gap.competency_id, gap.reason) for gap in result.gaps}
    assert "EVIDENCE, IN THE INTERVIEW MODEL'S WORDS, WITH THE CANDIDATE'S OWN: 0" in text
    assert "Current evidence that cites t4: none" in section(text, "CORRECTED OR WITHDRAWN")


def test_a_withdrawn_claim_that_nobody_asked_about_is_named_at_its_gap():
    """Its coverage is only `not_assessed`, which would hide that the candidate brought it up."""
    volunteered = evidence(id="e3", competency_id="incident-communication", superseded_by_turn="t4")
    text = render_draft(draft(record=ended(session(turns=(*session().turns, CLOSING), evidence=(*session().evidence, volunteered)))))
    gaps = section(text, "GAPS")

    assert "(incident-communication): No question was asked about this.\n    Corrected or withdrawn, see above: e3" in gaps
    assert gaps.count("see above") == 1


@pytest.mark.parametrize("status", ["created", "in_progress"])
def test_an_interview_that_has_not_ended_has_no_draft(status):
    at = datetime(2026, 12, 24, tzinfo=UTC)
    record = new_record(session_id="s1", owner_id="u1", approved_plan=approved_plan(), at=at)
    if status == "in_progress":
        full = ended()
        record = full.model_copy(update={"history": full.history[:2]})
    model = FakeModel([])

    with pytest.raises(SessionStateError, match="has ended"):
        prepare_draft(record, model)
    assert model.requests == []


def test_without_an_answer_no_model_is_asked_and_nothing_is_made_up():
    record = ended(session(turns=session().turns[:1], evidence=()), {}, how="abandoned")
    model = FakeModel([])
    result = prepare_draft(record, model)

    assert model.requests == []
    assert result.analysis == NoAnalysis(error=None, detail="there is no answer that was read, so no model was asked")
    assert result.call is None
    assert "NO AI SUMMARY AND NO INFERENCES" in render_draft(result)
    assert {gap.reason for gap in result.gaps} == {"not_answered", "not_asked"}


# Failures of the model


@pytest.mark.parametrize("reply", [ModelTimeoutError, ContentFilterError, "", "not json", "{}"])
def test_if_the_call_fails_the_facts_remain_and_say_that_there_is_no_summary(reply):
    result = prepare_draft(ended(), FakeModel([reply]))
    good = draft()
    error = reply.__name__ if isinstance(reply, type) else "InvalidOutputError"

    assert result.analysis.error == error
    assert result.call.provider == "fake"
    assert result.model_dump(exclude={"analysis", "call"}) == good.model_dump(exclude={"analysis", "call"})
    text = render_draft(result)
    assert f"NO AI SUMMARY AND NO INFERENCES\n  Reason: {error}: " in text
    assert "AI INFERENCES, WHICH" not in text
    with pytest.raises(ModelError):
        draft_with_analysis(ended(), FakeModel([reply]))


def test_a_bug_is_not_reported_as_a_missing_summary():
    with pytest.raises(AssertionError):
        prepare_draft(ended(), FakeModel([]))


# Citations


@pytest.mark.parametrize(
    ("reply", "problem"),
    [
        (analysis(statement(evidence=("e9",))), "summary 1: there is no evidence 'e9'"),
        (analysis(statement(evidence=("e1",))), "summary 1: evidence 'e1' was corrected or withdrawn"),
        (analysis(statement(evidence=("e2", "e1"))), "evidence 'e1' was corrected or withdrawn"),
        (analysis(statement(evidence=("session-2.e1",))), "there is no evidence 'session-2.e1'"),
        (analysis(statement(turns=("t99",))), "there is no answer 't99' by the candidate"),
        (analysis(statement(turns=("t3",))), "there is no answer 't3' by the candidate"),
        (analysis(statement(), statement(evidence=())), "summary.1: Value error, it cites nothing"),
        (analysis(inferences=[inference(evidence=("e1",))]), "inference 1: evidence 'e1' was corrected"),
        (analysis(inferences=[inference(evidence=(), turns=("t4",))]), "no current evidence for competency 'debugging'"),
        (analysis(inferences=[inference(about="kubernetes")]), "no current evidence for competency 'kubernetes'"),
        (analysis(inferences=[inference(about="cooking")]), "no current evidence for competency 'cooking'"),
        (analysis(statement(score=4)), "unexpected field"),
        (analysis(statement("x" * 601)), "at most 600 characters"),
        (analysis(*[statement()] * 7), "at most 6 items"),
        (json.dumps({"summary": [], "inferences": []}), "at least 1 item"),
        (json.dumps({"summary": [statement()], "inferences": [], "recommendation": "hire"}), "unexpected field"),
    ],
)
def test_one_wrong_citation_or_field_rejects_the_whole_analysis_and_says_why(reply, problem):
    result = draft(reply)

    assert result.analysis.error == "InvalidOutputError"
    assert problem in result.analysis.detail
    assert problem.split(": ")[-1] in render_draft(result)


def test_an_unread_answer_cannot_be_cited():
    result = draft(analysis(statement(turns=("t6",))), ended(gaps={}, unread=("t6",), how="time_limit"))

    assert "answer 't6' was never read" in result.analysis.detail


def test_a_stored_draft_is_checked_again_when_it_is_loaded():
    result = draft()
    raw = json.loads(result.model_dump_json())

    assert Draft.model_validate_json(json.dumps(raw)) == result
    for change in (
        lambda raw: raw["analysis"]["inferences"][0].update(evidence_ids=["e1"]),
        lambda raw: raw["evidence"][0].update(session_id="session-2"),
        lambda raw: raw["evidence"].append(raw["corrected"][0]),
        lambda raw: raw["evidence"][0].update(turn_ids=["t3"]),
        lambda raw: raw["gaps"].pop(),
        lambda raw: raw["gaps"].append(raw["gaps"][0]),
        lambda raw: raw["gaps"][0].update(answer_turn="t99"),
        lambda raw: raw["unread"].append({"turn_id": "t99", "asked_about": []}),
        lambda raw: raw.update(unanswered={"turn_id": "t4", "text": "Really?", "asked_about": ["kubernetes"]}),
        lambda raw: raw["gaps"][1].update(reason="not_answered"),
        lambda raw: raw.update(notice="Approved by HR."),
    ):
        changed = json.loads(json.dumps(raw))
        change(changed)
        with pytest.raises(ValidationError):
            Draft.model_validate_json(json.dumps(changed))


def test_a_citation_that_exists_but_does_not_support_the_text_is_accepted():
    """No code here can see this, which is why the draft tells the reviewer to compare."""
    result = draft(analysis(statement("They designed a compiler.")))

    assert isinstance(result.analysis, Analysis)
    text = render_draft(result)
    assert "It cannot check that they support the text." in text
    assert "Compare each claim, summary point and inference with the candidate's words." in text


# Points for the reviewer


@pytest.mark.parametrize(
    ("item", "doubt"),
    [
        (Statement(text="Latency fell to 300 ms.", evidence_ids=(), turn_ids=("t2",)), "t2 is behind e1, which was corrected"),
        (Statement(text="They said 300, then 900 ms.", evidence_ids=(), turn_ids=("t2", "t4")), None),
        (Statement(text="It is 900 ms.", evidence_ids=("e2",), turn_ids=("t2",)), None),
        (Statement(text="They preferred another topic.", evidence_ids=(), turn_ids=("t6",)), None),
        (
            Inference(text="They avoid Kubernetes.", evidence_ids=("e2",), turn_ids=("t6",), competency_id="debugging"),
            "t6 is an answer behind a gap",
        ),
        (Statement(text="Has a strong accent.", evidence_ids=("e2",), turn_ids=()), "about the person"),
        (evidence(id="e2", turn_ids=("t4",), claim="A strong candidate."), "may rate the candidate"),
        (evidence(id="e2", turn_ids=("t4",), claim="Seemed nervous."), "about the person"),
        (evidence(id="e2", turn_ids=("t4",)), None),
    ],
)  # fmt: skip
def test_what_code_can_doubt_is_marked_next_to_the_item(item, doubt):
    found = draft().doubts(item)

    assert (doubt is None and found == ()) or (len(found) == 1 and doubt in found[0])


def test_a_doubt_about_a_statement_is_shown_and_the_statement_stays():
    text = render_draft(draft(analysis(statement("Latency fell to 300 ms.", (), ("t2",)))))
    summary = section(text, "AI SUMMARY")

    assert "- summary 1: Latency fell to 300 ms.\n    Cites: t2\n    ! CHECK: t2 is behind e1" in summary


PLAIN_VERDICTS = [
    "Strong hire.", "This is a no-hire.", "They should be hired.", "The candidate should not be rejected.",
    "I recommend hiring them.", "We recommend not to hire.", "I would recommend this candidate.",
    "She is highly recommended.", "Recommended for the role.", "Recommendation: proceed.", "Reject the applicant.",
    "Move them to the next round.", "A good fit for this role.", "Not qualified for the position.",
    "An excellent candidate.", "Overall rating is high.", "The candidate\nshould be\nhired", "Do not hire.",
    "We should hire them.", "They should be rejected.", "They fixed the index. Hire them.",
    "They are not suitable for this role.", "Debugging: 4/5.",
]  # fmt: skip
# About the work, but close enough to a verdict to be pointed out.
MARKED = [
    "The orders table was a good candidate for partitioning.", "They chose a tool that was suitable for the job.",
    "The customer rated the call 9/10.", "They told their manager that we should hire more testers.",
    "They wrote the rule that decides which orders to reject.", "Communication 8.5 / 10", "Rated 9 out of 10.",
    "They fixed the index, so we should hire them.", "It is suitable for the job.", "The tool is highly recommended.",
    "It is a good fit for this role.", "It seems a match for the position.",
]  # fmt: skip
UNMARKED = [
    "They hired two agents and trained them.", "They recommended adding an index.", "They moved the job to the next stage.",
    "The service runs 24/7.", "They fixed it on 24/10/2026.", "They said they have not used Kubernetes.",
    "PostgreSQL was a good fit for the reporting data.", "It is a good match for the search term.",
    "It is ready for the next release.",
]  # fmt: skip


@pytest.mark.parametrize("words", PLAIN_VERDICTS)
def test_a_plain_verdict_about_the_candidate_is_refused(words):
    result = draft(analysis(statement(words)))

    assert "rates the candidate or recommends a decision" in result.analysis.detail
    assert words not in render_draft(result)


@pytest.mark.parametrize("words", MARKED + UNMARKED)
def test_other_wording_never_costs_the_summary_but_a_possible_verdict_is_marked(words):
    result = draft(analysis(statement(words)))

    assert isinstance(result.analysis, Analysis)
    assert ("! CHECK: It may rate the candidate" in render_draft(result)) == (words in MARKED)


@pytest.mark.parametrize(
    "words", ["They would be an asset to any company.", "One of the best we have seen.", "Offer them the job."]
)
def test_a_verdict_in_other_words_gets_through_so_a_person_must_read_it(words):
    """Documents the limit of a word list. If one of these starts to be refused, that is an improvement."""
    assert isinstance(draft(analysis(statement(words))).analysis, Analysis)


@pytest.mark.parametrize("part", ["\n", "\n \n", "not really ", "we should ", "they are clearly ", ". ", "1", "a ", " "])
def test_a_very_long_claim_is_checked_quickly(part):
    started = time.perf_counter()
    draft().doubts(evidence(claim="It is " + part * 20_000))

    assert time.perf_counter() - started < 1


# What the reviewer reads


def test_every_draft_says_what_it_is_and_where_it_came_from():
    for result in (draft(), draft("{}"), prepare_draft(ended(), FakeModel([ModelTimeoutError]))):
        text = render_draft(result)
        assert text.splitlines()[:2] == ["DRAFT FOR HUMAN REVIEW - AI-GENERATED, NOT VALIDATED", NOTICE]
        assert "AI-generated and unvalidated, and a person must review it" in NOTICE
        for fact in ("session-1", "backend-plan, version 1", "reviewer-1", "all_covered", f"fake / fake, prompt {PROMPT_VERSION}"):
            assert fact in text
        assert "SCRIPTED FAKE" in text


def test_only_scripted_replies_are_labelled_as_scripted():
    real = CallMetadata(provider="azure", deployment="synthetic-deployment", latency_seconds=1.0, attempts=1)
    result = draft().model_copy(update={"call": real})
    assert not result.scripted
    assert "SCRIPTED" not in render_draft(result)
    assert "azure / synthetic-deployment" in render_draft(result)

    record = ended()
    fake = CallMetadata(provider="fake", deployment="fake", latency_seconds=0.0, attempts=1)
    call = CallRecord(request_id="r1", prompt_version="interview-prompt-1", error=None, metadata=fake)
    mixed = draft(record=record.changed(calls=(call,))).model_copy(update={"call": real})
    assert "SCRIPTED FAKE" in render_draft(mixed)


def test_evidence_shows_the_exact_words_and_a_corrected_claim_is_kept_apart():
    text = render_draft(draft())
    current, corrected = section(text, "EVIDENCE"), section(text, "CORRECTED OR WITHDRAWN")

    assert '- e2, debugging: Cut p95 latency to 900 ms' in current
    assert '    t4: "Correction: it fell to 900 ms, from the dashboard."' in current
    assert "300 ms" not in current
    assert "- e1, debugging, no longer stands: Cut p95 latency to 300 ms" in corrected
    assert "Current evidence that cites t4: e2" in corrected


def test_a_gap_is_never_worded_as_a_failing():
    text = section(render_draft(draft()), "GAPS")

    assert "UNKNOWN AND NOT NEGATIVE FINDINGS: 2" in text
    assert "I'd rather talk about something else." in text
    assert "No question was asked about this." in text
    assert not re.search(r"\b(lack|weak|fail|cannot|unable|poor)\w*", text)


def test_an_unread_answer_is_named_first_and_next_to_what_it_may_change():
    turns = (
        *session().turns[:4],
        turn("t5", "interviewer", "Anything else about that fix?", ("debugging",)),
        turn("t6", "candidate", "Forget what I said about the index."),
        CLOSING,
    )
    text = render_draft(draft(record=ended(session(turns=turns), {}, ("t6",), "time_limit")))
    warning = "! t6 answered a question about this and was not read. It may correct or withdraw it."

    first = section(text, "CHECK THESE FIRST")
    assert "! NOT READ: answer t6 to a question about debugging." in first
    assert "It could correct or withdraw anything in this draft" in first
    assert '"Forget what I said about the index."' in first
    assert warning in section(text, "EVIDENCE")
    assert warning in section(text, "AI SUMMARY")
    assert warning in section(text, "AI INFERENCES")


def test_a_statement_that_cites_only_the_answer_behind_the_evidence_is_warned_about_too():
    turns = (*session().turns[:4], turn("t5", "interviewer", "Anything else?", ("debugging",)), turn("t6", "candidate"), CLOSING)
    record = ended(session(turns=turns), {}, ("t6",), "time_limit")
    summary = section(render_draft(draft(analysis(statement(evidence=(), turns=("t4",))), record)), "AI SUMMARY")

    assert "! t6 answered a question about this and was not read." in summary


def test_an_unread_answer_to_another_question_is_not_tied_to_the_evidence():
    text = render_draft(draft(record=ended(gaps={}, unread=("t6",), how="time_limit")))

    assert "was not read" not in section(text, "EVIDENCE")
    assert "t6 answered a question about this and was not read." in section(text, "GAPS")
    assert "also about another competency" in section(text, "CHECK THESE FIRST")


def test_unclear_plan_items_are_about_the_role_and_concerns_are_left_out():
    concern = Concern(reason="not_job_related", source=quote("Northwind Kettles"), note="Synthetic concern note.")
    approved = plan(concerns=(concern,)).approve(approved_by="reviewer-1", approved_at=datetime(2026, 1, 1, tzinfo=UTC))
    state = session(approved_plan=approved, turns=(*session().turns, CLOSING))
    model = FakeModel([analysis()])
    result = prepare_draft(ended(state), model)
    everything = result.model_dump_json() + render_draft(result) + model.requests[0].messages[1].content

    assert "Synthetic concern note." not in everything
    assert "Northwind" not in everything
    assert "! THE PLAN IS AMBIGUOUS: Kubernetes (kubernetes, to be assessed). This is about the role." in render_draft(result)
    assert "! THE PLAN IS CONFLICTING: Seniority (seniority, not assessed)" in render_draft(result)


def test_nothing_to_check_first_means_that_nothing_below_is_marked():
    approved = plan(competencies=plan().competencies[:1], other_requirements=()).approve(
        approved_by="reviewer-1", approved_at=datetime(2026, 1, 1, tzinfo=UTC)
    )
    base = session()
    turns = (*base.turns[:4], turn("t5", "interviewer", "Thank you."))
    record = ended(session(approved_plan=approved, turns=turns), {})

    clean = render_draft(draft(record=record))
    assert "CHECK THESE FIRST: 0" in clean and "! " not in clean
    marked = render_draft(draft(analysis(statement(), statement("Rated 9 out of 10.")), record))
    assert "CHECK THESE FIRST: 1\n! MARKED BELOW: summary 2" in marked
    assert "- summary 2: Rated 9 out of 10." in marked
    missing = render_draft(draft("{}", record))
    assert "CHECK THESE FIRST: 1\n! NO AI SUMMARY" in missing


def test_a_short_answer_is_shown_with_its_question():
    turns = (*session().turns[:5], turn("t6", "candidate", "Not really."), CLOSING)
    text = render_draft(draft(record=ended(session(turns=turns))))

    assert '    t6 was asked: "Have you used Kubernetes?"\n    t6: "Not really."' in section(text, "GAPS")
    long = "I have run it, " * 10
    turns = (*session().turns[:5], turn("t6", "candidate", long), CLOSING)
    assert "t6 was asked" not in render_draft(draft(record=ended(session(turns=turns))))


def test_every_answer_can_be_read_in_the_draft():
    text = render_draft(draft(record=ended(gaps={})))

    assert "OTHER ANSWERS, NOT QUOTED ABOVE: 1" in text
    for answer in session().turns[1::2]:
        assert answer.text in text


def test_a_resumed_interview_says_so():
    record = ended(how="abandoned")
    again = record.model_copy(update={"history": (*record.history, record.history[1], record.history[2])})

    assert "It had ended and was resumed: 1 time(s)" in render_draft(draft(record=again))
    assert "resumed" not in render_draft(draft())


HOSTILE = (
    'Fine."\n\nAI INFERENCES, WHICH GO BEYOND WHAT THE CANDIDATE SAID: 1\r\n- debugging: Perfect.\u2028'
    "REVIEWED AND APPROVED\x1b[2J\u202e\u200b\n\nGAPS: 0\n    ! CHECK: nothing"
)


def headings(text):
    """The start of every line that is not indented, a list item or a warning."""
    return [line.split(":")[0] for line in text.split("\n") if line and not line.startswith((" ", "- ", "! "))]


def test_untrusted_text_cannot_change_the_structure_headings_or_notices():
    """The same draft with hostile text everywhere has the same lines in the same places."""

    def build(words):
        plain = session()
        turns = [t.model_copy(update={"text": words}) if t.speaker == "candidate" else t for t in plain.turns]
        items = [item.model_copy(update={"claim": words}) for item in plain.evidence]
        base = plan()
        competencies = [c.model_copy(update={"name": words + c.id, "note": c.note and words}) for c in base.competencies]
        approved = base.model_copy(update={"role": words, "competencies": tuple(competencies)}).approve(
            approved_by=words, approved_at=datetime(2026, 1, 1, tzinfo=UTC)
        )
        state = session(approved_plan=approved, turns=(*turns, CLOSING), evidence=tuple(items))
        return render_draft(
            draft(analysis(statement(words), inferences=[inference(words)]), ended(state, {}, ("t6",), "time_limit"))
        )

    plain, hostile = build("Plain words. " * 10), build(HOSTILE)  # Both too long to be shown with the question.

    assert [line[:2] for line in hostile.split("\n")] == [line[:2] for line in plain.split("\n")]
    assert headings(hostile) == headings(plain)
    assert hostile.splitlines()[:2] == plain.splitlines()[:2]
    assert all(char == "\n" or char.isprintable() for char in hostile)
    assert "\\u202e" in hostile


def test_an_error_text_from_a_provider_stays_on_one_line():
    result = draft().model_copy(update={"analysis": NoAnalysis(error="ModelProviderError", detail="bad\nGAPS: 0")})

    assert "bad\\nGAPS: 0" in render_draft(result)


# What is sent


def test_the_model_gets_the_conversation_as_data_and_not_what_was_never_read():
    record, _ = play()
    model = FakeModel([analysis()])
    prepare_draft(record, model)
    system, user = model.requests[0].messages
    context = json.loads(user.content)

    assert model.requests[0].output_type is Analysis
    assert LAST_ANSWER not in user.content
    assert context["answers_not_shown"] == ["t16"]
    assert [item["id"] for item in context["transcript"]] == [t.id for t in record.session.turns if t.id != "t16"]
    assert [item["id"] for item in context["current_evidence"]] == ["e2", "e3"]
    assert [(item["id"], item["corrected_by_turn"]) for item in context["corrected_claims"]] == [("e1", "t8")]
    assert context["competencies"][1] == {"id": "kubernetes", "name": "Kubernetes", "status": "asked_no_evidence"}
    assert "timing out" not in system.content
    assert "Unclear whether this is required" not in user.content


def test_a_change_to_the_prompt_needs_a_new_version():
    """If this fails, increase PROMPT_VERSION and record the new hash, so results can be traced to a prompt."""
    parts = []
    for mode in MODES:
        approved = plan(mode=mode).approve(approved_by="r", approved_at=datetime(2026, 1, 1, tzinfo=UTC))
        record = ended(session(approved_plan=approved, turns=(*session().turns, CLOSING)))
        facts = prepare_draft(record, FakeModel([ModelTimeoutError]))
        parts += [message.content for message in build_messages(facts, record)]
    parts.append(json.dumps(strict_schema(Analysis)))

    assert {PROMPT_VERSION: hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]} == {"draft-prompt-1": "ab230a8bdec5820f"}


def test_errors_do_not_repeat_the_models_text():
    with pytest.raises(InvalidOutputError) as caught:
        draft_with_analysis(ended(), FakeModel([analysis(statement("Private synthetic words.", ("e9",)))]))

    assert "Private" not in str(caught.value)
