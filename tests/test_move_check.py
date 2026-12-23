"""The interview-moves dataset format, the evaluation subject and the runner. Replies are scripted."""

import json
from pathlib import Path

import pytest
from azure_stub import completion, running_stub

import voice_interviewer.evals.run as run_module
from voice_interviewer.evals.dataset import MODES, MOVE_BEHAVIORS, DatasetError, load_dataset
from voice_interviewer.evals.labels import main as labels_main
from voice_interviewer.evals.move_check import answer_case
from voice_interviewer.evals.run import main, run
from voice_interviewer.interviewer import Move
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import ModelTimeoutError

EVALS = Path(__file__).parents[1] / "evals"
MOVES = EVALS / "interview-moves.json"
CORE = EVALS / "interview-core.json"


def draft(expected_action, about, evidence, asks_about, end_reason):
    return json.dumps(
        {
            "competency_id": about,
            "action": expected_action,
            "evidence": evidence,
            "corrections": [],
            "asks_about": asks_about,
            "end_reason": end_reason,
            "text": "Synthetic\nwords.",
        }
    )


def core_reply(case):
    """A correct reply for an interview-core case, whose only competency is competency-1."""
    action, turns = case.expected.next_action, list(case.expected.evidence_turns)
    stays = action in ("follow_up", "clarify")
    evidence = [{"competency_id": "competency-1", "turn_ids": turns, "claim": "Synthetic."}] if turns else []
    return draft(action, "competency-1", evidence, "competency-1" if stays else None, None if stays else "all_covered")


def test_the_dataset_covers_every_behavior_and_mode():
    dataset = load_dataset(MOVES)

    assert (dataset.task, dataset.split) == ("interview_move", "development")
    assert {case.behavior for case in dataset.cases} == set(MOVE_BEHAVIORS)
    assert {case.input.approved_plan.plan.mode for case in dataset.cases} == set(MODES)
    assert "no person has reviewed" in json.loads(MOVES.read_text(encoding="utf-8"))["description"]


def test_interviewer_turns_in_the_dataset_say_what_they_ask_about():
    for case in load_dataset(MOVES).cases:
        assert all(turn.asks_about for turn in case.input.turns if turn.speaker == "interviewer"), case.id


def test_the_interviewer_answers_the_v0_03_contract():
    dataset = load_dataset(CORE)
    model = FakeModel([core_reply(case) for case in dataset.cases])
    report = run(dataset, lambda case_input: answer_case(case_input, model), "test")

    assert report.counts == {"pass": len(dataset.cases), "fail": 0, "error": 0}
    for case, request in zip(dataset.cases, model.requests, strict=True):
        context = json.loads(request.messages[1].content)
        assert context["competencies"] == [{"id": "competency-1", "name": case.input.competency}]
        assert [turn["text"] for turn in context["transcript"]] == [turn.text for turn in case.input.turns]


def test_no_expectation_or_note_reaches_the_model():
    dataset = load_dataset(MOVES)
    model = FakeModel(["{}"] * 2 * len(dataset.cases))
    run(dataset, lambda case_input: answer_case(case_input, model), "test")

    sent = "".join(message.content for request in model.requests for message in request.messages)
    for case in dataset.cases:
        assert case.id not in sent and case.notes not in sent and case.expected.read_for not in sent


def test_unusable_replies_fail_and_provider_problems_are_errors():
    dataset = load_dataset(MOVES)
    count = len(dataset.cases)
    unusable = FakeModel(["not a move"] * 2 * count)
    late = FakeModel([ModelTimeoutError] * count)

    assert run(dataset, lambda x: answer_case(x, unusable), "test").counts == {"pass": 0, "fail": count, "error": 0}
    assert run(dataset, lambda x: answer_case(x, late), "test").counts == {"pass": 0, "fail": 0, "error": count}


def test_a_subject_that_returns_no_move_fails():
    report = run(load_dataset(MOVES), run_module.always_follow_up, "test")

    assert {reason for result in report.results for reason in result.reasons} == {"output must be a Move"}


def test_command_line_shows_the_words_for_a_person_to_read(tmp_path, monkeypatch, capsys):
    pytest.importorskip("openai", reason='needs the "azure" extra')
    raw = json.loads(MOVES.read_text(encoding="utf-8"))
    raw["cases"] = [case for case in raw["cases"] if case["id"] == "gap-01"]
    path, report = tmp_path / "one.json", tmp_path / "report.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    args = ["--dataset", str(path), "--subject", "interviewer", "--report", str(report)]
    reply = draft("no_evidence", "kubernetes", [], "reviews", None)

    with running_stub() as stub:
        for name, value in stub.environ().items():
            monkeypatch.setenv(name, value)
        stub.answers += [completion(reply), completion(reply)]
        try:
            assert main(args) == 0
            assert "Synthetic" not in capsys.readouterr().out
            assert main([*args, "--show-output"]) == 0
            run_module._configured_model().close()
        finally:
            run_module._configured_model.cache_clear()

    out = capsys.readouterr().out
    assert "OUTPUT gap-01  Synthetic words." in out
    assert "READ FOR: Accepts the gap" in out
    assert "PASS" in out
    assert "Synthetic words" not in report.read_text(encoding="utf-8")


def test_labelling_refuses_this_dataset(tmp_path, capsys):
    assert labels_main(["sheet", "--dataset", str(MOVES), "--out", str(tmp_path / "a.json")]) == 2
    assert "interview_step datasets only" in capsys.readouterr().err


# Validation


def valid():
    raw = json.loads(MOVES.read_text(encoding="utf-8"))
    return raw | {"cases": [case for case in raw["cases"] if case["id"] == "correction-01"]}


def problems(tmp_path, raw):
    path = tmp_path / "moves.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    with pytest.raises(DatasetError) as caught:
        load_dataset(path)
    return str(caught.value)


@pytest.mark.parametrize(
    ("part", "key", "value", "problem"),
    [
        ("input", "mode", "audition", "'mode' must be one of"),
        ("input", "role", None, "missing 'role'"),
        ("input", "competencies", [], "input: competencies"),
        ("input", "competencies", ["sql"], "input: competencies"),
        ("input", "turns", None, "missing 'turns'"),
        ("input", "turns", [{"id": "t1", "speaker": "candidate"}], "input: turns.0"),
        ("input", "evidence", [{"id": "e1"}], "input: evidence.0"),
        ("expected", "next_action", ["move_on"], "'next_action' has 'move_on'"),
        ("expected", "next_action", [], "must list at least one choice"),
        ("expected", "next_action", [None], "'about' must name a competency exactly when"),
        ("expected", "about", ["cooking"], "'about' has 'cooking'"),
        ("expected", "about", [], "'about' must name a competency exactly when"),
        ("expected", "asks_about", ["cooking"], "'asks_about' has 'cooking'"),
        ("expected", "asks_about", [], "'asks_about' must name a competency exactly when"),
        ("expected", "end_reason", ["time_limit"], "'end_reason' has 'time_limit'"),
        ("expected", "end_reason", [], "must list at least one choice"),
        ("expected", "end_reason", ["all_covered"], "'asks_about' must name a competency exactly when"),
        ("expected", "evidence", ["pipelines"], "evidence[0]: must be an object"),
        ("expected", "evidence", [{"competency_id": "pipelines"}], "missing 'must_cite'"),
        (
            "expected",
            "evidence",
            [{"competency_id": "pipelines", "must_cite": ["t1"], "may_cite": []}],
            "'must_cite' has 't1'",
        ),
        (
            "expected",
            "evidence",
            [{"competency_id": "cooking", "must_cite": [], "may_cite": ["t9"]}],
            "'competency_id' has 'cooking'",
        ),
        ("expected", "corrected", [{"evidence_id": "e9", "turn_id": "t4"}], "'evidence_id' has 'e9'"),
        ("expected", "corrected", [{"evidence_id": "e1"}], "'turn_id' has None"),
        ("expected", "read_for", " ", "'read_for' must not be empty"),
    ],
)
def test_an_invalid_case_is_reported(tmp_path, part, key, value, problem):
    raw = valid()
    raw["cases"][0][part][key] = value

    assert problem in problems(tmp_path, raw)


def test_the_candidate_must_have_the_last_word(tmp_path):
    raw = valid()
    raw["cases"][0]["input"]["turns"].pop()

    assert "the last turn must be the candidate's" in problems(tmp_path, raw)
