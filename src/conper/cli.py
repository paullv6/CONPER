"""Typer CLI entry point for CONPER."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Literal, Optional
import typer

from conper.compiler import compile_profile, export_bundle_folder, format_fetched_documents
from conper.config import resolve_vault_path
from conper.github_sync import sync_github_readmes
from conper.models import Sensitivity
from conper.proposals import (
    approve_proposal,
    create_proposal,
    generate_meta_prompt,
    get_proposal,
    list_proposals,
    reject_proposal,
    render_proposal_diff,
)
from conper.skills import (
    CLI_SKILL_DIRS,
    import_skills,
    install_bundled_humanizer,
    list_skills,
    sync_skills,
)
from conper.targets import load_targets
from conper.vault import Vault, init_vault

app = typer.Typer(
    name="conper",
    help="CONPER — Moteur local-first de contexte personnel et skills centralisés.",
    no_args_is_help=True,
)

skills_app = typer.Typer(help="Gérer la bibliothèque centralisée de skills.")
sync_app = typer.Typer(help="Synchroniser des sources externes (GitHub).")
proposals_app = typer.Typer(help="Boîte de réception et validation par diff des mises à jour.")
prompts_app = typer.Typer(help="Générer des méta-prompts (zéro clé API).")

app.add_typer(skills_app, name="skills")
app.add_typer(sync_app, name="sync")
app.add_typer(proposals_app, name="proposals")
app.add_typer(prompts_app, name="prompts")


def _vault(vault_opt: Optional[Path]) -> Vault:
    return Vault(resolve_vault_path(cli_vault=vault_opt))


def _copy_to_clipboard(text: str) -> bool:
    candidates = [
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
        ["clip.exe"],
    ]
    for cmd in candidates:
        exe = shutil.which(cmd[0])
        if not exe:
            continue
        try:
            subprocess.run([exe, *cmd[1:]], input=text, text=True, check=True)
            return True
        except Exception:
            continue
    return False


@app.command()
def init(
    vault: Optional[Path] = typer.Option(None, "--vault", help="Chemin du vault à initialiser."),
    no_humanizer: bool = typer.Option(False, "--no-humanizer", help="Ne pas installer humanizer."),
) -> None:
    """Initialiser un vault personnel CONPER."""
    target = resolve_vault_path(cli_vault=vault)
    created = init_vault(target, install_humanizer=not no_humanizer)
    typer.echo(f"Vault initialisé : {created}")


@app.command()
def status(
    vault: Optional[Path] = typer.Option(None, "--vault", help="Chemin du vault."),
) -> None:
    """Afficher l'état du vault (dossiers, documents, profils, skills, proposals)."""
    v = _vault(vault)
    docs = v.list_documents()
    counts = Counter(d.id.split("/")[0] if "/" in d.id else "(racine)" for d in docs)
    profiles = v.list_profiles()
    skills = list_skills(v.root)
    pending = list_proposals(v.root, status="pending")

    typer.echo(f"Vault : {v.root}")
    typer.echo(f"Documents ({len(docs)}) :")
    for folder, count in sorted(counts.items()):
        typer.echo(f"  - {folder}: {count}")
    typer.echo(f"Profils ({len(profiles)}) : {', '.join(p.id for p in profiles) or 'aucun'}")
    typer.echo(f"Skills ({len(skills)}) : {', '.join(s.name for s in skills) or 'aucun'}")
    typer.echo(f"Proposals en attente : {len(pending)}")


@app.command()
def profiles(
    vault: Optional[Path] = typer.Option(None, "--vault", help="Chemin du vault."),
) -> None:
    """Lister les profils configurés."""
    v = _vault(vault)
    for prof in v.list_profiles():
        typer.echo(f"- {prof.id}: {prof.name} ({len(prof.sources)} sources, skills={prof.skills})")


@app.command("compile")
def compile_cmd(
    profile: str = typer.Argument(..., help="ID du profil (ex. recherche-de-stage)."),
    vault: Optional[Path] = typer.Option(None, "--vault", help="Chemin du vault."),
    target: str = typer.Option("claude", "--target", "-t", help="Cible LLM."),
    lang: Optional[str] = typer.Option(None, "--lang", "-l", help="Filtre langue (fr|en)."),
    variant: Optional[str] = typer.Option(None, "--variant", help="Filtre variante (ex. data)."),
    include: list[str] = typer.Option([], "--include", "-i", help="IDs à charger en entier."),
    offer_file: Optional[Path] = typer.Option(None, "--offer-file", help="Fichier d'offre de stage."),
    offer: Optional[str] = typer.Option(None, "--offer", help="Texte d'offre ponctuelle."),
    redact_pii: Optional[bool] = typer.Option(None, "--redact-pii/--no-redact-pii", help="Masquer PII."),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Écrire dans un fichier."),
    copy: bool = typer.Option(False, "--copy", help="Copier le résultat dans le presse-papiers."),
) -> None:
    """Compiler un profil vers une cible LLM."""
    v = _vault(vault)
    offer_text = offer
    if offer_file is not None:
        offer_text = offer_file.read_text(encoding="utf-8")

    bundle = compile_profile(
        v,
        profile,
        target_id=target,
        lang=lang,
        variant=variant,
        extra_doc_ids=include or None,
        ad_hoc_offer=offer_text,
        redact_pii=redact_pii,
    )

    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(bundle.text, encoding="utf-8")
        typer.echo(f"Écrit dans {output} ({bundle.char_count} chars / ~{bundle.estimated_tokens} tokens)", err=True)
    else:
        typer.echo(bundle.text, nl=False)

    if copy:
        ok = _copy_to_clipboard(bundle.text)
        msg = "Copié dans le presse-papiers." if ok else "Presse-papiers indisponible."
        typer.echo(msg, err=True)

    for warn in bundle.warnings:
        typer.echo(f"[warning] {warn}", err=True)


@app.command()
def fetch(
    ids: list[str] = typer.Argument(None, help="IDs de documents à développer."),
    from_text: Optional[Path] = typer.Option(None, "--from-text", help="Fichier contenant la réponse du LLM (ou '-' pour stdin)."),
    vault: Optional[Path] = typer.Option(None, "--vault", help="Chemin du vault."),
    target: str = typer.Option("claude", "--target", "-t", help="Format de sortie (claude|chatgpt|gemini)."),
    copy: bool = typer.Option(False, "--copy", help="Copier dans le presse-papiers."),
) -> None:
    """Développer en entier des documents du catalogue (directement ou depuis une réponse LLM)."""
    v = _vault(vault)
    requested_ids = list(ids or [])
    if from_text is not None:
        raw_text = sys.stdin.read() if str(from_text) == "-" else from_text.read_text(encoding="utf-8")
        for detected in v.extract_ids_from_text(raw_text):
            if detected not in requested_ids:
                requested_ids.append(detected)

    if not requested_ids:
        typer.echo("Aucun ID fourni ou détecté.", err=True)
        raise typer.Exit(code=1)

    targets = load_targets(v.root)
    if target not in targets:
        raise typer.BadParameter(f"Cible inconnue: {target}")
    preset = targets[target]

    docs, warnings = v.read_documents(
        requested_ids,
        max_sensitivity=preset.max_sensitivity,
        redact=preset.redact_pii,
    )
    rendered = format_fetched_documents(docs, preset)
    typer.echo(rendered)
    if copy:
        _copy_to_clipboard(rendered)
    for warn in warnings:
        typer.echo(f"[warning] {warn}", err=True)


@app.command("export")
def export_cmd(
    profile: str = typer.Argument(..., help="ID du profil."),
    out: Path = typer.Option(..., "--out", help="Dossier de destination."),
    vault: Optional[Path] = typer.Option(None, "--vault", help="Chemin du vault."),
    target: str = typer.Option("claude", "--target", "-t", help="Cible LLM."),
    lang: Optional[str] = typer.Option(None, "--lang", "-l"),
    variant: Optional[str] = typer.Option(None, "--variant"),
    include: list[str] = typer.Option([], "--include", "-i"),
) -> None:
    """Exporter un dossier complet (CONTEXT + MANIFEST.json + pièces jointes PDF/MD)."""
    v = _vault(vault)
    bundle = compile_profile(
        v,
        profile,
        target_id=target,
        lang=lang,
        variant=variant,
        extra_doc_ids=include or None,
    )
    dest = export_bundle_folder(bundle, v, out, include_raw_pdfs=True)
    typer.echo(f"Exporté vers {dest}")


@app.command()
def search(
    query: str = typer.Argument(..., help="Mots-clés à rechercher."),
    vault: Optional[Path] = typer.Option(None, "--vault"),
    folder: Optional[str] = typer.Option(None, "--folder"),
    limit: int = typer.Option(10, "--limit"),
) -> None:
    """Recherche plein texte légère dans le vault."""
    v = _vault(vault)
    hits = v.search(query, folder=folder, limit=limit)
    if not hits:
        typer.echo("Aucun résultat.")
        return
    for hit in hits:
        typer.echo(f"- [{hit['id']}] (score={hit['score']}) : {hit['summary']}")
        if hit["snippet"]:
            typer.echo(f"  {hit['snippet']}")


@skills_app.command("list")
def skills_list_cmd(vault: Optional[Path] = typer.Option(None, "--vault")) -> None:
    """Lister les skills centralisés dans le vault."""
    v = _vault(vault)
    for s in list_skills(v.root):
        typer.echo(f"- {s.name}: {s.description}")


@skills_app.command("install-humanizer")
def skills_install_humanizer_cmd(
    vault: Optional[Path] = typer.Option(None, "--vault"),
    overwrite: bool = typer.Option(False, "--overwrite"),
) -> None:
    """Installer le skill humanizer (EN+FR) dans le vault."""
    v = _vault(vault)
    dest = install_bundled_humanizer(v.root, overwrite=overwrite)
    typer.echo(f"Humanizer installé : {dest}")


@skills_app.command("import")
def skills_import_cmd(
    from_cli: str = typer.Option("antigravity", "--from-cli", help="CLI source ou chemin."),
    vault: Optional[Path] = typer.Option(None, "--vault"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    overwrite: bool = typer.Option(False, "--overwrite"),
) -> None:
    """Importer des skills existants (sans toucher à skill-advisor)."""
    v = _vault(vault)
    src = CLI_SKILL_DIRS.get(from_cli, Path(from_cli))
    res = import_skills(src, v.root, dry_run=dry_run, overwrite=overwrite)
    typer.echo(f"Import skills ({src}) -> {res}")


@skills_app.command("sync")
def skills_sync_cmd(
    to_cli: str = typer.Option("antigravity", "--to-cli", help="CLI cible ou chemin."),
    vault: Optional[Path] = typer.Option(None, "--vault"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    force: bool = typer.Option(False, "--force"),
) -> None:
    """Synchroniser les skills du vault vers un CLI par symlinks (compatible skill-advisor)."""
    v = _vault(vault)
    dst = CLI_SKILL_DIRS.get(to_cli, Path(to_cli))
    res = sync_skills(v.root, dst, dry_run=dry_run, force=force)
    typer.echo(f"Sync skills -> {dst}: {res}")


@sync_app.command("github")
def sync_github_cmd(
    vault: Optional[Path] = typer.Option(None, "--vault"),
    user: Optional[str] = typer.Option(None, "--user"),
    repo: list[str] = typer.Option([], "--repo"),
    limit: int = typer.Option(30, "--limit"),
    include_private: bool = typer.Option(False, "--include-private"),
) -> None:
    """Synchroniser les READMEs GitHub dans projets-github/ via gh."""
    v = _vault(vault)
    res = sync_github_readmes(
        v.root,
        username=user,
        repos=repo or None,
        limit=limit,
        include_private=include_private,
    )
    typer.echo(f"Owner: {res['owner']} | Synced: {len(res['synced'])} | Skipped: {len(res['skipped'])}")
    for err in res["errors"]:
        typer.echo(f"[warning] {err}", err=True)


@proposals_app.command("list")
def proposals_list_cmd(
    vault: Optional[Path] = typer.Option(None, "--vault"),
    status_filter: Optional[str] = typer.Option(None, "--status"),
) -> None:
    """Lister les proposals."""
    v = _vault(vault)
    for p in list_proposals(v.root, status=status_filter):
        typer.echo(f"- {p.id} [{p.status}] {p.action} -> {p.target_path} ({p.rationale})")


@proposals_app.command("create")
def proposals_create_cmd(
    action: Literal["create", "update", "append", "index_entry"] = typer.Option(..., "--action"),
    target: str = typer.Option(..., "--target"),
    rationale: str = typer.Option(..., "--rationale"),
    content: Optional[str] = typer.Option(None, "--content"),
    content_file: Optional[Path] = typer.Option(None, "--content-file"),
    source: str = typer.Option("cli", "--source"),
    vault: Optional[Path] = typer.Option(None, "--vault"),
) -> None:
    """Créer une proposition de mise à jour en attente de validation."""
    v = _vault(vault)
    body = content_file.read_text(encoding="utf-8") if content_file else (content or "")
    prop = create_proposal(
        v.root,
        action=action,
        target_path=target,
        content=body,
        rationale=rationale,
        source=source,
    )
    typer.echo(f"Proposal créée : {prop.id}")


@proposals_app.command("diff")
def proposals_diff_cmd(
    proposal_id: str = typer.Argument(...),
    vault: Optional[Path] = typer.Option(None, "--vault"),
) -> None:
    """Afficher le diff unifié d'une proposition."""
    v = _vault(vault)
    prop = get_proposal(v.root, proposal_id)
    typer.echo(render_proposal_diff(v.root, prop))


@proposals_app.command("approve")
def proposals_approve_cmd(
    proposal_id: str = typer.Argument(...),
    vault: Optional[Path] = typer.Option(None, "--vault"),
) -> None:
    """Valider et appliquer une proposition."""
    v = _vault(vault)
    target = approve_proposal(v.root, proposal_id)
    typer.echo(f"Approuvée et appliquée à : {target}")


@proposals_app.command("reject")
def proposals_reject_cmd(
    proposal_id: str = typer.Argument(...),
    vault: Optional[Path] = typer.Option(None, "--vault"),
) -> None:
    """Rejeter une proposition."""
    v = _vault(vault)
    prop = reject_proposal(v.root, proposal_id)
    typer.echo(f"Rejetée : {prop.id}")


@prompts_app.command("bootstrap")
def prompts_bootstrap_cmd(vault: Optional[Path] = typer.Option(None, "--vault")) -> None:
    """Afficher le méta-prompt de bootstrap (zéro clé API)."""
    v = _vault(vault)
    typer.echo(generate_meta_prompt("bootstrap", vault=v))


@prompts_app.command("capture")
def prompts_capture_cmd(vault: Optional[Path] = typer.Option(None, "--vault")) -> None:
    """Afficher le méta-prompt de capture en fin de session."""
    v = _vault(vault)
    typer.echo(generate_meta_prompt("capture", vault=v))


@prompts_app.command("index-pdfs")
def prompts_index_pdfs_cmd(
    folder: str = typer.Option("cours", "--folder"),
    vault: Optional[Path] = typer.Option(None, "--vault"),
) -> None:
    """Afficher le méta-prompt d'indexation 1-ligne pour un dossier."""
    v = _vault(vault)
    typer.echo(generate_meta_prompt("index-pdfs", vault=v, folder=folder))


@app.command()
def mcp(
    vault: Optional[Path] = typer.Option(None, "--vault", help="Chemin du vault."),
) -> None:
    """Lancer le serveur MCP local (stdio)."""
    from conper.mcp_server import create_mcp_server

    server = create_mcp_server(resolve_vault_path(cli_vault=vault))
    server.run(transport="stdio")


@app.command()
def ui(
    vault: Optional[Path] = typer.Option(None, "--vault", help="Chemin du vault."),
    host: str = typer.Option("127.0.0.1", "--host", help="Adresse d'écoute locale."),
    port: int = typer.Option(8765, "--port", help="Port local."),
) -> None:
    """Lancer l'interface web locale FastAPI."""
    import uvicorn
    from conper.web.app import create_app

    resolved = resolve_vault_path(cli_vault=vault)
    fastapi_app = create_app(resolved)
    uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    app()
