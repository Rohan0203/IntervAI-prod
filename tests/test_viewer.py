"""The MLflow viewer: what it is given, and that MLflow stays quiet and on this machine.

The tests that start MLflow run it as its own process, in which every attempt to
reach another machine is written down and stopped. They need the `metrics` extra.
"""

import json
import sqlite3
import time
import urllib.request
from contextlib import closing

import pytest
from metric_runs import LabelledModel, core_run, known_script

import voice_interviewer.evals.report as report_module
import voice_interviewer.evals.run as run_module
from voice_interviewer.evals import viewer
from voice_interviewer.evals.report import load_report, write_report
from voice_interviewer.model.fake import FakeModel


@pytest.fixture
def save(tmp_path):
    def make(name, provider="azure"):
        path = tmp_path / f"{name}-report.json"
        write_report(path, core_run(model=LabelledModel(FakeModel(known_script()), provider)))
        return path

    return make


# What the viewer is given


def test_figures_match_the_report_and_leave_out_what_is_not_known(save):
    figures = dict(viewer.figures(load_report(save("a"))))

    expected = {
        "accuracy": 0.75, "cases": 5, "cases_judged": 4, "cases_error": 1, "calls": 6, "calls_failed": 2, "retries": 3,
        "latency_p50_seconds": 2, "latency_p95_seconds": 4, "latency_sample_size": 4, "failed_latency_p95_seconds": 10,
        "tokens_input": 60, "tokens_input_calls_not_reported": 2, "tokens_cached_calls_not_reported": 6,
        "errors.ModelTimeoutError": 1, "stage.interview.calls": 6,
    }  # fmt: skip
    assert {name: figures[name] for name in expected} == expected
    assert "tokens_cached" not in figures  # Not reported, so not zero.


def test_a_run_without_a_model_has_no_accuracy_and_its_own_experiment(save):
    real, fake = load_report(save("a")), load_report(save("b", "fake"))
    names = dict(viewer.figures(fake))

    assert not any(name.startswith("accuracy") for name in names)
    assert names["checks_passed_NOT_ACCURACY"] == 0.75
    assert viewer._experiment(fake) == "[SCRIPTED FAKE, NOT A MODEL] interview-core v2 (development)"
    assert viewer._experiment(real) == "interview-core v2 (development)"
    assert viewer._run_name(fake).startswith("[SCRIPTED FAKE, NOT A MODEL] ")
    assert "This says nothing about a model" in viewer._notes(fake)[0]


def test_the_server_is_local_only_and_gets_no_secrets(tmp_path):
    command = viewer.server_command(tmp_path / "my store", 5001)
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert command[command.index("--backend-store-uri") + 1].endswith("/my store/mlflow.db")

    given = viewer.server_environment(
        {"Path": "p", "VOICE_INTERVIEWER_MODEL_API_KEY": "k", "MLFLOW_TRACKING_URI": "https://x.example", "DATABRICKS_TOKEN": "t"}
    )
    assert given == {"Path": "p", "MLFLOW_DISABLE_TELEMETRY": "true", "DO_NOT_TRACK": "true", "MLFLOW_SERVER_ENABLE_JOB_EXECUTION": "false"}


def test_without_mlflow_the_command_says_what_to_do(save, monkeypatch, capsys):
    monkeypatch.setattr(viewer, "find_spec", lambda name: None)

    assert viewer.main(["add", str(save("a"))]) == 2
    err = capsys.readouterr().err
    assert ".[metrics]" in err and "evals.compare" in err


def test_a_missing_store_or_report_is_an_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(viewer, "find_spec", lambda name: True)

    assert viewer.main(["serve", "--store", str(tmp_path)]) == 2
    assert viewer.main(["add", str(tmp_path / "none.json"), "--store", str(tmp_path / "store")]) == 2
    err = capsys.readouterr().err
    assert "add a report first" in err and "cannot read report" in err
    assert not (tmp_path / "store").exists()


def test_a_report_without_a_run_id_is_refused_and_nothing_is_added(save, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(viewer, "find_spec", lambda name: True)
    old = save("old")
    raw = json.loads(old.read_text(encoding="utf-8"))
    del raw["metadata"]["run_id"]
    old.write_text(json.dumps(raw), encoding="utf-8")

    assert viewer.main(["add", str(save("a")), str(old), "--store", str(tmp_path / "store")]) == 2
    assert "has no run id" in capsys.readouterr().err
    assert not (tmp_path / "store").exists()


def other_program(path):
    with closing(sqlite3.connect(path)) as database, database:
        database.execute("create table notes (text)")


def cut_short(path):
    with closing(sqlite3.connect(path)) as database, database:
        database.execute("create table alembic_version (text)")
        database.executemany("insert into alembic_version values (?)", [("x" * 3000,)] * 20)
    path.write_bytes(path.read_bytes()[:12_000])


@pytest.mark.parametrize("command", ["add", "serve"])
@pytest.mark.parametrize("damage", [lambda path: path.write_bytes(b"not a database" * 99), other_program, cut_short])
def test_a_store_that_is_not_ours_or_damaged_is_an_error_and_stays_as_it_is(save, tmp_path, monkeypatch, capsys, command, damage):
    monkeypatch.setattr(viewer, "find_spec", lambda name: True)
    reports = [str(save("a"))] if command == "add" else []
    monkeypatch.setattr(viewer.subprocess, "run", lambda *args, **options: pytest.fail("the server was started"))
    store = tmp_path / "store"
    store.mkdir()
    damage(store / "mlflow.db")
    before = (store / "mlflow.db").read_bytes()

    assert viewer.main([command, *reports, "--store", str(store)]) == 2
    err = capsys.readouterr().err
    assert "mlflow.db cannot be used" in err and "It was not changed" in err
    assert [path.name for path in store.iterdir()] == ["mlflow.db"]
    assert (store / "mlflow.db").read_bytes() == before


# With MLflow


def test_two_runs_with_the_same_figures_in_the_same_second_are_both_added(save, tmp_path, run_viewer, monkeypatch):
    for module in (report_module, run_module):
        monkeypatch.setattr(module, "now", lambda: "2026-12-24T12:00:00+00:00")
    a, b, store = save("a"), save("b"), tmp_path / "store"
    done = run_viewer("add", a, b, a, "--store", store)

    assert done.returncode == 0, done.stderr
    assert [line.split(":")[0] for line in done.stdout.splitlines()] == ["added", "added", "already there"]
    with closing(sqlite3.connect(store / "mlflow.db")) as database:
        assert database.execute("select count(*) from runs").fetchone() == (2,)


def test_a_store_of_another_mlflow_version_is_an_error_without_a_traceback(save, tmp_path, run_viewer):
    store = tmp_path / "store"
    assert run_viewer("add", save("a"), "--store", store).returncode == 0
    with closing(sqlite3.connect(store / "mlflow.db")) as database, database:
        database.execute("update alembic_version set version_num = 'from_the_future'")
    before = (store / "mlflow.db").read_bytes()
    done = run_viewer("add", save("b"), "--store", store)

    assert done.returncode == 2, done.stderr
    assert "error: MLflow cannot use the store" in done.stderr
    assert "Traceback" not in done.stderr
    assert (store / "mlflow.db").read_bytes() == before


def test_runs_are_added_once_and_a_folder_that_exists_keeps_its_gitignore(save, tmp_path, run_viewer):
    store = tmp_path / "Interv AI store"
    store.mkdir()
    (store / ".gitignore").write_text("mine\n", encoding="utf-8")
    first = run_viewer("add", save("a"), "--store", store)
    again = run_viewer("add", tmp_path / "a-report.json", save("b", "fake"), "--store", store)

    assert (first.returncode, again.returncode) == (0, 0), first.stderr + again.stderr
    assert run_viewer.outside() == []
    assert "already there: interview-core" in again.stdout
    assert "added: [SCRIPTED FAKE, NOT A MODEL] interview-core" in again.stdout
    assert (store / ".gitignore").read_text(encoding="utf-8") == "mine\n"
    with sqlite3.connect(store / "mlflow.db") as database:
        accuracy = database.execute("select value from metrics where key = 'accuracy'").fetchall()
        names = {name for (name,) in database.execute("select name from experiments")}
    assert accuracy == [(0.75,)]
    assert names == {"Default", "interview-core v2 (development)", "[SCRIPTED FAKE, NOT A MODEL] interview-core v2 (development)"}


def test_without_our_settings_mlflow_would_report_usage(save, tmp_path, run_viewer):
    """Shows that the check for silence in the other tests works. The attempt is stopped on this machine."""
    loud = run_viewer("add", save("a"), "--store", tmp_path / "loud", quiet=False)
    assert loud.returncode == 0, loud.stderr
    assert any("mlflow-telemetry" in host for host in run_viewer.outside())


def test_the_server_shows_the_runs_on_this_machine_and_stays_quiet(save, tmp_path, run_viewer, free_port):
    store = tmp_path / "my store"
    assert run_viewer("add", save("a"), "--store", store).returncode == 0
    base = f"http://127.0.0.1:{free_port}"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def ask(path, data=None):
        body = None if data is None else json.dumps(data).encode()
        request = urllib.request.Request(base + path, data=body, headers={"Content-Type": "application/json"})
        with opener.open(request, timeout=20) as reply:
            return reply.read().decode()

    with run_viewer.started("serve", "--store", store, "--port", free_port):
        deadline = time.monotonic() + 240  # The first start after an installation is slow.
        while True:
            try:
                assert ask("/health") == "OK"
                break
            except OSError:
                assert time.monotonic() < deadline, "the server did not start"
                time.sleep(0.5)
        assert "<title>MLflow</title>" in ask("/")
        assert json.loads(ask("/ajax-api/3.0/mlflow/ui-telemetry"))["disable_ui_telemetry"] is True
        ids = [item["experiment_id"] for item in json.loads(ask("/api/2.0/mlflow/experiments/search", {"max_results": 9}))["experiments"]]
        (run,) = json.loads(ask("/api/2.0/mlflow/runs/search", {"experiment_ids": ids}))["runs"]

    assert {item["key"]: item["value"] for item in run["data"]["metrics"]}["accuracy"] == 0.75
    assert run_viewer.outside() == []
    assert run_viewer.listened_on(free_port) == {"127.0.0.1"}
