import json
from pathlib import Path

import pytest

from voice_interviewer.evals.dataset import DatasetError, load_dataset

CORE_DATASET = Path(__file__).parents[1] / "evals" / "interview-core.json"


def valid_case(**overrides):
    case = {
        "id": "case-1",
        "behavior": "clear_answer",
        "notes": "Synthetic.",
        "input": {
            "mode": "screening",
            "competency": "Debugging",
            "turns": [
                {"id": "t1", "speaker": "interviewer", "text": "Describe a bug you fixed."},
                {"id": "t2", "speaker": "candidate", "text": "I traced a timeout to a missing index."},
            ],
        },
        "expected": {"next_action": "record_evidence", "evidence_turns": ["t2"]},
    }
    case.update(overrides)
    return case


def write_dataset(tmp_path, cases, **overrides):
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps({"name": "test", "version": 1, "split": "development", "cases": cases} | overrides))
    return path


def test_core_dataset_is_valid_and_covers_required_behaviors():
    dataset = load_dataset(CORE_DATASET)

    assert dataset.version >= 1
    assert {case.behavior for case in dataset.cases} >= {
        "clear_answer",
        "vague_answer",
        "ambiguity",
        "correction",
        "missing_evidence",
    }


def test_loads_a_valid_case(tmp_path):
    dataset = load_dataset(write_dataset(tmp_path, [valid_case()]))

    case = dataset.cases[0]
    assert case.input.turns[1].speaker == "candidate"
    assert case.expected.evidence_turns == ("t2",)


def test_reports_every_problem_at_once(tmp_path):
    bad = valid_case(id="case-1", behavior="unknown")
    bad["expected"] = {"next_action": "record_evidence", "evidence_turns": ["t1", "t9"]}
    path = write_dataset(tmp_path, [bad, valid_case(id="case-1")])

    with pytest.raises(DatasetError) as raised:
        load_dataset(path)

    message = str(raised.value)
    assert "duplicate case id 'case-1'" in message
    assert "behavior" in message
    assert "'t1' is not a candidate turn" in message
    assert "'t9' is not a candidate turn" in message


def test_action_and_evidence_must_agree(tmp_path):
    no_evidence = valid_case(expected={"next_action": "record_evidence", "evidence_turns": []})
    cites_on_follow_up = valid_case(
        id="case-2", expected={"next_action": "follow_up", "evidence_turns": ["t2"]}
    )
    path = write_dataset(tmp_path, [no_evidence, cites_on_follow_up])

    with pytest.raises(DatasetError) as raised:
        load_dataset(path)

    assert "record_evidence requires evidence turns" in str(raised.value)
    assert "follow_up must not cite evidence turns" in str(raised.value)


def test_missing_field_is_an_error_not_a_crash(tmp_path):
    case = valid_case()
    del case["input"]["competency"]

    with pytest.raises(DatasetError, match="competency"):
        load_dataset(write_dataset(tmp_path, [case]))


def test_unreadable_file_is_an_error(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not json")

    with pytest.raises(DatasetError, match="broken.json"):
        load_dataset(path)

    with pytest.raises(DatasetError, match="missing.json"):
        load_dataset(tmp_path / "missing.json")


def test_non_utf8_file_is_an_error(tmp_path):
    path = tmp_path / "latin1.json"
    path.write_bytes('{"name": "caf\u00e9"}'.encode("latin-1"))

    with pytest.raises(DatasetError, match="latin1.json"):
        load_dataset(path)


def test_duplicate_turn_ids_are_reported(tmp_path):
    case = valid_case()
    case["input"]["turns"].append({"id": "t2", "speaker": "candidate", "text": "I added the index."})

    with pytest.raises(DatasetError, match="duplicate turn id 't2'"):
        load_dataset(write_dataset(tmp_path, [case]))


@pytest.mark.parametrize("turn_id", [{"id": "t2"}, ["t2"], 2, None])
def test_non_string_evidence_id_is_reported(tmp_path, turn_id):
    case = valid_case(expected={"next_action": "record_evidence", "evidence_turns": [turn_id]})

    with pytest.raises(DatasetError, match="must be a turn id string"):
        load_dataset(write_dataset(tmp_path, [case]))


def test_duplicate_evidence_turns_are_reported(tmp_path):
    case = valid_case(expected={"next_action": "record_evidence", "evidence_turns": ["t2", "t2"]})

    with pytest.raises(DatasetError, match="duplicate evidence turn 't2'"):
        load_dataset(write_dataset(tmp_path, [case]))


def test_core_dataset_is_marked_as_development():
    assert load_dataset(CORE_DATASET).split == "development"


def test_held_out_split_is_accepted(tmp_path):
    assert load_dataset(write_dataset(tmp_path, [valid_case()], split="held_out")).split == "held_out"


@pytest.mark.parametrize("split", [None, "", "test", "held-out", ["held_out"]])
def test_missing_or_unknown_split_is_reported(tmp_path, split):
    with pytest.raises(DatasetError, match="split"):
        load_dataset(write_dataset(tmp_path, [valid_case()], split=split))


@pytest.mark.parametrize("content", ["[" * 100_000, "1" * 10_000], ids=["too-deep", "huge-number"])
def test_json_that_python_refuses_to_parse_is_an_error(tmp_path, content):
    path = tmp_path / "extreme.json"
    path.write_text(content)

    with pytest.raises(DatasetError, match="extreme.json"):
        load_dataset(path)
