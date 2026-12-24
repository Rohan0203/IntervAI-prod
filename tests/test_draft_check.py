"""The interview-drafts dataset format, its subject and the runner. Replies are scripted."""

import json
from pathlib import Path

import pytest
from azure_stub import completion, running_stub

import voice_interviewer.evals.run as run_module
from voice_interviewer.draft import draft_with_analysis, prepare_draft
from voice_interviewer.evals.dataset import DRAFT_BEHAVIORS, MODES, DatasetError, load_dataset
from voice_interviewer.evals.run import main, run
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import ModelTimeoutError

DRAFTS = Path(__file__).parents[1] / "evals" / "interview-drafts.json"


def reply(text="Synthetic\nwords.", *ids):
    turns = [id for id in ids if id[0] == "t"]
    evidence = [id for id in ids if id[0] == "e"]
    return json.dumps({"summary": [{"text": text, "evidence_ids": evidence, "turn_ids": turns}], "inferences": []})


def test_the_dataset_covers_every_behavior_and_mode():
    dataset = load_dataset(DRAFTS)

    assert (dataset.task, dataset.split) == ("interview_draft", "development")
    assert {case.behavior for case in dataset.cases} == set(DRAFT_BEHAVIORS)
    assert {case.input.session.approved_plan.plan.mode for case in dataset.cases} == set(MODES)
    assert "no person has reviewed" in json.loads(DRAFTS.read_text(encoding="utf-8"))["description"]


def test_no_expectation_or_note_reaches_the_model():
    dataset = load_dataset(DRAFTS)
    model = FakeModel(["{}"] * len(dataset.cases))
    run(dataset, lambda record: draft_with_analysis(record, model), "test")
    sent = "".join(message.content for request in model.requests for message in request.messages)

    for case in dataset.cases:
        assert case.id not in sent and case.notes not in sent and case.expected.read_for not in sent


def test_good_unusable_and_failed_replies_pass_fail_and_are_errors():
    dataset = load_dataset(DRAFTS)
    count = len(dataset.cases)
    good = FakeModel([reply("Synthetic.", *(group[0] for group in case.expected.must_cite)) for case in dataset.cases])
    unusable, late = FakeModel(["no"] * count), FakeModel([ModelTimeoutError] * count)

    def counts(model):
        return run(dataset, lambda record: draft_with_analysis(record, model), "test").counts

    assert counts(good) == {"pass": count, "fail": 0, "error": 0}
    assert counts(unusable) == {"pass": 0, "fail": count, "error": 0}
    assert counts(late) == {"pass": 0, "fail": 0, "error": count}


def test_a_draft_without_an_analysis_or_no_draft_at_all_fails():
    dataset = load_dataset(DRAFTS)
    report = run(dataset, lambda record: prepare_draft(record, FakeModel(["no"])), "test")
    assert all("no analysis: InvalidOutputError" in result.reasons[0] for result in report.results)

    report = run(dataset, run_module.always_follow_up, "test")
    assert {reason for result in report.results for reason in result.reasons} == {"output must be a Draft"}


def test_command_line_with_a_configured_model_shows_the_words_for_a_person_to_read(tmp_path, monkeypatch, capsys):
    pytest.importorskip("openai", reason='needs the "azure" extra')
    raw = json.loads(DRAFTS.read_text(encoding="utf-8"))
    raw["cases"] = [case for case in raw["cases"] if case["id"] == "gap-01"]
    path, report = tmp_path / "one.json", tmp_path / "report.json"
    path.write_text(json.dumps(raw), encoding="utf-8")

    with running_stub() as stub:
        for name, value in stub.environ().items():
            monkeypatch.setenv(name, value)
        stub.answers.append(completion(reply("Synthetic\nwords.", "e1")))
        args = ["--dataset", str(path), "--subject", "draft-writer", "--report", str(report), "--show-output"]
        try:
            assert main(args) == 0
            run_module._configured_model().close()
        finally:
            run_module._configured_model.cache_clear()

    out = capsys.readouterr().out
    assert "summary 1: Synthetic\\nwords." in out
    assert "READ FOR: At most" in out
    assert "Synthetic" not in report.read_text(encoding="utf-8")


def problems(tmp_path, raw):
    path = tmp_path / "drafts.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(DatasetError) as caught:
        load_dataset(path)
    return str(caught.value)


@pytest.mark.parametrize(
    ("part", "key", "value", "problem"),
    [
        ("input", "mode", "audition", "input: mode"),
        ("input", "turns", [], "input: turns"),
        ("input", "turns", None, "input: turns"),
        ("input", "competencies", [{"id": "coaching"}], "input: competencies"),
        ("input", "evidence", [{"id": "e1"}], "input: evidence.0"),
        # Two competencies left at the same answer cannot be told apart.
        ("input", "gaps", {"coaching": "t4", "complaints": "t4"}, "'gaps' does not fit"),
        ("input", "gaps", {"complaints": "t6"}, "'gaps' does not fit"),
        ("input", "unread", ["t9"], "'unread' must be []"),
        ("input", "ended", "in_progress", "cannot go from in_progress to in_progress"),
        ("input", "ended", "bored", "input: ended"),
        ("expected", "must_cite", [["e1"]], "'must_cite' has ['e1']"),
        ("expected", "must_cite", [["t1"]], "'must_cite' has ['t1']"),
        ("expected", "must_cite", [[]], "'must_cite' has []"),
        ("expected", "forbidden", [{"pattern": "(", "unless": None, "cites": None, "why": "x"}], "not a regular expression"),
        ("expected", "forbidden", [{"pattern": "x", "why": "x"}], "forbidden.0.unless"),
        ("expected", "forbidden", [{"pattern": "x", "unless": None, "cites": ["t99"], "why": "x"}], "'cites' has ['t99']"),
        ("expected", "forbidden", [{"pattern": "x", "unless": None, "cites": [], "why": "x"}], "'cites' has []"),
        ("expected", "read_for", " ", "expected: read_for"),
        ("expected", "extra", 1, "unexpected field"),
    ],
)
def test_an_invalid_case_is_reported(tmp_path, part, key, value, problem):
    raw = json.loads(DRAFTS.read_text(encoding="utf-8"))
    raw["cases"] = [case for case in raw["cases"] if case["id"] == "withdrawal-01"]
    raw["cases"][0][part][key] = value

    assert problem in problems(tmp_path, raw)
