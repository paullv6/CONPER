"""Tests for sensitivity filtering and PII redaction."""

from __future__ import annotations

from pathlib import Path
from conper.models import Document, Sensitivity
from conper.privacy import filter_by_sensitivity, redact_pii


def _doc(doc_id: str, sensitivity: Sensitivity) -> Document:
    return Document(
        id=doc_id,
        path=Path(doc_id),
        title=doc_id,
        summary="summary",
        content="content",
        file_type="markdown",
        tags=[],
        sensitivity=sensitivity,
    )


def test_filter_by_sensitivity_levels() -> None:
    docs = [
        _doc("a.md", Sensitivity.PUBLIC),
        _doc("b.md", Sensitivity.STANDARD),
        _doc("c.md", Sensitivity.PRIVATE),
    ]
    assert [d.id for d in filter_by_sensitivity(docs, Sensitivity.PUBLIC)] == ["a.md"]
    assert [d.id for d in filter_by_sensitivity(docs, Sensitivity.STANDARD)] == ["a.md", "b.md"]
    assert [d.id for d in filter_by_sensitivity(docs, Sensitivity.PRIVATE)] == ["a.md", "b.md", "c.md"]


def test_redact_pii_masks_contacts_and_keeps_metrics() -> None:
    raw = (
        "Camille Moreau\n"
        "Email: camille.moreau@example.com\n"
        "Tel: +33 6 12 34 56 78 ou 06.98.76.54.32\n"
        "Adresse: 12 rue des Lilas, 75011 Paris\n"
        "GitHub: https://github.com/camille/project — F1=0.89 en avril 2027 (4-6 mois).\n"
    )
    cleaned = redact_pii(raw, extra_patterns=["Camille Moreau"])
    assert "camille.moreau@example.com" not in cleaned
    assert "+33 6 12 34 56 78" not in cleaned
    assert "06.98.76.54.32" not in cleaned
    assert "12 rue des Lilas, 75011 Paris" not in cleaned
    assert "Camille Moreau" not in cleaned
    assert "[REDACTED_EMAIL]" in cleaned
    assert "[REDACTED_PHONE]" in cleaned
    assert "[REDACTED_ADDRESS]" in cleaned
    assert "https://github.com/camille/project" in cleaned
    assert "F1=0.89" in cleaned
