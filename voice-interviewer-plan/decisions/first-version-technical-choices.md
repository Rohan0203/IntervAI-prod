# First version: technical choices and source facts

Recorded 2026-12-23 by the orchestrator under the owner's delegation. Facts come from public docs read that day; nothing was tested against a live service. Correct this file if a ticket finds otherwise.

## Model adapter (V1-03)

**Choice:** a small text-generation interface with a fake, plus one Azure adapter using the official `openai` SDK as an optional extra (`[azure]`). The owner supplies configuration and runs all live calls. Tests point the adapter at a local stub server; nothing here calls Azure.

- Base URL: `https://<resource>.openai.azure.com/openai/v1/`. No `api-version` needed. The deployment name goes in the body as `model`. [Lifecycle](https://learn.microsoft.com/en-us/azure/ai-foundry/openai/api-version-lifecycle)
- API key header is `api-key`. Entra ID also works, but the docs disagree on the token scope, so start with the key only, read from an environment variable and never logged.
- Structured output: `response_format` = `{"type": "json_schema", "json_schema": {"name", "strict": true, "schema"}}`. Every field must be in `required`; every object needs `additionalProperties: false`; optional means a null union. Length, pattern, range and item-count keywords are unsupported, so validate those in code. Limits: 100 properties, five nesting levels. [Structured outputs](https://learn.microsoft.com/en-us/azure/ai-foundry/openai/how-to/structured-outputs)
- Most reasoning models reject `temperature`, `top_p` and `max_tokens`. Use `max_completion_tokens`; make `temperature` and `reasoning_effort` optional settings, sent only when set. [Reasoning](https://learn.microsoft.com/en-us/azure/ai-foundry/openai/how-to/reasoning)
- Handle `finish_reason` of `length` and `content_filter`, a non-null `message.refusal`, and invalid JSON as distinct visible errors.
- Usage: `prompt_tokens`, `completion_tokens`, `prompt_tokens_details.cached_tokens`, `completion_tokens_details.reasoning_tokens`. Any may be missing; record missing, not zero.
- 429 responses document `retry-after-ms`. The SDK retries twice by default; set retries and timeout explicitly and make retries visible in metrics. Per-code error meanings and the blocked-prompt body were not found in the docs.

## Metrics viewer (V1-08)

**Choice:** the app saves its own JSON run report when a run is started with `--report`. Its metrics are content-free and do not depend on MLflow. MLflow is an optional extra (`[metrics]`) used as the local viewer to compare runs.

- Latest version seen: 3.19.0, Python 3.11 or later, Apache licence. `mlflow-skinny` has no UI. Install size was not found; measure it.
- **Usage telemetry is on by default.** Set `MLFLOW_DISABLE_TELEMETRY=true` before importing MLflow and before starting its server. [Usage tracking](https://mlflow.org/docs/latest/community/usage-tracking/)
- Local store: SQLite (`sqlite:///mlflow.db`); the file store is legacy. `mlflow server` serves the UI on `http://127.0.0.1:5000`, local only by default. [Backend store](https://mlflow.org/docs/latest/self-hosting/architecture/backend-store/)
- No Windows notes were found. This project path contains spaces, so test the SQLite URI and artifact path here. Git-ignore all local stores.
