"""What every text model must do, run against the fake and against the Azure adapter with a local stub."""

from importlib.util import find_spec
from typing import Annotated, Literal

import pytest
from azure_stub import completion, failure, running_stub
from pydantic import Field
from schema_types import UNSUPPORTED

from voice_interviewer.base import DomainModel, Id
from voice_interviewer.config import load_model_settings
from voice_interviewer.model.fake import FakeModel
from voice_interviewer.model.interface import (
    ContentFilterError,
    InvalidOutputError,
    Message,
    ModelAuthenticationError,
    ModelError,
    ModelProviderError,
    ModelRateLimitError,
    ModelRefusalError,
    ModelTimeoutError,
    TruncatedOutputError,
    create_model,
)

QUESTION = [Message(role="system", content="Be brief."), Message(role="user", content="Synthetic question?")]
FAILURES = {
    ModelAuthenticationError: failure(401),
    ModelTimeoutError: completion(),  # Delayed below.
    ModelRateLimitError: failure(429),
    ModelProviderError: failure(500),
    ModelRefusalError: completion(None, refusal="Synthetic refusal."),
    ContentFilterError: completion("Partial", finish_reason="content_filter"),
    TruncatedOutputError: completion('{"id": "a', finish_reason="length"),
    InvalidOutputError: completion(""),
}


class Choice(DomainModel):
    id: Id
    reasons: tuple[str, ...]
    note: str | None


class Ask(DomainModel):
    kind: Literal["ask"]


class Finish(DomainModel):
    kind: Literal["finish"]


class Step(DomainModel):
    action: Annotated[Ask | Finish, Field(discriminator="kind")]


@pytest.fixture(params=["fake", "azure"])
def make_model(request):
    """Builds a model that gives the scripted replies: text, or an error type to raise."""
    if request.param == "fake":
        yield FakeModel
        return
    if find_spec("openai") is None:
        pytest.skip("needs the [azure] extra")
    with running_stub() as stub:
        models = []

        def make(script):
            for reply in script:
                answer = completion(reply) if isinstance(reply, str) else FAILURES[reply]
                answer.delay = 3.0 if reply is ModelTimeoutError else 0.0
                stub.answers.append(answer)
            timeout = "0.3" if ModelTimeoutError in script else "10"
            models.append(create_model(load_model_settings(stub.environ(TIMEOUT_SECONDS=timeout))))
            return models[-1]

        yield make
        for model in models:
            model.close()


def test_replies_with_text_and_metadata(make_model):
    model = make_model(["First.", "Second \u00e9\u4f60."])

    first, second = model.generate(QUESTION), model.generate(QUESTION)

    assert (first.content, second.content) == ("First.", "Second \u00e9\u4f60.")
    assert first.metadata.provider and first.metadata.deployment
    assert first.metadata.attempts == 1
    assert first.metadata.latency_seconds >= 0


def test_unreported_token_usage_is_missing_not_zero(make_model):
    usage = make_model(["Text."]).generate(QUESTION).metadata.usage

    assert (usage.input_tokens, usage.output_tokens, usage.cached_tokens, usage.reasoning_tokens) == (None,) * 4


def test_structured_reply_is_validated_into_the_model(make_model):
    model = make_model(['{"id": "a", "reasons": ["one", "two"], "note": null}'])

    assert model.generate(QUESTION, Choice).content == Choice(id="a", reasons=("one", "two"), note=None)


@pytest.mark.parametrize(
    ("reply", "problem"),
    [
        ("Sorry, not JSON SECRET", "Invalid JSON"),
        ('{"id": "a", "reasons": []', "Invalid JSON"),
        ('{"id": "a", "reasons": []}', "note: Field required"),
        ('{"id": "has space SECRET", "reasons": [], "note": null}', "id: String should match pattern"),
        ('{"id": "a", "reasons": "SECRET", "note": null}', "reasons: "),
        ("[]", "Input should be an object"),
        ("", "empty"),
        ("  \n", "empty"),
    ],
)
def test_invalid_structured_reply_is_an_error_that_names_the_problem_only(make_model, reply, problem):
    with pytest.raises(InvalidOutputError) as caught:
        make_model([reply]).generate(QUESTION, Choice)

    assert problem in str(caught.value)
    assert "SECRET" not in str(caught.value)
    assert caught.value.__cause__ is caught.value.__context__ is None


@pytest.mark.parametrize(
    ("reply", "problem"),
    [
        ('{"action": {"kind": "SECRET"}}', "action: unknown value for 'kind'"),
        ('{"action": {"kind": "ask", "SECRET": 1}}', "action.ask: unexpected field"),
        ('{"action": {"kind": "ask"}, "SECRET": 1}', "Step: unexpected field"),
    ],
)
def test_unexpected_names_and_tags_are_not_repeated_in_the_error(make_model, reply, problem):
    with pytest.raises(InvalidOutputError) as caught:
        make_model([reply]).generate(QUESTION, Step)

    assert problem in str(caught.value)
    assert "SECRET" not in str(caught.value)


@pytest.mark.parametrize("output_type", UNSUPPORTED)
def test_output_type_that_azure_cannot_use_is_rejected_by_every_model(make_model, output_type):
    model = make_model(["{}"])

    with pytest.raises(TypeError, match=output_type.__name__):
        model.generate(QUESTION, output_type)


@pytest.mark.parametrize("error", FAILURES, ids=lambda error: error.__name__)
def test_each_failure_has_its_own_error_with_metadata(make_model, error):
    with pytest.raises(ModelError) as caught:
        make_model([error]).generate(QUESTION)

    assert type(caught.value) is error
    assert str(caught.value)
    assert caught.value.metadata.attempts == 1
    assert caught.value.metadata.provider
