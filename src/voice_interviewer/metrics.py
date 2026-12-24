"""How model calls went: failures, waiting time and tokens. Nothing here holds what was sent or said.

    summary = summarize_calls(record.calls)      # the calls of one interview
    print("\n".join(describe_calls(summary)))

A missing token count stays missing. It is counted, and never added as zero.
"""

import math
from collections import Counter
from collections.abc import Iterable, Sequence
from typing import Protocol

from voice_interviewer.base import DomainModel
from voice_interviewer.model.interface import CallMetadata

# With fewer values than this, the 95th percentile is simply the largest one.
P95_NEEDS = 20


class Call(Protocol):
    """What is needed of a call. `record.CallRecord` and `CaseCall` both have it."""

    @property
    def prompt_version(self) -> str: ...
    @property
    def error(self) -> str | None: ...
    @property
    def metadata(self) -> CallMetadata: ...


class CaseCall(DomainModel):
    """One model call of an evaluation case. `error` is the type of the error, also if a check refused the reply."""

    stage: str  # plan, interview or draft.
    prompt_version: str
    error: str | None
    metadata: CallMetadata


class Latency(DomainModel):
    """Seconds for whole calls, including retries. Each percentile is a value that was measured (nearest rank)."""

    sample_size: int
    p50: float | None
    p95: float | None


class TokenCount(DomainModel):
    total: int | None  # Of the calls that reported it. None if none did.
    calls_not_reported: int


class CallSummary(DomainModel):
    calls: int
    failed: int
    attempts: int
    retries: int  # Attempts after the first of each call.
    latency: Latency  # Of the calls that gave a usable result.
    failed_latency: Latency
    tokens: dict[str, TokenCount]  # Cached tokens are part of input, and reasoning tokens part of output.
    errors: dict[str, int]
    models: dict[str, int]  # "provider / deployment", and its calls.
    reported_models: dict[str, int]  # What the provider said it ran.
    model_not_reported: int
    prompt_versions: dict[str, int]


def summarize_calls(calls: Iterable[Call]) -> CallSummary:
    calls = tuple(calls)
    details = [call.metadata for call in calls]
    attempts = sum(item.attempts for item in details)
    reported = [item.reported_model for item in details if item.reported_model is not None]
    return CallSummary(
        calls=len(calls),
        failed=sum(call.error is not None for call in calls),
        attempts=attempts,
        retries=attempts - sum(item.attempts > 0 for item in details),
        latency=_latency([call.metadata.latency_seconds for call in calls if call.error is None]),
        failed_latency=_latency([call.metadata.latency_seconds for call in calls if call.error is not None]),
        tokens={
            kind: _tokens([getattr(item.usage, f"{kind}_tokens") for item in details])
            for kind in ("input", "output", "cached", "reasoning")
        },
        errors=_count(call.error for call in calls if call.error is not None),
        models=_count(f"{item.provider} / {item.deployment}" for item in details),
        reported_models=_count(reported),
        model_not_reported=len(calls) - len(reported),
        prompt_versions=_count(call.prompt_version for call in calls),
    )


def percentile(values: Sequence[float], percent: int) -> float | None:
    """The smallest value that at least this percentage of the values do not exceed. None if there are no values."""
    if not values:
        return None
    return sorted(values)[max(1, math.ceil(len(values) * percent / 100)) - 1]


def _latency(seconds: list[float]) -> Latency:
    return Latency(sample_size=len(seconds), p50=percentile(seconds, 50), p95=percentile(seconds, 95))


def _tokens(counts: list[int | None]) -> TokenCount:
    known = [count for count in counts if count is not None]
    return TokenCount(total=sum(known) if known else None, calls_not_reported=len(counts) - len(known))


def _count(names: Iterable[str]) -> dict[str, int]:
    return dict(sorted(Counter(names).items()))


def describe_calls(summary: CallSummary) -> list[str]:
    """The summary as lines of text. It says how many values each figure rests on."""
    if not summary.calls:
        return ["model calls: none"]
    lines = [
        f"model calls: {summary.calls}, {summary.failed} failed; {summary.attempts} attempts, {summary.retries} retries",
        f"latency of usable calls: {describe_latency(summary.latency)}",
    ]
    if summary.failed:
        errors = ", ".join(f"{name} {count}" for name, count in summary.errors.items())
        lines += [f"latency of failed calls: {describe_latency(summary.failed_latency)}", f"call errors: {errors}"]
    lines.append("tokens: " + "; ".join(f"{kind} {describe_tokens(count)}" for kind, count in summary.tokens.items()))
    for title, counts, missing in (
        ("model", summary.models, 0),
        ("reported by the provider", summary.reported_models, summary.model_not_reported),
        ("prompts", summary.prompt_versions, 0),
    ):
        names = [f"{name} (calls: {count})" for name, count in counts.items()]
        lines.append(f"{title}: {', '.join([*names, *([f'not reported (calls: {missing})'] if missing else [])])}")
    return lines


def describe_latency(latency: Latency) -> str:
    if not latency.sample_size:
        return "none"
    few = ", so p95 is the slowest call" if latency.sample_size < P95_NEEDS else ""
    return f"p50 {latency.p50:.2f} s, p95 {latency.p95:.2f} s (n={latency.sample_size}{few})"


def describe_tokens(count: TokenCount) -> str:
    if count.total is None:
        return "not reported"
    return f"{count.total}" + (f" (calls that did not report it: {count.calls_not_reported})" if count.calls_not_reported else "")
