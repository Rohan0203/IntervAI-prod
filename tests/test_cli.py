"""The commands a tester uses. The demo and a local stub answer, so nothing here is about a model's quality."""

import io
import json
import re
import sys
from pathlib import Path

import pytest
from azure_stub import STUB_KEY, Answer, completion, failure, running_stub
from test_scripted_interview import reply

from voice_interviewer.cli import _parser, main
from voice_interviewer.demo import PLAN
from voice_interviewer.demo import _move as real_move
from voice_interviewer.files import DataFolder

ROOT = Path(__file__).parents[1]
JOB = str(ROOT / "docs" / "demo-job.txt")
LABEL = "SCRIPTED DEMO"
CTRL_C = KeyboardInterrupt()


class Keyboard(io.StringIO):
    """Gives the typed lines in order, or raises Ctrl+C. At the end, input is closed."""

    def __init__(self, *lines):
        super().__init__()
        self.lines = list(lines)

    def readline(self, *_):
        line = self.lines.pop(0) if self.lines else None
        if line is CTRL_C:
            raise KeyboardInterrupt
        return "" if line is None else f"{line}\n"


@pytest.fixture
def folder(tmp_path, monkeypatch):
    path = tmp_path / "my data"
    monkeypatch.setenv("VOICE_INTERVIEWER_DATA_FOLDER", str(path))
    return path


@pytest.fixture
def run(folder, monkeypatch, capsys):
    """Run one command with these lines typed. Returns its exit code and all that it printed."""

    def run(*args, typed=()):
        monkeypatch.setattr("sys.stdin", Keyboard(*typed))
        code = main(args)
        printed = capsys.readouterr()
        assert "Traceback" not in printed.out + printed.err
        assert "unexpected" not in printed.err
        return code, printed.out + printed.err

    return run


@pytest.fixture
def stub(monkeypatch):
    pytest.importorskip("openai", reason="needs the [azure] extra")
    with running_stub() as running:
        for name, value in running.environ().items():
            monkeypatch.setenv(name, value)
        yield running


@pytest.fixture
def demo(run):
    """An approved demo plan."""
    assert run("plan", JOB, "--demo")[0] == 0
    assert run("approve", "demo-plan-1", typed=["Jo Tester", "approve"])[0] == 0


@pytest.fixture
def real(run, stub):
    """An approved plan that a model on the local stub made."""
    stub.answers = [completion(json.dumps(PLAN))]
    assert run("plan", JOB)[0] == 0
    assert run("approve", "plan-1", typed=["Jo Tester", "approve"])[0] == 0
    return stub


def question(text="What did you fix?"):
    return completion(reply(text, ask="competency-1"))


def record(folder, name):
    return json.loads((folder / f"{name}.json").read_text(encoding="utf-8"))["record"]


def answers(folder, name):
    return [turn["text"] for turn in record(folder, name)["session"]["turns"] if turn["speaker"] == "candidate"]


# The demo


def test_the_whole_demo_is_labelled_at_every_step(run, folder, monkeypatch):
    monkeypatch.setattr("voice_interviewer.cli.create_model", lambda _: pytest.fail("the demo made a real model"))
    outputs = [
        run("plan", JOB, "--demo"),
        run("approve", "demo-plan-1", typed=["Jo Tester", "approve"]),
        run("interview", "demo-plan-1", typed=["", "I fixed it.", "", "I did it.", "", "No.", "", "By chat.", ""]),
        run("report", "demo-interview-1"),
        run("list"),
    ]
    assert [code for code, _ in outputs] == [0] * 5
    assert all(LABEL in text for _, text in outputs)

    interview, report = outputs[2][1], outputs[3][1]
    for told in ("an AI interviewer, not to a person", str(folder), "not sent anywhere", "45 minutes", "no hiring recommendation"):
        assert told in interview
    assert report.count(LABEL) >= 6  # Before and after the draft, on what a model would have written, and on the figures.
    assert "A person must review this draft. It gives no score" in report
    assert "SCRIPTED FAKE" in report and "Plan approved by: Jo Tester" in report
    assert record(folder, "demo-interview-1")["limits"]["max_seconds"] == 2700
    # The stored files say it too.
    assert all(path.name.startswith("demo-") for path in folder.iterdir())
    assert LABEL in (folder / "demo-interview-1.draft.json").read_text(encoding="utf-8")


def test_the_demo_refuses_another_job_text(run, tmp_path):
    other = tmp_path / "job.txt"
    other.write_text("Baker at an invented bakery.", encoding="utf-8")
    code, text = run("plan", str(other), "--demo")
    assert code == 2 and "works with docs/demo-job.txt only" in text


# Approval


@pytest.mark.parametrize("typed", [[], [""], ["Jo"], ["Jo", ""], ["Jo", "yes"], [CTRL_C], ["Jo", CTRL_C]])
def test_a_plan_is_approved_only_by_a_name_and_the_word(run, folder, typed):
    run("plan", JOB, "--demo")
    assert run("approve", "demo-plan-1", typed=typed)[0] == 1

    code, text = run("interview", "demo-plan-1", typed=[""])
    assert code == 2 and "nobody has approved this plan" in text
    assert not list(folder.glob("*interview*"))


def test_a_plan_changed_after_approval_needs_a_new_one(run, folder, demo):
    path = folder / "demo-plan-1.json"
    path.write_text(path.read_text(encoding="utf-8").replace("Place of work", "Place of rest"), encoding="utf-8")
    code, text = run("interview", "demo-plan-1", typed=[""])
    assert code == 2 and "changed after it was approved" in text
    assert not list(folder.glob("*interview*"))

    code, text = run("approve", "demo-plan-1", typed=["Jo Tester", "approve"])
    assert code == 0 and "Place of rest" in text
    assert run("interview", "demo-plan-1", typed=["", "/stop"])[0] == 0


# Leaving and going on


@pytest.mark.parametrize(
    ("typed", "status", "kept"),
    [
        (["/stop"], "finished", []),
        ([" /STOP "], "finished", []),
        (["First.", "/stop"], "finished", ["First."]),
        (["First.", "Second.", CTRL_C], "abandoned", ["First.\nSecond."]),
        (["First."], "abandoned", ["First."]),
        ([CTRL_C], "abandoned", []),
        ([], "abandoned", []),
        (["", "/skip", "/stop"], "finished", []),
        (["Please block this.", "", "/stop"], "finished", ["Please block this."]),
        (["Please block this.", "", CTRL_C], "abandoned", ["Please block this."]),
    ],
)
def test_leaving_at_any_prompt_keeps_what_was_written_and_can_be_resumed(run, folder, demo, typed, status, kept):
    run("interview", "demo-plan-1", typed=["", *typed])
    saved = record(folder, "demo-interview-1")
    assert (saved["history"][-1]["status"], answers(folder, "demo-interview-1")) == (status, kept)
    assert len(saved["calls"]) == (2 if "Please block this." in typed else 1)  # Leaving made no call.

    run("resume", "demo-interview-1", typed=["", "/skip" if "Please block this." in typed else "Later.", ""])
    assert answers(folder, "demo-interview-1")[: len(kept)] == kept
    assert record(folder, "demo-interview-1")["session"]["turns"][:1] == saved["session"]["turns"][:1]


def test_leaving_before_the_start_stores_nothing(run, folder, demo):
    assert run("interview", "demo-plan-1", typed=["/stop"])[0] == 1
    assert not list(folder.glob("*interview*"))


def test_an_interview_whose_window_was_closed_goes_on_without_the_time_away(run, folder, demo, monkeypatch):
    with monkeypatch.context() as patch:  # As if the process had died: nothing marks the end.
        patch.setattr("voice_interviewer.terminal.close_session", lambda *_: sys.exit())
        with pytest.raises(SystemExit):
            run("interview", "demo-plan-1", typed=["", "I fixed it.", ""])
    path = folder / "demo-interview-1.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["record"]["history"][-1]["status"] == "in_progress"
    raw["record"]["history"][-1]["at"] = "2026-01-01T10:00:00Z"
    raw["saved_at"] = "2026-01-01T10:05:00Z"
    path.write_text(json.dumps(raw), encoding="utf-8")

    assert "has not ended" in run("report", "demo-interview-1")[1]
    code, text = run("resume", "demo-interview-1", typed=["", "I did it.", "", "/stop"])
    assert code == 0 and "goes on after 5 minute(s)" in text and "limit" not in text.split("INTERVIEWER")[-1]
    assert answers(folder, "demo-interview-1") == ["I fixed it.", "I did it."]


def test_ctrl_c_during_a_call_keeps_the_answer(run, folder, demo, monkeypatch):
    def interrupted(*_):
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr("voice_interviewer.demo._move", lambda context, said: interrupted() if said else real_move(context, said))
        code, text = run("interview", "demo-plan-1", typed=["", "I fixed it.", ""])
    assert code == 1 and "resume demo-interview-1" in text
    assert answers(folder, "demo-interview-1") == ["I fixed it."]

    text = run("resume", "demo-interview-1", typed=["", "/stop"])[1]
    assert "sent first" in text and "Which part of that" in text


def test_long_and_multi_line_answers_are_kept_whole(run, folder, demo):
    long = "x" * 10_001
    text = run("interview", "demo-plan-1", typed=["", long, "", "One.", "  Two, zoë \ud800", "", "/stop"])[1]
    assert "longer than 10,000 characters" in text
    assert answers(folder, "demo-interview-1") == [long, "One.\n  Two, zoë ?"]


def test_a_skipped_answer_is_shown_as_not_read(run, folder, demo):
    run("interview", "demo-plan-1", typed=["", "Please block this.", "", "", "/skip", "Other words.", "", "/stop"])
    text = run("report", "demo-interview-1")[1]
    assert "NOT READ: answer t2" in text and "Please block this." in text
    assert "2, of which 1 not read" in text and "ContentFilterError 2" in text


def test_an_interview_open_in_another_window_is_left_alone(run, folder, demo):
    run("interview", "demo-plan-1", typed=["", CTRL_C])
    with DataFolder(folder).only_here("demo-interview-1"):
        code, text = run("resume", "demo-interview-1", typed=[""])
    assert code == 2 and "open in another window" in text


# A configured model


def test_the_same_commands_work_with_a_configured_model(run, folder, real):
    real.answers = [
        question(),
        completion(reply("Thank you.", "record_evidence", "competency-1", evidence=[("competency-1", ["t2"], "Fixed it.")], end="candidate_stopped")),
        completion("{}"),
    ]
    code, text = run("interview", "plan-1", typed=["", "I fixed it, stop now.", ""])
    assert code == 0 and "also sent to a test server on this computer" in text and "synthetic-deployment" in text
    code, report = run("report", "interview-1")
    assert code == 1 and "NO AI SUMMARY" in report and "To try again" in report

    summary = {"text": "They fixed it.", "evidence_ids": ["e1"], "turn_ids": []}
    real.answers = [completion(json.dumps({"summary": [summary], "inferences": []}))]
    code, report = run("report", "interview-1")
    assert code == 0 and "They fixed it." in report and "model calls: 2, 1 failed" in report
    sent = len(real.requests)
    assert run("report", "interview-1")[0] == 0 and len(real.requests) == sent  # The stored draft is shown.

    everything = text + report + "".join(path.read_text(encoding="utf-8") for path in folder.iterdir())
    assert LABEL not in everything and STUB_KEY not in everything


@pytest.mark.parametrize(
    ("answer", "says"),
    [
        (failure(401), "refused the key"),
        (failure(429), "limiting requests"),
        (Answer(delay=5), "did not answer in time"),
        (failure(500), "could not be reached or gave an error"),
        (completion(""), "could not be used"),
        (completion("not json"), "could not be used"),
        (failure(400, code="content_filter"), "content filter"),
    ],
    ids=["wrong key", "rate limit", "timeout", "server", "empty", "malformed", "filter"],
)
def test_a_failed_call_says_what_to_do_and_loses_nothing(run, folder, real, monkeypatch, answer, says):
    monkeypatch.setenv("VOICE_INTERVIEWER_MODEL_TIMEOUT_SECONDS", "0.5" if answer.delay else "10")
    real.answers = [answer]
    code, text = run("plan", JOB)
    assert code == 1 and says in text and not (folder / "plan-2.json").exists()

    real.answers = [question(), answer, answer]  # An invalid reply is asked for twice.
    text = run("interview", "plan-1", typed=["", "I fixed it.", "", "/stop"])[1]
    assert says in text and STUB_KEY not in text
    assert answers(folder, "interview-1") == ["I fixed it."]
    if "refused" not in says:  # With a wrong key the interview pauses by itself.
        assert record(folder, "interview-1")["history"][-1]["end_reason"] == "candidate_stopped"

    monkeypatch.setenv("VOICE_INTERVIEWER_MODEL_TIMEOUT_SECONDS", "10")
    real.answers = [question("And then?")]
    assert "And then?" in run("resume", "interview-1", typed=["", "/stop"])[1]
    assert STUB_KEY not in "".join(path.read_text(encoding="utf-8") for path in folder.iterdir())


# Settings and files


def test_check_shows_the_model_but_not_the_key_and_calls_nothing(run, stub):
    code, text = run("check")
    assert code == 0 and "synthetic-deployment" in text and "No model was called" in text
    assert STUB_KEY not in text and stub.requests == []


@pytest.mark.parametrize("args", [("check",), ("plan", JOB)])
def test_missing_or_wrong_settings_are_named(run, folder, monkeypatch, args):
    code, text = run(*args)
    assert code == 2 and "missing required settings" in text and "MODEL_API_KEY" in text
    for name, value in {"PROVIDER": "azure", "ENDPOINT": "http://x.example", "DEPLOYMENT": "d", "API_KEY": STUB_KEY}.items():
        monkeypatch.setenv(f"VOICE_INTERVIEWER_MODEL_{name}", value)
    code, text = run(*args)
    assert code == 2 and "must use https" in text and STUB_KEY not in text


def test_a_job_file_that_cannot_be_used_is_explained(run, tmp_path):
    for name, data, says in (
        ("none.txt", None, "there is no file"),
        ("empty.txt", b" \n", "is empty"),
        ("job.docx", b"PK\x03\x04\x00\xff\xfe\x00", "not plain text"),
    ):
        path = tmp_path / name
        if data is not None:
            path.write_bytes(data)
        code, text = run("plan", str(path), "--demo")
        assert code == 2 and says in text
    assert "cannot read" in run("plan", str(tmp_path), "--demo")[1]


def test_a_job_file_from_windows_powershell_works(run, tmp_path):
    path = tmp_path / "job.txt"
    path.write_bytes(Path(JOB).read_text(encoding="utf-8").replace("\n", "\r\n").encode("utf-16"))
    assert run("plan", str(path), "--demo")[0] == 0


@pytest.mark.parametrize("name", ["plan-9", "../plan-1", "demo-interview-1", ""])
def test_an_unknown_name_points_to_the_list(run, demo, name):
    for command in ("approve", "interview", "resume", "report"):
        if (command, name) not in {("resume", "demo-interview-1"), ("report", "demo-interview-1")}:
            code, text = run(command, name)
            assert code == 2 and "python -m voice_interviewer list" in text


@pytest.mark.parametrize("damage", [lambda text: text[:300], lambda text: "", lambda text: text.replace('"created"', '"abandoned"')])
def test_a_damaged_interview_is_named_and_left_as_it_is(run, folder, demo, damage):
    run("interview", "demo-plan-1", typed=["", "SECRET answer.", "", "/stop"])
    path = folder / "demo-interview-1.json"
    path.write_text(damage(path.read_text(encoding="utf-8")), encoding="utf-8")
    before = path.read_bytes()

    for command in ("resume", "report"):
        code, text = run(command, "demo-interview-1", typed=[""])
        assert code == 2 and "is damaged" in text and "SECRET" not in text
    code, text = run("list")
    assert code == 2 and "DAMAGED" in text and "demo-plan-1" in text
    assert path.read_bytes() == before


def test_a_data_folder_that_cannot_be_used_is_explained(run, folder):
    folder.write_text("a file, not a folder", encoding="utf-8")
    code, text = run("plan", JOB, "--demo")
    assert code == 2 and "cannot write" in text


def test_the_commands_in_the_guide_exist():
    guide = (ROOT / "docs" / "tester-guide.md").read_text(encoding="utf-8")
    commands = re.findall(r"^python -m voice_interviewer (.+)$", guide, re.MULTILINE)
    assert len(commands) >= 7
    for command in commands:
        _parser().parse_args(command.split())
