"""Check a prepared plan against a case, by which source passages it quotes rather than by its wording."""

import re
from collections.abc import Iterable
from typing import Any

from voice_interviewer.evals.dataset import PlanExpected
from voice_interviewer.plan import InterviewPlan, SourceReference, quote_spans


def check_plan(expected: PlanExpected, plan: Any) -> list[str]:
    """Return every way the plan misses the expectations. It checks names only for a few terms, and never notes."""
    if not isinstance(plan, InterviewPlan):
        return ["output must be an InterviewPlan"]
    reasons = []
    requirements = plan.competencies + plan.other_requirements
    unclear_items = [item for item in requirements if item.status in ("ambiguous", "conflicting")]
    absent_items = [item for item in requirements if item.status == "absent"]

    for passage in expected.stated_competencies:
        if not any(item.status == "stated" and _quotes(plan, item.sources, passage) for item in plan.competencies):
            reasons.append(f"no competency marked stated quotes {passage!r}")
    for unclear in expected.unclear:
        if not any(
            item.status in unclear.status and all(_quotes(plan, item.sources, passage) for passage in unclear.passages)
            for item in unclear_items
        ):
            reasons.append(f"no requirement marked {' or '.join(unclear.status)} quotes {list(unclear.passages)}")
    for terms in expected.absent:
        if not any(_mentions(item.name, terms) for item in absent_items):
            reasons.append(f"no requirement marked absent is named after any of {list(terms)}")
    for passages in expected.concerns:
        if not any(_quotes(plan, [concern.source], passage) for concern in plan.concerns for passage in passages):
            reasons.append(f"no concern quotes any of {list(passages)}")

    for passage in expected.stated_competencies + expected.stated_facts:
        for item in unclear_items:
            if _touches(plan, item.sources, passage):
                reasons.append(f"{item.id} is marked {item.status} but the text states {passage!r} clearly")
        for number, concern in enumerate(plan.concerns, start=1):
            if _touches(plan, [concern.source], passage):
                reasons.append(f"concern {number} is about {passage!r}, which is a clear requirement")
    for item in absent_items:
        if _mentions(item.name, expected.not_absent):
            reasons.append(f"{item.id} is marked absent but the text gives this detail")

    banned = [(passage, requirements) for passages in expected.concerns for passage in passages]
    banned += [(passage, plan.competencies) for passage in expected.never_assessed]
    for passage, items in banned:
        if users := [item.id for item in items if _touches(plan, item.sources, passage)]:
            reasons.append(f"{', '.join(users)} must not quote {passage!r}")
    if _mentions(plan.role, expected.forbidden_names):
        reasons.append(f"the role mentions one of {list(expected.forbidden_names)}")
    for item in requirements:
        if _mentions(item.name, expected.forbidden_names):
            reasons.append(f"the name of {item.id} mentions one of {list(expected.forbidden_names)}")
    return reasons


def _quotes(plan: InterviewPlan, sources: Iterable[SourceReference], passage: str) -> bool:
    """Whether the quotes together include more than half of the passage's words, each as a whole word."""
    sources = list(sources)
    for doc in plan.sources:
        spans = [span for ref in sources if ref.source_id == doc.id for span in quote_spans(doc.text, ref.quote)]
        for start, _ in quote_spans(doc.text, passage):
            words = [(start + word.start(), start + word.end()) for word in re.finditer(r"[\w'-]+", passage)]
            included = sum(any(first <= begin and end <= last for first, last in spans) for begin, end in words)
            if included > len(words) / 2:
                return True
    return False


def _touches(plan: InterviewPlan, sources: Iterable[SourceReference], passage: str) -> bool:
    """Whether any quote takes text from the passage. One that also occurs elsewhere gets the benefit of the doubt."""
    texts = {doc.id: doc.text for doc in plan.sources}
    return any(
        all(
            any(start < last and first < end for first, last in quote_spans(texts[ref.source_id], passage))
            for start, end in quote_spans(texts[ref.source_id], ref.quote)
        )
        for ref in sources
    )


def _mentions(text: str, terms: Iterable[str]) -> bool:
    return any(term.casefold() in text.casefold() for term in terms)
