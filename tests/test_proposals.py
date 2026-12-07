"""Tests for proposals inbox workflow and zero-API-key meta-prompts."""

from __future__ import annotations

from pathlib import Path
import pytest
import yaml

from conper.proposals import (
    approve_proposal,
    create_proposal,
    generate_meta_prompt,
    get_proposal,
    list_proposals,
    reject_proposal,
    render_proposal_diff,
)
from conper.vault import Vault


def test_proposal_create_diff_approve_and_reject(sample_vault: Path) -> None:
    target = sample_vault / "profil.md"
    before = target.read_text(encoding="utf-8")

    # 1. Create update proposal (must NOT modify target yet)
    p1 = create_proposal(
        sample_vault,
        action="update",
        target_path="profil.md",
        content=before + "\n- Nouvelle competence: Kubernetes\n",
        rationale="Ajout competence Kubernetes suite a un TP.",
        source="claude-chat",
    )
    assert target.read_text(encoding="utf-8") == before
    assert p1.status == "pending"

    diff = render_proposal_diff(sample_vault, p1)
    assert "+- Nouvelle competence: Kubernetes" in diff

    # 2. Approve applies update
    approved_path = approve_proposal(sample_vault, p1.id)
    assert approved_path == target.resolve()
    assert "Kubernetes" in target.read_text(encoding="utf-8")
    assert get_proposal(sample_vault, p1.id).status == "approved"

    # 3. Create + reject leaves target untouched
    p2 = create_proposal(
        sample_vault,
        action="create",
        target_path="lettres-motivation/nouvelle.md",
        content="# Brouillon rejete\n",
        rationale="Test rejet.",
    )
    rejected = reject_proposal(sample_vault, p2.id)
    assert rejected.status == "rejected"
    assert not (sample_vault / "lettres-motivation/nouvelle.md").exists()

    # 4. Append + index_entry
    p3 = create_proposal(
        sample_vault,
        action="append",
        target_path="criteres-stage.md",
        content="- Disponibilite immediate",
        rationale="Preciser disponibilite",
    )
    approve_proposal(sample_vault, p3.id)
    assert "Disponibilite immediate" in (sample_vault / "criteres-stage.md").read_text(encoding="utf-8")

    p4 = create_proposal(
        sample_vault,
        action="index_entry",
        target_path="cours/_index.yaml",
        content="systemes-distribues.md:\n  title: Systemes Distribues\n  summary: Raft et Kafka en Python.\n",
        rationale="Indexer le cours systemes distribues",
    )
    approve_proposal(sample_vault, p4.id)
    idx = yaml.safe_load((sample_vault / "cours/_index.yaml").read_text(encoding="utf-8"))
    assert "systemes-distribues.md" in idx
    assert "tp-nlp-camembert.pdf" in idx

    assert len(list_proposals(sample_vault, status="approved")) == 3
    assert len(list_proposals(sample_vault, status="rejected")) == 1


def test_proposal_rejects_path_traversal(sample_vault: Path) -> None:
    with pytest.raises(ValueError):
        create_proposal(
            sample_vault,
            action="create",
            target_path="../../outside.md",
            content="evil",
            rationale="escape",
        )


def test_generate_meta_prompts(sample_vault: Path) -> None:
    vault = Vault(sample_vault)
    p_boot = generate_meta_prompt("bootstrap", vault=vault)
    p_cap = generate_meta_prompt("capture", vault=vault)
    p_idx = generate_meta_prompt("index-pdfs", vault=vault, folder="cours")

    assert "profil.md" in p_boot
    assert "action:" in p_cap and "target_path:" in p_cap
    assert "tp-nlp-camembert.pdf" in p_idx or "systemes-distribues.md" in p_idx
