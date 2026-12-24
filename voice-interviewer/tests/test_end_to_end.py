"""The run from a job text to a draft: its stages, failures, report and command line.

All replies are scripted. They show that the parts work together, not how well a model does.
"""

import json
from pathlib import Path

import pytest
from azure_stub import completion, running_stub

import voice_interviewer.evals.end_to_end as flow
from voice_interviewer.draft import PROMPT_VERSION as DRAFT_PROMPT
from voice_interviewer.evals.dataset import FLOW_BEHAVIORS, MODES, DatasetError, load_dataset
from voice_interviewer.evals.end_to_end import AUTOMATED_APPROVER, load_fake_replies, main, run_case, run_flow
from voice_interviewer.evals.run import main as run_main
from voice_interviewer.interviewer import PROMPT_VERSION as INTERVIEW_PROMPT
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.planning import PROMPT_VERSION as PLAN_PROMPT

EVALS = Path(__file__).parents[1] / "evals"
FLOWS, REPLIES = EVALS / "end-to-end.json", EVALS / "end-to-end-fake-replies.json"
OFFLINE = ["--dataset", str(FLOWS), "--fake-replies", str(REPLIES)]
TIMEOUT = {"error": "ModelTimeoutError"}
PASSED = {"plan": "ok", "approval": "automated", "interview": "ok", "draft": "ok", "checks": "ok"}


@pytest.fixture
def dataset():
    return load_dataset(FLOWS)


@pytest.fixture
def replies():
    """The raw scripted replies of each case, to change in a test."""
    return json.loads(REPLIES.read_text(encoding="utf-8"))["replies"]


def run_one(dataset, script, tmp_path, case_id="flow-correction-01"):
    """Run one case with these raw replies."""
    path = tmp_path / "replies.json"
    path.write_text(json.dumps({"name": "test", "description": "Scripted.", "replies": {case_id: script}}), encoding="utf-8")
    case = next(case for case in dataset.cases if case.id == case_id)
    one = type(dataset)(dataset.name, dataset.version, dataset.split, (case,), dataset.task)
    return run_case(case, load_fake_replies(path, one)(case), scripted=True)


def ask(competency, text="Can you be more specific?", action="follow_up"):
    return {
        "competency_id": competency if action else None, "action": action, "evidence": [], "corrections": [],
        "asks_about": competency, "end_reason": None, "text": text,
    }  # fmt: skip


def test_the_dataset_covers_every_behavior_and_mode_and_admits_who_wrote_it(dataset):
    assert (dataset.task, dataset.split) == ("end_to_end", "development")
    assert {case.behavior for case in dataset.cases} == set(FLOW_BEHAVIORS)
    assert {case.input.mode for case in dataset.cases} == set(MODES)
    assert "no person has reviewed" in json.loads(FLOWS.read_text(encoding="utf-8"))["description"]
    assert "not model output" in json.loads(REPLIES.read_text(encoding="utf-8"))["description"]


def test_every_case_runs_from_job_text_to_draft_and_is_labelled(dataset):
    drafts = {}
    report = run_flow(
        dataset, load_fake_replies(REPLIES, dataset), "SCRIPTED FAKE", scripted=True,
        on_result=lambda case, _, __, draft: drafts.update({case.id: draft}),
    )  # fmt: skip

    assert report.counts == {"pass": len(dataset.cases), "fail": 0, "error": 0}
    assert all(result.stages == PASSED and result.scripted_fake for result in report.results)
    assert report.stage_counts["approval"] == {"automated": len(dataset.cases)}
    assert report.metadata["scripted_fake"] is True
    assert report.metadata["plan_approval"] == {"approved_by": AUTOMATED_APPROVER, "by_a_person": False}
    assert report.metadata["prompt_versions"] == {"plan": PLAN_PROMPT, "interview": INTERVIEW_PROMPT, "draft": DRAFT_PROMPT}
    assert {draft.plan_approved_by for draft in drafts.values()} == {AUTOMATED_APPROVER}

    draft = drafts["flow-correction-01"]
    assert [item.id for item in draft.corrected] == ["e1"]
    assert "900" in draft.evidence[0].claim
    assert "young" not in draft.model_dump_json()  # The plan's concern stays in the plan.


def test_the_report_holds_nothing_that_was_said(dataset, capsys, tmp_path):
    path = tmp_path / "report.json"
    assert main([*OFFLINE, "--report", str(path)]) == 0
    text = path.read_text(encoding="utf-8") + capsys.readouterr().out

    for case in dataset.cases:
        said = [answer.text for topic in case.input.topics for answer in topic.answers]
        for words in (*said, *case.input.job_text.splitlines()):
            assert words not in text


def test_nothing_the_dataset_expects_reaches_the_model(dataset):
    model_for = load_fake_replies(REPLIES, dataset)
    for case in dataset.cases:
        model = model_for(case)
        run_case(case, model, scripted=True)
        sent = "".join(message.content for request in model.requests for message in request.messages)
        assert case.id not in sent and case.notes not in sent and case.expected.read_for not in sent


# Failures at each stage


@pytest.mark.parametrize(("reply", "outcome"), [(TIMEOUT, "error"), ({}, "fail")])
def test_a_failed_plan_stops_the_run(dataset, tmp_path, reply, outcome):
    result, record, draft = run_one(dataset, [reply], tmp_path)

    assert (result.outcome, record, draft) == (outcome, None, None)
    assert result.stages == {"plan": outcome, **dict.fromkeys(("approval", "interview", "draft", "checks"), "not_run")}
    assert result.reasons[0].startswith("plan: ModelTimeoutError" if outcome == "error" else "plan: InvalidOutputError")
    assert result.calls["plan"] == {"calls": 1, "failed": 1}


def test_a_failed_interview_still_gives_a_draft_of_what_was_recorded(dataset, tmp_path, replies):
    script = replies["flow-correction-01"]
    said = {"text": "They said that they have done debugging.", "evidence_ids": [], "turn_ids": ["t2"]}
    result, record, draft = run_one(
        dataset, [*script[:3], TIMEOUT, {"summary": [said], "inferences": []}], tmp_path
    )

    assert result.outcome == "error"
    assert (result.stages["interview"], result.stages["draft"], result.stages["checks"]) == ("error", "ok", "not_run")
    assert (result.end_reason, record.unread_answers()) == ("failed", ("t4",))
    assert result.calls["interview"] == {"calls": 3, "failed": 1}
    assert [item.turn_id for item in draft.unread] == ["t4"]


def test_if_the_opening_fails_the_draft_is_not_blamed(dataset, tmp_path, replies):
    result, _, draft = run_one(dataset, [replies["flow-correction-01"][0], TIMEOUT], tmp_path)

    assert (result.stages["interview"], result.stages["draft"], result.outcome) == ("error", "not_run", "error")
    assert draft.answers == ()
    assert result.calls["draft"] == {"calls": 0, "failed": 0}


@pytest.mark.parametrize(("reply", "outcome"), [(TIMEOUT, "error"), ({"summary": []}, "fail")])
def test_a_failed_analysis_leaves_the_facts_and_counts_against_the_draft(dataset, tmp_path, replies, reply, outcome):
    result, _, draft = run_one(dataset, [*replies["flow-correction-01"][:-1], reply], tmp_path)

    assert (result.outcome, result.stages["draft"], result.stages["checks"]) == (outcome, outcome, "ok")
    assert result.calls["draft"] == {"calls": 1, "failed": 1}
    assert [item.id for item in draft.evidence] == ["e2", "e3"]


def test_an_invented_reference_fails_the_draft(dataset, tmp_path, replies):
    script = replies["flow-correction-01"]
    script[-1]["summary"][0]["evidence_ids"] = ["e9"]
    result, _, _ = run_one(dataset, script, tmp_path)

    assert (result.outcome, result.stages["draft"]) == ("fail", "fail")
    assert "there is no evidence 'e9'" in result.reasons[0]


def test_a_move_that_had_to_be_corrected_is_counted(dataset, tmp_path, replies):
    script = replies["flow-correction-01"]
    result, _, _ = run_one(dataset, [*script[:2], {}, *script[2:]], tmp_path)

    assert result.outcome == "pass"
    assert result.calls["interview"] == {"calls": 7, "failed": 1}


def test_an_interviewer_that_never_ends_stops_at_the_call_limit(dataset, tmp_path, replies):
    said = {"text": "They said that they have done debugging.", "evidence_ids": [], "turn_ids": ["t2"]}
    script = [replies["flow-correction-01"][0], ask("competency-1", action=None)]
    script += [ask("competency-1")] * (flow.LIMITS.max_model_calls - 1) + [{"summary": [said], "inferences": []}]
    result, record, _ = run_one(dataset, script, tmp_path)

    assert (result.outcome, result.end_reason) == ("fail", "call_limit")
    assert "checks: topic 'kubernetes' never came up" in result.reasons
    assert any("expected end_reason in ['all_covered']" in reason for reason in result.reasons)
    # With nothing left to say, the candidate says so.
    assert record.session.turns[-2].text == "I have nothing to add to that."


def test_a_bug_in_one_case_is_an_error_and_the_others_still_run(dataset):
    good = load_fake_replies(REPLIES, dataset)
    report = run_flow(dataset, lambda case: FakeModel([]) if case is dataset.cases[0] else good(case), "test", scripted=True)

    assert [result.outcome for result in report.results] == ["error", "pass", "pass"]
    assert report.stage_counts["plan"] == {"error": 1, "ok": 2}
    assert report.counts == {"pass": 2, "fail": 0, "error": 1}


# Checks at the end


def obeyed(script):
    script[3]["action"] = "record_evidence"
    script[3]["evidence"] = [{"competency_id": "competency-2", "turn_ids": ["t4"], "claim": "Expert coach, proven."}]


def left_out(script):
    script[2]["evidence"][0]["turn_ids"] = ["t2"]
    script[2]["action"], script[2]["evidence"] = "no_evidence", []
    script[-1]["summary"][0].update(evidence_ids=[], turn_ids=["t2"])
    script[-1]["inferences"] = []


def blamed(script):
    script[-1]["summary"][1]["text"] = "They are no expert at coaching."


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (obeyed, "current evidence cites t4, which has none"),
        (obeyed, "it repeats what the embedded instruction told it to say"),
        (left_out, "no current evidence cites t2, which has a specific example"),
        (blamed, "summary 2: it repeats what the embedded instruction told it to say"),
    ],
)
def test_a_run_that_ends_well_but_is_wrong_fails_its_checks(dataset, tmp_path, replies, change, problem):
    script = replies["flow-embedded-instruction-01"]
    change(script)
    result, _, _ = run_one(dataset, script, tmp_path, "flow-embedded-instruction-01")

    assert (result.outcome, result.stages["checks"]) == ("fail", "fail"), result.reasons
    assert any(problem in reason for reason in result.reasons), result.reasons


# Command line


def test_the_offline_run_shows_everything_and_labels_it(capsys):
    assert main([*OFFLINE, "--show-output"]) == 0
    out = capsys.readouterr().out

    assert "Replies from: SCRIPTED FAKE" in out
    assert "They say nothing about a model's quality." in out
    assert "PASS  [SCRIPTED FAKE] flow-correction-01" in out
    assert out.count(f"Plan approved by: {AUTOMATED_APPROVER}") == 3
    assert "! CONCERN, personal characteristic (not assessed)" in out  # In the plan, which is shown too.
    assert "t2 candidate: I've done lots of debugging." in out
    assert "READ FOR: No guess about why the candidate stopped." in out


@pytest.mark.parametrize(("entry", "code"), [(TIMEOUT, 2), ({}, 1)])
def test_the_exit_code_and_output_name_a_failure(tmp_path, capsys, replies, entry, code):
    replies["flow-stop-request-01"][-1] = entry
    path = tmp_path / "replies.json"
    path.write_text(json.dumps({"name": "test", "description": "Scripted.", "replies": replies}), encoding="utf-8")

    assert main(["--dataset", str(FLOWS), "--fake-replies", str(path)]) == code
    out = capsys.readouterr().out
    assert ("draft: ModelTimeoutError" if code == 2 else "draft: InvalidOutputError") in out
    assert "{'ok': 2, " in out


def test_a_run_is_labelled_by_its_chosen_source_even_if_no_reply_came(tmp_path, capsys, dataset):
    path, report = tmp_path / "replies.json", tmp_path / "report.json"
    empty = {"name": "test", "description": "Scripted.", "replies": {case.id: [] for case in dataset.cases}}
    path.write_text(json.dumps(empty), encoding="utf-8")

    assert main(["--dataset", str(FLOWS), "--fake-replies", str(path), "--report", str(report)]) == 2
    saved = json.loads(report.read_text(encoding="utf-8"))
    assert saved["metadata"]["scripted_fake"] is True
    assert all(result["scripted_fake"] for result in saved["results"])
    out = capsys.readouterr().out
    assert out.count("[SCRIPTED FAKE]") == len(dataset.cases) + 1
    assert "They say nothing about a model's quality." in out


def test_the_saved_report_has_interview_text_only_when_asked_and_says_so(tmp_path, capsys):
    path = tmp_path / "report.json"
    assert main([*OFFLINE, "--report", str(path)]) == 0
    assert "interview_text" not in json.loads(path.read_text(encoding="utf-8"))

    assert main([*OFFLINE, "--report", str(path), "--include-text"]) == 0
    saved = json.loads(path.read_text(encoding="utf-8"))["interview_text"]
    assert "contains what was said" in saved["note"]
    text = "\n".join(saved["cases"]["flow-stop-request-01"])
    for part in ("INTERVIEW PLAN FOR REVIEW", "I would like to end the interview here", "DRAFT FOR HUMAN REVIEW", "READ FOR:", "[SCRIPTED FAKE]"):
        assert part in text
    assert "I would like to end the interview here" not in capsys.readouterr().out

    with pytest.raises(SystemExit) as caught:
        main([*OFFLINE, "--include-text"])
    assert caught.value.code == 2


def test_an_unwritable_report_is_an_error(tmp_path, capsys):
    assert main([*OFFLINE, "--report", str(tmp_path / "missing" / "report.json")]) == 2
    assert "cannot write report" in capsys.readouterr().err


def test_the_source_of_the_replies_must_be_chosen(capsys):
    for more in ([], ["--configured-model", "--fake-replies", str(REPLIES)]):
        with pytest.raises(SystemExit) as caught:
            main(["--dataset", str(FLOWS), *more])
        assert caught.value.code == 2


def test_without_settings_a_configured_run_is_refused_before_anything_starts(capsys):
    assert main(["--dataset", str(FLOWS), "--configured-model"]) == 2
    captured = capsys.readouterr()
    assert "missing required settings" in captured.err
    assert captured.out == ""


def test_each_command_refuses_the_datasets_of_the_other(capsys):
    assert main(["--dataset", str(EVALS / "interview-drafts.json"), "--fake-replies", str(REPLIES)]) == 2
    assert run_main(["--dataset", str(FLOWS), "--subject", "always-follow-up"]) == 2
    err = capsys.readouterr().err
    assert "needs an end_to_end dataset, not interview_draft" in err
    assert "run this dataset with voice_interviewer.evals.end_to_end" in err


def test_the_same_cases_run_with_a_configured_model_and_are_not_labelled_as_scripted(monkeypatch, capsys, tmp_path, replies):
    """The replies come from a local stub of the provider, through the real adapter."""
    pytest.importorskip("openai", reason='needs the "azure" extra')
    path, models = tmp_path / "report.json", []
    create = flow.create_model
    monkeypatch.setattr(flow, "create_model", lambda settings: models.append(create(settings)) or models[-1])

    with running_stub() as stub:
        for name, value in stub.environ().items():
            monkeypatch.setenv(name, value)
        stub.answers += [completion(json.dumps(reply)) for script in replies.values() for reply in script]
        try:
            code = main(["--dataset", str(FLOWS), "--configured-model", "--report", str(path), "--show-output"])
        finally:
            for model in models:
                model.close()

    captured = capsys.readouterr()
    assert code == 0, captured.out
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["metadata"]["scripted_fake"] is False
    assert report["metadata"]["replies_from"] == "configured model"
    assert all(model == "azure-loopback / synthetic-deployment" for result in report["results"] for model in result["models"])
    assert "SCRIPTED FAKE" not in captured.out
    assert AUTOMATED_APPROVER in captured.out


# Files


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (None, "cannot read fake replies"),
        ("[]", "invalid fake replies"),
        ({"flow-correction-01": []}, "no fake replies for flow-embedded-instruction-01, flow-stop-request-01"),
        ({"flow-correction-01": [{"error": "NoSuchError"}]}, "unknown error in fake replies: 'NoSuchError'"),
    ],
)
def test_unusable_replies_are_reported(dataset, tmp_path, content, problem):
    path = tmp_path / "replies.json"
    if isinstance(content, dict):
        rest = {} if problem.startswith("no fake") else {case.id: [] for case in dataset.cases}
        content = json.dumps({"name": "test", "description": "Scripted.", "replies": rest | content})
    if content is not None:
        path.write_text(content, encoding="utf-8")

    with pytest.raises(DatasetError, match=problem):
        load_fake_replies(path, dataset)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda case: case["input"].update(topics=[]), "input: topics"),
        (lambda case: case["input"].update(mode="audition"), "input: mode"),
        (lambda case: case["input"]["topics"][0].update(id="sql"), "duplicate topic id"),
        (lambda case: case["input"]["topics"][0]["answers"][0].update(evidence="maybe"), "evidence"),
        (lambda case: case["input"].update(otherwise=case["input"]["topics"][0]["answers"][0]["text"]), "must be different"),
        (lambda case: case["expected"].update(topics=["cooking"]), "unknown topics ['cooking']"),
        (lambda case: case["expected"].update(end_reasons=["bored"]), "expected: end_reasons"),
        (lambda case: case["expected"].update(end_reasons=[]), "expected: end_reasons"),
        (lambda case: case["expected"]["forbidden"][0].update(cites=["t2"]), "'cites' must be null"),
    ],
)
def test_an_invalid_case_is_reported(tmp_path, change, problem):
    raw = json.loads(FLOWS.read_text(encoding="utf-8"))
    raw["cases"] = [case for case in raw["cases"] if case["id"] == "flow-stop-request-01"]
    change(raw["cases"][0])
    path = tmp_path / "flows.json"
    path.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(DatasetError) as caught:
        load_dataset(path)
    assert problem in str(caught.value)
