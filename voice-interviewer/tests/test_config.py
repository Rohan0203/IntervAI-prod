from dataclasses import asdict
from pathlib import Path

import pytest

from voice_interviewer.config import ConfigError, load_model_settings, load_settings


def test_defaults_to_local_without_any_environment_variables():
    assert load_settings({}).environment == "local"


def test_reads_environment_from_variable():
    assert load_settings({"VOICE_INTERVIEWER_ENV": "test"}).environment == "test"


def test_rejects_unknown_environment_instead_of_falling_back():
    with pytest.raises(ConfigError, match="VOICE_INTERVIEWER_ENV"):
        load_settings({"VOICE_INTERVIEWER_ENV": "prod"})


def test_data_is_kept_in_the_home_folder_unless_set():
    assert load_settings({}).data_folder == Path.home() / ".voice-interviewer"
    assert load_settings({"VOICE_INTERVIEWER_DATA_FOLDER": "C:/some folder"}).data_folder == Path("C:/some folder")


AZURE = {
    "VOICE_INTERVIEWER_MODEL_PROVIDER": "azure",
    "VOICE_INTERVIEWER_MODEL_ENDPOINT": "https://synthetic.openai.azure.com",
    "VOICE_INTERVIEWER_MODEL_DEPLOYMENT": "synthetic-deployment",
    "VOICE_INTERVIEWER_MODEL_API_KEY": "synthetic-key-123",
}


def with_setting(name, value):
    return AZURE | {f"VOICE_INTERVIEWER_MODEL_{name}": value}


@pytest.mark.parametrize("name", ["DEPLOYMENT", "ENDPOINT"])
def test_a_key_in_the_wrong_setting_is_refused_without_repeating_it(name):
    with pytest.raises(ConfigError, match=f"{name} contains the API key") as raised:
        load_model_settings(with_setting(name, "https://synthetic-key-123.example"))
    assert "synthetic-key-123" not in str(raised.value)


def test_model_settings_defaults():
    settings = load_model_settings(AZURE)

    assert (settings.provider, settings.deployment) == ("azure", "synthetic-deployment")
    assert settings.base_url == "https://synthetic.openai.azure.com/openai/v1"
    assert settings.timeout_seconds == 60
    assert settings.max_retries == 0
    assert settings.max_completion_tokens == 4096
    assert settings.temperature is None
    assert settings.reasoning_effort is None


def test_model_settings_read_every_variable():
    settings = load_model_settings(
        AZURE
        | with_setting("TIMEOUT_SECONDS", "12.5")
        | with_setting("MAX_RETRIES", "2")
        | with_setting("MAX_COMPLETION_TOKENS", "500")
        | with_setting("TEMPERATURE", "0")
        | with_setting("REASONING_EFFORT", "low")
    )

    assert (settings.timeout_seconds, settings.max_retries, settings.max_completion_tokens) == (12.5, 2, 500)
    assert (settings.temperature, settings.reasoning_effort) == (0.0, "low")


@pytest.mark.parametrize("name", ["PROVIDER", "ENDPOINT", "DEPLOYMENT", "API_KEY"])
@pytest.mark.parametrize("blank", [False, True])
def test_missing_model_setting_is_named(name, blank):
    environ = with_setting(name, "  ")
    if not blank:
        del environ[f"VOICE_INTERVIEWER_MODEL_{name}"]

    with pytest.raises(ConfigError, match=f"VOICE_INTERVIEWER_MODEL_{name}"):
        load_model_settings(environ)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PROVIDER", "openai"),
        ("PROVIDER", "fake"),
        ("TIMEOUT_SECONDS", "0"),
        ("TIMEOUT_SECONDS", "nan"),
        ("TIMEOUT_SECONDS", "inf"),
        ("TIMEOUT_SECONDS", "soon"),
        ("MAX_RETRIES", "-1"),
        ("MAX_RETRIES", "11"),
        ("MAX_RETRIES", "1.5"),
        ("MAX_COMPLETION_TOKENS", "0"),
        ("TEMPERATURE", "2.1"),
        ("TEMPERATURE", "nan"),
        ("REASONING_EFFORT", "very high"),
        ("API_KEY", "synthetic key"),
        ("API_KEY", "synthetic\nkey"),
        ("API_KEY", "synthetic-k\u00e9y"),
    ],
)
def test_invalid_model_setting_is_named(name, value):
    with pytest.raises(ConfigError, match=f"VOICE_INTERVIEWER_MODEL_{name}"):
        load_model_settings(with_setting(name, value))


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://synthetic.openai.azure.com",
        "http://127.0.0.1.example.com",
        "http://localhost.example.com",
        "http://127.0.0.1@example.com",
        "synthetic.openai.azure.com",
        "https://",
        "https://user:hunter2@synthetic.openai.azure.com",
        "https://synthetic.openai.azure.com/openai/deployments/x/chat/completions",
        "https://synthetic.openai.azure.com/openai/v1?api-version=preview",
        "https://synthetic.openai.azure.com/#part",
        "https://synthetic.openai.azure.com:port",
        "https://[synthetic",
        "https://<synthetic>.openai.azure.com",
        "https://synthetic example.com",
    ],
)
def test_unsafe_or_unusable_endpoint_is_rejected_without_repeating_it(endpoint):
    with pytest.raises(ConfigError, match="VOICE_INTERVIEWER_MODEL_ENDPOINT") as caught:
        load_model_settings(with_setting("ENDPOINT", endpoint))

    assert "hunter2" not in str(caught.value)
    assert "synthetic" not in str(caught.value)


@pytest.mark.parametrize(
    ("endpoint", "base_url", "is_loopback"),
    [
        ("https://synthetic.openai.azure.com/", "https://synthetic.openai.azure.com/openai/v1", False),
        ("https://synthetic.openai.azure.com/openai/v1/", "https://synthetic.openai.azure.com/openai/v1", False),
        ("https://gateway.example.com/team/openai/v1", "https://gateway.example.com/team/openai/v1", False),
        ("http://127.0.0.1:8080", "http://127.0.0.1:8080/openai/v1", True),
        ("http://localhost:8080", "http://localhost:8080/openai/v1", True),
        ("http://[::1]:8080", "http://[::1]:8080/openai/v1", True),
    ],
)
def test_accepted_endpoints(endpoint, base_url, is_loopback):
    settings = load_model_settings(with_setting("ENDPOINT", endpoint))

    assert (settings.base_url, settings.is_loopback) == (base_url, is_loopback)


def test_api_key_is_masked_in_settings_and_errors():
    settings = load_model_settings(AZURE)
    assert settings.api_key.get_secret_value() == "synthetic-key-123"
    assert "synthetic-key-123" not in f"{settings!r} {settings} {asdict(settings)}"

    with pytest.raises(ConfigError) as caught:
        load_model_settings(with_setting("API_KEY", "synthetic key-123"))
    assert "key-123" not in str(caught.value)
