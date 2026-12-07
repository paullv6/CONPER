"""Vault management, profile loading, full-text search, and ID detection."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any
import unicodedata
import yaml

from conper.config import safe_resolve_under
from conper.extractor import SUPPORTED_EXTENSIONS, load_document, load_folder_index
from conper.models import Document, LoadMode, Profile, ProfileSource, Sensitivity
from conper.privacy import redact_pii

_RESERVED_TOP_DIRS = {"skills", "profiles", "proposals", "targets", ".conper-cache", ".git"}

_DEFAULT_FOLDERS = [
    "cvs",
    "lettres-motivation",
    "cours",
    "projets-github",
    "style",
    "skills",
    "profiles",
    "proposals",
]


def _normalize_search(text: str) -> str:
    nfkd = unicodedata.normalize("NFD", text.lower())
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _write_if_missing(path: Path, content: str) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def init_vault(vault_path: Path, install_humanizer: bool = True) -> Path:
    """Create a CONPER personal vault skeleton non-destructively."""
    root = vault_path.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)

    for folder in _DEFAULT_FOLDERS:
        (root / folder).mkdir(parents=True, exist_ok=True)

    _write_if_missing(
        root / ".gitignore",
        ".conper-cache/\n*.pyc\n__pycache__/\n",
    )

    _write_if_missing(
        root / "profil.md",
        """---
id: profil
title: Profil personnel
summary: Identite, formation, experiences cles et stack technique.
tags: [profil, identite]
sensitivity: public
priority: 100
---
# Profil personnel

- Nom : [Prenom Nom]
- Formation : [Diplome / Ecole / Universite]
- Competences principales : [Python, SQL, ML, ...]
- Projets marquants : [A completer]
""",
    )

    _write_if_missing(
        root / "criteres-stage.md",
        """---
id: criteres-stage
title: Criteres de recherche de stage
summary: Duree, disponibilites, postes cibles et localisation.
tags: [stage, criteres]
sensitivity: standard
priority: 95
---
# Criteres de recherche de stage

- Postes cibles : [ex. Stage Data / ML / Backend]
- Duree & debut : [ex. 4 a 6 mois des avril]
- Localisation : [Paris / Remote / ...]
""",
    )

    for folder in ("cvs", "lettres-motivation", "cours", "projets-github", "style"):
        _write_if_missing(
            root / folder / "_index.yaml",
            "# Index 1-ligne par fichier pour le chargement catalogue (progressive disclosure).\n"
            "# exemple.pdf:\n"
            "#   title: Titre lisible\n"
            "#   summary: Description en 1 ligne.\n"
            "#   tags: [tag1, tag2]\n"
            "#   lang: fr\n"
            "#   sensitivity: standard\n",
        )

    _write_if_missing(
        root / "profiles/recherche-de-stage.yaml",
        """id: recherche-de-stage
name: Recherche de stage
description: Profil routeur pour candidatures, CV, lettres de motivation et entretiens.
default_sensitivity: standard
skills:
  - humanizer
sources:
  - path: profil.md
    mode: always
  - path: criteres-stage.md
    mode: always
  - path: cvs
    mode: always
  - path: style
    mode: always
  - path: cours
    mode: catalog
  - path: projets-github
    mode: catalog
  - path: lettres-motivation
    mode: catalog
""",
    )

    if install_humanizer:
        from conper.skills import install_bundled_humanizer

        install_bundled_humanizer(root, overwrite=False)

    return root


class Vault:
    """Read, search, and resolve documents and profiles in a CONPER vault."""

    def __init__(self, root: Path) -> None:
        self.root = root.expanduser().resolve()
        self.cache_dir = self.root / ".conper-cache"

    def extra_pii_patterns(self) -> list[str]:
        """Load optional literal PII patterns from ``vault.yaml`` if present."""
        cfg = self.root / "vault.yaml"
        if not cfg.exists():
            return []
        try:
            data = yaml.safe_load(cfg.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            return []
        if isinstance(data, dict) and isinstance(data.get("pii_literals"), list):
            return [str(x) for x in data["pii_literals"] if str(x).strip()]
        return []

    def list_profiles(self) -> list[Profile]:
        """List all YAML profile manifests under ``profiles/``."""
        prof_dir = self.root / "profiles"
        if not prof_dir.exists():
            return []
        profiles: list[Profile] = []
        for path in sorted(prof_dir.iterdir()):
            if path.suffix.lower() not in (".yaml", ".yml"):
                continue
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if not isinstance(data, dict):
                continue
            data.setdefault("id", path.stem)
            data.setdefault("name", path.stem.replace("-", " ").title())
            profiles.append(Profile.model_validate(data))
        return profiles

    def get_profile(self, profile_id: str) -> Profile:
        """Load a profile by ID."""
        for profile in self.list_profiles():
            if profile.id == profile_id:
                return profile
        raise FileNotFoundError(f"Profile '{profile_id}' not found in {self.root / 'profiles'}.")

    def _is_vault_doc_file(self, path: Path) -> bool:
        if not path.is_file():
            return False
        if path.name.startswith(".") or path.name == "_index.yaml" or path.name.endswith(".meta.yaml"):
            return False
        if path.suffix.lower() not in SUPPORTED_EXTENSIONS:
            return False
        rel_parts = path.relative_to(self.root).parts
        if rel_parts and rel_parts[0] in _RESERVED_TOP_DIRS:
            return False
        if any(part.startswith(".") for part in rel_parts):
            return False
        return True

    def list_documents(
        self,
        folder: str | None = None,
        max_sensitivity: Sensitivity = Sensitivity.PRIVATE,
    ) -> list[Document]:
        """List all supported vault documents (optionally scoped to a subfolder)."""
        if folder:
            base = safe_resolve_under(self.root, folder)
            if not base.exists():
                return []
            candidates = [base] if base.is_file() else sorted(base.rglob("*"))
        else:
            candidates = sorted(self.root.rglob("*"))

        folder_cache: dict[Path, dict[str, dict[str, Any]]] = {}
        docs: list[Document] = []
        for file_path in candidates:
            if not self._is_vault_doc_file(file_path):
                continue
            parent = file_path.parent
            if parent not in folder_cache:
                idx, _ = load_folder_index(parent)
                folder_cache[parent] = idx
            doc = load_document(self.root, file_path, self.cache_dir, folder_index=folder_cache[parent])
            if doc.sensitivity.allows(max_sensitivity):
                docs.append(doc)

        docs.sort(key=lambda d: (-d.priority, d.id))
        return docs

    def resolve_document(self, doc_id: str) -> Document:
        """Resolve an exact relative document ID or unambiguous stem inside the vault."""
        clean = doc_id.strip()
        while clean.startswith("./"):
            clean = clean[2:]
        candidate = safe_resolve_under(self.root, clean)
        if candidate.is_file() and self._is_vault_doc_file(candidate):
            idx, _ = load_folder_index(candidate.parent)
            return load_document(self.root, candidate, self.cache_dir, folder_index=idx)

        # Try unambiguous stem match (e.g. "cours/tp-nlp-camembert" -> "cours/tp-nlp-camembert.pdf")
        all_docs = self.list_documents(max_sensitivity=Sensitivity.PRIVATE)
        stem_matches = [
            d for d in all_docs
            if d.id.rsplit(".", 1)[0] == clean
        ]
        if len(stem_matches) == 1:
            return stem_matches[0]
        if len(stem_matches) > 1:
            raise ValueError(f"Ambiguous document ID '{doc_id}': {[d.id for d in stem_matches]}")

        raise FileNotFoundError(f"Document '{doc_id}' not found in vault.")

    def read_documents(
        self,
        doc_ids: list[str],
        max_sensitivity: Sensitivity = Sensitivity.PRIVATE,
        redact: bool = False,
    ) -> tuple[list[Document], list[str]]:
        """Read multiple documents by ID, returning ``(docs, warnings)``."""
        docs: list[Document] = []
        warnings: list[str] = []
        extra = self.extra_pii_patterns() if redact else []

        for raw_id in doc_ids:
            try:
                doc = self.resolve_document(raw_id)
            except (FileNotFoundError, ValueError) as exc:
                warnings.append(str(exc))
                continue

            if not doc.sensitivity.allows(max_sensitivity):
                warnings.append(
                    f"Document '{doc.id}' blocked by sensitivity level '{max_sensitivity.value}'."
                )
                continue

            if redact:
                doc = doc.model_copy(
                    update={
                        "content": redact_pii(doc.content, extra_patterns=extra),
                        "summary": redact_pii(doc.summary, extra_patterns=extra),
                    }
                )
            docs.append(doc)
        return docs, warnings

    def search(
        self,
        query: str,
        folder: str | None = None,
        max_sensitivity: Sensitivity = Sensitivity.PRIVATE,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Perform lightweight accent-tolerant keyword search across vault documents."""
        tokens = [t for t in re.split(r"\s+", _normalize_search(query)) if t]
        if not tokens:
            return []

        docs = self.list_documents(folder=folder, max_sensitivity=max_sensitivity)
        scored: list[tuple[int, Document, str]] = []
        for doc in docs:
            title_n = _normalize_search(doc.title)
            summary_n = _normalize_search(doc.summary)
            tags_n = _normalize_search(" ".join(doc.tags))
            content_n = _normalize_search(doc.content)

            score = 0
            for tok in tokens:
                if tok in title_n:
                    score += 5
                if tok in tags_n:
                    score += 4
                if tok in summary_n:
                    score += 3
                if tok in content_n:
                    score += 1 + min(3, content_n.count(tok))

            if score > 0:
                snippet = _make_snippet(doc.content, tokens[0])
                scored.append((score, doc, snippet))

        scored.sort(key=lambda item: (-item[0], -item[1].priority, item[1].id))
        return [
            {
                "id": doc.id,
                "title": doc.title,
                "summary": doc.summary,
                "tags": doc.tags,
                "score": score,
                "snippet": snippet,
            }
            for score, doc, snippet in scored[:limit]
        ]

    def extract_ids_from_text(self, pasted_text: str) -> list[str]:
        """Detect valid vault document IDs referenced inside a pasted LLM response."""
        docs = self.list_documents(max_sensitivity=Sensitivity.PRIVATE)
        if not docs or not pasted_text.strip():
            return []

        hits: list[tuple[int, str]] = []
        seen: set[str] = set()
        for doc in docs:
            idx = pasted_text.find(doc.id)
            if idx != -1 and doc.id not in seen:
                hits.append((idx, doc.id))
                seen.add(doc.id)
                continue
            stem = doc.id.rsplit(".", 1)[0]
            pattern = re.compile(rf"(?<![\w/\-]){re.escape(stem)}(?![\w/\-\.])")
            m = pattern.search(pasted_text)
            if m and doc.id not in seen:
                hits.append((m.start(), doc.id))
                seen.add(doc.id)

        hits.sort(key=lambda pair: pair[0])
        return [doc_id for _, doc_id in hits]


def _make_snippet(content: str, token_norm: str, radius: int = 90) -> str:
    content_norm = _normalize_search(content)
    pos = content_norm.find(token_norm)
    if pos == -1:
        return content[: radius * 2].replace("\n", " ").strip()
    start = max(0, pos - radius)
    end = min(len(content), pos + len(token_norm) + radius)
    snippet = content[start:end].replace("\n", " ").strip()
    if start > 0:
        snippet = "..." + snippet
    if end < len(content):
        snippet = snippet + "..."
    return snippet
