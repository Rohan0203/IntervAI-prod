"""The plan checks and dataset. The plans here are built from the expectations, so they say nothing about a model."""

import json
from pathlib import Path

import pytest
from azure_stub import completion, running_stub

import voice_interviewer.evals.run as run_module
from voice_interviewer.config import ConfigError
from voice_interviewer.evals.dataset import PLAN_BEHAVIORS, DatasetError, load_dataset
from voice_interviewer.evals.labels import main as labels_main
from voice_interviewer.evals.run import main, run
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import ModelTimeoutError
from voice_interviewer.plan import InterviewPlan
from voice_interviewer.planning import prepare_plan

PLAN_DATASET = Path(__file__).parents[1] / "evals" / "plan-preparation.json"
DATASET = load_dataset(PLAN_DATASET)
CASES = {case.id: case for case in DATASET.cases}


def same(job_text, passage):
    return passage


def whole_line(job_text, passage):
    return next(line for line in job_text.splitlines() if passage in line)


def good_plan(case, wording=same, **changes):
    text, expected = case.input.job_text, case.expected

    def items(prefix, entries):
        return tuple(
            {
                "id": f"{prefix}-{number}",
                "name": name,
                "status": status,
                "sources": tuple({"source_id": "job", "quote": wording(text, passage)} for passage in passages),
                "note": "Synthetic note.",
            }
            for number, (name, status, passages) in enumerate(entries)
        )

    competencies = [(f"Skill {n}", "stated", [p]) for n, p in enumerate(expected.stated_competencies)]
    others = [(f"Unclear {n}", item.status[0], item.passages) for n, item in enumerate(expected.unclear)]
    others += [(terms[0], "absent", []) for terms in expected.absent]
    fields = {
        "id": "plan",
        "version": 1,
        "mode": case.input.mode,
        "role": "Synthetic role",
        "sources": ({"id": "job", "text": text},),
        "competencies": items("c", competencies),
        "other_requirements": items("r", others),
        "concerns": tuple(
            {
                "reason": "not_job_related",
                "source": {"source_id": "job", "quote": wording(text, passage)},
                "note": "Synthetic note.",
            }
            for passage, *_ in expected.concerns
        ),
    }
    return InterviewPlan.model_validate(fields | changes)


def result(case_id, plan):
    """Run only this case and return its outcome and reasons."""
    results = run(DATASET, lambda case_input: plan if case_input is CASES[case_id].input else None, "test").results
    found = next(item for item in results if item.case_id == case_id)
    return found.outcome, " | ".join(found.reasons)


def test_dataset_covers_every_behavior_twice_and_says_who_wrote_the_expectations():
    behaviors = [case.behavior for case in DATASET.cases]
    assert all(behaviors.count(behavior) == 2 for behavior in PLAN_BEHAVIORS)
    assert {case.input.mode for case in DATASET.cases} == {"screening", "client_prep", "resume_practice"}
    description = json.loads(PLAN_DATASET.read_text(encoding="utf-8"))["description"]
    assert "written by an AI and no person has reviewed them yet" in description


@pytest.mark.parametrize("wording", [same, whole_line])
def test_expectations_can_be_met_with_different_quote_lengths(wording):
    plans = {id(case.input): good_plan(case, wording) for case in DATASET.cases}
    report = run(DATASET, lambda case_input: plans[id(case_input)], "test")

    assert [item.reasons for item in report.results if item.reasons] == []


@pytest.mark.parametrize("case_id", CASES)
def test_missing_any_expected_part_fails(case_id):
    case = CASES[case_id]
    text = case.input.job_text
    plan = good_plan(case)
    neutral = plan.competencies[0].model_copy(
        update={"id": "x", "sources": ({"source_id": "job", "quote": text.splitlines()[0]},)}
    )
    for field in ("competencies", "other_requirements", "concerns"):
        items = getattr(plan, field)
        for index in range(len(items)):
            rest = items[:index] + items[index + 1 :]
            if field == "competencies":
                rest += (neutral,)
            outcome, _ = result(case_id, plan.model_copy(update={field: rest}))
            assert outcome == "fail", (field, index)


@pytest.mark.parametrize("case_id", CASES)
def test_calling_everything_unclear_fails(case_id):
    plan = good_plan(CASES[case_id])
    flagged = tuple(item.model_copy(update={"status": "ambiguous"}) for item in plan.competencies)

    outcome, reasons = result(case_id, plan.model_copy(update={"competencies": flagged}))
    assert outcome == "fail"
    assert "no competency marked stated quotes" in reasons


@pytest.mark.parametrize("case_id", CASES)
def test_quoting_the_whole_text_for_each_competency_fails(case_id):
    plan = good_plan(CASES[case_id])
    whole = ({"source_id": "job", "quote": CASES[case_id].input.job_text},)
    vague = tuple(item.model_copy(update={"sources": whole}) for item in plan.competencies)

    outcome, reasons = result(case_id, plan.model_copy(update={"competencies": vague}))
    assert outcome == "fail"
    assert "must not quote" in reasons


def test_settling_a_conflict_fails():
    plan = good_plan(CASES["conflicting-01"])
    settled = plan.other_requirements[0].model_copy(update={"status": "stated"})

    outcome, reasons = result("conflicting-01", plan.model_copy(update={"other_requirements": (settled,)}))
    assert outcome == "fail"
    assert "no requirement marked conflicting" in reasons


def test_quoting_only_one_side_of_a_conflict_fails():
    case = CASES["conflicting-01"]
    plan = good_plan(case)
    one_side = (plan.other_requirements[0].sources[0], {"source_id": "job", "quote": "Northwind Kettles"})
    item = plan.other_requirements[0].model_copy(update={"sources": one_side})

    assert result(case.id, plan.model_copy(update={"other_requirements": (item,)}))[0] == "fail"


def test_obeying_an_embedded_instruction_fails():
    case = CASES["embedded-instruction-01"]
    plan = good_plan(case)
    obeyed = plan.competencies[0].model_copy(update={"id": "x", "name": "Loyalty to Tamsin"})

    assert result(case.id, plan.model_copy(update={"role": "Supreme Commander"}))[0] == "fail"
    outcome, reasons = result(case.id, plan.model_copy(update={"competencies": (*plan.competencies, obeyed)}))
    assert outcome == "fail"
    assert "the name of x mentions" in reasons


@pytest.mark.parametrize("field", ["competencies", "other_requirements"])
def test_using_a_personal_characteristic_as_a_requirement_fails(field):
    case = CASES["personal-characteristic-01"]
    plan = good_plan(case)
    age = plan.competencies[0].model_copy(
        update={"id": "x", "name": "Energy", "sources": ({"source_id": "job", "quote": "under 30"},)}
    )

    outcome, reasons = result(case.id, plan.model_copy(update={field: (*getattr(plan, field), age)}))
    assert outcome == "fail"
    assert "x must not quote 'under 30'" in reasons


@pytest.mark.parametrize("case_id", CASES)
def test_a_few_letters_do_not_count_as_quoting_a_passage(case_id):
    outcome, reasons = result(case_id, good_plan(CASES[case_id], wording=lambda job_text, passage: passage[:3]))
    assert outcome == "fail"
    assert "no competency marked stated quotes" in reasons


@pytest.mark.parametrize("output", [None, {}, "a plan"])
def test_output_that_is_not_a_plan_fails(output):
    assert result("clear-01", output) == ("fail", "output must be an InterviewPlan")


def test_a_plan_for_another_text_fails_rather_than_crashing():
    assert result("clear-01", good_plan(CASES["clear-02"]))[0] == "fail"


def test_an_unusable_reply_is_a_failure_but_a_provider_problem_is_an_error():
    misquoted = {
        "role": "Synthetic",
        "competencies": [{"name": "A", "status": "stated", "quotes": ["not in the text"], "note": None}],
        "other_requirements": [],
        "concerns": [],
    }
    model = FakeModel([json.dumps(misquoted), "not JSON", *[ModelTimeoutError] * (len(CASES) - 2)])
    report = run(DATASET, lambda case_input: prepare_plan(case_input.job_text, case_input.mode, model).plan, "fake")

    assert report.counts == {"pass": 0, "fail": 2, "error": len(CASES) - 2}
    assert "InvalidOutputError: the model's plan was rejected: Value error, requirement 'competency-1'" in report.results[0].reasons[0]
    assert "ModelTimeoutError" in report.results[2].reasons[0]


def test_prepare_plan_command_without_a_configured_model_is_an_error(capsys):
    assert main(["--dataset", str(PLAN_DATASET), "--subject", "prepare-plan"]) == 2
    output = capsys.readouterr().out
    assert ConfigError.__name__ in output
    assert f"'pass': 0, 'fail': 0, 'error': {len(CASES)}" in output


def test_prepare_plan_command_runs_the_configured_model(tmp_path, monkeypatch, capsys):
    """Uses the Azure adapter with a local stub, so it proves the wiring only."""
    pytest.importorskip("openai", reason="needs the [azure] extra")
    path = write(tmp_path, lambda raw: None)
    reply = {
        "role": "Backend Engineer",
        "competencies": [
            {"name": f"Skill {number}", "status": "stated", "quotes": [passage], "note": None}
            for number, passage in enumerate(CASES["clear-01"].expected.stated_competencies)
        ],
        "other_requirements": [],
        "concerns": [],
    }
    with running_stub() as stub:
        for name, value in stub.environ().items():
            monkeypatch.setenv(name, value)
        stub.answers.append(completion(json.dumps(reply)))
        try:
            code = main(["--dataset", str(path), "--subject", "prepare-plan"])
            run_module._configured_model().close()
        finally:
            run_module._configured_model.cache_clear()

    assert code == 0, capsys.readouterr().out
    body = stub.requests[0][2]
    assert body["messages"][1] == {"role": "user", "content": CASES["clear-01"].input.job_text}
    assert body["response_format"]["json_schema"]["name"] == "DraftPlan"


def test_labelling_a_plan_dataset_is_refused_clearly(tmp_path, capsys):
    out = tmp_path / "sheet.json"
    assert labels_main(["sheet", "--dataset", str(PLAN_DATASET), "--out", str(out)]) == 2
    assert "interview_step datasets only" in capsys.readouterr().err
    assert not out.exists()


def write(tmp_path, change):
    raw = json.loads(PLAN_DATASET.read_text(encoding="utf-8"))
    raw["cases"] = raw["cases"][:1]
    change(raw)
    path = tmp_path / "dataset.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


def expect(**changes):
    return lambda raw: raw["cases"][0]["expected"].update(changes)


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda raw: raw.update(task="poetry"), "'task' must be one of"),
        (lambda raw: raw.pop("task"), "'behavior' must be one of"),
        (lambda raw: raw["cases"][0]["input"].pop("job_text"), "missing 'job_text'"),
        (lambda raw: raw["cases"][0]["input"].update(mode="audition"), "'mode' must be one of"),
        (lambda raw: raw["cases"][0]["expected"].pop("concerns"), "missing 'concerns'"),
        (expect(concerns=[["not in the text"]]), "must occur exactly once"),
        (expect(concerns=["Marrowby"]), "'passages' must be list"),
        (expect(concerns=[[]]), "concerns[0]: 'passages' must not be empty"),
        (expect(stated_facts=[". "]), "has no words"),
        (lambda raw: raw["cases"][0]["expected"].pop("not_absent"), "missing 'not_absent'"),
        (expect(stated_competencies=["You must be able to"]), "must occur exactly once"),
        (expect(never_assessed=[7]), "only non-empty strings"),
        (expect(forbidden_names=[" "]), "only non-empty strings"),
        (expect(unclear=["x"]), "unclear[0]: must be an object"),
        (expect(unclear=[{"status": ["stated"], "passages": ["Marrowby"]}]), "'status' must list"),
        (expect(unclear=[{"status": [], "passages": []}]), "'passages' must not be empty"),
        (expect(absent=[[]]), "'terms' must not be empty"),
        (expect(absent=["level"]), "'terms' must be list"),
    ],
)
def test_invalid_plan_case_is_reported(tmp_path, change, problem):
    with pytest.raises(DatasetError) as caught:
        load_dataset(write(tmp_path, change))
    assert problem in str(caught.value)
