"""FastAPI application serving CONPER's local context workbench."""

from __future__ import annotations

from collections import defaultdict
import io
from pathlib import Path
import re
import tempfile
from typing import Literal, Optional
import zipfile

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import yaml

from conper.compiler import compile_profile, export_bundle_folder, format_fetched_documents
from conper.config import safe_resolve_under
from conper.extractor import SUPPORTED_EXTENSIONS, load_folder_index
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
from conper.vault import Vault, _RESERVED_TOP_DIRS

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


class CreateFolderRequest(BaseModel):
    name: str


class CreateDocumentRequest(BaseModel):
    folder: str = "."
    filename: str
    title: str = ""
    summary: str = ""
    content: str = ""
    lang: Optional[str] = None
    variant: Optional[str] = None
    sensitivity: Sensitivity = Sensitivity.STANDARD
    tags: list[str] = Field(default_factory=list)


class UpdateDocumentRequest(BaseModel):
    raw_text: Optional[str] = None
    title: Optional[str] = None
    summary: Optional[str] = None
    lang: Optional[str] = None
    variant: Optional[str] = None
    sensitivity: Optional[Sensitivity] = None
    tags: Optional[list[str]] = None


class BatchMoveRequest(BaseModel):
    doc_ids: list[str]
    target_folder: str


class BatchDeleteRequest(BaseModel):
    doc_ids: list[str]


_FOLDER_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_\-]{0,60}$")


def _slugify(text: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return (clean or "offre")[:50]


def _parse_tags(raw: str | list[str] | None) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(t).strip() for t in raw if str(t).strip()]
    return [t.strip() for t in raw.split(",") if t.strip()]


def _validate_target_folder(vault_root: Path, folder: str) -> Path:
    clean = folder.strip()
    if clean in ("", ".", "racine"):
        return vault_root
    if not _FOLDER_NAME_RE.match(clean) or clean in _RESERVED_TOP_DIRS:
        raise ValueError(f"Nom de dossier invalide ou réservé : '{folder}'.")
    return safe_resolve_under(vault_root, clean)


def _list_vault_folders(vault_root: Path) -> list[str]:
    folders = ["."]
    if not vault_root.exists():
        return folders
    for entry in sorted(vault_root.iterdir()):
        if (
            entry.is_dir()
            and not entry.name.startswith(".")
            and entry.name not in _RESERVED_TOP_DIRS
        ):
            folders.append(entry.name)
    return folders


def _upsert_folder_index(
    folder_dir: Path,
    filename: str,
    *,
    title: Optional[str] = None,
    summary: Optional[str] = None,
    lang: Optional[str] = None,
    variant: Optional[str] = None,
    sensitivity: Optional[str] = None,
    tags: Optional[list[str]] = None,
) -> None:
    idx, _ = load_folder_index(folder_dir)
    entry = dict(idx.get(filename, {}))
    if title is not None and title.strip():
        entry["title"] = title.strip()
    if summary is not None and summary.strip():
        entry["summary"] = summary.strip()
    if lang is not None:
        if lang.strip():
            entry["lang"] = lang.strip().lower()
        else:
            entry.pop("lang", None)
    if variant is not None:
        if variant.strip():
            entry["variant"] = variant.strip().lower()
        else:
            entry.pop("variant", None)
    if sensitivity is not None and sensitivity.strip():
        entry["sensitivity"] = sensitivity.strip().lower()
    if tags is not None:
        if tags:
            entry["tags"] = tags
        else:
            entry.pop("tags", None)
    idx[filename] = entry
    (folder_dir / "_index.yaml").write_text(
        yaml.safe_dump(idx, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def _remove_folder_index_entry(folder_dir: Path, filename: str) -> None:
    index_path = folder_dir / "_index.yaml"
    if not index_path.exists():
        return
    idx, _ = load_folder_index(folder_dir)
    if filename in idx:
        del idx[filename]
        index_path.write_text(
            yaml.safe_dump(idx, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )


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
            "folders": _list_vault_folders(v.root),
            "documents_count": len(docs),
            "profiles": [p.model_dump(mode="json") for p in profiles],
            "targets": {tid: t.model_dump(mode="json") for tid, t in targets.items()},
            "documents_by_folder": dict(sorted(grouped.items())),
            "skills_count": len(skills),
            "pending_proposals_count": len(pending),
        }

    @app.get("/api/folders")
    def api_list_folders() -> dict:
        return {"folders": _list_vault_folders(resolved_vault)}

    @app.post("/api/folders")
    def api_create_folder(req: CreateFolderRequest) -> dict:
        clean = req.name.strip()
        try:
            folder_dir = _validate_target_folder(resolved_vault, clean)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if folder_dir == resolved_vault:
            raise HTTPException(status_code=400, detail="Nom de dossier requis.")
        folder_dir.mkdir(parents=True, exist_ok=True)
        index_file = folder_dir / "_index.yaml"
        if not index_file.exists():
            index_file.write_text("{}\n", encoding="utf-8")
        return {"folder": clean}

    @app.post("/api/documents/upload")
    async def api_upload_document(
        file: UploadFile = File(...),
        folder: str = Form("cours"),
        title: str = Form(""),
        summary: str = Form(""),
        lang: str = Form(""),
        variant: str = Form(""),
        sensitivity: str = Form("standard"),
        tags: str = Form(""),
    ) -> dict:
        v = _vault()
        raw_name = Path(file.filename or "").name
        if not raw_name or raw_name.startswith("."):
            raise HTTPException(status_code=400, detail="Nom de fichier invalide.")
        if Path(raw_name).suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise HTTPException(
                status_code=400,
                detail=f"Extension non supportée ({Path(raw_name).suffix}). Autorisées : .pdf, .md, .txt",
            )
        try:
            folder_dir = _validate_target_folder(v.root, folder)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        folder_dir.mkdir(parents=True, exist_ok=True)
        target = safe_resolve_under(folder_dir, raw_name)
        data = await file.read()
        target.write_bytes(data)

        parsed_tags = _parse_tags(tags)
        if folder_dir != v.root and (
            target.suffix.lower() == ".pdf"
            or any(x.strip() for x in (title, summary, lang, variant, tags))
        ):
            _upsert_folder_index(
                folder_dir,
                raw_name,
                title=title or Path(raw_name).stem.replace("-", " ").replace("_", " "),
                summary=summary or None,
                lang=lang,
                variant=variant,
                sensitivity=sensitivity,
                tags=parsed_tags if tags.strip() else None,
            )

        rel_id = target.resolve().relative_to(v.root.resolve()).as_posix()
        doc = v.resolve_document(rel_id)
        return {
            "id": doc.id,
            "title": doc.title,
            "summary": doc.summary,
            "warnings": doc.warnings,
        }

    @app.post("/api/documents/create")
    def api_create_document(req: CreateDocumentRequest) -> dict:
        v = _vault()
        raw_name = Path(req.filename.strip()).name
        if not raw_name or raw_name.startswith("."):
            raise HTTPException(status_code=400, detail="Nom de fichier invalide.")
        if not Path(raw_name).suffix:
            raw_name = f"{raw_name}.md"
        if Path(raw_name).suffix.lower() not in (".md", ".markdown", ".txt"):
            raise HTTPException(status_code=400, detail="Extension autorisée pour création : .md ou .txt")
        try:
            folder_dir = _validate_target_folder(v.root, req.folder)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        folder_dir.mkdir(parents=True, exist_ok=True)
        target = safe_resolve_under(folder_dir, raw_name)

        title = req.title.strip() or Path(raw_name).stem.replace("-", " ").replace("_", " ")
        summary = req.summary.strip() or title
        fm: dict = {
            "title": title,
            "summary": summary,
            "sensitivity": req.sensitivity.value,
        }
        if req.tags:
            fm["tags"] = req.tags
        if req.lang:
            fm["lang"] = req.lang.strip().lower()
        if req.variant:
            fm["variant"] = req.variant.strip().lower()

        fm_yaml = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False).strip()
        target.write_text(f"---\n{fm_yaml}\n---\n\n{req.content.strip()}\n", encoding="utf-8")

        if folder_dir != v.root:
            _upsert_folder_index(
                folder_dir,
                raw_name,
                title=title,
                summary=summary,
                lang=req.lang or "",
                variant=req.variant or "",
                sensitivity=req.sensitivity.value,
                tags=req.tags,
            )

        rel_id = target.resolve().relative_to(v.root.resolve()).as_posix()
        return {"id": rel_id}

    def _resolve_doc_target(v: Vault, doc_id: str) -> Path:
        target = safe_resolve_under(v.root, doc_id)
        rel_parts = target.relative_to(v.root).parts
        if rel_parts and rel_parts[0] in _RESERVED_TOP_DIRS:
            raise ValueError(f"Reserved folder in '{doc_id}'")
        return target

    @app.post("/api/documents/move")
    def api_move_documents(req: BatchMoveRequest) -> dict:
        v = _vault()
        try:
            dest_dir = _validate_target_folder(v.root, req.target_folder)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        dest_dir.mkdir(parents=True, exist_ok=True)

        moved: list[dict[str, str]] = []
        errors: list[str] = []
        for doc_id in req.doc_ids:
            try:
                src = _resolve_doc_target(v, doc_id)
                if not src.is_file():
                    errors.append(f"Introuvable : {doc_id}")
                    continue
                dst = safe_resolve_under(dest_dir, src.name)
                if dst == src:
                    continue
                old_meta: dict = {}
                if src.parent != v.root:
                    old_idx, _ = load_folder_index(src.parent)
                    old_meta = dict(old_idx.get(src.name, {}))
                src.rename(dst)
                if src.parent != v.root:
                    _remove_folder_index_entry(src.parent, src.name)
                if dest_dir != v.root and old_meta:
                    _upsert_folder_index(
                        dest_dir,
                        dst.name,
                        title=old_meta.get("title"),
                        summary=old_meta.get("summary"),
                        lang=old_meta.get("lang"),
                        variant=old_meta.get("variant"),
                        sensitivity=old_meta.get("sensitivity"),
                        tags=old_meta.get("tags"),
                    )
                new_id = dst.resolve().relative_to(v.root.resolve()).as_posix()
                moved.append({"from": doc_id, "to": new_id})
            except ValueError as exc:
                errors.append(str(exc))
        return {"moved": moved, "errors": errors}

    @app.post("/api/documents/batch-delete")
    def api_batch_delete_documents(req: BatchDeleteRequest) -> dict:
        v = _vault()
        deleted: list[str] = []
        errors: list[str] = []
        for doc_id in req.doc_ids:
            try:
                target = _resolve_doc_target(v, doc_id)
                if not target.is_file():
                    errors.append(f"Introuvable : {doc_id}")
                    continue
                target.unlink()
                if target.parent != v.root:
                    _remove_folder_index_entry(target.parent, target.name)
                deleted.append(doc_id)
            except ValueError as exc:
                errors.append(str(exc))
        return {"deleted": deleted, "errors": errors}

    @app.get("/api/documents/{doc_id:path}")
    def api_get_document(doc_id: str) -> dict:
        v = _vault()
        try:
            target = safe_resolve_under(v.root, doc_id)
            rel_parts = target.relative_to(v.root).parts
            if rel_parts and rel_parts[0] in _RESERVED_TOP_DIRS:
                raise ValueError("Reserved folder")
            doc = v.resolve_document(doc_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        editable = doc.file_type in ("markdown", "text")
        raw_text = target.read_text(encoding="utf-8", errors="replace") if editable else None
        return {
            "id": doc.id,
            "title": doc.title,
            "summary": doc.summary,
            "file_type": doc.file_type,
            "lang": doc.lang or "",
            "variant": doc.variant or "",
            "sensitivity": doc.sensitivity.value,
            "tags": doc.tags,
            "editable": editable,
            "raw_text": raw_text,
            "extracted_text": doc.content,
            "warnings": doc.warnings,
        }

    @app.put("/api/documents/{doc_id:path}")
    def api_update_document(doc_id: str, req: UpdateDocumentRequest) -> dict:
        v = _vault()
        try:
            target = safe_resolve_under(v.root, doc_id)
            rel_parts = target.relative_to(v.root).parts
            if rel_parts and rel_parts[0] in _RESERVED_TOP_DIRS:
                raise ValueError("Reserved folder")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if not target.is_file():
            raise HTTPException(status_code=404, detail=f"Document '{doc_id}' introuvable.")

        if req.raw_text is not None:
            if target.suffix.lower() not in (".md", ".markdown", ".txt"):
                raise HTTPException(status_code=400, detail="Seuls les fichiers Markdown/texte sont éditables en brut.")
            target.write_text(req.raw_text, encoding="utf-8")

        if target.parent != v.root and any(
            x is not None for x in (req.title, req.summary, req.lang, req.variant, req.sensitivity, req.tags)
        ):
            _upsert_folder_index(
                target.parent,
                target.name,
                title=req.title,
                summary=req.summary,
                lang=req.lang,
                variant=req.variant,
                sensitivity=req.sensitivity.value if req.sensitivity else None,
                tags=req.tags,
            )

        doc = v.resolve_document(doc_id)
        return {"id": doc.id, "title": doc.title, "summary": doc.summary}

    @app.delete("/api/documents/{doc_id:path}")
    def api_delete_document(doc_id: str) -> dict:
        v = _vault()
        try:
            target = safe_resolve_under(v.root, doc_id)
            rel_parts = target.relative_to(v.root).parts
            if rel_parts and rel_parts[0] in _RESERVED_TOP_DIRS:
                raise ValueError("Reserved folder")
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if not target.is_file():
            raise HTTPException(status_code=404, detail=f"Document '{doc_id}' introuvable.")

        target.unlink()
        if target.parent != v.root:
            _remove_folder_index_entry(target.parent, target.name)
        return {"deleted": doc_id}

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
