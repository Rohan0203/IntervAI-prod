import pytest

from voice_interviewer.config import ConfigError, load_settings


def test_defaults_to_local_without_any_environment_variables():
    assert load_settings({}).environment == "local"


def test_reads_environment_from_variable():
    assert load_settings({"VOICE_INTERVIEWER_ENV": "test"}).environment == "test"


def test_rejects_unknown_environment_instead_of_falling_back():
    with pytest.raises(ConfigError, match="VOICE_INTERVIEWER_ENV"):
        load_settings({"VOICE_INTERVIEWER_ENV": "prod"})
