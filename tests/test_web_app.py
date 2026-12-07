"""Tests for the CONPER local FastAPI web workbench."""

from __future__ import annotations

import io
from pathlib import Path
import shutil
import zipfile

from fastapi.testclient import TestClient

from conper.proposals import create_proposal
from conper.web.app import create_app


def test_web_overview_compile_detect_and_export_zip(sample_vault: Path) -> None:
    app = create_app(sample_vault)
    client = TestClient(app)

    res_home = client.get("/")
    assert res_home.status_code == 200
    assert "CONPER" in res_home.text

    res_over = client.get("/api/overview")
    assert res_over.status_code == 200
    over = res_over.json()
    assert any(p["id"] == "recherche-de-stage" for p in over["profiles"])
    assert "claude" in over["targets"]
    assert over["skills_count"] >= 1

    # Compile for Claude
    res_comp = client.post(
        "/api/compile",
        json={
            "profile_id": "recherche-de-stage",
            "target_id": "claude",
            "lang": "fr",
            "extra_doc_ids": ["cours/tp-nlp-camembert.pdf"],
            "ad_hoc_offer": "Stage ML Engineer chez Mistral AI",
        },
    )
    assert res_comp.status_code == 200
    comp = res_comp.json()
    assert "<personal_context" in comp["text"]
    assert "Mistral AI" in comp["text"]
    assert "F1=0.89" in comp["text"]

    # Compile for ChatGPT Custom Instructions
    res_ci = client.post(
        "/api/compile",
        json={
            "profile_id": "recherche-de-stage",
            "target_id": "chatgpt-custom-instructions",
        },
    )
    assert res_ci.status_code == 200
    assert res_ci.json()["char_count"] <= 1500

    # Detect IDs from pasted LLM response
    res_det = client.post(
        "/api/detect-ids",
        json={
            "text": "Peux-tu me fournir [cours/tp-nlp-camembert.pdf] et projets-github/skill-router.md ?",
            "target_id": "claude",
        },
    )
    assert res_det.status_code == 200
    det = res_det.json()
    assert det["detected_ids"] == ["cours/tp-nlp-camembert.pdf", "projets-github/skill-router.md"]
    assert "F1=0.89" in det["formatted_text"]

    # Export ZIP with CONTEXT + MANIFEST.json + raw PDF attachment
    res_zip = client.post(
        "/api/export-zip",
        json={
            "profile_id": "recherche-de-stage",
            "target_id": "claude",
            "extra_doc_ids": ["cours/tp-nlp-camembert.pdf"],
        },
    )
    assert res_zip.status_code == 200
    zf = zipfile.ZipFile(io.BytesIO(res_zip.content))
    names = zf.namelist()
    assert "CONTEXT.xml" in names
    assert "MANIFEST.json" in names
    assert any(n.startswith("attachments/") and n.endswith("tp-nlp-camembert.pdf") for n in names)


def test_web_proposals_skills_prompts_and_save_offer(sample_vault: Path, tmp_path: Path) -> None:
    vault_copy = tmp_path / "vault-web"
    shutil.copytree(sample_vault, vault_copy)
    prop = create_proposal(
        vault_copy,
        action="append",
        target_path="profil.md",
        content="- Competence Web UI : FastAPI",
        rationale="Test web approval",
    )

    client = TestClient(create_app(vault_copy))

    res_list = client.get("/api/proposals")
    assert res_list.status_code == 200
    assert any(p["id"] == prop.id for p in res_list.json()["proposals"])

    res_diff = client.get(f"/api/proposals/{prop.id}/diff")
    assert res_diff.status_code == 200
    assert "FastAPI" in res_diff.json()["diff"]

    res_app = client.post(f"/api/proposals/{prop.id}/approve")
    assert res_app.status_code == 200
    assert "FastAPI" in (vault_copy / "profil.md").read_text(encoding="utf-8")

    # Skills + prompts
    res_skills = client.get("/api/skills")
    assert res_skills.status_code == 200
    assert any(s["name"] == "humanizer" for s in res_skills.json()["skills"])

    res_hum = client.get("/api/skills/humanizer")
    assert res_hum.status_code == 200
    assert "force de proposition" in res_hum.json()["body"].lower()

    res_prompt = client.get("/api/prompts/bootstrap")
    assert res_prompt.status_code == 200
    assert "CONPER" in res_prompt.json()["prompt"]

    # Save ad-hoc offer
    res_save = client.post(
        "/api/save-offer",
        json={"title": "Mistral ML Intern", "content": "Description offre Mistral"},
    )
    assert res_save.status_code == 200
    saved_rel = res_save.json()["path"]
    assert (vault_copy / saved_rel).exists()
