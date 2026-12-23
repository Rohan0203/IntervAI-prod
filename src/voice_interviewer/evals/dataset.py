"""Versioned synthetic evaluation dataset: format and validation.

A case is an interview excerpt for one competency. The subject under test
decides the interviewer's next action and which candidate turns support
evidence. `load_dataset` validates the whole file and reports every problem.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MODES = ("screening", "client_prep", "resume_practice")
BEHAVIORS = ("clear_answer", "vague_answer", "ambiguity", "correction", "missing_evidence")
ACTIONS = ("record_evidence", "follow_up", "clarify", "no_evidence")
SPEAKERS = ("interviewer", "candidate")
# A held-out dataset is a separate file whose cases nobody building the system has seen.
SPLITS = ("development", "held_out")


class DatasetError(ValueError):
    """Raised when a dataset cannot be read or is invalid."""


@dataclass(frozen=True)
class Turn:
    id: str
    speaker: str
    text: str


@dataclass(frozen=True)
class CaseInput:
    """What the subject under test receives. It never includes expectations."""

    mode: str
    competency: str
    turns: tuple[Turn, ...]


@dataclass(frozen=True)
class Expected:
    next_action: str
    evidence_turns: tuple[str, ...]


@dataclass(frozen=True)
class Case:
    id: str
    behavior: str
    notes: str
    input: CaseInput
    expected: Expected


@dataclass(frozen=True)
class Dataset:
    name: str
    version: int
    split: str
    cases: tuple[Case, ...]


def load_dataset(path: Path | str) -> Dataset:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        raise DatasetError(f"cannot read dataset {path}: {error}") from error

    problems: list[str] = []
    dataset = _parse_dataset(raw, problems)
    if problems:
        raise DatasetError(f"invalid dataset {path}:\n- " + "\n- ".join(problems))
    return dataset


def _parse_dataset(raw: Any, problems: list[str]) -> Dataset:
    if not isinstance(raw, dict):
        problems.append("dataset must be an object")
        return Dataset("", 0, "", ())
    name = read_field(raw, "name", str, "dataset", problems)
    version = read_field(raw, "version", int, "dataset", problems)
    if isinstance(version, int) and version < 1:
        problems.append("dataset: version must be at least 1")
    split = read_choice(raw, "split", SPLITS, "dataset", problems)
    raw_cases = read_field(raw, "cases", list, "dataset", problems) or []
    if not raw_cases:
        problems.append("dataset: cases must not be empty")

    cases = []
    seen: set[str] = set()
    for index, raw_case in enumerate(raw_cases):
        case = _parse_case(raw_case, f"case[{index}]", problems)
        if case is None:
            continue
        if case.id in seen:
            problems.append(f"duplicate case id {case.id!r}")
        seen.add(case.id)
        cases.append(case)
    return Dataset(name or "", version or 0, split or "", tuple(cases))


def _parse_case(raw: Any, where: str, problems: list[str]) -> Case | None:
    if not isinstance(raw, dict):
        problems.append(f"{where}: must be an object")
        return None
    case_id = read_field(raw, "id", str, where, problems)
    where = f"case {case_id!r}" if case_id else where
    behavior = read_choice(raw, "behavior", BEHAVIORS, where, problems)
    notes = read_field(raw, "notes", str, where, problems)
    raw_input = read_field(raw, "input", dict, where, problems) or {}
    raw_expected = read_field(raw, "expected", dict, where, problems) or {}

    mode = read_choice(raw_input, "mode", MODES, where, problems)
    competency = read_field(raw_input, "competency", str, where, problems)
    turns = _parse_turns(read_field(raw_input, "turns", list, where, problems) or [], where, problems)

    action = read_choice(raw_expected, "next_action", ACTIONS, where, problems)
    evidence = read_field(raw_expected, "evidence_turns", list, where, problems) or []
    check_evidence(action, evidence, turns, where, problems)

    return Case(
        id=case_id or "",
        behavior=behavior or "",
        notes=notes or "",
        input=CaseInput(mode or "", competency or "", turns),
        expected=Expected(action or "", tuple(str(turn_id) for turn_id in evidence)),
    )


def check_evidence(
    action: str | None, evidence: list, turns: tuple[Turn, ...], where: str, problems: list[str]
) -> None:
    """Report evidence that is malformed, not said by the candidate, or inconsistent with the action."""
    candidate_turns = {turn.id for turn in turns if turn.speaker == "candidate"}
    seen: set[str] = set()
    for turn_id in evidence:
        if not isinstance(turn_id, str):
            problems.append(f"{where}: evidence turn {turn_id!r} must be a turn id string")
            continue
        if turn_id not in candidate_turns:
            problems.append(f"{where}: evidence turn {turn_id!r} is not a candidate turn")
        if turn_id in seen:
            problems.append(f"{where}: duplicate evidence turn {turn_id!r}")
        seen.add(turn_id)
    if action == "record_evidence" and not evidence:
        problems.append(f"{where}: record_evidence requires evidence turns")
    if action and action != "record_evidence" and evidence:
        problems.append(f"{where}: {action} must not cite evidence turns")


def _parse_turns(raw_turns: list, where: str, problems: list[str]) -> tuple[Turn, ...]:
    if not raw_turns:
        problems.append(f"{where}: turns must not be empty")
    turns = []
    for index, raw in enumerate(raw_turns):
        turn_where = f"{where} turn[{index}]"
        if not isinstance(raw, dict):
            problems.append(f"{turn_where}: must be an object")
            continue
        turn_id = read_field(raw, "id", str, turn_where, problems)
        speaker = read_choice(raw, "speaker", SPEAKERS, turn_where, problems)
        text = read_field(raw, "text", str, turn_where, problems)
        if turn_id in {turn.id for turn in turns}:
            problems.append(f"{where}: duplicate turn id {turn_id!r}")
        turns.append(Turn(turn_id or "", speaker or "", text or ""))
    return tuple(turns)


def read_field(raw: dict, key: str, kind: type, where: str, problems: list[str]) -> Any:
    value = raw.get(key)
    if value is None:
        problems.append(f"{where}: missing {key!r}")
        return None
    if not isinstance(value, kind) or isinstance(value, bool) and kind is int:
        problems.append(f"{where}: {key!r} must be {kind.__name__}")
        return None
    if kind is str and not value.strip():
        problems.append(f"{where}: {key!r} must not be empty")
        return None
    return value


def read_choice(raw: dict, key: str, options: tuple[str, ...], where: str, problems: list[str]) -> str | None:
    value = read_field(raw, key, str, where, problems)
    if value is not None and value not in options:
        problems.append(f"{where}: {key!r} must be one of {options}, got {value!r}")
        return None
    return value
