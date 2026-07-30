"""Groundedness reconciliation — the anti-hallucination check.

Modeled directly on day-4's ``rag_workshop.validation.validate_citations``: there, every
citation *quote* must appear in a retrieved chunk (normalized membership). Here, every
price / booking URL that appears in the synthesizer's PROSE must appear in the real
option data — otherwise the model invented it. Because flights/hotels/budget are injected
by Python from the API, a well-behaved narrative contains no such tokens at all; this
catches regressions.
"""

import re

from travel_workshop.schemas import ReconciliationCheck

# A price like "$1,234", "1234 USD", "45 000 KZT", "€90".
_PRICE = re.compile(
    r"(?:[$€£]\s?\d[\d,\. ]*\d|\b\d[\d,\. ]*\d\s?(?:usd|kzt|eur|try|gbp|jpy|aed)\b)",
    re.IGNORECASE,
)
_URL = re.compile(r"https?://[^\s)\]]+")


def _norm(s: str) -> str:
    return " ".join(str(s).split()).casefold()


def reconcile(text: str, allowed_values: list[str]) -> ReconciliationCheck:
    """Ensure every price/URL in ``text`` appears in ``allowed_values`` (the real data)."""
    haystack = _norm(" || ".join(str(v) for v in allowed_values))
    errors: list[str] = []
    for token in _URL.findall(text or ""):
        if _norm(token) not in haystack:
            errors.append(f"ungrounded url: {token}")
    for token in _PRICE.findall(text or ""):
        if _norm(token) not in haystack:
            errors.append(f"ungrounded price: {token.strip()}")
    return ReconciliationCheck(valid=not errors, errors=errors)
