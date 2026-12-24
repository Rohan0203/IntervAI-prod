"""Known runs of the scripted fake, with figures that can be worked out by hand."""

import json
from pathlib import Path

from voice_interviewer.evals.dataset import load_dataset
from voice_interviewer.evals.run import BUILTIN_SUBJECTS, run
from voice_interviewer.model.fake import FakeCall, FakeModel
from voice_interviewer.model.interface import CallMetadata, ModelError, ModelTimeoutError, Reply, Usage

EVALS = Path(__file__).parents[1] / "evals"
CORE = load_dataset(EVALS / "interview-core.json")


def right_reply(case, text="Scripted."):
    """What the interviewer must reply to pass an interview-core case."""
    action = case.expected.next_action
    goes_on = action in ("follow_up", "clarify")
    cited = [{"competency_id": "competency-1", "turn_ids": list(case.expected.evidence_turns), "claim": text}]
    return json.dumps(
        {
            "competency_id": "competency-1",
            "action": action,
            "evidence": cited if action == "record_evidence" else [],
            "corrections": [],
            "asks_about": "competency-1" if goes_on else None,
            "end_reason": None if goes_on else "all_covered",
            "text": text,
        }
    )


def wrong_reply(case):
    other = "clarify" if case.expected.next_action == "follow_up" else "follow_up"
    return json.dumps(json.loads(right_reply(case)) | {"action": other, "evidence": [], "asks_about": "competency-1", "end_reason": None})


def known_script(cases=CORE.cases):
    """Six calls for five cases: pass after a refused reply, pass, fail, error, pass."""
    return [
        FakeCall("{}", Usage(input_tokens=10, output_tokens=5), latency_seconds=1.0),
        FakeCall(right_reply(cases[0]), Usage(input_tokens=20, output_tokens=8), latency_seconds=2.0, attempts=3),
        FakeCall(right_reply(cases[1]), latency_seconds=4.0),
        FakeCall(wrong_reply(cases[2]), Usage(input_tokens=30, output_tokens=2), latency_seconds=3.0),
        FakeCall(ModelTimeoutError, latency_seconds=10.0, attempts=2),
        FakeCall(right_reply(cases[4]), Usage(input_tokens=0, output_tokens=1), latency_seconds=0.5),
    ]


class LabelledModel:
    """Passes a fake's calls on under another provider's name, to test how a real run would be shown."""

    def __init__(self, model, provider="azure", deployment="synthetic-deployment"):
        self._model, self._names = model, (provider, deployment)

    def _renamed(self, metadata):
        used = (metadata.latency_seconds, metadata.attempts, "synthetic-model-1", metadata.usage)
        return CallMetadata(*self._names, *used)

    def generate(self, messages, output_type=str):
        try:
            reply = self._model.generate(messages, output_type)
        except ModelError as error:
            error.metadata = self._renamed(error.metadata)
            raise
        return Reply(reply.content, self._renamed(reply.metadata))


def core_run(script=None, model=None, dataset=CORE, settings=None):
    model = model or FakeModel(script or known_script())
    return run(dataset, BUILTIN_SUBJECTS["interviewer"], "interviewer", model_for=lambda: model, settings=settings)
