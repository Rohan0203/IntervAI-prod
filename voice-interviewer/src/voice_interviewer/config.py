"""Application settings read from environment variables.

Nothing here reads or creates a file. The model API key is the only credential; it is held
as a `SecretStr`, so printing the settings masks it. Errors name the variable
and never repeat an endpoint or key.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import SecretStr

ENVIRONMENTS = ("local", "test")
MODEL_PROVIDERS = ("azure",)
LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")
API_PATH = "/openai/v1"


class ConfigError(ValueError):
    """Raised when configuration is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    environment: str
    data_folder: Path  # Where the commands keep plans, interviews and drafts.


def load_settings(environ: Mapping[str, str]) -> Settings:
    environment = environ.get("VOICE_INTERVIEWER_ENV", "local")
    if environment not in ENVIRONMENTS:
        raise ConfigError(
            f"VOICE_INTERVIEWER_ENV must be one of {ENVIRONMENTS}, got {environment!r}"
        )
    # Not in the project: a project folder can be synchronized to a cloud service or committed.
    folder = environ.get("VOICE_INTERVIEWER_DATA_FOLDER", "").strip()
    return Settings(environment=environment, data_folder=Path(folder) if folder else Path.home() / ".voice-interviewer")


@dataclass(frozen=True)
class ModelSettings:
    provider: str
    base_url: str
    is_loopback: bool
    deployment: str
    api_key: SecretStr
    timeout_seconds: float  # For a whole call, including retries and the waits between them.
    max_retries: int  # Extra attempts after the first.
    max_completion_tokens: int  # Includes hidden reasoning tokens on reasoning models.
    temperature: float | None  # None means it is not sent; some models reject it.
    reasoning_effort: str | None


def load_model_settings(environ: Mapping[str, str]) -> ModelSettings:
    """Read and validate the model settings. Blank values count as not set."""

    def variable(name: str) -> str:
        return f"VOICE_INTERVIEWER_MODEL_{name}"

    def read(name: str) -> str | None:
        return environ.get(variable(name), "").strip() or None

    def number[N: (int, float)](name: str, convert: Callable[[str], N], low: float, high: float) -> N | None:
        text = read(name)
        if text is None:
            return None
        try:
            value = convert(text)
        except ValueError:
            value = None
        if value is None or not low <= value <= high:  # NaN fails the comparison.
            raise ConfigError(f"{variable(name)} must be a number from {low} to {high}")
        return value

    required = {name: read(name) for name in ("PROVIDER", "ENDPOINT", "DEPLOYMENT", "API_KEY")}
    if missing := [variable(name) for name, value in required.items() if value is None]:
        raise ConfigError(f"missing required settings: {', '.join(missing)}")
    if required["PROVIDER"] not in MODEL_PROVIDERS:
        raise ConfigError(f"{variable('PROVIDER')} must be one of {MODEL_PROVIDERS}, got {required['PROVIDER']!r}")
    # An HTTP client's own error for an invalid header value could repeat the key.
    if not re.fullmatch(r"[!-~]+", required["API_KEY"]):
        raise ConfigError(f"{variable('API_KEY')} must contain only printable ASCII characters and no spaces")
    # Pasted into the wrong setting, the key would be shown and recorded with every call.
    for name in ("ENDPOINT", "DEPLOYMENT"):
        if required["API_KEY"] in required[name]:
            raise ConfigError(f"{variable(name)} contains the API key; put the key only in {variable('API_KEY')}")
    base_url, is_loopback = _parse_endpoint(required["ENDPOINT"], variable("ENDPOINT"))
    reasoning_effort = read("REASONING_EFFORT")
    # The accepted levels differ by model, so the provider checks the exact word.
    if reasoning_effort and not re.fullmatch(r"[a-z]+", reasoning_effort):
        raise ConfigError(f"{variable('REASONING_EFFORT')} must be one lower-case word, such as low")

    return ModelSettings(
        provider=required["PROVIDER"],
        base_url=base_url,
        is_loopback=is_loopback,
        deployment=required["DEPLOYMENT"],
        api_key=SecretStr(required["API_KEY"]),
        timeout_seconds=number("TIMEOUT_SECONDS", float, 0.1, 3600) or 60.0,
        max_retries=number("MAX_RETRIES", int, 0, 10) or 0,
        max_completion_tokens=number("MAX_COMPLETION_TOKENS", int, 1, 1_000_000) or 4096,
        temperature=number("TEMPERATURE", float, 0, 2),
        reasoning_effort=reasoning_effort,
    )


def _parse_endpoint(endpoint: str, variable: str) -> tuple[str, bool]:
    """Return the API base URL and whether it is on this machine."""
    try:
        parts = urlsplit(endpoint)
        host, _ = parts.hostname, parts.port  # Reading the port validates it.
    except ValueError:
        host = None
    # Also catches the <resource> placeholder.
    if not host or not re.fullmatch(r"[a-z0-9._:-]+", host):
        raise ConfigError(f"{variable} must be a full URL, such as https://<resource>.openai.azure.com")
    is_loopback = host in LOOPBACK_HOSTS
    if parts.scheme != "https" and not (parts.scheme == "http" and is_loopback):
        raise ConfigError(f"{variable} must use https; http is allowed only for this machine")
    if "@" in parts.netloc or parts.query or parts.fragment:
        raise ConfigError(f"{variable} must not contain a user name, password, query or fragment")
    path = parts.path.rstrip("/") or API_PATH
    if not path.endswith(API_PATH):
        raise ConfigError(f"{variable} must be the resource address alone or end with {API_PATH}")
    return f"{parts.scheme}://{parts.netloc}{path}", is_loopback
