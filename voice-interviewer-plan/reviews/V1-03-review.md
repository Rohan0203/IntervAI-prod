# Ticket review: V1-03 - Model adapter and configurable reasoning

- **Status:** accepted by reviewer agent, 2026-12-23.
- **Prerequisites and scope:**
  - V0-02 and V0-03 are accepted.
  - Included: a small text model interface, a scripted fake, one Azure OpenAI adapter, validated settings and an optional live smoke command.
  - Excluded: prompts and plan creation (V1-02), interview behavior (V1-04), model quality (V1-07), stored metrics (V1-08) and speech.
- **Not done:** no real model has been called. The live smoke run is **blocked on the owner's Azure configuration**.

## Problem

The interviewer and report need a model, but their code should not contain Azure details, and tests should not need a paid service. Failures must also be visible: a cut-off or refused reply must never look like a normal answer.

## Concepts

- **Adapter:** the one place that knows how a provider works. The rest of the application sees only our interface.
- **Contract test:** the same tests run against the fake and the real adapter, so the fake behaves like the real thing where it matters.
- **Structured output:** we send a JSON schema and the provider tries to follow it. We still validate the reply ourselves.
- **Reasoning tokens:** hidden tokens some models use to think. They count towards the output limit.

## Approach

`model.generate(messages)` returns text. `model.generate(messages, SomeModel)` returns a validated `SomeModel`. The result carries `content` and `metadata`: provider, deployment, latency, attempts, reported model and token usage. A count the provider does not report is `None`, not zero.

A failed call raises one of these, with the same metadata:

| Error | Meaning |
| --- | --- |
| `ConfigError` | A setting is missing or invalid, or the SDK is not installed. Raised before any call, without metadata |
| `ModelAuthenticationError` | HTTP 401 or 403 |
| `ModelTimeoutError` | The whole call passed the time limit |
| `ModelRateLimitError` | HTTP 429 |
| `ModelProviderError` | Any other provider or connection failure |
| `ModelRefusalError` | The model declined |
| `ContentFilterError` | The prompt or reply was blocked |
| `TruncatedOutputError` | The reply reached the token limit |
| `InvalidOutputError` | The reply was empty or did not match the type |

- **Retries:** none by default, at most 10. Only rate limits, HTTP 408, server errors and dropped connections are retried.
- **Timeout:** 60 seconds by default. It covers every attempt and wait. If the provider asks for a wait longer than the time left, the call fails at once with the provider's error.
- **Strict schemas:** unsupported limits such as length are removed from the schema sent and checked on the reply instead. A type that strict mode cannot express raises `TypeError` before anything is sent.
- **Fake:** gives scripted replies or errors in order, records requests, is labelled `fake`, and raises an error when its script runs out.

## Code walkthrough (reading order)

1. [interface.py](../../voice-interviewer/src/voice_interviewer/model/interface.py): `TextModel`, `Reply`, the errors, `create_model`, `parse_reply`.
2. [config.py](../../voice-interviewer/src/voice_interviewer/config.py): `load_model_settings`.
3. [fake.py](../../voice-interviewer/src/voice_interviewer/model/fake.py): `FakeModel`.
4. [azure.py](../../voice-interviewer/src/voice_interviewer/model/azure.py): `generate` and `_send` for time and retries, `_read_response`, `strict_schema`.
5. [smoke.py](../../voice-interviewer/src/voice_interviewer/model/smoke.py): the live check.
6. [test_model_contract.py](../../voice-interviewer/tests/test_model_contract.py), then [test_azure_model.py](../../voice-interviewer/tests/test_azure_model.py) and [conftest.py](../../voice-interviewer/tests/conftest.py), which blocks network access.

## Tests and evaluations

Run in `voice-interviewer/` on Windows 11 with Python 3.12, pytest 9.2.0, pydantic 2.14.4 and openai 3.76.1.

- **Full suite:** `.venv/Scripts/python.exe -m pytest -q` reported **359 passed**. Fake Azure, OpenAI and proxy variables pointing at an unreachable address were set for this run, and the tests ignored them.
- **Without the SDK:** a separate temporary environment with only pydantic and pytest gave **278 passed, 26 skipped**. The skips are the Azure tests.
- **No outside calls:** a guard fails any test that looks up or connects to another machine. Two tests check the guard with an invalid name and a reserved address.
- **Smoke command:** run as a real process against the local stub. It exited 0 for text and structured replies, 1 for HTTP 401 and for a timeout, and 2 for a missing setting. No key was printed.
- **Do the tests catch defects?** I put 19 defects into temporary copies, one at a time, such as following redirects or reporting missing usage as zero. All 19 were caught, and the unchanged copy passed.
- **Secrets:** a pattern search of source, tests, README, `.env.example` and `pyproject.toml` found no matches.

This ticket was finished from an earlier, unverified draft. Its own tests passed, but checking it found five gaps. Each now has a test that failed before the fix:

1. An unknown union tag from the reply was repeated in the error.
2. An unexpected field name from the reply was repeated in the error.
3. A very deeply nested response crashed with `RecursionError` instead of `ModelProviderError`.
4. A list or union as the top-level output type was sent, although strict mode needs an object.
5. The `<resource>` placeholder from the README was accepted as an endpoint.

**Not covered:** the stub copies the documented Azure format, so these tests cannot show that a real deployment behaves the same way. No evaluation cases were added, because this ticket has no prompts or model behavior to judge. The results say nothing about model quality.

## Alternatives and trade-offs

- **New optional dependency, `openai==3.76.1` (Apache-2.0):** the official client, named in the recorded design. It handles connections, proxies and certificates. It brings in several more packages, so it is an extra and is imported only when Azure is selected. A plain HTTP client would be smaller, but the adapter would then own those details.
- **Our own retry loop:** the SDK can retry, but it does not report attempts in our result, and its timeout applies to each attempt. Ours is about 30 lines.
- **Background event loop:** `generate` is an ordinary blocking call, but the request runs on a background thread so it can be cancelled on time, even when data arrives slowly. The cost is one thread per model. Async code must call it from a worker thread.
- **No retries by default:** failures and costs are easier to see. The owner can raise the limit.
- **Only one provider:** nothing here claims to work with others.

## Security, privacy and accessibility

- The key comes only from `VOICE_INTERVIEWER_MODEL_API_KEY`. Tests check that it does not appear in settings output, errors, tracebacks, debug logs or metadata.
- Errors leave out the prompt, the reply and the provider's own message, which could quote the prompt. They keep the HTTP status and a short error code. One exception: a message written in an output type's own validator is shown, so validators must not include values.
- Endpoints must use HTTPS, except on this machine. Redirects are not followed, because they would carry the key to another address.
- Calls to a local address are labelled `azure-loopback`, so stub results cannot pass as real ones.
- There is no user interface, so accessibility does not apply yet.

## Limitations and follow-ups

- The Azure docs did not describe the body of a blocked prompt or the meaning of each error code. The adapter recognizes `content_filter` and `ResponsibleAIPolicyViolation`. A different code would appear as `ModelProviderError`, which is still visible. Check this in the first real run.
- After a timeout the provider may still finish and charge for the request.
- A retried or timed-out call reports usage only from a final response, so V1-08 must not present it as the full cost.
- The fake cannot report token counts yet. V1-08 can add that when it needs it.
- Strict mode's limits of 100 properties and five levels are not checked here; the provider would return an error.
- Only API keys are supported. Entra ID sign-in can be added if the company requires it.

## Owner actions

1. Confirm you are authorized to use the Azure deployment for this project.
2. Follow "Check a real deployment" in the [README](../../voice-interviewer/README.md) and share the output. It contains no key.

## Interview-ready explanation

"I put the model behind one small function with a fake and an Azure adapter, and ran the same contract tests on both. Every failure has its own error, including refusals and cut-off replies, so nothing incomplete passes as an answer. The time limit covers the whole call, retries included, and missing token counts stay missing. I tested it against a local stub, including planted defects. That proves the wiring and error handling, not real Azure behavior or model quality."

## Review questions

1. Are no retries and a 60-second limit the right defaults?
2. Is it right to hide the provider's own error message and show only the status and code?
3. Is a blocking interface acceptable for the text version? Voice may need streaming, which would be a separate decision.

## Approval

Accepted by reviewer agent on 2026-12-23, under the owner's delegation. This is AI review, not user or human approval.
