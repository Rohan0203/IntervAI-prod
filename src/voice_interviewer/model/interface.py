"""The interface the application uses to call a text model.

    model = create_model(load_model_settings(os.environ))
    model.generate(messages).content                 # str
    model.generate(messages, InterviewPlan).content  # a validated InterviewPlan

A call returns a `Reply` or raises a `ModelError`. Both carry `CallMetadata`.
Error messages leave out the prompt, the reply text and the key. For structured
output they name the bad fields, plus any message from the output type's own validators.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import isfinite
from typing import Any, Literal, Protocol

from pydantic import BaseModel, ValidationError

from voice_interviewer.base import DomainModel, Text
from voice_interviewer.config import ConfigError, ModelSettings


class Message(DomainModel):
    role: Literal["system", "user", "assistant"]
    content: Text


@dataclass(frozen=True)
class Usage:
    """Token counts from the provider. None means it did not report one, which is not zero."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    cached_tokens: int | None = None  # Part of input_tokens.
    reasoning_tokens: int | None = None  # Part of output_tokens.


@dataclass(frozen=True)
class CallMetadata:
    provider: str
    deployment: str
    latency_seconds: float  # The whole call, including retries.
    attempts: int
    reported_model: str | None = None
    usage: Usage = field(default_factory=Usage)

    def __post_init__(self) -> None:
        if not isfinite(self.latency_seconds):  # JSON cannot hold it, so a saved session could not be loaded.
            raise ValueError("latency_seconds must be a finite number")


@dataclass(frozen=True)
class Reply[T]:
    content: T
    metadata: CallMetadata


class ModelError(Exception):
    """A model call that gave no usable result. Raised as one of the types below.

    `earlier_calls` holds the rejected calls before this one, when the caller asked for a correction.
    """

    def __init__(self, message: str, metadata: CallMetadata):
        super().__init__(message)
        self.metadata = metadata
        self.earlier_calls: tuple[CallMetadata, ...] = ()


class ModelAuthenticationError(ModelError):
    """The provider rejected the key or its access."""


class ModelTimeoutError(ModelError):
    """The whole call took longer than the configured timeout."""


class ModelRateLimitError(ModelError):
    """The provider is limiting requests."""


class ModelProviderError(ModelError):
    """Any other provider failure: connection, HTTP error or a response that makes no sense."""


class ModelRefusalError(ModelError):
    """The model declined to answer."""


class ContentFilterError(ModelError):
    """The provider's content filter blocked the prompt or the reply."""


class TruncatedOutputError(ModelError):
    """The reply reached the token limit and is incomplete."""


class InvalidOutputError(ModelError):
    """The reply was empty or did not match the requested type."""


class TextModel(Protocol):
    def generate[T: str | BaseModel](self, messages: Sequence[Message], output_type: type[T] = str) -> Reply[T]:
        """Send one request and wait for the reply. `output_type` is `str` or a pydantic model."""


def create_model(settings: ModelSettings) -> TextModel:
    """Build the model for the configured provider. Azure is the only one."""
    try:
        from voice_interviewer.model.azure import AzureModel
    except ModuleNotFoundError as error:
        if error.name != "openai":
            raise
        raise ConfigError(
            'the azure provider needs the openai package; run: python -m pip install -e ".[azure]"'
        ) from error
    return AzureModel(settings)


def parse_reply[T: str | BaseModel](text: str | None, output_type: type[T], metadata: CallMetadata) -> Reply[T]:
    """Turn a model's raw text into a reply. Shared by the implementations."""
    if not text or not text.strip():
        raise InvalidOutputError("the model returned an empty reply", metadata)
    if output_type is str:
        return Reply(text, metadata)
    try:
        return Reply(output_type.model_validate_json(text), metadata)
    except ValidationError as error:
        problems = describe_problems(error)
    raise InvalidOutputError(f"the reply is not a valid {output_type.__name__}: {problems}", metadata)


def describe_problems(error: ValidationError) -> str:
    """Name each bad field and its problem without repeating the rejected values."""
    return "; ".join(_describe(detail) for detail in error.errors(include_input=False))


def _describe(detail: Mapping[str, Any]) -> str:
    """Describe one validation error without repeating the reply, which pydantic's text does for two types."""
    location, message = detail["loc"], detail["msg"]
    if detail["type"] == "extra_forbidden":
        location, message = location[:-1], "unexpected field"
    elif detail["type"] == "union_tag_invalid":
        message = f"unknown value for {detail['ctx']['discriminator']}"
    return ": ".join(filter(None, (".".join(map(str, location)), message)))
