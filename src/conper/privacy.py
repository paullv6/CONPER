"""Sensitivity tier filtering and PII redaction utilities."""

from __future__ import annotations

import re

from conper.models import Document, Sensitivity

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")

# Matches French/international phone formats like +33 6 12 34 56 78, 06.98.76.54.32, 01-23-45-67-89
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s.\-]?)?(?:\(0\)\s?)?(?:0[1-9]|[1-9])(?:[\s.\-]?\d{2}){4}(?!\d)"
)

# Matches street addresses such as "12 rue des Lilas, 75011 Paris" or "45 avenue Jean Jaures 69007 Lyon"
_ADDRESS_RE = re.compile(
    r"\b\d{1,4}(?:\s?(?:bis|ter))?,?\s+"
    r"(?:rue|avenue|av\.|boulevard|bd|impasse|allee|allée|place|chemin|route)\s+"
    r"[^\n,]{2,60}(?:,?\s*\d{5}\s+[A-Za-zÀ-ÿ\-\s]{2,40})?",
    flags=re.IGNORECASE,
)


def filter_by_sensitivity(docs: list[Document], max_level: Sensitivity) -> list[Document]:
    """Return only documents whose sensitivity does not exceed ``max_level``."""
    return [doc for doc in docs if doc.sensitivity.allows(max_level)]


def redact_pii(text: str, extra_patterns: list[str] | None = None) -> str:
    """Mask personal identifying information (email, phone, street address, custom literals)."""
    result = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    result = _ADDRESS_RE.sub("[REDACTED_ADDRESS]", result)
    result = _PHONE_RE.sub("[REDACTED_PHONE]", result)
    if extra_patterns:
        for literal in extra_patterns:
            clean = literal.strip()
            if clean:
                result = re.sub(re.escape(clean), "[REDACTED]", result)
    return result
