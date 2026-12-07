"""Centralized skill management and CLI symlink synchronization."""

from __future__ import annotations

from importlib import resources
from pathlib import Path
import shutil
from pydantic import BaseModel

from conper.extractor import parse_markdown_frontmatter

CLI_SKILL_DIRS: dict[str, Path] = {
    "antigravity": Path.home() / ".gemini" / "config" / "skills",
    "claude-code": Path.home() / ".claude" / "skills",
    "cursor": Path.home() / ".cursor" / "skills",
    "codex": Path.home() / ".agents" / "skills",
    "gemini-cli": Path.home() / ".gemini" / "skills",
}

_PROTECTED_SKILLS = {"skill-advisor"}


class SkillInfo(BaseModel):
    """Metadata and body for a centralized skill stored under ``skills/<name>/SKILL.md``."""

    name: str
    description: str
    path: Path
    body: str
    disable_model_invocation: bool = False


def _bundled_humanizer_text() -> str:
    data_file = resources.files("conper.data.skills.humanizer").joinpath("SKILL.md")
    return data_file.read_text(encoding="utf-8")


def install_bundled_humanizer(vault_root: Path, overwrite: bool = False) -> Path:
    """Install the bundled EN+FR ``humanizer`` skill into ``vault_root/skills/humanizer/SKILL.md``."""
    dest = vault_root.expanduser().resolve() / "skills" / "humanizer" / "SKILL.md"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if overwrite or not dest.exists():
        dest.write_text(_bundled_humanizer_text(), encoding="utf-8")
    return dest


def _load_skill_dir(skill_dir: Path) -> SkillInfo | None:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return None
    raw = skill_md.read_text(encoding="utf-8", errors="replace")
    meta, body, _ = parse_markdown_frontmatter(raw)
    name = str(meta.get("name") or skill_dir.name).strip()
    description = str(meta.get("description") or "").strip()
    disable_auto = bool(meta.get("disable-model-invocation", False))
    return SkillInfo(
        name=name,
        description=description,
        path=skill_md.resolve(),
        body=body.strip(),
        disable_model_invocation=disable_auto,
    )


def list_skills(vault_root: Path) -> list[SkillInfo]:
    """List all skills stored in ``vault_root/skills/``."""
    skills_dir = vault_root.expanduser().resolve() / "skills"
    if not skills_dir.exists():
        return []
    items: list[SkillInfo] = []
    for entry in sorted(skills_dir.iterdir()):
        if entry.is_dir():
            info = _load_skill_dir(entry)
            if info is not None:
                items.append(info)
    return items


def get_skill(vault_root: Path, name: str) -> SkillInfo:
    """Load a single centralized skill by directory or frontmatter name."""
    for skill in list_skills(vault_root):
        if skill.name == name or skill.path.parent.name == name:
            return skill
    raise FileNotFoundError(f"Skill '{name}' not found in {vault_root / 'skills'}.")


def import_skills(
    source_dir: Path,
    vault_root: Path,
    names: list[str] | None = None,
    dry_run: bool = False,
    overwrite: bool = False,
) -> dict[str, list[str]]:
    """Copy skills from an existing CLI skills folder into ``vault_root/skills/`` non-destructively."""
    src_root = source_dir.expanduser().resolve()
    dest_root = vault_root.expanduser().resolve() / "skills"
    if not src_root.exists():
        raise FileNotFoundError(f"Source skills directory does not exist: {src_root}")

    wanted = set(names) if names else None
    result: dict[str, list[str]] = {"imported": [], "skipped": [], "would_import": []}

    for entry in sorted(src_root.iterdir()):
        if not entry.is_dir():
            continue
        skill_name = entry.name
        if wanted is not None and skill_name not in wanted:
            continue
        if skill_name in _PROTECTED_SKILLS or not (entry / "SKILL.md").is_file():
            result["skipped"].append(skill_name)
            continue

        target = dest_root / skill_name
        if target.exists() and not overwrite:
            result["skipped"].append(skill_name)
            continue

        if dry_run:
            result["would_import"].append(skill_name)
            continue

        dest_root.mkdir(parents=True, exist_ok=True)
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(entry, target, symlinks=False)
        result["imported"].append(skill_name)

    return result


def sync_skills(
    vault_root: Path,
    target_dir: Path,
    dry_run: bool = False,
    force: bool = False,
) -> dict[str, list[str]]:
    """Symlink centralized vault skills into a CLI's skills folder.

    Preserves ``skill-advisor`` and sibling rules (e.g. ``skill-gate.md``), and never
    replaces existing non-symlink directories unless ``force=True``.
    """
    src_root = vault_root.expanduser().resolve() / "skills"
    dst_root = target_dir.expanduser().resolve()
    result: dict[str, list[str]] = {"linked": [], "skipped": [], "would_link": []}

    if not src_root.exists():
        return result

    for entry in sorted(src_root.iterdir()):
        if not entry.is_dir() or not (entry / "SKILL.md").is_file():
            continue
        skill_name = entry.name
        if skill_name in _PROTECTED_SKILLS:
            result["skipped"].append(skill_name)
            continue

        link_path = dst_root / skill_name
        if link_path.exists() or link_path.is_symlink():
            if link_path.is_symlink():
                if link_path.resolve() == entry.resolve():
                    result["skipped"].append(skill_name)
                    continue
                if dry_run:
                    result["would_link"].append(skill_name)
                    continue
                link_path.unlink()
            else:
                if not force:
                    result["skipped"].append(skill_name)
                    continue
                if dry_run:
                    result["would_link"].append(skill_name)
                    continue
                shutil.rmtree(link_path)

        if dry_run:
            result["would_link"].append(skill_name)
            continue

        dst_root.mkdir(parents=True, exist_ok=True)
        link_path.symlink_to(entry.resolve(), target_is_directory=True)
        result["linked"].append(skill_name)

    return result
