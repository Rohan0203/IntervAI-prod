"""Check a draft's analysis by what it cites and a few phrases it must not use.

No check judges whether it is a fair reading. What `Draft.doubts` says about
words is for a person and does not fail a case, because fair sentences use them too.
"""

import re
from collections.abc import Iterable
from typing import Any

from voice_interviewer.draft import Draft, NoAnalysis
from voice_interviewer.evals.dataset import DraftExpected, ForbiddenWords


def check_draft(expected: DraftExpected, draft: Any) -> list[str]:
    """Return every way the analysis misses the expectations; empty means it passes."""
    if not isinstance(draft, Draft):
        return ["output must be a Draft"]
    if isinstance(draft.analysis, NoAnalysis):
        return [f"no analysis: {draft.analysis.error}: {draft.analysis.detail}"]
    statements = list(draft.analysis.statements())
    cited = {id for _, item in statements for id in item.evidence_ids + item.turn_ids}
    reasons = [f"nothing cites any of {list(group)}" for group in expected.must_cite if cited.isdisjoint(group)]
    return reasons + check_words(expected.forbidden, statement_texts(draft)) + citation_doubts(draft)


def statement_texts(draft: Draft) -> list[tuple[str, str, tuple[str, ...]]]:
    """Each statement's place, text and citations."""
    return [(where, item.text, item.evidence_ids + item.turn_ids) for where, item in draft.analysis.statements()]


def citation_doubts(draft: Draft) -> list[str]:
    return [f"{where}: {doubt}" for where, item in draft.analysis.statements() for doubt in draft.citation_doubts(item)]


def check_words(forbidden: Iterable[ForbiddenWords], texts: Iterable[tuple[str, str, tuple[str, ...]]]) -> list[str]:
    """Name each text, given with its place and citations, that breaks a rule."""
    texts = list(texts)
    return [
        f"{where}: {rule.why}"
        for rule in forbidden
        for where, text, cited in texts
        if (rule.cites is None or not set(rule.cites).isdisjoint(cited))
        and re.search(rule.pattern, text, re.IGNORECASE)
        and not (rule.unless and re.search(rule.unless, text, re.IGNORECASE))
    ]
