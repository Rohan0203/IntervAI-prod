"""Metrics against figures worked out by hand, from known runs of the scripted fake."""

import json
from dataclasses import replace

import pytest
from metric_runs import CORE, EVALS, LabelledModel, core_run, known_script, right_reply
from synthetic import approved_plan

from voice_interviewer.conduct import create_session, take_step
from voice_interviewer.evals.dataset import load_dataset
from voice_interviewer.evals.end_to_end import run_flow
from voice_interviewer.evals.report import describe_metrics, measure, wilson_interval
from voice_interviewer.evals.run import run
from voice_interviewer.metrics import CaseCall, Latency, TokenCount, describe_calls, percentile, summarize_calls
from voice_interviewer.model.fake import FakeCall, FakeModel
from voice_interviewer.model.interface import ModelRateLimitError, ModelTimeoutError, Usage
from voice_interviewer.store import InMemorySessionStore


@pytest.mark.parametrize(
    ("values", "p50", "p95"),
    [
        ([], None, None),
        ([7], 7, 7),
        ([4, 1, 3, 2], 2, 4),
        (range(1, 20), 10, 19),
        (range(20, 0, -1), 10, 19),  # From 20 values on, the largest one no longer decides it.
        (range(1, 101), 50, 95),
    ],
)
def test_percentiles_are_measured_values(values, p50, p95):
    assert (percentile(list(values), 50), percentile(list(values), 95)) == (p50, p95)


@pytest.mark.parametrize(
    ("passed", "judged", "low", "high"),
    [(3, 3, 0.4385, 1.0), (0, 3, 0.0, 0.5615), (5, 10, 0.2366, 0.7634), (3, 4, 0.3006, 0.9544), (81, 263, 0.2553, 0.3662)],
)
def test_the_interval_matches_published_or_hand_worked_values(passed, judged, low, high):
    """The last is Newcombe's (1998) example for this method."""
    assert wilson_interval(passed, judged) == pytest.approx((low, high), abs=0.0001)


def test_a_run_with_errors_retries_a_refused_reply_and_missing_tokens():
    report = core_run()
    metrics = report.metrics
    outcomes, calls = metrics.outcomes, metrics.calls

    assert [result.outcome for result in report.results] == ["pass", "pass", "fail", "error", "pass"]
    assert (outcomes.cases, outcomes.passed, outcomes.failed, outcomes.errors) == (5, 3, 1, 1)
    assert (outcomes.judged, outcomes.pass_rate) == (4, 0.75)  # The error is neither right nor wrong.
    assert report.counts == {"pass": 3, "fail": 1, "error": 1}

    assert (calls.calls, calls.failed, calls.attempts, calls.retries) == (6, 2, 9, 3)
    assert calls.latency == Latency(sample_size=4, p50=2.0, p95=4.0)  # 0.5, 2, 3, 4
    assert calls.failed_latency == Latency(sample_size=2, p50=1.0, p95=10.0)
    assert calls.errors == {"InvalidOutputError": 1, "ModelTimeoutError": 1}
    assert calls.tokens == {
        "input": TokenCount(total=60, calls_not_reported=2),
        "output": TokenCount(total=16, calls_not_reported=2),
        "cached": TokenCount(total=None, calls_not_reported=6),
        "reasoning": TokenCount(total=None, calls_not_reported=6),
    }
    assert (calls.models, calls.reported_models, calls.model_not_reported) == ({"fake / fake": 6}, {}, 6)
    assert list(calls.prompt_versions.values()) == [6]
    assert metrics.calls_by_stage == {"interview": calls}

    timed_out = metrics.behaviors[CORE.cases[3].behavior]
    assert (timed_out.errors, timed_out.judged, timed_out.pass_rate, timed_out.low) == (1, 0, None, None)
    assert metrics.behaviors[CORE.cases[2].behavior].pass_rate == 0.0


def test_each_call_is_kept_with_its_case():
    results = core_run().results

    assert [len(result.call_details) for result in results] == [2, 1, 1, 1, 1]
    assert [call.error for call in results[0].call_details] == ["InvalidOutputError", None]
    assert results[3].call_details[0].metadata.latency_seconds == 10.0


def test_each_stage_of_the_end_to_end_run_has_its_own_figures():
    """One plan, six moves of which one needed a second try, and a draft that timed out."""
    dataset = load_dataset(EVALS / "end-to-end.json")
    one = replace(dataset, cases=dataset.cases[:1])
    replies = json.loads((EVALS / "end-to-end-fake-replies.json").read_text(encoding="utf-8"))["replies"]
    plan, *moves, _ = map(json.dumps, replies[one.cases[0].id])
    script = [
        FakeCall(plan, Usage(input_tokens=1000, output_tokens=200), latency_seconds=3.0),
        FakeCall("{}", latency_seconds=2.0),
        *(FakeCall(move, Usage(input_tokens=100, output_tokens=10), latency_seconds=1.0) for move in moves),
        FakeCall(ModelTimeoutError, latency_seconds=9.0, attempts=2),
    ]
    metrics = run_flow(one, lambda case: FakeModel(script), "test", scripted=True).metrics
    stages = metrics.calls_by_stage

    assert (metrics.outcomes.errors, metrics.outcomes.judged, metrics.outcomes.pass_rate) == (1, 0, None)
    assert (metrics.stages["interview"], metrics.stages["draft"]) == ({"ok": 1}, {"error": 1})
    assert [(name, item.calls, item.failed, item.retries) for name, item in stages.items()] == [
        ("plan", 1, 0, 0), ("interview", 7, 1, 0), ("draft", 1, 1, 1),
    ]  # fmt: skip
    assert stages["interview"].latency == Latency(sample_size=6, p50=1.0, p95=1.0)
    assert stages["interview"].failed_latency == Latency(sample_size=1, p50=2.0, p95=2.0)
    assert stages["interview"].tokens["input"] == TokenCount(total=600, calls_not_reported=1)
    assert stages["draft"].tokens["input"] == TokenCount(total=None, calls_not_reported=1)
    assert metrics.calls.tokens["output"] == TokenCount(total=260, calls_not_reported=2)
    assert metrics.calls.errors == {"InvalidOutputError": 1, "ModelTimeoutError": 1}


def test_a_reply_that_a_check_refused_counts_as_a_failed_call():
    """The JSON is valid, so only the interviewer's own check can tell that the evidence cites no real turn."""
    bad = json.loads(right_reply(CORE.cases[0]))
    bad["evidence"][0]["turn_ids"] = ["t99"]
    report = core_run([json.dumps(bad)] * 2 + [right_reply(case) for case in CORE.cases[1:]])

    assert report.results[0].outcome == "fail"
    assert [call.error for call in report.results[0].call_details] == ["InvalidOutputError"] * 2
    assert report.metrics.calls.failed == 2


def test_calls_that_were_not_recorded_are_not_shown_as_none():
    report = run(CORE, lambda case_input: {}, "test")

    assert report.metrics.calls is None
    assert report.results[0].call_details is None
    assert report.metrics.replies == "not_recorded"
    assert "model calls: not recorded for this subject" in describe_metrics(report.metrics)


def test_nothing_measured_gives_no_rate_or_percentile():
    metrics = measure([], [])

    assert (metrics.outcomes.pass_rate, metrics.calls.latency.p50, metrics.calls.tokens["input"].total) == (None, None, None)
    assert describe_calls(metrics.calls) == ["model calls: none"]


def test_only_replies_of_a_real_model_are_called_accuracy():
    def shown(provider):
        report = core_run(model=LabelledModel(FakeModel(known_script()), provider))
        return report.metrics.replies, "\n".join(describe_metrics(report.metrics))

    kind, text = shown("azure")
    assert kind == "model"
    assert "accuracy: 3 of 4 judged cases = 75% (95% interval 30% to 95%), errors not counted: 1" in text
    assert "! Small sample: 4 judged cases." in text
    assert "! 1 of 5 cases ended in an error, so the rate leaves them out." in text
    assert "p95 4.00 s (n=4, so p95 is the slowest call)" in text
    assert "input 60 (calls that did not report it: 2)" in text
    assert "cached not reported" in text

    for provider, expected in (("fake", "scripted_fake"), ("azure-loopback", "local_endpoint")):
        kind, text = shown(provider)
        assert kind == expected
        assert "checks passed, not an accuracy: 3 of 4 judged cases" in text
        assert "%" not in text


def test_a_call_that_was_never_sent_has_no_retries():
    calls = core_run([FakeCall(ModelTimeoutError, attempts=0)] + [FakeCall("{}", attempts=3)] * 8).metrics.calls

    assert (calls.calls, calls.attempts, calls.retries) == (9, 24, 16)


def test_one_scripted_reply_makes_the_whole_run_scripted():
    real = LabelledModel(FakeModel(["Text."])).generate([], str).metadata
    calls = [CaseCall(stage="plan", prompt_version="p", error=None, metadata=item) for item in (real, replace(real, provider="fake"))]

    assert measure([("x", "pass")], calls[:1]).replies == "model"
    assert measure([("x", "pass")], calls).replies == measure([("x", "pass")], calls[::-1]).replies == "scripted_fake"


def test_a_chosen_fake_is_named_even_if_it_was_never_called():
    assert measure([("x", "error")], [], scripted=True).replies == "scripted_fake"


def test_the_calls_of_an_interview_can_be_summarized():
    """What the text interview will use. The record holds every call, also failed ones."""
    opening = {
        "competency_id": None, "action": None, "evidence": [], "corrections": [],
        "asks_about": None, "end_reason": None, "text": "Hello.",
    }  # fmt: skip
    plan = approved_plan()
    opening["asks_about"] = plan.plan.competencies[0].id
    model = FakeModel(
        [
            FakeCall(ModelRateLimitError, latency_seconds=0.25, attempts=2),
            FakeCall(json.dumps(opening), Usage(input_tokens=100, output_tokens=7), latency_seconds=1.25),
        ]
    )
    store = InMemorySessionStore()
    who = {"user_id": "user-1", "session_id": create_session(store, "user-1", plan).session.id, "request_id": "r1"}
    with pytest.raises(ModelRateLimitError):
        take_step(store, model, **who)
    summary = summarize_calls(take_step(store, model, **who).record.calls)

    assert (summary.calls, summary.failed, summary.retries, summary.errors) == (2, 1, 1, {"ModelRateLimitError": 1})
    assert summary.latency == Latency(sample_size=1, p50=1.25, p95=1.25)
    assert summary.tokens["input"] == TokenCount(total=100, calls_not_reported=1)
