"""Azure adapter behaviour against a local stub. No real provider is called."""

import logging
import time
import traceback

import pytest
from azure_stub import STUB_KEY, Answer, completion, failure, running_stub
from pydantic import BaseModel, Field
from schema_types import UNSUPPORTED

pytest.importorskip("openai", reason="needs the [azure] extra")

from voice_interviewer.config import load_model_settings
from voice_interviewer.model.interface import (
    ContentFilterError,
    Message,
    ModelAuthenticationError,
    ModelError,
    ModelProviderError,
    ModelRateLimitError,
    ModelTimeoutError,
    TruncatedOutputError,
    Usage,
    create_model,
)

QUESTION = [Message(role="system", content="Be brief."), Message(role="user", content="PRIVATE-PROMPT")]


@pytest.fixture
def stub():
    with running_stub() as running:
        yield running


@pytest.fixture
def make_model(stub):
    models = []

    def make(*answers, **settings):
        stub.answers.extend(answers)
        models.append(create_model(load_model_settings(stub.environ(**settings))))
        return models[-1]

    yield make
    for model in models:
        model.close()


def fail(model, *args):
    with pytest.raises(ModelError) as caught:
        model.generate(QUESTION, *args)
    return caught.value


class Reply(BaseModel):
    word: str = Field(min_length=2, description="One word.")


# Requests


def test_text_request_has_only_the_configured_fields(stub, make_model):
    make_model(completion()).generate(QUESTION)

    path, headers, body = stub.requests[0]
    assert path == "/openai/v1/chat/completions"
    assert headers["api-key"] == STUB_KEY
    assert "authorization" not in headers
    assert body == {
        "model": "synthetic-deployment",
        "messages": [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "PRIVATE-PROMPT"}],
        "max_completion_tokens": 4096,
    }


def test_optional_settings_are_sent_when_set(stub, make_model):
    make_model(completion(), TEMPERATURE="0", REASONING_EFFORT="low", MAX_COMPLETION_TOKENS="50").generate(QUESTION)

    body = stub.requests[0][2]
    assert (body["temperature"], body["reasoning_effort"], body["max_completion_tokens"]) == (0, "low", 50)


def test_structured_request_uses_a_strict_schema(stub, make_model):
    reply = make_model(completion('{"word": "ready"}')).generate(QUESTION, Reply)

    assert reply.content == Reply(word="ready")
    assert stub.requests[0][2]["response_format"] == {
        "type": "json_schema",
        "json_schema": {
            "name": "Reply",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {"word": {"type": "string", "description": "One word."}},
                "required": ["word"],
                "additionalProperties": False,
            },
        },
    }


def test_openai_variables_on_the_machine_do_not_change_the_request(stub, make_model, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "ambient-key")
    monkeypatch.setenv("OPENAI_ADMIN_KEY", "ambient-admin")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://ambient.example.com")
    monkeypatch.setenv("OPENAI_ORG_ID", "ambient-org")
    monkeypatch.setenv("OPENAI_PROJECT_ID", "ambient-project")
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", "Authorization: Bearer ambient-header\napi-key: ambient-header")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")

    make_model(completion()).generate(QUESTION)

    headers = stub.requests[0][1]
    assert headers["api-key"] == STUB_KEY
    assert "ambient" not in str(headers)


# Metadata


def test_reported_usage_and_model_are_recorded(make_model):
    usage = {
        "prompt_tokens": 20,
        "completion_tokens": 9,
        "prompt_tokens_details": {"cached_tokens": 0},
        "completion_tokens_details": {"reasoning_tokens": 4},
    }
    metadata = make_model(completion(usage=usage)).generate(QUESTION).metadata

    assert metadata.usage == Usage(input_tokens=20, output_tokens=9, cached_tokens=0, reasoning_tokens=4)
    assert metadata.reported_model == "synthetic-model-2026-01-01"
    assert metadata.deployment == "synthetic-deployment"
    # The adapter is real but the endpoint is on this machine, so the result says so.
    assert metadata.provider == "azure-loopback"


@pytest.mark.parametrize(
    ("usage", "expected"),
    [
        ({"prompt_tokens": 20}, Usage(input_tokens=20)),
        ({"prompt_tokens": 20, "prompt_tokens_details": None}, Usage(input_tokens=20)),
        ({"prompt_tokens": "20", "completion_tokens": -1, "prompt_tokens_details": []}, Usage()),
        ("many", Usage()),
    ],
)
def test_partial_or_malformed_usage_stays_missing(make_model, usage, expected):
    assert make_model(completion(usage=usage)).generate(QUESTION).metadata.usage == expected


def test_usage_is_kept_when_the_output_is_unusable(make_model):
    error = fail(make_model(completion("Cut", finish_reason="length", usage={"completion_tokens": 4096})))

    assert type(error) is TruncatedOutputError
    assert error.metadata.usage == Usage(output_tokens=4096)


# Failures


@pytest.mark.parametrize(
    ("answer", "error_type", "text"),
    [
        (failure(401), ModelAuthenticationError, "HTTP 401"),
        (failure(403), ModelAuthenticationError, "HTTP 403"),
        (failure(404, code="DeploymentNotFound"), ModelProviderError, "HTTP 404, code DeploymentNotFound"),
        (
            failure(400, code="unsupported_parameter", param="temperature"),
            ModelProviderError,
            "HTTP 400, code unsupported_parameter, param temperature",
        ),
        (failure(400, code="content_filter"), ContentFilterError, "content filter"),
        (
            failure(400, code="BadRequest", innererror={"code": "ResponsibleAIPolicyViolation"}),
            ContentFilterError,
            "content filter",
        ),
        (Answer(status=400, body=b"<html>nope</html>"), ModelProviderError, "HTTP 400"),
        (Answer(status=400, body=b"[1]"), ModelProviderError, "HTTP 400"),
        (Answer(status=503), ModelProviderError, "HTTP 503"),
        (Answer(body=b"<html>login page</html>"), ModelProviderError, "unexpected response"),
        (Answer(body=b"[" * 100_000), ModelProviderError, "unexpected response"),
        (Answer(body=b""), ModelProviderError, "unexpected response"),
        (Answer(body={"choices": []}), ModelProviderError, "unexpected response"),
        (Answer(body={"choices": [{"finish_reason": "stop"}]}), ModelProviderError, "unexpected response"),
        (completion("Hi", finish_reason="tool_calls"), ModelProviderError, "finish reason tool_calls"),
        (completion("Hi", finish_reason=None), ModelProviderError, "finish reason"),
        (Answer(disconnect=True), ModelProviderError, "connection failed"),
    ],
)
def test_provider_failures_are_distinct_and_not_retried_by_default(stub, make_model, answer, error_type, text):
    error = fail(make_model(answer))

    assert type(error) is error_type
    assert text in str(error)
    assert error.metadata.attempts == len(stub.requests) == 1


def test_redirect_is_not_followed_with_the_key(stub, make_model):
    with running_stub() as elsewhere:
        error = fail(make_model(Answer(status=307, headers={"Location": f"{elsewhere.url}/openai/v1/chat"})))

        assert "HTTP 307" in str(error)
        assert elsewhere.requests == []


def test_unreachable_endpoint_is_a_provider_error(make_model):
    assert "connection failed (ConnectError: " in str(fail(make_model(ENDPOINT="http://127.0.0.1:1")))


@pytest.mark.parametrize("host", ["synthetic.invalid", "192.0.2.1"])
def test_the_test_suite_blocks_calls_that_leave_this_machine(make_model, host):
    with pytest.raises(BaseException) as caught:  # The SDK may wrap the failure in a group.
        make_model(ENDPOINT=f"https://{host}").generate(QUESTION)

    assert not isinstance(caught.value, ModelError)
    assert f"tried to reach the network host '{host}'" in "".join(traceback.format_exception(caught.value))


@pytest.mark.parametrize("status", [401, 400, 200])
def test_key_prompt_and_reply_never_appear_in_errors_metadata_or_logs(make_model, caplog, status):
    caplog.set_level(logging.DEBUG)
    leak = f"{STUB_KEY} PRIVATE-REPLY"
    if status == 200:
        answer = completion(leak, model=STUB_KEY, finish_reason=STUB_KEY)
    else:
        answer = failure(status, message=leak, code=STUB_KEY, param=leak)
    model = make_model(answer)
    error = fail(model)

    seen = "".join(traceback.format_exception(error)) + repr(error) + repr(error.metadata) + repr(model) + caplog.text
    for private in (STUB_KEY, "PRIVATE-PROMPT", "PRIVATE-REPLY"):
        assert private not in seen
    assert error.__cause__ is error.__context__ is None


# Retries and timeout


@pytest.mark.parametrize(
    "first", [failure(429, headers={"retry-after-ms": "1"}), failure(503, headers={"Retry-After": "0"})]
)
def test_transient_failure_is_retried_up_to_the_limit_and_counted(stub, make_model, first):
    reply = make_model(first, first, completion("Done."), MAX_RETRIES="2").generate(QUESTION)

    assert reply.content == "Done."
    assert reply.metadata.attempts == len(stub.requests) == 3


def test_last_error_is_raised_when_retries_run_out(stub, make_model):
    limited = failure(429, headers={"retry-after-ms": "1"})
    error = fail(make_model(limited, limited, completion(), MAX_RETRIES="1"))

    assert type(error) is ModelRateLimitError
    assert error.metadata.attempts == len(stub.requests) == 2


def test_dropped_connection_is_retried(make_model):
    model = make_model(Answer(disconnect=True), completion("Done."), MAX_RETRIES="1")

    assert model.generate(QUESTION).metadata.attempts == 2


@pytest.mark.parametrize("header", ["soon", "nan", "-5"])
def test_unusable_retry_delay_falls_back_to_the_normal_wait(make_model, header):
    model = make_model(failure(429, headers={"retry-after": header}), completion("Done."), MAX_RETRIES="1")

    assert 0.4 < model.generate(QUESTION).metadata.latency_seconds < 5


def test_permanent_failures_are_not_retried(stub, make_model):
    fail(make_model(failure(401), completion(), MAX_RETRIES="3"))
    assert len(stub.requests) == 1


def test_wait_longer_than_the_time_left_reports_the_rate_limit_at_once(make_model):
    started = time.perf_counter()
    error = fail(make_model(failure(429, headers={"retry-after": "60"}), MAX_RETRIES="3", TIMEOUT_SECONDS="5"))

    assert type(error) is ModelRateLimitError
    assert time.perf_counter() - started < 3


@pytest.mark.parametrize(
    ("answers", "limit", "at_most", "attempts"),
    [
        ([Answer(delay=6)], 0.5, 2.5, 1),
        # Every byte arrives quickly, so a per-read timeout would never fire.
        ([Answer(body=b" " * 120, drip=0.05)], 0.5, 2.5, 1),
        # A limit on each attempt instead of the whole call would take 3 seconds.
        ([Answer(status=503, delay=1, headers={"retry-after-ms": "1"}), Answer(delay=6)], 2, 2.7, 2),
    ],
    ids=["silent", "dripping", "retries"],
)
def test_timeout_bounds_the_whole_call(make_model, answers, limit, at_most, attempts):
    """The times leave room for a busy machine."""
    model = make_model(*answers, TIMEOUT_SECONDS=str(limit), MAX_RETRIES="4")
    started = time.perf_counter()
    error = fail(model)

    assert type(error) is ModelTimeoutError
    assert f"within {limit} seconds" in str(error)
    assert limit - 0.1 < time.perf_counter() - started < at_most
    assert error.metadata.attempts == attempts


def test_a_timeout_closes_the_connection(stub, make_model):
    """Otherwise the provider keeps working on a reply that nobody waits for, and sockets pile up."""
    model = make_model(Answer(delay=6), TIMEOUT_SECONDS="0.5")

    assert type(fail(model)) is ModelTimeoutError
    assert stub.hung_up.wait(2)


def test_model_still_works_after_a_timeout(stub, make_model):
    model = make_model(Answer(delay=6), completion("Done."), TIMEOUT_SECONDS="1")
    fail(model)

    assert model.generate(QUESTION).content == "Done."


@pytest.mark.parametrize("output_type", UNSUPPORTED)
def test_type_that_strict_mode_cannot_express_is_rejected_before_any_call(stub, make_model, output_type):
    with pytest.raises(TypeError, match=output_type.__name__):
        make_model(completion("{}")).generate(QUESTION, output_type)
    assert stub.requests == []
