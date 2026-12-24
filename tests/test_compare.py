"""Saved reports, what they record about a run, and the comparison of runs. All replies are scripted."""

import json
import re
import subprocess
from dataclasses import replace

import pytest
from azure_stub import STUB_KEY
from metric_runs import CORE, EVALS, LabelledModel, core_run, known_script, right_reply

import voice_interviewer.evals.report as report_module
from voice_interviewer.config import load_model_settings
from voice_interviewer.evals.compare import compare, main
from voice_interviewer.evals.dataset import load_dataset
from voice_interviewer.evals.report import ReportError, code_version, load_report, write_report
from voice_interviewer.model.fake import FakeModel

SETTINGS = {
    "VOICE_INTERVIEWER_MODEL_PROVIDER": "azure",
    "VOICE_INTERVIEWER_MODEL_ENDPOINT": "https://private-resource.openai.azure.com",
    "VOICE_INTERVIEWER_MODEL_DEPLOYMENT": "synthetic-deployment",
    "VOICE_INTERVIEWER_MODEL_API_KEY": STUB_KEY,
}
CLEAN = {"commit": "a" * 40, "uncommitted_changes": False}


@pytest.fixture(autouse=True)
def _clean_code(monkeypatch):
    monkeypatch.setattr(report_module, "code_version", lambda folder: CLEAN)


@pytest.fixture
def save(tmp_path):
    """Save a run under a name and give its path."""

    def make(name, script=None, *, provider="azure", deployment="dep-a", change=None, **settings):
        chosen = load_model_settings(SETTINGS | {f"VOICE_INTERVIEWER_MODEL_{key}": value for key, value in settings.items()})
        model = LabelledModel(FakeModel(script or known_script()), provider, deployment)
        path = tmp_path / f"{name}-report.json"
        write_report(path, core_run(model=model, settings=chosen))
        if change:
            raw = json.loads(path.read_text(encoding="utf-8"))
            change(raw)
            path.write_text(json.dumps(raw), encoding="utf-8")
        return path

    return make


def compared(*paths):
    return "\n".join(compare([load_report(path) for path in paths]))


def row(text, title):
    """The values of one line of the table."""
    line = next(line for line in text.splitlines() if line.startswith(title))
    return re.split(r"\s{2,}", line[len(title) :].strip())


ALL_RIGHT = [right_reply(case) for case in CORE.cases]


# What a report records


def test_a_report_says_what_the_run_was_made_with_but_not_the_endpoint_or_key(save):
    path = save("a", TEMPERATURE="0", MAX_RETRIES="2")
    saved = json.loads(path.read_text(encoding="utf-8"))
    about = saved["metadata"]

    assert (about["dataset"], about["dataset_version"], about["cases"]) == ("interview-core", CORE.version, 5)
    assert (about["commit"], about["uncommitted_changes"]) == ("a" * 40, False)
    assert about["model_settings"] == {
        "timeout_seconds": 60.0, "max_retries": 2, "max_completion_tokens": 4096, "temperature": 0.0, "reasoning_effort": None,
    }  # fmt: skip
    assert about["prompt_versions"].keys() == {"interview"}
    assert about["started_at"] <= about["finished_at"]
    assert saved["metrics"]["calls"]["tokens"]["input"] == {"total": 60, "calls_not_reported": 2}
    assert saved["results"][0]["call_details"][1]["metadata"]["latency_seconds"] == 2.0
    text = path.read_text(encoding="utf-8")
    assert "private-resource" not in text and STUB_KEY not in text


def test_the_commit_is_recorded_with_a_flag_for_uncommitted_changes(tmp_path):
    def git(*args):
        identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
        done = subprocess.run(["git", *identity, *args], cwd=tmp_path, capture_output=True, text=True, timeout=30, check=True)
        return done.stdout.strip()

    unknown = {"commit": None, "uncommitted_changes": None}
    assert code_version(tmp_path) == unknown  # Not a repository.
    git("init")
    package = tmp_path / "package"
    package.mkdir()
    (package / "code.py").write_text("one = 1\n")
    (tmp_path / ".gitignore").write_text("installed/\n")
    git("add", "package/code.py", ".gitignore")
    assert code_version(package) == unknown  # No commit yet.
    git("commit", "-m", "Synthetic")

    commit = git("rev-parse", "HEAD")
    assert code_version(package) == {"commit": commit, "uncommitted_changes": False}
    (package / "new.py").write_text("two = 2\n")
    assert code_version(package) == {"commit": commit, "uncommitted_changes": True}
    (tmp_path / "installed").mkdir()
    (tmp_path / "installed" / "code.py").write_text("one = 1\n")
    assert code_version(tmp_path / "installed") == unknown  # A copy, which can differ from the commit.


def test_without_git_the_commit_is_not_known(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    assert code_version(tmp_path) == {"commit": None, "uncommitted_changes": None}


# Comparison


def test_two_deployments_are_compared_side_by_side(save):
    a, b = save("a"), save("b", ALL_RIGHT, deployment="dep-b")
    text = compared(a, b)

    assert text.startswith("COMPARISON OF 2 RUNS: interview-core v2, development, 5 cases")
    assert row(text, "model   ") == ["azure / dep-a", "azure / dep-b"]
    assert row(text, "pass / fail / error") == ["3 / 1 / 1", "5 / 0 / 0"]
    assert "A: 3 of 4 judged cases = 75% (95% interval 30% to 95%), errors not counted: 1" in text
    assert "B: 5 of 5 judged cases = 100% (95% interval 57% to 100%)" in text
    assert row(text, "on the 4 cases judged in every run") == ["3 passed", "4 passed"]
    assert row(text, "model calls") == ["6, 2 failed, 3 retries", "5, 0 failed, 0 retries"]
    assert "A: 60 (calls that did not report it: 2)" in text
    assert "B: not reported" in text
    assert "CASES WITH A DIFFERENT RESULT: 2 of 5" in text
    assert f"  {CORE.cases[2].id}: A fail, B pass" in text
    assert f"  {CORE.cases[3].id}: A error, B pass" in text

    assert "! A: Small sample: 4 judged cases." in text
    assert "! The accuracy intervals of A and B overlap, so a difference in accuracy may be chance." in text
    assert "More than one thing differs" not in text  # Only the deployment does.
    assert "exact code" not in text


def test_two_prompt_versions_can_be_compared_and_other_differences_are_pointed_out(save):
    new_prompt = lambda raw: raw["metadata"]["prompt_versions"].update(interview="interview-prompt-2")  # noqa: E731
    text = compared(save("a"), save("b", change=new_prompt))
    assert row(text, "prompts") == ["interview-prompt-1", "interview-prompt-2"]
    assert "More than one thing differs" not in text

    text = compared(save("a"), save("b", change=new_prompt, deployment="dep-b", TEMPERATURE="1"))
    assert "! More than one thing differs (model, prompts, settings)" in text


def test_three_runs_and_a_repeat_of_the_same_setup(save):
    text = compared(save("a"), save("b"), save("c"))

    assert text.startswith("COMPARISON OF 3 RUNS")
    assert "! No recorded part of the setup differs. " in text
    assert "chance" not in text.replace("may be chance", "")  # A provider can change a model without notice.
    assert "CASES WITH A DIFFERENT RESULT: 0 of 5" in text


@pytest.mark.parametrize(
    ("intervals", "pairs"),
    [
        ([(0.9, 1.0), (0.1, 0.2)], None),
        ([(0.1, 0.4), (0.2, 0.5), (0.8, 1.0)], "A and B"),
        ([(0.1, 0.4), (0.8, 1.0), (0.3, 0.9)], "A and C, B and C"),
    ],
)
def test_each_pair_of_overlapping_intervals_is_named(save, intervals, pairs):
    def between(low, high):
        return lambda raw: raw["metrics"]["outcomes"].update(low=low, high=high)

    text = compared(*(save(name, change=between(*interval)) for name, interval in zip("abc", intervals)))
    if pairs is None:
        assert "may be chance" not in text
    else:
        assert f"! The accuracy intervals of {pairs} overlap, so a difference in accuracy may be chance." in text


def without(raw, *names):
    for name in names:
        del raw["metadata"][name]


def test_a_report_without_a_dataset_hash_is_not_said_to_have_the_same_cases_or_setup(save):
    text = compared(save("a"), save("b", change=lambda raw: without(raw, "dataset_hash")))

    assert "! B: the content of the dataset was not recorded, so its cases may differ" in text
    assert "No recorded part of the setup differs" not in text


@pytest.mark.parametrize(
    "change",
    [
        lambda case: case["input"]["turns"][-1].update(text="Another answer."),
        lambda case: case["expected"].update(next_action="clarify", evidence_turns=[]),
        lambda case: case.update(behavior="vague_answer"),
    ],
    ids=["answer", "expected action", "behavior"],
)
def test_changed_cases_are_refused_even_if_the_version_was_not_raised(save, tmp_path, capsys, change):
    raw = json.loads((EVALS / "interview-core.json").read_text(encoding="utf-8"))
    change(raw["cases"][0])
    dataset, path = tmp_path / "changed.json", tmp_path / "changed-report.json"
    dataset.write_text(json.dumps(raw), encoding="utf-8")
    write_report(path, core_run(dataset=load_dataset(dataset)))

    assert main([str(save("a")), str(path)]) == 2
    assert "the cases were changed without a new dataset version" in capsys.readouterr().err


def test_the_layout_of_a_dataset_file_is_not_a_change(tmp_path):
    raw = json.loads((EVALS / "interview-core.json").read_text(encoding="utf-8"))
    path = tmp_path / "same.json"
    path.write_text(json.dumps(raw | {"cases": raw["cases"][::-1]}, indent=7), encoding="utf-8")

    assert load_dataset(path).content_hash == CORE.content_hash


def test_a_renamed_behavior_is_refused_without_a_hash_too(save):
    def renamed(raw):
        without(raw, "dataset_hash")
        raw["results"][0]["behavior"] = "renamed"

    with pytest.raises(ReportError, match="different cases"):
        compared(save("a"), save("b", change=renamed))


@pytest.mark.parametrize("provider", ["fake", "azure-loopback"])
def test_a_run_without_a_real_model_is_never_shown_as_a_models_performance(save, provider):
    text = compared(save("a"), save("b", ALL_RIGHT, provider=provider))

    assert "! B: replies came from" in text
    assert "! The replies came from different kinds of source. DO NOT compare their results or times." in text
    assert "B: 5 of 5 judged cases\n" in text + "\n"
    assert "100%" not in text.replace("30% to 95%", "")
    assert "accuracy" not in text
    assert row(text, "replies from")[1] == ("SCRIPTED FAKE" if provider == "fake" else "LOCAL ENDPOINT")


def test_code_that_is_not_exactly_known_is_pointed_out(save):
    dirty = save("b", change=lambda raw: raw["metadata"].update(uncommitted_changes=True))
    unknown = save("c", change=lambda raw: raw["metadata"].update(commit=None, uncommitted_changes=None))

    assert "! B, C: the exact code is not known" in compared(save("a"), dirty, unknown)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda raw: raw["metadata"].update(dataset_version=99), "different dataset versions: 2, 99"),
        (lambda raw: raw["metadata"].update(dataset="other"), "different datasets: interview-core, other"),
        (lambda raw: raw["metadata"].update(dataset_split="held_out"), "different dataset splits"),
        (lambda raw: raw["results"].pop(), "same dataset version but different cases"),
    ],
)
def test_runs_of_different_cases_are_refused(save, capsys, change, problem):
    assert main([str(save("a")), str(save("b", change=change))]) == 2
    captured = capsys.readouterr()
    assert problem in captured.err
    assert captured.out == ""


def test_command_line_names_the_files(save, capsys):
    a, b = save("a"), save("b")
    assert main([str(a), str(b)]) == 0
    assert f"A: {a}\nB: {b}\nCOMPARISON OF 2 RUNS" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("content", "problem"),
    [(None, "cannot read report"), ("[]", "not a report with metrics"), ('{"metadata": {}, "results": []}', "make it again")],
)
def test_an_unusable_report_is_an_error(save, tmp_path, capsys, content, problem):
    path = tmp_path / "old-report.json"
    if content:
        path.write_text(content, encoding="utf-8")

    assert main([str(save("a")), str(path)]) == 2
    assert problem in capsys.readouterr().err


def test_one_report_is_not_a_comparison(save):
    with pytest.raises(ReportError, match="from 2 to 26 reports"):
        compared(save("a"))


def test_a_long_value_is_shown_whole(save):
    name = "deployment-" + "x" * 80
    assert f"B: azure / {name}" in compared(save("a"), save("b", deployment=name))


def test_a_dataset_with_the_same_cases_in_another_order_can_be_compared(tmp_path, save):
    turned = replace(CORE, cases=CORE.cases[::-1])
    path = tmp_path / "turned-report.json"
    write_report(path, core_run([right_reply(case) for case in turned.cases], dataset=turned))

    assert "CASES WITH A DIFFERENT RESULT: 0 of 5" in compared(save("a", ALL_RIGHT), path)
