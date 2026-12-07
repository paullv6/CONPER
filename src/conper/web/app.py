"""FastAPI application serving CONPER's local context workbench."""

from __future__ import annotations

from collections import defaultdict
import io
from pathlib import Path
import re
import tempfile
from typing import Literal, Optional
import zipfile

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from conper.compiler import compile_profile, export_bundle_folder, format_fetched_documents
from conper.config import safe_resolve_under
from conper.models import Sensitivity
from conper.proposals import (
    approve_proposal,
    generate_meta_prompt,
    get_proposal,
    list_proposals,
    reject_proposal,
    render_proposal_diff,
)
from conper.skills import get_skill, list_skills
from conper.targets import load_targets
from conper.vault import Vault

STATIC_DIR = Path(__file__).resolve().parent / "static"


class CompileRequest(BaseModel):
    profile_id: str
    target_id: str = "claude"
    lang: Optional[str] = None
    variant: Optional[str] = None
    extra_doc_ids: list[str] = Field(default_factory=list)
    ad_hoc_offer: Optional[str] = None
    max_sensitivity: Optional[Sensitivity] = None
    redact_pii: Optional[bool] = None


class DetectIdsRequest(BaseModel):
    text: str
    target_id: str = "claude"


class SaveOfferRequest(BaseModel):
    title: str
    content: str


def _slugify(text: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return (clean or "offre")[:50]


def create_app(vault_path: Path) -> FastAPI:
    """Create the local FastAPI workbench bound to ``vault_path``."""
    resolved_vault = vault_path.expanduser().resolve()
    app = FastAPI(title="CONPER Workbench", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    def _vault() -> Vault:
        return Vault(resolved_vault)

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        html_path = STATIC_DIR / "index.html"
        return HTMLResponse(html_path.read_text(encoding="utf-8"))

    @app.get("/api/overview")
    def overview() -> dict:
        v = _vault()
        profiles = v.list_profiles()
        targets = load_targets(v.root)
        docs = v.list_documents(max_sensitivity=Sensitivity.PRIVATE)
        grouped: dict[str, list[dict]] = defaultdict(list)
        for doc in docs:
            folder = doc.id.split("/")[0] if "/" in doc.id else "racine"
            grouped[folder].append(
                {
                    "id": doc.id,
                    "title": doc.title,
                    "summary": doc.summary,
                    "file_type": doc.file_type,
                    "lang": doc.lang,
                    "variant": doc.variant,
                    "sensitivity": doc.sensitivity.value,
                    "tags": doc.tags,
                }
            )
        skills = list_skills(v.root)
        pending = list_proposals(v.root, status="pending")
        return {
            "vault_path": str(v.root),
            "profiles": [p.model_dump(mode="json") for p in profiles],
            "targets": {tid: t.model_dump(mode="json") for tid, t in targets.items()},
            "documents_by_folder": dict(sorted(grouped.items())),
            "skills_count": len(skills),
            "pending_proposals_count": len(pending),
        }

    @app.post("/api/compile")
    def api_compile(req: CompileRequest) -> dict:
        v = _vault()
        try:
            bundle = compile_profile(
                v,
                req.profile_id,
                target_id=req.target_id,
                lang=req.lang or None,
                variant=req.variant or None,
                extra_doc_ids=req.extra_doc_ids or None,
                ad_hoc_offer=req.ad_hoc_offer or None,
                max_sensitivity=req.max_sensitivity,
                redact_pii=req.redact_pii,
            )
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        targets = load_targets(v.root)
        preset = targets[bundle.target_id]
        payload = bundle.model_dump(mode="json")
        payload["source_files"] = [str(p) for p in bundle.source_files]
        payload["max_chars"] = preset.max_chars
        return payload

    @app.post("/api/detect-ids")
    def api_detect_ids(req: DetectIdsRequest) -> dict:
        v = _vault()
        targets = load_targets(v.root)
        if req.target_id not in targets:
            raise HTTPException(status_code=400, detail=f"Unknown target: {req.target_id}")
        preset = targets[req.target_id]
        detected = v.extract_ids_from_text(req.text)
        docs, warnings = v.read_documents(
            detected,
            max_sensitivity=preset.max_sensitivity,
            redact=preset.redact_pii,
        )
        formatted = format_fetched_documents(docs, preset) if docs else ""
        return {
            "detected_ids": detected,
            "formatted_text": formatted,
            "warnings": warnings,
        }

    @app.post("/api/export-zip")
    def api_export_zip(req: CompileRequest) -> StreamingResponse:
        v = _vault()
        try:
            bundle = compile_profile(
                v,
                req.profile_id,
                target_id=req.target_id,
                lang=req.lang or None,
                variant=req.variant or None,
                extra_doc_ids=req.extra_doc_ids or None,
                ad_hoc_offer=req.ad_hoc_offer or None,
                max_sensitivity=req.max_sensitivity,
                redact_pii=req.redact_pii,
            )
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        buf = io.BytesIO()
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = export_bundle_folder(bundle, v, Path(tmpdir) / "export", include_raw_pdfs=True)
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for path in sorted(out_dir.rglob("*")):
                    if path.is_file():
                        zf.write(path, arcname=path.relative_to(out_dir).as_posix())
        buf.seek(0)
        filename = f"conper-{bundle.profile_id}-{bundle.target_id}.zip"
        return StreamingResponse(
            buf,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.post("/api/save-offer")
    def api_save_offer(req: SaveOfferRequest) -> dict:
        v = _vault()
        slug = _slugify(req.title)
        rel = f"candidatures/{slug}.md"
        target = safe_resolve_under(v.root, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        body = (
            f"---\ntitle: {req.title.strip() or slug}\nsummary: Offre enregistrée depuis l'interface CONPER.\n"
            f"tags: [candidature, offre]\nsensitivity: standard\n---\n\n{req.content.strip()}\n"
        )
        target.write_text(body, encoding="utf-8")
        return {"path": rel}

    @app.get("/api/proposals")
    def api_list_proposals(status: Optional[str] = None) -> dict:
        items = list_proposals(resolved_vault, status=status)
        return {"proposals": [p.model_dump(mode="json") for p in items]}

    @app.get("/api/proposals/{proposal_id}/diff")
    def api_proposal_diff(proposal_id: str) -> dict:
        try:
            prop = get_proposal(resolved_vault, proposal_id)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "proposal": prop.model_dump(mode="json"),
            "diff": render_proposal_diff(resolved_vault, prop),
        }

    @app.post("/api/proposals/{proposal_id}/approve")
    def api_approve_proposal(proposal_id: str) -> dict:
        try:
            target = approve_proposal(resolved_vault, proposal_id)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "approved", "target_path": str(target)}

    @app.post("/api/proposals/{proposal_id}/reject")
    def api_reject_proposal(proposal_id: str) -> dict:
        try:
            prop = reject_proposal(resolved_vault, proposal_id)
        except (FileNotFoundError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": prop.status, "id": prop.id}

    @app.get("/api/prompts/{kind}")
    def api_prompt(kind: Literal["bootstrap", "capture", "index-pdfs"], folder: str = "cours") -> dict:
        prompt = generate_meta_prompt(kind, vault=_vault(), folder=folder)
        return {"kind": kind, "prompt": prompt}

    @app.get("/api/skills")
    def api_skills() -> dict:
        items = list_skills(resolved_vault)
        return {
            "skills": [
                {
                    "name": s.name,
                    "description": s.description,
                    "disable_model_invocation": s.disable_model_invocation,
                }
                for s in items
            ]
        }

    @app.get("/api/skills/{name}")
    def api_get_skill(name: str) -> dict:
        try:
            skill = get_skill(resolved_vault, name)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return skill.model_dump(mode="json", exclude={"path"})

    return app
