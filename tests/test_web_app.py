"""Tests for the CONPER local FastAPI web workbench."""

from __future__ import annotations

import io
from pathlib import Path
import shutil
import zipfile

from fastapi.testclient import TestClient
import yaml

from conper.proposals import create_proposal
from conper.web.app import create_app
from tests.conftest import make_pdf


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


def test_web_folders_and_document_upload_crud(sample_vault: Path, tmp_path: Path) -> None:
    vault_copy = tmp_path / "vault-docs"
    shutil.copytree(sample_vault, vault_copy)
    client = TestClient(create_app(vault_copy))

    # 1. List & create folders (reject reserved & traversal)
    res_folders = client.get("/api/folders")
    assert res_folders.status_code == 200
    assert "cours" in res_folders.json()["folders"]
    assert "." in res_folders.json()["folders"]

    res_new_folder = client.post("/api/folders", json={"name": "scolarite"})
    assert res_new_folder.status_code == 200
    assert (vault_copy / "scolarite/_index.yaml").exists()

    assert client.post("/api/folders", json={"name": "skills"}).status_code == 400
    assert client.post("/api/folders", json={"name": "../escape"}).status_code == 400

    # 2. Upload real PDF into cours/ with 1-line summary
    pdf_src = make_pdf(tmp_path / "tp-rag.pdf", "TP RAG avec FAISS et embeddings multilingues.")
    with pdf_src.open("rb") as fh:
        res_up = client.post(
            "/api/documents/upload",
            data={
                "folder": "cours",
                "title": "TP RAG FAISS",
                "summary": "Indexation vectorielle FAISS et pipeline RAG en Python.",
                "tags": "rag, faiss",
                "sensitivity": "public",
            },
            files={"file": ("tp-rag.pdf", fh, "application/pdf")},
        )
    assert res_up.status_code == 200, res_up.text
    up_data = res_up.json()
    assert up_data["id"] == "cours/tp-rag.pdf"
    assert (vault_copy / "cours/tp-rag.pdf").exists()

    idx = yaml.safe_load((vault_copy / "cours/_index.yaml").read_text(encoding="utf-8"))
    assert "tp-nlp-camembert.pdf" in idx
    assert idx["tp-rag.pdf"]["summary"] == "Indexation vectorielle FAISS et pipeline RAG en Python."

    # Appears in compiled catalog immediately
    res_comp = client.post(
        "/api/compile",
        json={"profile_id": "recherche-de-stage", "target_id": "claude"},
    )
    assert "[cours/tp-rag.pdf]" in res_comp.text

    # Rejects unsupported extension
    res_bad_ext = client.post(
        "/api/documents/upload",
        data={"folder": "cours"},
        files={"file": ("virus.exe", b"MZ", "application/octet-stream")},
    )
    assert res_bad_ext.status_code == 400

    # 3. Create Markdown document
    res_create = client.post(
        "/api/documents/create",
        json={
            "folder": "scolarite",
            "filename": "notes-m1",
            "title": "Notes M1",
            "summary": "Releve de notes M1 Data Science.",
            "content": "# Notes M1\n\nMoyenne generale : 16.2/20.",
            "lang": "fr",
            "sensitivity": "standard",
            "tags": ["notes", "m1"],
        },
    )
    assert res_create.status_code == 200
    assert res_create.json()["id"] == "scolarite/notes-m1.md"

    # 4. Read MD (editable) and PDF (extracted text + editable metadata)
    res_get_md = client.get("/api/documents/scolarite/notes-m1.md")
    assert res_get_md.status_code == 200
    md_doc = res_get_md.json()
    assert md_doc["editable"] is True
    assert "16.2/20" in md_doc["raw_text"]

    res_get_pdf = client.get("/api/documents/cours/tp-rag.pdf")
    assert res_get_pdf.status_code == 200
    pdf_doc = res_get_pdf.json()
    assert pdf_doc["editable"] is False
    assert "FAISS" in pdf_doc["extracted_text"]

    # 5. Update MD content & update PDF metadata
    res_put_md = client.put(
        "/api/documents/scolarite/notes-m1.md",
        json={"raw_text": "---\ntitle: Notes M1\nsummary: Releve mis a jour.\n---\nMoyenne : 16.8/20.\n"},
    )
    assert res_put_md.status_code == 200
    assert "16.8/20" in (vault_copy / "scolarite/notes-m1.md").read_text(encoding="utf-8")

    res_put_pdf = client.put(
        "/api/documents/cours/tp-rag.pdf",
        json={"summary": "Nouveau resume 1-ligne RAG FAISS.", "tags": ["rag", "llm"]},
    )
    assert res_put_pdf.status_code == 200
    idx2 = yaml.safe_load((vault_copy / "cours/_index.yaml").read_text(encoding="utf-8"))
    assert idx2["tp-rag.pdf"]["summary"] == "Nouveau resume 1-ligne RAG FAISS."

    # 6. Delete PDF removes file and cleans _index.yaml
    res_del = client.delete("/api/documents/cours/tp-rag.pdf")
    assert res_del.status_code == 200
    assert not (vault_copy / "cours/tp-rag.pdf").exists()
    idx3 = yaml.safe_load((vault_copy / "cours/_index.yaml").read_text(encoding="utf-8"))
    assert "tp-rag.pdf" not in idx3

    # 7. Path traversal guard
    assert client.get("/api/documents/../../etc/passwd").status_code in (400, 404)
    assert client.delete("/api/documents/../../etc/passwd").status_code in (400, 404)


def test_web_batch_move_and_batch_delete(sample_vault: Path, tmp_path: Path) -> None:
    vault_copy = tmp_path / "vault-batch"
    shutil.copytree(sample_vault, vault_copy)
    client = TestClient(create_app(vault_copy))

    assert client.post("/api/folders", json={"name": "archive"}).status_code == 200

    # Batch move 2 docs from cours/ to archive/ + 1 traversal ID
    res_move = client.post(
        "/api/documents/move",
        json={
            "doc_ids": [
                "cours/tp-nlp-camembert.pdf",
                "cours/systemes-distribues.md",
                "../../etc/passwd",
            ],
            "target_folder": "archive",
        },
    )
    assert res_move.status_code == 200, res_move.text
    move_data = res_move.json()
    assert len(move_data["moved"]) == 2
    assert len(move_data["errors"]) == 1
    assert (vault_copy / "archive/tp-nlp-camembert.pdf").exists()
    assert (vault_copy / "archive/systemes-distribues.md").exists()
    assert not (vault_copy / "cours/tp-nlp-camembert.pdf").exists()

    # _index.yaml metadata migrated cleanly
    arch_idx = yaml.safe_load((vault_copy / "archive/_index.yaml").read_text(encoding="utf-8"))
    assert "tp-nlp-camembert.pdf" in arch_idx
    old_idx = yaml.safe_load((vault_copy / "cours/_index.yaml").read_text(encoding="utf-8"))
    assert "tp-nlp-camembert.pdf" not in old_idx

    # Batch delete the 2 moved docs + 1 invalid ID
    res_del = client.post(
        "/api/documents/batch-delete",
        json={
            "doc_ids": [
                "archive/tp-nlp-camembert.pdf",
                "archive/systemes-distribues.md",
                "../../etc/passwd",
            ]
        },
    )
    assert res_del.status_code == 200, res_del.text
    del_data = res_del.json()
    assert set(del_data["deleted"]) == {
        "archive/tp-nlp-camembert.pdf",
        "archive/systemes-distribues.md",
    }
    assert len(del_data["errors"]) == 1
    assert not (vault_copy / "archive/tp-nlp-camembert.pdf").exists()
    arch_idx_after = yaml.safe_load((vault_copy / "archive/_index.yaml").read_text(encoding="utf-8"))
    assert "tp-nlp-camembert.pdf" not in arch_idx_after


