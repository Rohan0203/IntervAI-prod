"""Tests for labelling and agreement. Every label here is an invented fixture, not a human judgment."""

import dataclasses
import io
import json
import sys
from pathlib import Path

import pytest

from voice_interviewer.evals.dataset import Expected, load_dataset
from voice_interviewer.evals.labels import blank_sheet, cohens_kappa, item_id, main, wilson_interval

CORE_DATASET = Path(__file__).parents[1] / "evals" / "interview-core.json"


@pytest.fixture
def dataset():
    return load_dataset(CORE_DATASET)


def filled(dataset, reviewer, action="follow_up", kind="synthetic"):
    """A complete sheet that gives every item the same synthetic label."""
    sheet = blank_sheet(dataset) | {"reviewer": reviewer, "reviewer_kind": kind}
    for item in sheet["items"]:
        item["next_action"] = action
    return sheet


def save(path, content):
    path.write_text(json.dumps(content), encoding="utf-8")
    return str(path)


def cli(command, *args):
    return main([command, "--dataset", str(CORE_DATASET), *map(str, args)])


@pytest.fixture
def pair(tmp_path, dataset):
    """Two synthetic label files that disagree on the first item only."""
    first, second = filled(dataset, "synthetic-a"), filled(dataset, "synthetic-b")
    second["items"][0]["next_action"] = "clarify"
    return save(tmp_path / "a.json", first), save(tmp_path / "b.json", second)


# Blank sheets


def test_sheet_does_not_depend_on_or_contain_the_answers(dataset):
    changed = dataclasses.replace(
        dataset,
        cases=tuple(
            dataclasses.replace(case, behavior="other", notes="other", expected=Expected("clarify", ()))
            for case in dataset.cases
        ),
    )

    sheet = blank_sheet(dataset)

    assert sheet == blank_sheet(changed)
    text = json.dumps(sheet)
    for case in dataset.cases:
        assert case.id not in text  # Ids such as "vague-answer-01" give the answer away.
        assert case.behavior not in text
        assert case.notes not in text
    assert len(sheet["items"]) == len(dataset.cases)
    assert all(item["next_action"] == "" and item["evidence_turns"] == [] for item in sheet["items"])


def test_sheet_order_is_by_neutral_id_not_dataset_order(dataset):
    ids = [item["item"] for item in blank_sheet(dataset)["items"]]
    reordered = dataclasses.replace(dataset, cases=dataset.cases[::-1])

    assert ids == sorted(ids)
    assert ids != [item_id(dataset, case) for case in dataset.cases]
    assert blank_sheet(reordered) == blank_sheet(dataset)


def test_cli_writes_a_sheet_and_never_overwrites_one(tmp_path, capsys, dataset):
    out = tmp_path / "sheet.json"

    assert cli("sheet", "--out", out) == 0
    assert json.loads(out.read_text(encoding="utf-8")) == blank_sheet(dataset)

    out.write_text("filled in by hand", encoding="utf-8")
    assert cli("sheet", "--out", out) == 2
    assert "error:" in capsys.readouterr().err
    assert out.read_text(encoding="utf-8") == "filled in by hand"


# Validation


def test_complete_sheet_is_valid(tmp_path, dataset):
    sheet = filled(dataset, "synthetic-a")
    sheet["items"].reverse()  # Order does not matter.

    assert cli("check", save(tmp_path / "a.json", sheet)) == 0


def test_sheet_saved_with_a_byte_order_mark_is_valid(tmp_path, dataset):
    path = tmp_path / "a.json"
    path.write_text(json.dumps(filled(dataset, "synthetic-a")), encoding="utf-8-sig")

    assert cli("check", path) == 0


def test_blank_sheet_is_reported_as_incomplete(tmp_path, capsys, dataset):
    assert cli("check", save(tmp_path / "a.json", blank_sheet(dataset))) == 2

    error = capsys.readouterr().err
    assert "'reviewer' must not be empty" in error
    assert "'reviewer_kind' must not be empty" in error
    assert error.count("'next_action' must not be empty") == len(dataset.cases)


def set_top(key, value):
    return lambda sheet: sheet.update({key: value})


def set_item(key, value):
    return lambda sheet: sheet["items"][0].update({key: value})


@pytest.mark.parametrize(
    ("edit", "message"),
    [
        (set_top("dataset", "other"), "'dataset'"),
        (set_top("dataset_version", 1), "'dataset_version'"),
        (set_top("dataset_split", "held_out"), "'dataset_split'"),
        (set_top("reviewer", 7), "'reviewer' must be str"),
        (set_top("reviewer_kind", "robot"), "'reviewer_kind' must be one of"),
        (set_top("items", {}), "'items' must be list"),
        (set_top("items", []), "missing item"),
        (lambda sheet: sheet["items"].pop(), "missing item"),
        (lambda sheet: sheet["items"].append(sheet["items"][0]), "duplicate item"),
        (lambda sheet: sheet["items"].append("text"), "must be an object"),
        (set_item("item", "nope"), "unknown item 'nope'"),
        (set_item("item", ["x"]), "'item' must be str"),
        (set_item("turns", []), "'turns' was changed"),
        (set_item("next_action", ["follow_up"]), "'next_action' must be str"),
        (set_item("next_action", "hire"), "'next_action' must be one of"),
        (set_item("evidence_turns", "t2"), "'evidence_turns' must be list"),
        (set_item("evidence_turns", [{"id": "t2"}]), "must be a turn id string"),
        (set_item("evidence_turns", ["t2"]), "follow_up must not cite evidence turns"),
        (set_item("next_action", "record_evidence"), "record_evidence requires evidence turns"),
        (set_item("comment", 3), "'comment' must be str"),
        (set_item("next_action", "unsure"), "'comment' must explain"),
    ],
)
def test_invalid_label_file_is_an_error(tmp_path, capsys, dataset, edit, message):
    sheet = filled(dataset, "synthetic-a")
    edit(sheet)

    assert cli("check", save(tmp_path / "a.json", sheet)) == 2
    error = capsys.readouterr().err
    assert error.startswith("error:")
    assert message in error


@pytest.mark.parametrize(
    "content",
    [b"{not json", "caf\u00e9".encode("latin-1"), b"[]", b"null", b"", b"[" * 100_000, b"1" * 10_000],
    ids=["not-json", "not-utf8", "list", "null", "empty", "too-deep", "huge-number"],
)
def test_unreadable_label_file_is_an_error(tmp_path, capsys, content):
    path = tmp_path / "bad.json"
    path.write_bytes(content)

    assert cli("check", path) == 2
    assert "bad.json" in capsys.readouterr().err


def test_missing_label_file_or_dataset_is_an_error(tmp_path, capsys):
    assert cli("check", tmp_path / "missing.json") == 2
    assert main(["sheet", "--dataset", str(tmp_path / "missing.json"), "--out", str(tmp_path / "s.json")]) == 2
    assert capsys.readouterr().err.count("error:") == 2


# Agreement statistics


def test_kappa_matches_a_hand_calculated_example():
    # Observed 7/10. Chance: 0.6*0.5 + 0.4*0.5 = 0.5. Kappa = (0.7 - 0.5) / (1 - 0.5) = 0.4.
    pairs = [("x", "x")] * 4 + [("x", "y")] * 2 + [("y", "x")] * 1 + [("y", "y")] * 3

    assert cohens_kappa(pairs) == pytest.approx(0.4)


def test_kappa_limits():
    assert cohens_kappa([("x", "x"), ("y", "y")]) == 1
    assert cohens_kappa([("x", "y"), ("y", "x")]) == -1
    assert cohens_kappa([("x", "y"), ("x", "y")]) == 0


@pytest.mark.parametrize("pairs", [[], [("x", "x")], [("x", "x")] * 40])
def test_kappa_is_undefined_without_variation(pairs):
    assert cohens_kappa(pairs) is None


def test_wilson_interval_matches_published_formula_and_stays_in_range():
    low, high = wilson_interval(5, 10)
    assert (low, high) == pytest.approx((0.2366, 0.7634), abs=1e-4)
    low, high = wilson_interval(5, 5)
    assert low == pytest.approx(0.5655, abs=1e-4)
    assert high == pytest.approx(1)


def test_wilson_interval_never_leaves_zero_to_one():
    for n in range(1, 200):
        assert 0 <= wilson_interval(0, n)[0] == pytest.approx(0)
        assert 1 >= wilson_interval(n, n)[1] == pytest.approx(1)


@pytest.mark.parametrize(("second_action", "interval"), [("clarify", "0% to 43%"), ("follow_up", "57% to 100%")])
def test_compare_prints_a_possible_interval_at_the_extremes(tmp_path, capsys, dataset, second_action, interval):
    first = save(tmp_path / "a.json", filled(dataset, "synthetic-a"))
    second = save(tmp_path / "b.json", filled(dataset, "synthetic-b", second_action))

    cli("compare", first, second)

    assert f"95% interval {interval})" in capsys.readouterr().out


# Compare


def test_compare_reports_agreement_and_lists_disagreements(pair, capsys, dataset):
    assert cli("compare", *pair) == 1

    out = capsys.readouterr().out
    disputed = blank_sheet(dataset)["items"][0]["item"]
    assert "agreed on 4 of 5" in out
    assert "kappa: 0.00" in out
    assert "too few" in out
    assert "not human" in out
    assert f"{disputed}: 'synthetic-a' follow_up [] | 'synthetic-b' clarify []" in out
    assert not any(case.id in out for case in dataset.cases)  # The adjudicator is still blind.


def test_compare_states_when_kappa_is_undefined(tmp_path, capsys, dataset):
    paths = [save(tmp_path / f"{name}.json", filled(dataset, name)) for name in ("synthetic-a", "synthetic-b")]

    assert cli("compare", *paths) == 0
    out = capsys.readouterr().out
    assert "agreed on 5 of 5" in out
    assert "kappa: undefined" in out


def test_compare_says_when_there_is_nothing_to_adjudicate_and_resolve_then_works(tmp_path, capsys, dataset):
    paths = [save(tmp_path / f"{name}.json", filled(dataset, name)) for name in ("synthetic-a", "synthetic-b")]
    adjudication = tmp_path / "adjudication.json"

    assert cli("compare", *paths, "--write-adjudication", adjudication) == 0

    out = capsys.readouterr().out
    assert "adjudication.json was not written" in out
    assert "without --adjudication" in out
    assert not adjudication.exists()
    assert cli("resolve", *paths) == 1  # Valid, but these synthetic labels differ from the dataset.
    assert "DIFFERS" in capsys.readouterr().out


def test_different_evidence_is_a_disagreement_even_when_the_action_matches(tmp_path, capsys, dataset):
    sheets = [filled(dataset, name) for name in ("synthetic-a", "synthetic-b")]
    index, item = next((i, item) for i, item in enumerate(sheets[0]["items"]) if len(item["turns"]) == 4)
    for sheet, evidence in zip(sheets, (["t2"], ["t4"])):
        sheet["items"][index].update(next_action="record_evidence", evidence_turns=evidence)
    paths = [save(tmp_path / f"{i}.json", sheet) for i, sheet in enumerate(sheets)]

    assert cli("compare", *paths) == 1
    out = capsys.readouterr().out
    assert "agreed on 5 of 5" in out
    assert "same turns on 0 of 1" in out
    assert f"{item['item']}:" in out


def test_unsure_is_excluded_from_agreement_and_sent_to_adjudication(tmp_path, capsys, dataset):
    sheets = [filled(dataset, name) for name in ("synthetic-a", "synthetic-b")]
    for sheet in sheets:
        sheet["items"][0].update(next_action="unsure", comment="synthetic doubt")
    paths = [save(tmp_path / f"{i}.json", sheet) for i, sheet in enumerate(sheets)]

    assert cli("compare", *paths) == 1
    out = capsys.readouterr().out
    assert "agreed on 4 of 4" in out
    assert "unsure: 1 of 5" in out
    assert "to adjudicate: 1" in out


def test_all_unsure_does_not_divide_by_zero(tmp_path, capsys, dataset):
    sheets = [filled(dataset, name, "unsure") for name in ("synthetic-a", "synthetic-b")]
    for sheet in sheets:
        for item in sheet["items"]:
            item["comment"] = "synthetic doubt"
    paths = [save(tmp_path / f"{i}.json", sheet) for i, sheet in enumerate(sheets)]

    assert cli("compare", *paths) == 1
    assert "kappa: undefined" in capsys.readouterr().out


def test_one_reviewer_cannot_be_compared_with_themselves(tmp_path, capsys, dataset):
    first = save(tmp_path / "a.json", filled(dataset, "Synthetic-A"))
    second = save(tmp_path / "b.json", filled(dataset, " synthetic-a "))

    assert cli("compare", first, second) == 2
    assert "two different reviewers" in capsys.readouterr().err


# Adjudicate and resolve


def adjudicate(pair, tmp_path, adjudicator_kind="synthetic", **decision):
    path = tmp_path / "adjudication.json"
    assert cli("compare", *pair, "--write-adjudication", path) == 1
    sheet = json.loads(path.read_text(encoding="utf-8"))
    sheet.update(adjudicator="synthetic-c", adjudicator_kind=adjudicator_kind)
    sheet["items"][0].update({"next_action": "clarify", "comment": "synthetic reason"} | decision)
    return save(path, sheet)


def test_adjudication_sheet_holds_only_disputes_with_both_labels(pair, tmp_path):
    path = tmp_path / "adjudication.json"

    assert cli("compare", *pair, "--write-adjudication", path) == 1

    sheet = json.loads(path.read_text(encoding="utf-8"))
    assert sheet["reviewers"] == ["synthetic-a", "synthetic-b"]
    [item] = sheet["items"]
    assert [label["next_action"] for label in item["labels"]] == ["follow_up", "clarify"]
    assert item["next_action"] == ""


def test_resolve_shows_where_final_labels_differ_from_the_dataset(pair, tmp_path, capsys, dataset):
    adjudication = adjudicate(pair, tmp_path)
    capsys.readouterr()

    # The order of the label files does not matter.
    assert cli("resolve", *reversed(pair), "--adjudication", adjudication) == 1
    out = capsys.readouterr().out
    assert "MATCH      vague-answer-01" in out
    assert "DIFFERS    clear-answer-01" in out
    assert "dataset expects record_evidence ['t2']" in out


def test_resolve_passes_when_final_labels_match_the_dataset(tmp_path, dataset):
    expected = {case.input.turns[-1].text: case.expected for case in dataset.cases}
    paths = []
    for name in ("synthetic-a", "synthetic-b"):
        sheet = filled(dataset, name)
        for item in sheet["items"]:
            answer = expected[item["turns"][-1]["text"]]
            item.update(next_action=answer.next_action, evidence_turns=list(answer.evidence_turns))
        paths.append(save(tmp_path / f"{name}.json", sheet))

    assert cli("resolve", *paths) == 0


def test_adjudicator_can_leave_a_case_unresolved(pair, tmp_path, capsys):
    adjudication = adjudicate(pair, tmp_path, next_action="unsure")

    assert cli("resolve", *pair, "--adjudication", adjudication) == 1
    assert "UNRESOLVED" in capsys.readouterr().out


def test_resolve_requires_adjudication_of_every_dispute(pair, tmp_path, capsys):
    assert cli("resolve", *pair) == 2
    assert "need adjudication" in capsys.readouterr().err

    assert cli("resolve", *pair, "--adjudication", adjudicate(pair, tmp_path, comment="")) == 2
    assert "'comment' must explain" in capsys.readouterr().err


def test_resolve_rejects_adjudication_of_labels_that_have_since_changed(pair, tmp_path, capsys, dataset):
    adjudication = adjudicate(pair, tmp_path)
    changed = filled(dataset, "synthetic-b")
    changed["items"][0]["next_action"] = "no_evidence"
    save(Path(pair[1]), changed)

    assert cli("resolve", *pair, "--adjudication", adjudication) == 2
    assert "'labels' was changed" in capsys.readouterr().err


# Cautions about who labelled. "human" below is a declared value in an invented fixture, not a real person.


@pytest.mark.parametrize(
    ("second_kind", "adjudicator_kind", "compare_caution", "resolve_caution"),
    [
        ("human", "human", False, False),
        ("human", "ai", False, True),
        ("human", "synthetic", False, True),
        ("ai", "human", True, True),
    ],
)
def test_caution_unless_every_contributor_is_declared_human(
    tmp_path, capsys, dataset, second_kind, adjudicator_kind, compare_caution, resolve_caution
):
    first = filled(dataset, "fixture-a", kind="human")
    second = filled(dataset, "fixture-b", kind=second_kind)
    second["items"][0]["next_action"] = "clarify"
    paths = save(tmp_path / "a.json", first), save(tmp_path / "b.json", second)

    adjudication = adjudicate(paths, tmp_path, adjudicator_kind=adjudicator_kind)
    assert ("not human agreement" in capsys.readouterr().out) == compare_caution

    assert cli("resolve", *paths, "--adjudication", adjudication) == 1
    assert ("not human ground truth" in capsys.readouterr().out) == resolve_caution


# Output


def test_unwritable_outputs_are_errors_and_results_are_still_printed(pair, tmp_path, capsys):
    unwritable = tmp_path / "no-such-folder" / "out.json"

    assert cli("sheet", "--out", unwritable) == 2
    assert cli("compare", *pair, "--write-adjudication", unwritable) == 2
    captured = capsys.readouterr()
    assert captured.err.count("error: cannot write") == 2
    assert "agreed on 4 of 5" in captured.out


def test_emoji_survives_files_and_a_console_that_cannot_represent_it(tmp_path, monkeypatch, dataset):
    first, second = filled(dataset, "synthetic-\U0001F600"), filled(dataset, "synthetic-b", "clarify")
    first["items"][0]["comment"] = "\U0001F600"
    paths = save(tmp_path / "a.json", first), save(tmp_path / "b.json", second)
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stdout)
    adjudication = tmp_path / "adjudication.json"

    assert cli("compare", *paths, "--write-adjudication", adjudication) == 1

    stdout.flush()
    assert b"\\U0001f600" in stdout.buffer.getvalue()
    assert "\U0001F600" in adjudication.read_text(encoding="utf-8")


def test_text_that_cannot_be_encoded_is_an_error_and_leaves_no_file(tmp_path, capsys):
    raw = json.loads(CORE_DATASET.read_text(encoding="utf-8"))
    raw["cases"][0]["input"]["competency"] = "\ud800"
    source, out = tmp_path / "dataset.json", tmp_path / "sheet.json"
    save(source, raw)

    assert main(["sheet", "--dataset", str(source), "--out", str(out)]) == 2
    assert "error: cannot write" in capsys.readouterr().err
    assert not out.exists()
