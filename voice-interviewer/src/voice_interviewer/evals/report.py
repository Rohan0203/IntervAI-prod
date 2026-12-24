"""The figures of an evaluation run: how many cases passed, how sure that is, and what the model calls did.

They are saved in the run's JSON report, and `load_report` reads back only what
`compare` and `viewer` need. That leaves out the reasons, which can quote what
was said, and any text added with `--include-text`.
"""

import json
import math
import platform
import subprocess
from collections.abc import Iterable, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from voice_interviewer.base import DomainModel
from voice_interviewer.config import ModelSettings
from voice_interviewer.evals.dataset import Dataset
from voice_interviewer.metrics import CallSummary, CaseCall, describe_calls, summarize_calls
from voice_interviewer.model.interface import describe_problems

# Written out one by one, so that a new setting is not recorded by accident. The endpoint and key never are.
_SETTINGS = ("timeout_seconds", "max_retries", "max_completion_tokens", "temperature", "reasoning_effort")
_SMALL = 30  # Judged cases below which a pass rate is only a first impression.

Replies = Literal["model", "local_endpoint", "scripted_fake", "not_recorded"]
REPLIES: dict[Replies, str] = {
    "model": "a configured model",
    "local_endpoint": "AN ENDPOINT ON THIS MACHINE, which may be a test stub. NOT A CLOUD MODEL",
    "scripted_fake": "A SCRIPTED FAKE. This says nothing about a model",
    "not_recorded": "NOT KNOWN, because no model call was recorded",
}


class ReportError(ValueError):
    """Raised when a saved report cannot be read or has no metrics."""


class Outcomes(DomainModel):
    """How cases came out. An error is never counted as right or wrong.

    `pass_rate` is passed / judged, where judged = passed + failed. It is the
    accuracy of a model only if a model gave the replies. `low` and `high` are
    its 95% Wilson interval. All three are None if no case could be judged.
    """

    cases: int
    passed: int
    failed: int
    errors: int
    judged: int
    pass_rate: float | None
    low: float | None
    high: float | None


class RunMetrics(DomainModel):
    replies: Replies
    outcomes: Outcomes
    behaviors: dict[str, Outcomes]
    stages: dict[str, dict[str, int]]  # Empty if the dataset tests one stage only.
    calls: CallSummary | None  # None if calls were not recorded, which is not the same as none.
    calls_by_stage: dict[str, CallSummary]


def measure(
    results: Iterable[tuple[str, str]],
    calls: Sequence[CaseCall] | None,
    *,
    scripted: bool = False,
    stages: dict[str, dict[str, int]] | None = None,
) -> RunMetrics:
    """`results` has the behavior and outcome of each case. `scripted` says that the fake was chosen, even if unused."""
    results = tuple(results)
    providers = {call.metadata.provider for call in calls or ()}
    if scripted or "fake" in providers:
        replies = "scripted_fake"
    elif not providers:
        replies = "not_recorded"
    else:
        replies = "local_endpoint" if "azure-loopback" in providers else "model"
    behaviors = dict.fromkeys(behavior for behavior, _ in results)
    return RunMetrics(
        replies=replies,
        outcomes=_outcomes([outcome for _, outcome in results]),
        behaviors={name: _outcomes([outcome for behavior, outcome in results if behavior == name]) for name in behaviors},
        stages=stages or {},
        calls=None if calls is None else summarize_calls(calls),
        calls_by_stage={
            stage: summarize_calls(call for call in calls or () if call.stage == stage)
            for stage in dict.fromkeys(call.stage for call in calls or ())
        },
    )


def _outcomes(outcomes: list[str]) -> Outcomes:
    passed, failed = outcomes.count("pass"), outcomes.count("fail")
    low, high = wilson_interval(passed, passed + failed)
    return Outcomes(
        cases=len(outcomes),
        passed=passed,
        failed=failed,
        errors=outcomes.count("error"),
        judged=passed + failed,
        pass_rate=passed / (passed + failed) if passed + failed else None,
        low=low,
        high=high,
    )


def wilson_interval(passed: int, judged: int) -> tuple[float | None, float | None]:
    """A 95% interval for a proportion that also works for few cases, and for all or none passed."""
    if not judged:
        return None, None
    z = 1.959964
    rate, scale = passed / judged, 1 + z**2 / judged
    middle = (rate + z**2 / (2 * judged)) / scale
    margin = z / scale * math.sqrt(rate * (1 - rate) / judged + z**2 / (4 * judged**2))
    return max(0.0, middle - margin), min(1.0, middle + margin)


def describe_metrics(metrics: RunMetrics) -> list[str]:
    """The figures as lines of text. A line with `!` is a warning."""
    all_cases, real = metrics.outcomes, metrics.replies == "model"
    lines = [
        f"METRICS. Replies came from: {REPLIES[metrics.replies]}.",
        f"sample size: {all_cases.cases} cases: {all_cases.passed} pass, {all_cases.failed} fail, {all_cases.errors} error",
        f"{'accuracy' if real else 'checks passed, not an accuracy'}: {describe_rate(all_cases, real)}",
    ]
    lines += [f"! {warning}" for warning in outcome_warnings(all_cases, real)]
    lines += [f"  {behavior}: {describe_rate(item, real)}" for behavior, item in metrics.behaviors.items()]
    if metrics.calls is None:
        return [*lines, "model calls: not recorded for this subject"]
    lines += describe_calls(metrics.calls)
    if len(metrics.calls_by_stage) > 1:
        for stage, summary in metrics.calls_by_stage.items():
            lines += [f"  {stage}, {line}" for line in describe_calls(summary)[: 4 if summary.failed else 2]]
    return lines


def describe_rate(outcomes: Outcomes, real: bool) -> str:
    """The rate and its denominator. A percentage and interval are given only for replies of a real model."""
    text = f"{outcomes.passed} of {outcomes.judged} judged cases"
    if real and outcomes.pass_rate is not None:
        text += f" = {outcomes.pass_rate:.0%} (95% interval {outcomes.low:.0%} to {outcomes.high:.0%})"
    return text + (f", errors not counted: {outcomes.errors}" if outcomes.errors else "")


def outcome_warnings(outcomes: Outcomes, real: bool) -> list[str]:
    found = []
    if real and outcomes.judged < _SMALL:
        found.append(f"Small sample: {outcomes.judged} judged cases. The true rate can be anywhere in the interval, or outside it.")
    if outcomes.errors:
        found.append(f"{outcomes.errors} of {outcomes.cases} cases ended in an error, so the rate leaves them out.")
    return found


# What a run was made with


def run_metadata(
    dataset: Dataset, subject_name: str, prompt_versions: dict[str, str], settings: ModelSettings | None
) -> dict[str, Any]:
    """Call this when the run starts, because the code could change during it. The caller adds `finished_at`."""
    return {
        "run_id": uuid4().hex,  # Two runs can have the same figures and times.
        "dataset": dataset.name,
        "dataset_version": dataset.version,
        "dataset_hash": dataset.content_hash,
        "dataset_split": dataset.split,
        "cases": len(dataset.cases),
        "subject": subject_name,
        "prompt_versions": prompt_versions,
        "model_settings": {name: getattr(settings, name) for name in _SETTINGS} if settings else None,
        "app_version": version("voice-interviewer"),
        **code_version(Path(__file__).parent),
        "python_version": platform.python_version(),
        "started_at": now(),
    }


def code_version(folder: Path) -> dict[str, str | bool | None]:
    """The git commit of the code, and whether anything differs from it. Both are None if that is not known."""

    def git(*args: str) -> str:
        command = ["git", "--no-optional-locks", *args]
        return subprocess.run(
            command, cwd=folder, capture_output=True, text=True, encoding="utf-8", timeout=20, check=True
        ).stdout.strip()

    try:
        # An installed copy can lie inside a repository without being part of it.
        if not git("ls-files", "."):
            return {"commit": None, "uncommitted_changes": None}
        return {"commit": git("rev-parse", "HEAD"), "uncommitted_changes": bool(git("status", "--porcelain"))}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {"commit": None, "uncommitted_changes": None}


def describe_code(commit: str | None, uncommitted_changes: bool | None) -> str:
    if commit is None:
        return "commit not known"
    return commit[:12] + (" WITH UNCOMMITTED CHANGES" if uncommitted_changes else "")


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# Saved reports


def write_report(path: Path, report: Any, **extra: Any) -> None:
    """Save a report dataclass as JSON. Raises `OSError`."""
    saved = asdict(report) | extra
    path.write_text(json.dumps(saved, indent=2, default=lambda model: model.model_dump(mode="json")), encoding="utf-8")


class _Part(BaseModel):
    """A part of a saved report. Fields that are not named here are not read."""

    model_config = ConfigDict(frozen=True, extra="ignore", strict=True, hide_input_in_errors=True)


class SavedMetadata(_Part):
    run_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")] | None = None  # None in a report from before this was recorded. The same goes for the hash.
    dataset: str
    dataset_version: int
    dataset_hash: str | None = None
    dataset_split: str
    subject: str
    prompt_versions: dict[str, str]
    model_settings: dict[Literal[_SETTINGS], int | float | str | None] | None
    app_version: str
    commit: str | None
    uncommitted_changes: bool | None
    python_version: str
    started_at: str
    finished_at: str


class SavedCase(_Part):
    case_id: str
    behavior: str
    outcome: Literal["pass", "fail", "error"]


class SavedReport(_Part):
    metadata: SavedMetadata
    metrics: RunMetrics
    results: tuple[SavedCase, ...]


def load_report(path: Path) -> SavedReport:
    """Read the content-free part of a report. Raises `ReportError`."""
    try:
        return SavedReport.model_validate_json(path.read_bytes())
    except OSError as error:
        raise ReportError(f"cannot read report {path}: {error}") from error
    except ValidationError as error:
        raise ReportError(
            f"{path} is not a report with metrics, so make it again with this version: {describe_problems(error)}"
        ) from None
