"""Document, YAML frontmatter, folder index, and cached PDF text extraction."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal
from pypdf import PdfReader
import yaml

from conper.models import Document, Sensitivity

SUPPORTED_EXTENSIONS = {".md", ".markdown", ".pdf", ".txt"}


def parse_markdown_frontmatter(raw: str) -> tuple[dict[str, Any], str, list[str]]:
    """Parse optional YAML frontmatter at the top of a Markdown file."""
    warnings: list[str] = []
    if not raw.startswith("---"):
        return {}, raw, warnings

    lines = raw.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return {}, raw, warnings

    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break

    if end_idx is None:
        return {}, raw, warnings

    yaml_block = "".join(lines[1:end_idx])
    body = "".join(lines[end_idx + 1 :])
    try:
        parsed = yaml.safe_load(yaml_block)
    except yaml.YAMLError as exc:
        warnings.append(f"Malformed YAML frontmatter ignored: {exc}")
        return {}, body, warnings

    if parsed is None:
        return {}, body, warnings
    if not isinstance(parsed, dict):
        warnings.append("YAML frontmatter must be a mapping; ignored.")
        return {}, body, warnings
    return parsed, body, warnings


def load_folder_index(folder: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Read optional ``_index.yaml`` mapping filenames to 1-line summaries and metadata."""
    warnings: list[str] = []
    index_path = folder / "_index.yaml"
    if not index_path.exists():
        return {}, warnings

    try:
        data = yaml.safe_load(index_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        warnings.append(f"Malformed _index.yaml in {folder.name}: {exc}")
        return {}, warnings

    if data is None:
        return {}, warnings
    if not isinstance(data, dict):
        warnings.append(f"_index.yaml in {folder.name} must be a mapping.")
        return {}, warnings

    normalized: dict[str, dict[str, Any]] = {}
    for key, value in data.items():
        if isinstance(value, str):
            normalized[str(key)] = {"summary": value}
        elif isinstance(value, dict):
            normalized[str(key)] = dict(value)
    return normalized, warnings


def extract_pdf_text(pdf_path: Path, cache_dir: Path) -> tuple[str, list[str]]:
    """Extract text from a PDF file with a local mtime/size JSON cache."""
    warnings: list[str] = []
    stat = pdf_path.stat()
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(str(pdf_path.resolve()).encode("utf-8")).hexdigest()[:24]
    cache_file = cache_dir / f"{key}.json"

    if cache_file.exists():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if (
                cached.get("mtime_ns") == stat.st_mtime_ns
                and cached.get("size") == stat.st_size
            ):
                return str(cached.get("text", "")), list(cached.get("warnings", []))
        except (OSError, json.JSONDecodeError):
            pass

    text_parts: list[str] = []
    try:
        reader = PdfReader(str(pdf_path))
        if reader.is_encrypted:
            warnings.append(f"PDF is encrypted and could not be extracted: {pdf_path.name}")
        else:
            for page in reader.pages:
                extracted = page.extract_text() or ""
                if extracted.strip():
                    text_parts.append(extracted.strip())
    except Exception as exc:
        warnings.append(f"Failed to extract PDF '{pdf_path.name}': {exc}")

    full_text = "\n\n".join(text_parts).strip()
    if not full_text and not warnings:
        warnings.append(f"No extractable text found in PDF '{pdf_path.name}'.")

    payload = {
        "mtime_ns": stat.st_mtime_ns,
        "size": stat.st_size,
        "text": full_text,
        "warnings": warnings,
    }
    try:
        cache_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return full_text, warnings


def _load_sidecar_meta(file_path: Path) -> tuple[dict[str, Any], list[str]]:
    """Load optional ``<filename>.meta.yaml`` metadata sidecar."""
    sidecar = file_path.parent / f"{file_path.name}.meta.yaml"
    if not sidecar.exists():
        return {}, []
    try:
        data = yaml.safe_load(sidecar.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        return {}, [f"Malformed sidecar YAML '{sidecar.name}': {exc}"]
    if isinstance(data, dict):
        return data, []
    return {}, [f"Sidecar '{sidecar.name}' must be a mapping."]


def _first_nonempty_line(text: str, limit: int = 140) -> str:
    for line in text.splitlines():
        clean = line.strip().lstrip("#").strip()
        if clean:
            return clean[:limit]
    return ""


def _coerce_sensitivity(raw: Any) -> Sensitivity:
    val = str(raw or "standard").strip().lower()
    if val in ("public", "standard", "private"):
        return Sensitivity(val)
    return Sensitivity.STANDARD


def load_document(
    vault_root: Path,
    file_path: Path,
    cache_dir: Path,
    folder_index: dict[str, dict[str, Any]] | None = None,
) -> Document:
    """Load a Markdown, PDF, or text file into a normalized ``Document``.

    Metadata precedence: ``.meta.yaml`` sidecar > frontmatter > ``_index.yaml`` > fallback.
    """
    rel_id = file_path.resolve().relative_to(vault_root.resolve()).as_posix()
    warnings: list[str] = []
    suffix = file_path.suffix.lower()

    frontmatter: dict[str, Any] = {}
    file_type: Literal["markdown", "pdf", "text"] = "text"
    content = ""

    if suffix in (".md", ".markdown"):
        file_type = "markdown"
        raw = file_path.read_text(encoding="utf-8", errors="replace")
        frontmatter, content, fm_warnings = parse_markdown_frontmatter(raw)
        warnings.extend(fm_warnings)
    elif suffix == ".pdf":
        file_type = "pdf"
        content, pdf_warnings = extract_pdf_text(file_path, cache_dir)
        warnings.extend(pdf_warnings)
    else:
        file_type = "text"
        content = file_path.read_text(encoding="utf-8", errors="replace")

    idx_meta = (folder_index or {}).get(file_path.name, {})
    sidecar_meta, sidecar_warnings = _load_sidecar_meta(file_path)
    warnings.extend(sidecar_warnings)

    merged: dict[str, Any] = {}
    merged.update(idx_meta)
    merged.update(frontmatter)
    merged.update(sidecar_meta)

    title = str(merged.get("title") or file_path.stem.replace("-", " ").replace("_", " ").strip())
    summary = str(merged.get("summary") or _first_nonempty_line(content) or title)

    if not content and summary:
        content = f"[Texte indisponible dans le fichier — resume] {summary}"

    raw_tags = merged.get("tags") or []
    if isinstance(raw_tags, str):
        tags = [t.strip() for t in raw_tags.split(",") if t.strip()]
    else:
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]

    lang = str(merged["lang"]).strip().lower() if merged.get("lang") else None
    variant = str(merged["variant"]).strip().lower() if merged.get("variant") else None
    sensitivity = _coerce_sensitivity(merged.get("sensitivity"))
    try:
        priority = int(merged.get("priority", 50))
    except (TypeError, ValueError):
        priority = 50
    updated_at = str(merged["updated_at"]) if merged.get("updated_at") else None

    return Document(
        id=rel_id,
        path=file_path.resolve(),
        title=title,
        summary=summary,
        content=content.strip(),
        file_type=file_type,
        tags=tags,
        lang=lang,
        variant=variant,
        sensitivity=sensitivity,
        priority=priority,
        updated_at=updated_at,
        warnings=warnings,
    )
