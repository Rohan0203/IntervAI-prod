"""A scripted stand-in for a text model. It shows that code works, not how well a model answers."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from pydantic import BaseModel

from voice_interviewer.model.interface import CallMetadata, Message, ModelError, Reply, parse_reply
from voice_interviewer.model.schema import strict_schema


@dataclass(frozen=True)
class FakeRequest:
    messages: tuple[Message, ...]
    output_type: type


class FakeModel:
    """Gives the scripted replies in order.

    Each entry is the raw text of a reply (JSON for structured output, checked
    as a real reply would be) or a `ModelError` subclass to raise. `requests`
    holds what was asked. An output type that Azure would reject raises the same
    `TypeError` here, so a test cannot pass with an unusable type.
    """

    def __init__(self, script: Iterable[str | type[ModelError]]):
        self._script = list(script)
        self.requests: list[FakeRequest] = []

    def generate[T: str | BaseModel](self, messages: Sequence[Message], output_type: type[T] = str) -> Reply[T]:
        if output_type is not str:
            strict_schema(output_type)
        self.requests.append(FakeRequest(tuple(messages), output_type))
        if len(self.requests) > len(self._script):
            # Not a ModelError, so application error handling cannot hide it.
            raise AssertionError(f"the fake model's script ran out at request {len(self.requests)}")
        entry = self._script[len(self.requests) - 1]
        metadata = CallMetadata(provider="fake", deployment="fake", latency_seconds=0.0, attempts=1)
        if isinstance(entry, str):
            return parse_reply(entry, output_type, metadata)
        raise entry(f"scripted fake {entry.__name__}", metadata)
