"""Tests for centralized skills management and bundled humanizer (EN+FR)."""

from __future__ import annotations

from pathlib import Path
import pytest

from conper.skills import (
    get_skill,
    import_skills,
    install_bundled_humanizer,
    list_skills,
    sync_skills,
)


def test_install_bundled_humanizer_has_en_and_fr_rules(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    skill_path = install_bundled_humanizer(vault)
    assert skill_path.exists()
    content = skill_path.read_text(encoding="utf-8")
    assert "humanizer" in content.lower()
    assert "force de proposition" in content.lower()
    assert "delve" in content.lower()

    skills = list_skills(vault)
    assert [s.name for s in skills] == ["humanizer"]
    info = get_skill(vault, "humanizer")
    assert "humanizer" == info.name


def test_import_skills_dry_run_and_skips_skill_advisor(tmp_path: Path) -> None:
    src = tmp_path / "cli_skills"
    (src / "tdd").mkdir(parents=True)
    (src / "tdd/SKILL.md").write_text("---\nname: tdd\ndescription: Test first\n---\n# TDD\n", encoding="utf-8")
    (src / "skill-advisor").mkdir(parents=True)
    (src / "skill-advisor/SKILL.md").write_text("---\nname: skill-advisor\ndescription: Router\n---\n# Router\n", encoding="utf-8")

    vault = tmp_path / "vault"
    vault.mkdir()

    dry = import_skills(src, vault, dry_run=True)
    assert "tdd" in dry["would_import"]
    assert not (vault / "skills/tdd").exists()

    real = import_skills(src, vault, dry_run=False)
    assert "tdd" in real["imported"]
    assert "skill-advisor" in real["skipped"]
    assert (vault / "skills/tdd/SKILL.md").exists()
    assert not (vault / "skills/skill-advisor").exists()


def test_sync_skills_preserves_skill_advisor_and_rules(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    install_bundled_humanizer(vault)

    cli_root = tmp_path / ".gemini/config"
    skills_dir = cli_root / "skills"
    rules_dir = cli_root / "rules"
    skills_dir.mkdir(parents=True)
    rules_dir.mkdir(parents=True)

    gate_file = rules_dir / "skill-gate.md"
    gate_file.write_text("# Keep intact", encoding="utf-8")

    advisor_dir = skills_dir / "skill-advisor"
    advisor_dir.mkdir()
    (advisor_dir / "SKILL.md").write_text("# Advisor", encoding="utf-8")

    # Dry run creates nothing
    dry = sync_skills(vault, skills_dir, dry_run=True)
    assert "humanizer" in dry["would_link"]
    assert not (skills_dir / "humanizer").exists()

    # Real sync creates symlink for humanizer and leaves skill-advisor & rules untouched
    res = sync_skills(vault, skills_dir, dry_run=False)
    assert "humanizer" in res["linked"]
    assert (skills_dir / "humanizer").is_symlink()
    assert gate_file.read_text(encoding="utf-8") == "# Keep intact"
    assert (advisor_dir / "SKILL.md").exists()

    # Pre-existing real directory in target is NOT overwritten without force=True
    (vault / "skills/custom").mkdir(parents=True)
    (vault / "skills/custom/SKILL.md").write_text("---\nname: custom\ndescription: x\n---\n# Custom\n", encoding="utf-8")
    real_dir = skills_dir / "custom"
    real_dir.mkdir()
    (real_dir / "SKILL.md").write_text("# Local Real Dir", encoding="utf-8")

    res2 = sync_skills(vault, skills_dir, dry_run=False, force=False)
    assert "custom" in res2["skipped"]
    assert not real_dir.is_symlink()

    res3 = sync_skills(vault, skills_dir, dry_run=False, force=True)
    assert "custom" in res3["linked"]
    assert real_dir.is_symlink()
