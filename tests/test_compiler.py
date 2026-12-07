"""Tests for target presets, deterministic compiler, and bundle export."""

from __future__ import annotations

import json
from pathlib import Path

from conper.compiler import compile_profile, export_bundle_folder, format_fetched_documents
from conper.models import Sensitivity
from conper.targets import BUILTIN_TARGETS, load_targets
from conper.vault import Vault


def test_compile_claude_xml_and_catalog(sample_vault: Path) -> None:
    vault = Vault(sample_vault)
    bundle = compile_profile(vault, "recherche-de-stage", target_id="claude")

    assert "<personal_context" in bundle.text
    assert '<document id="profil.md"' in bundle.text
    assert "<catalog>" in bundle.text
    assert "[cours/tp-nlp-camembert.pdf]" in bundle.text
    assert "[cours/systemes-distribues.md]" in bundle.text
    assert "[projets-github/skill-router.md]" in bundle.text
    assert '<skill name="humanizer">' in bundle.text
    # Full PDF content of catalog item should NOT be injected by default
    assert "F1=0.89 avec PyTorch." not in bundle.text
    # Progressive disclosure instruction present
    assert "cours/tp-nlp-camembert.pdf" in bundle.text
    assert "notes-privees.md" not in bundle.text


def test_compile_chatgpt_markdown_and_language_filter(sample_vault: Path) -> None:
    vault = Vault(sample_vault)
    bundle = compile_profile(vault, "recherche-de-stage", target_id="chatgpt", lang="en")

    assert "# Personal Context" in bundle.text or "# Contexte" in bundle.text
    assert "Camille Moreau Resume EN" in bundle.text
    assert "CV Camille Moreau (FR)" not in bundle.text
    # Language-agnostic profil.md remains included
    assert "Master 1 Informatique" in bundle.text


def test_compile_extra_doc_ids_and_ad_hoc_offer(sample_vault: Path) -> None:
    vault = Vault(sample_vault)
    bundle = compile_profile(
        vault,
        "recherche-de-stage",
        target_id="claude",
        extra_doc_ids=["cours/tp-nlp-camembert.pdf"],
        ad_hoc_offer="Offre Stage ML Engineer chez Mistral AI, Paris.",
    )
    assert "TP NLP CamemBERT: fine-tuning sur corpus francais" in bundle.text
    assert "<job_offer>" in bundle.text
    assert "Mistral AI" in bundle.text


def test_compile_chatgpt_custom_instructions_budget_and_pii_redaction(sample_vault: Path) -> None:
    vault = Vault(sample_vault)
    bundle = compile_profile(
        vault,
        "recherche-de-stage",
        target_id="chatgpt-custom-instructions",
    )
    assert len(bundle.text) <= 1500
    assert bundle.char_count == len(bundle.text)
    # Standard and private documents excluded
    assert "criteres-stage.md" not in bundle.included_always
    assert "notes-privees.md" not in bundle.included_always
    # PII redacted
    assert "camille.moreau@example.com" not in bundle.text
    assert "06 12 34 56 78" not in bundle.text
    assert "12 rue des Lilas" not in bundle.text


def test_format_fetched_documents_and_export_bundle_folder(sample_vault: Path, tmp_path: Path) -> None:
    vault = Vault(sample_vault)
    bundle = compile_profile(
        vault,
        "recherche-de-stage",
        target_id="claude",
        lang="en",
        extra_doc_ids=["cours/tp-nlp-camembert.pdf"],
    )
    docs, _ = vault.read_documents(["cours/tp-nlp-camembert.pdf"], max_sensitivity=Sensitivity.STANDARD)
    formatted = format_fetched_documents(docs, BUILTIN_TARGETS["claude"])
    assert '<document id="cours/tp-nlp-camembert.pdf"' in formatted
    assert "F1=0.89" in formatted

    out_dir = tmp_path / "export-claude"
    export_bundle_folder(bundle, vault, out_dir, include_raw_pdfs=True)
    assert (out_dir / "CONTEXT.xml").exists()
    manifest = json.loads((out_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    assert manifest["profile_id"] == "recherche-de-stage"
    attachments = list((out_dir / "attachments").iterdir())
    assert any(p.name.endswith("tp-nlp-camembert.pdf") for p in attachments)


def test_load_targets_supports_custom_override(sample_vault: Path) -> None:
    targets_dir = sample_vault / "targets"
    targets_dir.mkdir(exist_ok=True)
    (targets_dir / "custom.yaml").write_text(
        "id: custom\nname: Custom Target\nformat: markdown\nmax_chars: 5000\nmax_sensitivity: public\nredact_pii: true\n",
        encoding="utf-8",
    )
    targets = load_targets(sample_vault)
    assert "custom" in targets
    assert targets["custom"].max_chars == 5000
    assert targets["custom"].redact_pii is True
