"""A scripted stand-in for a text model. It shows that code works, not how well a model answers."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel

from voice_interviewer.model.interface import CallMetadata, Message, ModelError, Reply, Usage, parse_reply
from voice_interviewer.model.schema import strict_schema


@dataclass(frozen=True)
class FakeRequest:
    messages: tuple[Message, ...]
    output_type: type


@dataclass(frozen=True)
class FakeCall:
    """A scripted reply or error, with what the call is said to have used. By default no token count is reported."""

    entry: str | type[ModelError]
    usage: Usage = Usage()
    latency_seconds: float = 0.0
    attempts: int = 1


class FakeModel:
    """Gives the scripted replies in order.

    Each entry is the raw text of a reply (JSON for structured output, checked
    as a real reply would be) or a `ModelError` subclass to raise. Put one in a
    `FakeCall` to give it token counts, latency or attempts. `requests`
    holds what was asked. An output type that Azure would reject raises the same
    `TypeError` here, so a test cannot pass with an unusable type.
    """

    def __init__(self, script: Iterable[str | type[ModelError] | FakeCall]):
        self._script = [call if isinstance(call, FakeCall) else FakeCall(call) for call in script]
        self.requests: list[FakeRequest] = []

    def generate[T: str | BaseModel](self, messages: Sequence[Message], output_type: type[T] = str) -> Reply[T]:
        if output_type is not str:
            strict_schema(output_type)
        self.requests.append(FakeRequest(tuple(messages), output_type))
        if len(self.requests) > len(self._script):
            # Not a ModelError, so application error handling cannot hide it.
            raise AssertionError(f"the fake model's script ran out at request {len(self.requests)}")
        call = self._script[len(self.requests) - 1]
        entry = call.entry
        metadata = CallMetadata(
            provider="fake",
            deployment="fake",
            latency_seconds=call.latency_seconds,
            attempts=call.attempts,
            usage=call.usage,
        )
        if isinstance(entry, str):
            return parse_reply(entry, output_type, metadata)
        raise entry(f"scripted fake {entry.__name__}", metadata)
