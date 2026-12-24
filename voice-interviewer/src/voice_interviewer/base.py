"""Shared rules and vocabulary for the domain models in `plan` and `session`.

Load JSON with `Model.model_validate_json(data)` and write it with
`model_dump_json()`. Invalid input raises pydantic's `ValidationError`, whose
text names the field and problem without the value. Its `errors()` method does
include values, so call it with `include_input=False` before logging.
"""

from collections.abc import Iterable, Mapping
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, StringConstraints

MODES = ("screening", "client_prep", "resume_practice")
SPEAKERS = ("interviewer", "candidate")
# What the interviewer decides about a competency after an answer.
ACTIONS = ("record_evidence", "follow_up", "clarify", "no_evidence")

# Short and free of spaces, so naming an id in an error cannot leak a conversation.
Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._-]{1,64}$")]
# Not stripped: quotes must match their source exactly.
Text = Annotated[str, StringConstraints(pattern=r"\S")]


class DomainModel(BaseModel):
    """Immutable and strict. Fields have no defaults, so an omission is an error, not a silent "none"."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        strict=True,
        revalidate_instances="always",
        hide_input_in_errors=True,
    )

    def model_copy(self, *, update: Mapping[str, Any] | None = None, deep: bool = False) -> Self:
        """Copy with changes and validate the result. Pydantic's own version skips validation."""
        return type(self).model_validate({**dict(self), **(update or {})})

    def copy(self, **_: Any) -> Self:
        """Pydantic's old name for `model_copy`. It skips validation, so it is refused."""
        raise TypeError("copy() would skip validation; use model_copy()")


def duplicates(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    repeated = []
    for value in values:
        if value in seen and value not in repeated:
            repeated.append(value)
        seen.add(value)
    return repeated


def raise_problems(problems: list[str]) -> None:
    if problems:
        raise ValueError("; ".join(problems))
