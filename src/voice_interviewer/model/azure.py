"""Text model backed by an Azure OpenAI deployment, using the v1 chat completions API.

The `openai` SDK only sends each request. Retries, the time limit and reading
the response are done here so that they are visible and bounded. Import this
through `create_model`, because the SDK is an optional extra.
"""

import asyncio
import json
import math
import re
import threading
import time
from collections.abc import Sequence
from typing import Any

import openai
from pydantic import BaseModel

from voice_interviewer.config import ModelSettings
from voice_interviewer.model.interface import (
    CallMetadata,
    ContentFilterError,
    Message,
    ModelAuthenticationError,
    ModelError,
    ModelProviderError,
    ModelRateLimitError,
    ModelRefusalError,
    ModelTimeoutError,
    Reply,
    TruncatedOutputError,
    Usage,
    parse_reply,
)

FILTER_CODES = {"content_filter", "ResponsibleAIPolicyViolation"}


class AzureModel:
    """Safe to share between threads. `generate` blocks, so call it from a worker thread in async code.

    Requests run on a background event loop because that is what lets a call
    be cancelled on time, whatever the network is doing.
    """

    def __init__(self, settings: ModelSettings):
        self._settings = settings
        self._client = openai.AsyncOpenAI(
            api_key=settings.api_key.get_secret_value(),
            base_url=settings.base_url,
            max_retries=0,
            timeout=None,  # `generate` limits the whole call instead.
            http_client=openai.DefaultAsyncHttpxClient(
                follow_redirects=False,  # A redirect would carry the key to another address.
                trust_env=not settings.is_loopback,  # Use the machine's proxy, but not to reach itself.
            ),
        )
        # The SDK loads this part on first use; do it now so it does not count as the first call's latency.
        self._completions = self._client.chat.completions.with_raw_response
        self._headers = {
            "api-key": settings.api_key.get_secret_value(),
            # The SDK would otherwise fill these in, some from OPENAI_* variables.
            "Authorization": openai.omit,
            "OpenAI-Organization": openai.omit,
            "OpenAI-Project": openai.omit,
        }
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, name="azure-model", daemon=True)
        self._thread.start()

    def close(self) -> None:
        """Close connections. Optional for a model that lives as long as the process."""
        asyncio.run_coroutine_threadsafe(self._client.close(), self._loop).result(timeout=5)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(timeout=5)
        self._loop.close()

    def generate[T: str | BaseModel](self, messages: Sequence[Message], output_type: type[T] = str) -> Reply[T]:
        settings = self._settings
        body: dict[str, Any] = {
            "model": settings.deployment,
            "messages": [message.model_dump() for message in messages],
            "max_completion_tokens": settings.max_completion_tokens,
        }
        if settings.temperature is not None:
            body["temperature"] = settings.temperature
        if settings.reasoning_effort is not None:
            body["reasoning_effort"] = settings.reasoning_effort
        if output_type is not str:
            name = re.sub(r"[^A-Za-z0-9_-]", "_", output_type.__name__)[:64]
            schema = {"name": name, "strict": True, "schema": strict_schema(output_type)}
            body["response_format"] = {"type": "json_schema", "json_schema": schema}

        call = _Call(settings)
        future = asyncio.run_coroutine_threadsafe(self._send(body, call), self._loop)
        try:
            response = future.result(timeout=settings.timeout_seconds)
        except TimeoutError:
            response = None
        finally:
            future.cancel()  # Does nothing if it finished.
        if response is None:
            raise ModelTimeoutError(f"no complete reply within {settings.timeout_seconds:g} seconds", call.metadata())
        return _read_response(response, output_type, call)

    async def _send(self, body: dict[str, Any], call: "_Call") -> bytes:
        while True:
            call.attempts += 1
            try:
                response = await self._completions.create(**body, extra_headers=self._headers)
                return response.content
            except openai.OpenAIError as error:
                failure = _describe(error, call)
                delay = _retry_delay(error, call.attempts)
            # Raised outside the handler so the SDK's error, which holds the response, is not attached.
            if delay is None or call.attempts > self._settings.max_retries or delay >= call.seconds_left():
                raise failure
            await asyncio.sleep(delay)


class _Call:
    """What is known so far about one `generate` call."""

    def __init__(self, settings: ModelSettings):
        self._settings = settings
        self._started = time.perf_counter()
        self.attempts = 0

    def seconds_left(self) -> float:
        return self._settings.timeout_seconds - (time.perf_counter() - self._started)

    def metadata(self, reported_model: str | None = None, usage: Usage = Usage()) -> CallMetadata:
        return CallMetadata(
            provider="azure-loopback" if self._settings.is_loopback else "azure",
            deployment=self._settings.deployment,
            latency_seconds=time.perf_counter() - self._started,
            attempts=self.attempts,
            reported_model=reported_model,
            usage=usage,
        )

    def identifier(self, value: Any) -> str | None:
        """Return a short code from the provider, or None if it could be free text or the key."""
        if not isinstance(value, str) or not re.fullmatch(r"[\w.\[\]-]{1,100}", value):
            return None
        return None if self._settings.api_key.get_secret_value() in value else value


def _describe(error: openai.OpenAIError, call: _Call) -> ModelError:
    """Turn an SDK error into ours. The provider's own message is left out because it can quote the prompt."""
    metadata = call.metadata()
    status = getattr(error, "status_code", None)
    if status is None:
        cause = error.__cause__ or error
        # Says whether the name lookup, the certificate or the port was the problem. Other causes may hold data.
        detail = f": {cause}" if type(cause).__name__ == "ConnectError" else ""
        return ModelProviderError(f"connection failed ({type(cause).__name__}{detail})", metadata)
    body = error.body if isinstance(error.body, dict) else {}
    code, param = call.identifier(body.get("code")), call.identifier(body.get("param"))
    inner = body.get("innererror")
    if code in FILTER_CODES or (isinstance(inner, dict) and inner.get("code") in FILTER_CODES):
        return ContentFilterError("the provider's content filter blocked the prompt", metadata)
    message = f"HTTP {status}" + (f", code {code}" if code else "") + (f", param {param}" if param else "")
    if status in (401, 403):
        return ModelAuthenticationError(f"{message}: check the key and its access to the deployment", metadata)
    if status == 429:
        return ModelRateLimitError(message, metadata)
    return ModelProviderError(message, metadata)


def _retry_delay(error: openai.OpenAIError, attempt: int) -> float | None:
    """Seconds to wait before another attempt, or None if trying again cannot help."""
    status = getattr(error, "status_code", None)
    if status is not None and status not in (408, 429) and status < 500:
        return None
    headers = error.response.headers if status is not None else {}
    for name, unit in (("retry-after-ms", 0.001), ("retry-after", 1)):
        try:
            delay = float(headers.get(name, "")) * unit
        except ValueError:  # Missing, or a date.
            continue
        if math.isfinite(delay) and delay >= 0:
            return delay
    return min(0.5 * 2 ** (attempt - 1), 8)


def _read_response[T: str | BaseModel](response: bytes, output_type: type[T], call: _Call) -> Reply[T]:
    try:
        body = json.loads(response)
        choice = body["choices"][0]
        message, finish_reason = choice["message"], choice.get("finish_reason")
        content, refusal = message.get("content"), message.get("refusal")
        if not isinstance(content, str | None):
            raise TypeError
    except (ValueError, LookupError, TypeError, AttributeError, RecursionError):
        body = None
    if body is None:
        raise ModelProviderError("unexpected response: not a chat completion", call.metadata())

    metadata = call.metadata(call.identifier(body.get("model")), _read_usage(body.get("usage")))
    if refusal:
        raise ModelRefusalError("the model declined to answer", metadata)
    if finish_reason == "content_filter":
        raise ContentFilterError("the provider's content filter blocked the reply", metadata)
    if finish_reason == "length":
        raise TruncatedOutputError("the reply reached max_completion_tokens and is incomplete", metadata)
    if finish_reason != "stop":
        raise ModelProviderError(f"unexpected finish reason {call.identifier(finish_reason)}", metadata)
    return parse_reply(content, output_type, metadata)


def _read_usage(usage: Any) -> Usage:
    def count(*path: str) -> int | None:
        value = usage
        for name in path:
            value = value.get(name) if isinstance(value, dict) else None
        return value if type(value) is int and value >= 0 else None

    return Usage(
        input_tokens=count("prompt_tokens"),
        output_tokens=count("completion_tokens"),
        cached_tokens=count("prompt_tokens_details", "cached_tokens"),
        reasoning_tokens=count("completion_tokens_details", "reasoning_tokens"),
    )


def strict_schema(output_type: type[BaseModel]) -> dict[str, Any]:
    """The JSON schema of a pydantic model, reduced to what strict structured output accepts.

    Limits such as lengths, patterns and ranges are dropped; `parse_reply` still
    enforces them. A type whose shape cannot be expressed raises TypeError.
    """
    unsupported = TypeError(f"{output_type.__name__} cannot be used for structured output: unsupported shape")
    root = output_type.model_json_schema()
    definitions = root.get("$defs", {})

    def convert(node: dict[str, Any]) -> dict[str, Any]:
        described = {"description": node["description"]} if "description" in node else {}
        if "$ref" in node:
            if not described and node is not root:
                return {"$ref": node["$ref"]}
            # Strict mode allows nothing beside $ref, so put the definition here.
            return convert(definitions[node["$ref"].removeprefix("#/$defs/")] | described)
        if options := node.get("anyOf") or node.get("oneOf"):
            return {"anyOf": [convert(option) for option in options]} | described
        if "const" in node:
            node = node | {"enum": [node["const"]]}
        kind = node.get("type")
        result = {key: node[key] for key in ("type", "enum") if key in node} | described
        if kind == "object" and node.get("additionalProperties", False) is False:
            properties = {name: convert(child) for name, child in node.get("properties", {}).items()}
            return result | {"properties": properties, "required": list(properties), "additionalProperties": False}
        if kind == "array" and "items" in node:
            return result | {"items": convert(node["items"])}
        if kind in ("string", "integer", "number", "boolean", "null") or "enum" in node:
            return result
        raise unsupported

    schema = convert(root)
    if schema.get("type") != "object":
        raise unsupported
    if definitions:
        schema["$defs"] = {name: convert(definition) for name, definition in definitions.items()}
    return schema
