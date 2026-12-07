"""Tests for Vault initialization, resolution, search, and ID extraction."""

from __future__ import annotations

from pathlib import Path
import pytest

from conper.models import Sensitivity
from conper.vault import Vault, init_vault


def test_init_vault_creates_structure_and_is_idempotent(tmp_path: Path) -> None:
    target = tmp_path / "my-vault"
    init_vault(target, install_humanizer=False)

    for rel in [
        "profil.md",
        "criteres-stage.md",
        "cvs/_index.yaml",
        "lettres-motivation/_index.yaml",
        "cours/_index.yaml",
        "projets-github/_index.yaml",
        "style/_index.yaml",
        "profiles/recherche-de-stage.yaml",
        "proposals",
        ".gitignore",
    ]:
        assert (target / rel).exists(), f"Missing {rel}"

    assert ".conper-cache/" in (target / ".gitignore").read_text(encoding="utf-8")

    # Modify profil.md and re-run init_vault: must preserve user edits
    (target / "profil.md").write_text("# Mon profil perso custom", encoding="utf-8")
    init_vault(target, install_humanizer=False)
    assert "Mon profil perso custom" in (target / "profil.md").read_text(encoding="utf-8")


def test_vault_profiles_and_resolve_document(sample_vault: Path) -> None:
    vault = Vault(sample_vault)
    profiles = vault.list_profiles()
    assert [p.id for p in profiles] == ["recherche-de-stage"]
    prof = vault.get_profile("recherche-de-stage")
    assert prof.skills == ["humanizer"]

    doc_exact = vault.resolve_document("cours/tp-nlp-camembert.pdf")
    assert doc_exact.id == "cours/tp-nlp-camembert.pdf"
    assert "CamemBERT" in doc_exact.content

    doc_stem = vault.resolve_document("cours/tp-nlp-camembert")
    assert doc_stem.id == "cours/tp-nlp-camembert.pdf"

    with pytest.raises(ValueError):
        vault.resolve_document("../../etc/passwd")


def test_vault_read_documents_sensitivity_and_missing(sample_vault: Path) -> None:
    vault = Vault(sample_vault)
    docs, warnings = vault.read_documents(
        ["cours/tp-nlp-camembert.pdf", "notes-privees.md", "does-not-exist.md"],
        max_sensitivity=Sensitivity.STANDARD,
    )
    assert [d.id for d in docs] == ["cours/tp-nlp-camembert.pdf"]
    assert len(warnings) == 2


def test_vault_search_and_extract_ids_from_text(sample_vault: Path) -> None:
    vault = Vault(sample_vault)
    hits = vault.search("CamemBERT", folder="cours")
    assert len(hits) >= 1
    assert hits[0]["id"] == "cours/tp-nlp-camembert.pdf"
    assert "CamemBERT" in hits[0]["snippet"] or "fine-tuning" in hits[0]["snippet"].lower()

    llm_reply = (
        "Pour rédiger cette lettre, j'aimerais consulter "
        "[cours/tp-nlp-camembert.pdf] ainsi que projets-github/skill-router.md "
        "(et encore cours/tp-nlp-camembert.pdf pour les métriques)."
    )
    detected = vault.extract_ids_from_text(llm_reply)
    assert detected == ["cours/tp-nlp-camembert.pdf", "projets-github/skill-router.md"]
