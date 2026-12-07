"""Tests for config path resolution, domain models, and document/PDF extraction."""

from __future__ import annotations

import os
from pathlib import Path
import pytest

from conper.config import resolve_vault_path, safe_resolve_under
from conper.extractor import (
    extract_pdf_text,
    load_document,
    load_folder_index,
    parse_markdown_frontmatter,
)
from conper.models import Sensitivity
from tests.conftest import make_pdf


def test_resolve_vault_path_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "config.yaml"
    cfg_vault = tmp_path / "from_cfg"
    env_vault = tmp_path / "from_env"
    cli_vault = tmp_path / "from_cli"
    cfg.write_text(f"vault_path: {cfg_vault}\n", encoding="utf-8")

    monkeypatch.delenv("CONPER_VAULT", raising=False)
    assert resolve_vault_path(config_file=cfg) == cfg_vault.resolve()

    monkeypatch.setenv("CONPER_VAULT", str(env_vault))
    assert resolve_vault_path(config_file=cfg) == env_vault.resolve()
    assert resolve_vault_path(cli_vault=cli_vault, config_file=cfg) == cli_vault.resolve()

    monkeypatch.delenv("CONPER_VAULT", raising=False)
    missing_cfg = tmp_path / "nonexistent.yaml"
    assert resolve_vault_path(config_file=missing_cfg) == (Path.home() / ".conper" / "vault").resolve()


def test_safe_resolve_under_rejects_traversal_and_symlinks(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("top secret", encoding="utf-8")

    valid = safe_resolve_under(vault, "cours/tp.md")
    assert valid == (vault / "cours/tp.md").resolve()

    with pytest.raises(ValueError):
        safe_resolve_under(vault, "../secret.txt")

    with pytest.raises(ValueError):
        safe_resolve_under(vault, "/etc/passwd")

    link = vault / "bad_link.txt"
    os.symlink(outside, link)
    with pytest.raises(ValueError):
        safe_resolve_under(vault, "bad_link.txt")


def test_markdown_frontmatter_and_malformed_yaml_warning(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    cache = vault / ".conper-cache"

    good = vault / "profil.md"
    good.write_text(
        "---\ntitle: Mon Profil\nsummary: Resume court.\ntags: [python, ia]\nlang: fr\nvariant: data\nsensitivity: public\npriority: 99\n---\nContenu reel.\n",
        encoding="utf-8",
    )
    doc = load_document(vault, good, cache)
    assert doc.id == "profil.md"
    assert doc.title == "Mon Profil"
    assert doc.summary == "Resume court."
    assert doc.tags == ["python", "ia"]
    assert doc.lang == "fr"
    assert doc.variant == "data"
    assert doc.sensitivity == Sensitivity.PUBLIC
    assert doc.priority == 99
    assert "Contenu reel." in doc.content
    assert doc.warnings == []

    bad = vault / "broken.md"
    bad.write_text("---\ntitle: [unclosed\n---\nCorps intact.\n", encoding="utf-8")
    bad_doc = load_document(vault, bad, cache)
    assert "Corps intact." in bad_doc.content
    assert any("yaml" in w.lower() or "frontmatter" in w.lower() for w in bad_doc.warnings)


def test_pdf_extraction_uses_and_invalidates_cache(tmp_path: Path) -> None:
    cache = tmp_path / ".conper-cache"
    pdf = make_pdf(tmp_path / "tp-nlp.pdf", "CamemBERT NLP TP F1 0.89")

    text1, warnings1 = extract_pdf_text(pdf, cache)
    assert "CamemBERT" in text1
    assert warnings1 == []
    cache_files = list(cache.glob("*.json"))
    assert len(cache_files) == 1

    # Corrupt raw file timestamp/size check: replace with new PDF text and bump mtime
    make_pdf(pdf, "Nouveau contenu Transformer BERT")
    stat = pdf.stat()
    os.utime(pdf, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))

    text2, warnings2 = extract_pdf_text(pdf, cache)
    assert "Transformer" in text2
    assert warnings2 == []


def test_corrupted_pdf_falls_back_to_index_summary_with_warning(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    cours = vault / "cours"
    cours.mkdir(parents=True)
    cache = vault / ".conper-cache"

    corrupt_pdf = cours / "corrupt.pdf"
    corrupt_pdf.write_bytes(b"%PDF-1.4\nnot-a-valid-pdf-stream-at-all")
    (cours / "_index.yaml").write_text(
        "corrupt.pdf:\n  title: Cours corrompu\n  summary: Resume de secours depuis index.\n  sensitivity: public\n",
        encoding="utf-8",
    )

    folder_idx, idx_warnings = load_folder_index(cours)
    assert idx_warnings == []
    doc = load_document(vault, corrupt_pdf, cache, folder_index=folder_idx)
    assert doc.title == "Cours corrompu"
    assert doc.summary == "Resume de secours depuis index."
    assert len(doc.warnings) >= 1


def test_sidecar_meta_overrides_index(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    cours = vault / "cours"
    cours.mkdir(parents=True)
    cache = vault / ".conper-cache"

    pdf = make_pdf(cours / "tp.pdf", "Contenu TP")
    (cours / "_index.yaml").write_text(
        "tp.pdf:\n  title: Titre Index\n  summary: Resume Index\n  lang: fr\n",
        encoding="utf-8",
    )
    (cours / "tp.pdf.meta.yaml").write_text(
        "title: Titre Sidecar\nsummary: Resume Sidecar\nlang: en\nvariant: ml\n",
        encoding="utf-8",
    )
    folder_idx, _ = load_folder_index(cours)
    doc = load_document(vault, pdf, cache, folder_index=folder_idx)
    assert doc.title == "Titre Sidecar"
    assert doc.summary == "Resume Sidecar"
    assert doc.lang == "en"
    assert doc.variant == "ml"
