"""GitHub README synchronization into projets-github/ via gh CLI."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import subprocess
from typing import Any, Callable
import yaml

from conper.extractor import load_folder_index

GhRunner = Callable[[list[str]], str]


def _default_gh_runner(args: list[str]) -> str:
    proc = subprocess.run(
        ["gh", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return proc.stdout


def _safe_filename(name: str) -> str:
    return "".join(ch if ch.isalnum() or ch in ("-", "_", ".") else "-" for ch in name).strip("-")


def sync_github_readmes(
    vault_root: Path,
    username: str | None = None,
    repos: list[str] | None = None,
    limit: int = 30,
    include_private: bool = False,
    runner: GhRunner | None = None,
) -> dict[str, Any]:
    """Fetch GitHub repository READMEs into ``vault_root/projets-github/``.

    Preserves existing manual Markdown files and manual ``_index.yaml`` entries.
    """
    gh = runner or _default_gh_runner
    root = vault_root.expanduser().resolve()
    proj_dir = root / "projets-github"
    proj_dir.mkdir(parents=True, exist_ok=True)

    owner = username or gh(["api", "user", "--jq", ".login"]).strip()
    list_args = [
        "repo",
        "list",
        owner,
        "--limit",
        str(limit),
        "--json",
        "name,description,url,primaryLanguage,repositoryTopics,isPrivate,updatedAt",
    ]
    if not include_private:
        list_args.extend(["--visibility", "public"])

    raw_repos = json.loads(gh(list_args))
    wanted = {r.lower() for r in repos} if repos else None

    existing_index, _ = load_folder_index(proj_dir)
    index_data: dict[str, dict[str, Any]] = dict(existing_index)

    synced: list[str] = []
    skipped: list[str] = []
    errors: list[str] = []

    for repo in raw_repos:
        name = str(repo.get("name", "")).strip()
        if not name:
            continue
        if wanted is not None and name.lower() not in wanted:
            continue
        if not include_private and repo.get("isPrivate"):
            skipped.append(name)
            continue

        try:
            b64_content = gh(["api", f"repos/{owner}/{name}/readme", "--jq", ".content"]).strip()
            readme_text = base64.b64decode(b64_content).decode("utf-8", errors="replace").strip()
        except Exception as exc:
            skipped.append(name)
            errors.append(f"{name}: {exc}")
            continue

        description = str(repo.get("description") or "").strip()
        url = str(repo.get("url") or f"https://github.com/{owner}/{name}")
        primary_lang = (repo.get("primaryLanguage") or {}).get("name")
        topics = [
            str(t.get("name", "")).strip()
            for t in (repo.get("repositoryTopics") or [])
            if isinstance(t, dict) and t.get("name")
        ]
        tags = ["github"]
        if primary_lang:
            tags.append(str(primary_lang).lower())
        for topic in topics:
            if topic.lower() not in tags:
                tags.append(topic.lower())

        summary = description or f"Projet GitHub {name} ({primary_lang or 'code'})."
        updated_at = str(repo.get("updatedAt") or "")
        filename = f"{_safe_filename(name)}.md"

        frontmatter = yaml.safe_dump(
            {
                "title": name,
                "summary": summary,
                "source": "github",
                "url": url,
                "tags": tags,
                "sensitivity": "public",
                "updated_at": updated_at,
            },
            allow_unicode=True,
            sort_keys=False,
        ).strip()

        doc_text = f"---\n{frontmatter}\n---\n\n{readme_text}\n"
        (proj_dir / filename).write_text(doc_text, encoding="utf-8")

        index_data[filename] = {
            "title": name,
            "summary": summary,
            "tags": tags,
            "sensitivity": "public",
        }
        synced.append(filename)

    (proj_dir / "_index.yaml").write_text(
        yaml.safe_dump(index_data, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )

    return {
        "owner": owner,
        "synced": synced,
        "skipped": skipped,
        "errors": errors,
    }
