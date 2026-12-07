"""Human-reviewed proposals inbox and zero-API-key meta-prompts."""

from __future__ import annotations

from datetime import datetime, timezone
import difflib
from pathlib import Path
import re
from typing import Literal
import yaml

from conper.config import safe_resolve_under
from conper.extractor import load_folder_index
from conper.models import Proposal
from conper.vault import Vault


def _slugify(text: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-")
    return (clean or "update")[:36]


def _proposals_dir(vault_root: Path) -> Path:
    d = vault_root.expanduser().resolve() / "proposals"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _proposal_path(vault_root: Path, proposal_id: str) -> Path:
    return safe_resolve_under(_proposals_dir(vault_root), f"{proposal_id}.yaml")


def _compute_new_text(vault_root: Path, proposal: Proposal) -> tuple[str, str]:
    """Return ``(current_text, proposed_text)`` for ``proposal`` without writing to disk."""
    target = safe_resolve_under(vault_root, proposal.target_path)
    current = target.read_text(encoding="utf-8") if target.exists() else ""

    if proposal.action == "create":
        return current, proposal.content
    if proposal.action == "update":
        return current, proposal.content
    if proposal.action == "append":
        sep = "" if (not current or current.endswith("\n")) else "\n"
        addition = proposal.content if proposal.content.endswith("\n") else proposal.content + "\n"
        return current, f"{current}{sep}{addition}"
    if proposal.action == "index_entry":
        existing, _ = load_folder_index(target.parent)
        patch = yaml.safe_load(proposal.content) or {}
        if not isinstance(patch, dict):
            raise ValueError("index_entry proposal content must be a YAML mapping.")
        merged = dict(existing)
        merged.update(patch)
        proposed = yaml.safe_dump(merged, allow_unicode=True, sort_keys=False)
        return current, proposed

    raise ValueError(f"Unsupported proposal action: {proposal.action}")


def create_proposal(
    vault_root: Path,
    *,
    action: Literal["create", "update", "append", "index_entry"],
    target_path: str,
    content: str,
    rationale: str,
    source: str = "manual",
) -> Proposal:
    """Write a pending proposal YAML inside ``proposals/`` without mutating ``target_path``."""
    safe_resolve_under(vault_root, target_path)
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y%m%d-%H%M%S-%f")
    slug = _slugify(Path(target_path).stem or action)
    prop_id = f"{stamp}-{slug}"

    proposal = Proposal(
        id=prop_id,
        created_at=now.isoformat(),
        status="pending",
        action=action,
        target_path=target_path,
        rationale=rationale,
        content=content,
        source=source,
    )
    out = _proposal_path(vault_root, prop_id)
    out.write_text(
        yaml.safe_dump(proposal.model_dump(mode="json"), allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return proposal


def list_proposals(vault_root: Path, status: str | None = None) -> list[Proposal]:
    """List proposals stored under ``proposals/``, optionally filtered by status."""
    p_dir = _proposals_dir(vault_root)
    items: list[Proposal] = []
    for path in sorted(p_dir.glob("*.yaml"), reverse=True):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            continue
        prop = Proposal.model_validate(data)
        if status is None or prop.status == status:
            items.append(prop)
    return items


def get_proposal(vault_root: Path, proposal_id: str) -> Proposal:
    """Load a single proposal by ID."""
    path = _proposal_path(vault_root, proposal_id)
    if not path.exists():
        raise FileNotFoundError(f"Proposal '{proposal_id}' not found.")
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return Proposal.model_validate(data)


def render_proposal_diff(vault_root: Path, proposal: Proposal) -> str:
    """Compute a unified diff comparing current file content with proposed content."""
    current, proposed = _compute_new_text(vault_root, proposal)
    diff_lines = difflib.unified_diff(
        current.splitlines(keepends=True),
        proposed.splitlines(keepends=True),
        fromfile=f"a/{proposal.target_path}",
        tofile=f"b/{proposal.target_path}",
    )
    text = "".join(diff_lines)
    return text or "(aucune différence)"


def _save_proposal(vault_root: Path, proposal: Proposal) -> None:
    path = _proposal_path(vault_root, proposal.id)
    path.write_text(
        yaml.safe_dump(proposal.model_dump(mode="json"), allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )


def approve_proposal(vault_root: Path, proposal_id: str) -> Path:
    """Apply an approved proposal atomically inside ``vault_root`` and update its status."""
    proposal = get_proposal(vault_root, proposal_id)
    target = safe_resolve_under(vault_root, proposal.target_path)
    _, proposed = _compute_new_text(vault_root, proposal)

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(proposed, encoding="utf-8")

    updated = proposal.model_copy(update={"status": "approved"})
    _save_proposal(vault_root, updated)
    return target


def reject_proposal(vault_root: Path, proposal_id: str) -> Proposal:
    """Mark a proposal as rejected without touching its target file."""
    proposal = get_proposal(vault_root, proposal_id)
    updated = proposal.model_copy(update={"status": "rejected"})
    _save_proposal(vault_root, updated)
    return updated


def generate_meta_prompt(
    kind: Literal["bootstrap", "capture", "index-pdfs"],
    vault: Vault | None = None,
    folder: str = "cours",
) -> str:
    """Generate zero-API-key meta-prompts for web LLMs (bootstrap, capture, PDF indexing)."""
    if kind == "bootstrap":
        return (
            "Tu vas m'aider à initialiser mon coffre de contexte personnel CONPER.\n"
            "Synthétise tout ce que tu sais déjà sur moi (parcours, expériences, projets, "
            "compétences techniques, critères de stage, préférences de rédaction et style) "
            "en blocs Markdown prêts à être enregistrés dans `profil.md`, `criteres-stage.md` "
            "et `style/regles.md`.\n\n"
            "Contraintes :\n"
            "- Utilise un frontmatter YAML (`title`, `summary`, `tags`, `sensitivity: public|standard|private`, `priority`).\n"
            "- Ne devine rien : indique `[À CONFIRMER]` pour toute information incertaine.\n"
            "- Cite les chiffres, stacks et projets réels dont nous avons déjà discuté.\n"
        )

    if kind == "capture":
        known_ids = ""
        if vault is not None:
            docs = vault.list_documents()
            if docs:
                known_ids = "\nFichiers existants dans le vault :\n" + "\n".join(
                    f"- {d.id}" for d in docs[:30]
                )
        return (
            "À partir de notre conversation actuelle, extrais uniquement les nouvelles informations "
            "durables sur mon profil, mes projets, mes cours/TP ou mes préférences de style "
            "(ignore le bruit ponctuel).\n\n"
            "Formate chaque mise à jour comme un YAML compatible `conper proposals create` :\n"
            "```yaml\n"
            "action: append  # create | update | append | index_entry\n"
            "target_path: profil.md\n"
            "rationale: Pourquoi cette info mérite d'être conservée pour mes prochains chats/LLMs\n"
            "content: |\n"
            "  - Texte concis à ajouter\n"
            "```"
            f"{known_ids}\n"
        )

    if kind == "index-pdfs":
        snippets: list[str] = []
        if vault is not None:
            docs = vault.list_documents(folder=folder)
            for doc in docs:
                excerpt = doc.content[:400].replace("\n", " ").strip()
                snippets.append(f"- `{doc.path.name}` (actuel: {doc.summary})\n  Extrait: {excerpt}")
        items_block = "\n".join(snippets) if snippets else f"(aucun document trouvé dans `{folder}/`)"
        return (
            f"Génère un fichier `{folder}/_index.yaml` propre pour CONPER.\n"
            "Pour chaque fichier ci-dessous, produis un résumé ultra-dense en **1 seule ligne** "
            "(max 140 caractères) incluant les technos, méthodes ou résultats clés afin qu'un LLM "
            "puisse décider s'il doit lire le document complet :\n\n"
            f"{items_block}\n\n"
            "Format attendu :\n"
            "```yaml\n"
            "nom-fichier.pdf:\n"
            "  title: Titre court\n"
            "  summary: Résumé factuel en 1 ligne avec technos et résultat clé.\n"
            "  tags: [cours, tag2]\n"
            "  sensitivity: public\n"
            "```\n"
        )

    raise ValueError(f"Unknown prompt kind '{kind}'. Expected bootstrap, capture, or index-pdfs.")
