"""Application settings read from environment variables.

Settings are non-secret configuration. Credentials are never read from this
module or stored in `.env` files committed to the repository.
"""

from collections.abc import Mapping
from dataclasses import dataclass

ENVIRONMENTS = ("local", "test")


class ConfigError(ValueError):
    """Raised when configuration is missing or invalid."""


@dataclass(frozen=True)
class Settings:
    environment: str


def load_settings(environ: Mapping[str, str]) -> Settings:
    environment = environ.get("VOICE_INTERVIEWER_ENV", "local")
    if environment not in ENVIRONMENTS:
        raise ConfigError(
            f"VOICE_INTERVIEWER_ENV must be one of {ENVIRONMENTS}, got {environment!r}"
        )
    return Settings(environment=environment)
