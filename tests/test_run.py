import io
import json
import sys
from pathlib import Path

import pytest

from voice_interviewer.evals.dataset import load_dataset
from voice_interviewer.evals.run import main, run

CORE_DATASET = Path(__file__).parents[1] / "evals" / "interview-core.json"


@pytest.fixture
def dataset():
    return load_dataset(CORE_DATASET)


def expected_answers(dataset):
    """A test subject that answers every core case correctly, keyed by turn text."""
    answers = {
        case.input.turns[-1].text: {
            "next_action": case.expected.next_action,
            "evidence_turns": list(case.expected.evidence_turns),
        }
        for case in dataset.cases
    }
    return lambda case_input: answers[case_input.turns[-1].text]


def test_correct_subject_passes_every_case(dataset):
    report = run(dataset, expected_answers(dataset), subject_name="test")

    assert report.counts == {"pass": len(dataset.cases), "fail": 0, "error": 0}


def test_wrong_action_or_evidence_fails_with_reasons(dataset):
    report = run(
        dataset,
        lambda case_input: {"next_action": "record_evidence", "evidence_turns": ["t1"]},
        subject_name="test",
    )

    by_id = {result.case_id: result for result in report.results}
    vague = next(c for c in dataset.cases if c.behavior == "vague_answer")
    assert by_id[vague.id].outcome == "fail"
    assert any("next_action" in reason for reason in by_id[vague.id].reasons)
    assert all(result.outcome == "fail" for result in report.results)


def test_malformed_output_fails_rather_than_crashing(dataset):
    report = run(dataset, lambda case_input: "follow up", subject_name="test")

    assert report.counts["fail"] == len(dataset.cases)
    assert "output must be an object" in report.results[0].reasons


def test_subject_exception_is_an_error_and_other_cases_still_run(dataset):
    first_id = dataset.cases[0].id
    correct = expected_answers(dataset)

    def flaky(case_input):
        if case_input is dataset.cases[0].input:
            raise TimeoutError("provider timed out")
        return correct(case_input)

    report = run(dataset, flaky, subject_name="test")

    by_id = {result.case_id: result for result in report.results}
    assert by_id[first_id].outcome == "error"
    assert "TimeoutError: provider timed out" in by_id[first_id].reasons
    assert report.counts == {"pass": len(dataset.cases) - 1, "fail": 0, "error": 1}


def test_report_records_run_metadata(dataset):
    report = run(dataset, expected_answers(dataset), subject_name="test")

    assert report.metadata["dataset"] == dataset.name
    assert report.metadata["dataset_version"] == dataset.version
    assert report.metadata["dataset_split"] == "development"
    assert report.metadata["subject"] == "test"
    assert {"app_version", "python_version", "started_at", "finished_at"} <= report.metadata.keys()


def test_cli_naive_baseline_reports_failure(tmp_path, capsys):
    report_path = tmp_path / "report.json"

    code = main(["--dataset", str(CORE_DATASET), "--subject", "always-follow-up",
                 "--report", str(report_path)])

    assert code == 1
    assert "FAIL" in capsys.readouterr().out
    report = json.loads(report_path.read_text())
    assert report["counts"]["fail"] > 0
    assert report["metadata"]["subject"] == "always-follow-up"


def test_cli_imports_subject_by_path_and_passes(tmp_path, monkeypatch, dataset):
    answers = {
        case.input.turns[-1].text: {
            "next_action": case.expected.next_action,
            "evidence_turns": list(case.expected.evidence_turns),
        }
        for case in dataset.cases
    }
    (tmp_path / "fake_subject.py").write_text(
        f"ANSWERS = {answers!r}\n"
        "def answer(case_input):\n"
        "    return ANSWERS[case_input.turns[-1].text]\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))

    assert main(["--dataset", str(CORE_DATASET), "--subject", "fake_subject:answer"]) == 0


def test_cli_subject_exception_exits_with_error(tmp_path, monkeypatch):
    (tmp_path / "broken_subject.py").write_text(
        "def answer(case_input):\n    raise ConnectionError('no network')\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))

    assert main(["--dataset", str(CORE_DATASET), "--subject", "broken_subject:answer"]) == 2


@pytest.mark.parametrize(
    "args",
    [
        ["--dataset", "does-not-exist.json", "--subject", "always-follow-up"],
        ["--dataset", str(CORE_DATASET), "--subject", "no_such_module:answer"],
        ["--dataset", str(CORE_DATASET), "--subject", "unknown-builtin"],
        ["--dataset", str(CORE_DATASET), "--subject", ":answer"],
    ],
)
def test_cli_broken_setup_exits_with_error(args, capsys):
    assert main(args) == 2
    assert "error:" in capsys.readouterr().err


def test_subject_calling_sys_exit_is_an_error_not_a_silent_success(tmp_path, monkeypatch, capsys):
    (tmp_path / "exiting_subject.py").write_text("import sys\ndef answer(case_input):\n    sys.exit(0)\n")
    monkeypatch.syspath_prepend(str(tmp_path))

    assert main(["--dataset", str(CORE_DATASET), "--subject", "exiting_subject:answer"]) == 2
    assert "SystemExit: 0" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("module", "source"),
    [
        ("exits_on_import", "import sys\nsys.exit(0)\n"),
        ("syntax_error_on_import", "def answer(:\n"),
        ("raises_on_import", "raise RuntimeError('bad setup')\n"),
    ],
)
def test_cli_subject_module_that_breaks_on_import_exits_with_error(tmp_path, monkeypatch, capsys, module, source):
    (tmp_path / f"{module}.py").write_text(source)
    monkeypatch.syspath_prepend(str(tmp_path))

    assert main(["--dataset", str(CORE_DATASET), "--subject", f"{module}:answer"]) == 2
    assert "error: cannot load subject" in capsys.readouterr().err


def test_keyboard_interrupt_still_stops_the_run(tmp_path, monkeypatch, dataset):
    def interrupted(case_input):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        run(dataset, interrupted, subject_name="test")

    (tmp_path / "interrupted_on_import.py").write_text("raise KeyboardInterrupt\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(KeyboardInterrupt):
        main(["--dataset", str(CORE_DATASET), "--subject", "interrupted_on_import:answer"])


def test_cli_unwritable_report_exits_with_error_after_printing_results(tmp_path, capsys):
    report_path = tmp_path / "no-such-folder" / "report.json"

    code = main(["--dataset", str(CORE_DATASET), "--subject", "always-follow-up", "--report", str(report_path)])

    captured = capsys.readouterr()
    assert code == 2
    assert "error: cannot write report" in captured.err
    assert "FAIL" in captured.out


def test_cli_prints_output_the_console_encoding_cannot_represent(tmp_path, monkeypatch):
    (tmp_path / "emoji_subject.py").write_text(
        "def answer(case_input):\n"
        "    return {'next_action': '\\U0001F600', 'evidence_turns': []}\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", stdout)
    report_path = tmp_path / "report.json"

    code = main(["--dataset", str(CORE_DATASET), "--subject", "emoji_subject:answer", "--report", str(report_path)])

    stdout.flush()
    assert code == 1
    assert b"\\U0001f600" in stdout.buffer.getvalue()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert "\U0001F600" in report["results"][0]["reasons"][0]
