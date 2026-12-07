"""Tests for GitHub README synchronization via gh CLI runner."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import yaml

from conper.github_sync import sync_github_readmes


def test_sync_github_readmes_preserves_manual_files_and_handles_missing_readme(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    proj_dir = vault / "projets-github"
    proj_dir.mkdir(parents=True)

    # Pre-existing manual file and _index.yaml entry
    (proj_dir / "manual-project.md").write_text("# Manual Project\n", encoding="utf-8")
    (proj_dir / "_index.yaml").write_text(
        "manual-project.md:\n  title: Manual Project\n  summary: Projet ajoute manuellement.\n  tags: [manual]\n",
        encoding="utf-8",
    )

    repos_payload = [
        {
            "name": "skill-advisor",
            "description": "Smart skill router for agent CLIs.",
            "url": "https://github.com/paullv6/Skill-advisor",
            "primaryLanguage": {"name": "Python"},
            "repositoryTopics": [{"name": "llm"}, {"name": "cli"}],
            "isPrivate": False,
            "updatedAt": "2026-11-30T10:00:00Z",
        },
        {
            "name": "empty-repo",
            "description": "Repo without README",
            "url": "https://github.com/paullv6/empty-repo",
            "primaryLanguage": {"name": "Go"},
            "repositoryTopics": [],
            "isPrivate": False,
            "updatedAt": "2026-10-01T10:00:00Z",
        },
    ]
    readme_b64 = base64.b64encode(b"# Skill Advisor\n\nCuts prompt bloat by 80%.").decode("ascii")

    def fake_runner(args: list[str]) -> str:
        if args[:2] == ["repo", "list"]:
            return json.dumps(repos_payload)
        if args[:2] == ["api", "repos/paullv6/skill-advisor/readme"]:
            return readme_b64
        if args[:2] == ["api", "repos/paullv6/empty-repo/readme"]:
            raise RuntimeError("HTTP 404: Not Found")
        if args[:2] == ["api", "user"]:
            return "paullv6"
        raise AssertionError(f"Unexpected gh call: {args}")

    result = sync_github_readmes(vault, username="paullv6", runner=fake_runner)
    assert "skill-advisor.md" in result["synced"]
    assert "empty-repo" in result["skipped"]

    synced_file = proj_dir / "skill-advisor.md"
    assert synced_file.exists()
    text = synced_file.read_text(encoding="utf-8")
    assert "Cuts prompt bloat by 80%." in text
    assert "https://github.com/paullv6/Skill-advisor" in text

    index = yaml.safe_load((proj_dir / "_index.yaml").read_text(encoding="utf-8"))
    assert "manual-project.md" in index
    assert "skill-advisor.md" in index
    assert (proj_dir / "manual-project.md").exists()
