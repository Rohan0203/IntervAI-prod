"""Nothing that was sent or said, no key and no address gets into the metrics, the comparison or the viewer's store."""

import json
import sqlite3

import pytest
from azure_stub import STUB_KEY, completion, failure, running_stub
from metric_runs import EVALS

import voice_interviewer.evals.run as run_module
from voice_interviewer.evals import compare, viewer
from voice_interviewer.evals.dataset import load_dataset
from voice_interviewer.evals.end_to_end import describe_run, run_flow
from voice_interviewer.evals.report import describe_metrics, load_report, write_report
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import CallMetadata, InvalidOutputError, ModelProviderError

SAID = ("text", "claim", "name", "role", "note")


def marked(value, mark):
    """The same JSON with a mark in every field that holds words. Quotes stay, because they must match the job text."""
    if isinstance(value, dict):
        return {k: f"{v} {mark}" if k in SAID and isinstance(v, str) else marked(v, mark) for k, v in value.items()}
    return [marked(item, mark) for item in value] if isinstance(value, list) else value


class FailingModel:
    """Fails with a message that quotes what was said, which no error of ours should."""

    def __init__(self, model, at, error):
        self._model, self._at, self._error = model, at, error

    def generate(self, messages, output_type=str):
        self._at -= 1
        if self._at == 0:
            raise self._error
        return self._model.generate(messages, output_type)


@pytest.fixture
def flow_reports(tmp_path):
    """Two reports of the end-to-end run with a mark in every input and error, saved with the text."""
    raw = json.loads((EVALS / "end-to-end.json").read_text(encoding="utf-8"))
    for case in raw["cases"]:
        case["notes"] += " MARK-NOTES"
        case["input"]["job_text"] += "\nMARK-JOB"
        case["input"]["otherwise"] += " MARK-ANSWER"
        case["expected"]["read_for"] += " MARK-READ"
        for topic in case["input"]["topics"]:
            for answer in topic["answers"]:
                answer["text"] += " MARK-ANSWER"
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    dataset = load_dataset(path)
    replies = json.loads((EVALS / "end-to-end-fake-replies.json").read_text(encoding="utf-8"))["replies"]
    details = CallMetadata("fake", "fake", 1.0, 1)
    errors = {
        dataset.cases[1].id: (4, ModelProviderError("MARK-ERROR", details)),
        dataset.cases[2].id: (2, RuntimeError("MARK-ERROR")),
    }

    def model_for(case):
        model = FakeModel([json.dumps(marked(reply, "MARK-REPLY")) for reply in replies[case.id]])
        return FailingModel(model, *errors[case.id]) if case.id in errors else model

    paths = []
    for name in ("a", "b"):
        texts = []
        report = run_flow(dataset, model_for, "MARK-SOURCE", scripted=True, on_result=lambda *all: texts.append(describe_run(*all)))
        paths.append(tmp_path / f"{name}-report.json")
        write_report(paths[-1], report, interview_text={"note": "Synthetic.", "cases": texts})
    assert [result.outcome for result in report.results] == ["pass", "error", "error"], report.results
    return paths


def test_only_the_text_and_reasons_of_a_report_hold_what_was_said(flow_reports):
    saved = json.loads(flow_reports[0].read_text(encoding="utf-8"))
    text = json.dumps(saved.pop("interview_text"))
    assert all(mark in text for mark in ("MARK-JOB", "MARK-ANSWER", "MARK-REPLY", "MARK-READ"))  # So the marks do work.
    assert "MARK-ERROR" in json.dumps([result.pop("reasons") for result in saved["results"]])
    saved["metadata"].pop("replies_from")

    assert "MARK" not in json.dumps(saved)
    # The draft after the provider error gets the next scripted move, which is no analysis.
    assert saved["metrics"]["calls"]["errors"] == {"InvalidOutputError": 1, "ModelProviderError": 1}


def test_a_comparison_shows_nothing_that_was_said(flow_reports, capsys):
    assert compare.main([str(path) for path in flow_reports]) == 0
    printed = capsys.readouterr().out
    loaded = load_report(flow_reports[0])

    assert "ModelProviderError 1" in printed
    assert "MARK" not in printed + repr(loaded) + "\n".join(describe_metrics(loaded.metrics))


def test_the_viewers_figures_and_names_hold_nothing_that_was_said(flow_reports):
    report = load_report(flow_reports[0])
    assert "MARK" not in repr([*viewer.figures(report), *viewer.setup(report)])


def test_the_viewers_store_holds_nothing_that_was_said(flow_reports, tmp_path, run_viewer):
    """Looks at the raw bytes of every file, so it does not matter where MLflow would have put it."""
    store = tmp_path / "my store"
    done = run_viewer("add", *flow_reports, "--store", store)
    assert done.returncode == 0, done.stderr

    files = [path for path in store.rglob("*") if path.is_file()]
    assert {path.name for path in files} == {".gitignore", "mlflow.db"}
    for path in files:
        assert b"MARK" not in path.read_bytes()
    with sqlite3.connect(store / "mlflow.db") as database:
        assert database.execute("select count(*) from runs").fetchone() == (2,)


def test_the_real_adapter_adds_no_key_address_or_error_text(tmp_path, monkeypatch, capsys):
    """Through the Azure adapter and a local stub, with the key and words in every part of the answers."""
    pytest.importorskip("openai", reason='needs the "azure" extra')
    raw = json.loads((EVALS / "interview-core.json").read_text(encoding="utf-8"))
    for case in raw["cases"]:
        for turn in case["input"]["turns"]:
            turn["text"] += " MARK-ANSWER"
    dataset, path = tmp_path / "dataset.json", tmp_path / "a-report.json"
    dataset.write_text(json.dumps(raw), encoding="utf-8")

    with running_stub() as stub:
        for name, value in stub.environ().items():
            monkeypatch.setenv(name, value)
        leak = f"MARK-ERROR {STUB_KEY} {stub.url}"
        stub.answers += [
            failure(400, message=leak, code=STUB_KEY, param=leak),
            completion(leak, model=STUB_KEY),
            completion(leak, model=leak),
            completion(leak, finish_reason="length"),
            failure(429, message=leak),
            completion(None, refusal=leak),
            failure(401, message=leak),
        ]
        try:
            code = run_module.main(["--dataset", str(dataset), "--subject", "interviewer", "--report", str(path)])
            run_module._configured_model().close()
        finally:
            run_module._configured_model.cache_clear()
        address = stub.url.removeprefix("http://")

    assert code == 2
    everything = path.read_text(encoding="utf-8") + capsys.readouterr().out
    report = load_report(path)
    assert report.metrics.calls.failed == report.metrics.calls.calls == 6
    assert report.metrics.calls.errors[InvalidOutputError.__name__] == 2
    for private in ("MARK", STUB_KEY, address):
        assert private not in everything
