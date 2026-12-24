import subprocess
import sys

import pytest

from pydantic import BaseModel

from voice_interviewer.config import ConfigError, load_model_settings
from voice_interviewer.model.fake import FakeCall, FakeModel, FakeRequest
from voice_interviewer.model.interface import CallMetadata, Message, ModelRateLimitError, Usage, create_model

QUESTION = [Message(role="user", content="Synthetic question?")]


def test_fake_is_labelled_in_results_and_errors():
    model = FakeModel(["Text.", ModelRateLimitError])

    assert model.generate(QUESTION).metadata.provider == "fake"
    with pytest.raises(ModelRateLimitError) as caught:
        model.generate(QUESTION)
    assert caught.value.metadata.provider == "fake"
    assert caught.value.metadata.deployment == "fake"
    assert "fake" in str(caught.value)


def test_fake_reports_what_a_call_used_only_if_told_to():
    used = Usage(input_tokens=20, output_tokens=0)
    model = FakeModel(["Text.", FakeCall("Text.", used, latency_seconds=1.5, attempts=3), FakeCall(ModelRateLimitError, used)])

    assert model.generate(QUESTION).metadata.usage == Usage()
    assert model.generate(QUESTION).metadata == CallMetadata("fake", "fake", 1.5, 3, None, used)
    with pytest.raises(ModelRateLimitError) as caught:
        model.generate(QUESTION)
    assert caught.value.metadata.usage == used


@pytest.mark.parametrize("latency", [float("nan"), float("inf"), float("-inf")])
def test_a_latency_that_cannot_be_saved_is_refused(latency):
    with pytest.raises(ValueError, match="latency_seconds must be a finite number"):
        CallMetadata(provider="fake", deployment="fake", latency_seconds=latency, attempts=1)


def test_fake_records_requests_as_they_were_when_sent():
    model = FakeModel(["One.", "Two."])
    messages = list(QUESTION)

    model.generate(messages)
    messages.append(Message(role="assistant", content="One."))
    model.generate(messages)

    assert model.requests == [FakeRequest(tuple(QUESTION), str), FakeRequest(tuple(messages), str)]


def test_fake_fails_loudly_when_the_script_runs_out():
    model = FakeModel(["Only one."])
    model.generate(QUESTION)

    with pytest.raises(AssertionError, match="script ran out at request 2"):
        model.generate(QUESTION)


def test_fake_rejects_an_unusable_output_type_before_recording_a_request():
    class OpenMap(BaseModel):
        values: dict[str, int]

    model = FakeModel(['{"values": {}}'])

    with pytest.raises(TypeError, match="OpenMap cannot be used for structured output"):
        model.generate(QUESTION, OpenMap)
    assert model.requests == []


def test_missing_sdk_is_a_clear_configuration_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "openai", None)
    monkeypatch.delitem(sys.modules, "voice_interviewer.model.azure", raising=False)
    settings = load_model_settings(
        {
            "VOICE_INTERVIEWER_MODEL_PROVIDER": "azure",
            "VOICE_INTERVIEWER_MODEL_ENDPOINT": "http://127.0.0.1:9",
            "VOICE_INTERVIEWER_MODEL_DEPLOYMENT": "synthetic-deployment",
            "VOICE_INTERVIEWER_MODEL_API_KEY": "synthetic-key-123",
        }
    )

    with pytest.raises(ConfigError, match=r"\[azure\]"):
        create_model(settings)


def test_only_the_azure_adapter_imports_the_sdk():
    code = (
        "import sys, voice_interviewer.config, voice_interviewer.model.interface, voice_interviewer.model.fake;"
        "import voice_interviewer.planning, voice_interviewer.evals.run;"
        "sys.exit('openai' in sys.modules)"
    )
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 0
