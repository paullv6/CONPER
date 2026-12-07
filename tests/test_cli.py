"""Tests for the CONPER Typer CLI."""

from __future__ import annotations

from pathlib import Path
import shutil
from typer.testing import CliRunner

from conper.cli import app

runner = CliRunner()
DEMO_VAULT = Path(__file__).resolve().parents[1] / "examples" / "demo-vault"


def test_cli_init_status_and_profiles(tmp_path: Path) -> None:
    new_vault = tmp_path / "vault"
    res_init = runner.invoke(app, ["init", "--vault", str(new_vault)])
    assert res_init.exit_code == 0, res_init.output
    assert (new_vault / "profil.md").exists()
    assert (new_vault / "skills/humanizer/SKILL.md").exists()

    res_status = runner.invoke(app, ["status", "--vault", str(DEMO_VAULT)])
    assert res_status.exit_code == 0, res_status.output
    assert "recherche-de-stage" in res_status.output
    assert "humanizer" in res_status.output

    res_prof = runner.invoke(app, ["profiles", "--vault", str(DEMO_VAULT)])
    assert res_prof.exit_code == 0, res_prof.output
    assert "recherche-de-stage" in res_prof.output


def test_cli_compile_fetch_export_and_search(tmp_path: Path) -> None:
    res_claude = runner.invoke(
        app,
        ["compile", "recherche-de-stage", "--vault", str(DEMO_VAULT), "--target", "claude"],
    )
    assert res_claude.exit_code == 0, res_claude.output
    assert "<personal_context" in res_claude.output
    assert "<catalog>" in res_claude.output
    assert '<skill name="humanizer">' in res_claude.output

    res_ci = runner.invoke(
        app,
        [
            "compile",
            "recherche-de-stage",
            "--vault",
            str(DEMO_VAULT),
            "--target",
            "chatgpt-custom-instructions",
        ],
    )
    assert res_ci.exit_code == 0, res_ci.output
    assert len(res_ci.output.strip()) <= 1500
    assert "camille.moreau@demo-mail.example" not in res_ci.output

    res_fetch = runner.invoke(
        app,
        ["fetch", "cours/tp-nlp-camembert.pdf", "--vault", str(DEMO_VAULT), "--target", "claude"],
    )
    assert res_fetch.exit_code == 0, res_fetch.output
    assert "14 000 tickets" in res_fetch.output

    llm_reply_file = tmp_path / "reply.txt"
    llm_reply_file.write_text(
        "Je veux voir [cours/tp-nlp-camembert.pdf] et projets-github/pulse-api.md.",
        encoding="utf-8",
    )
    res_fetch_text = runner.invoke(
        app,
        ["fetch", "--from-text", str(llm_reply_file), "--vault", str(DEMO_VAULT)],
    )
    assert res_fetch_text.exit_code == 0, res_fetch_text.output
    assert "CamemBERT" in res_fetch_text.output
    assert "pulse-api" in res_fetch_text.output

    out_dir = tmp_path / "bundle-out"
    res_export = runner.invoke(
        app,
        [
            "export",
            "recherche-de-stage",
            "--vault",
            str(DEMO_VAULT),
            "--out",
            str(out_dir),
            "--include",
            "cours/tp-nlp-camembert.pdf",
        ],
    )
    assert res_export.exit_code == 0, res_export.output
    assert (out_dir / "CONTEXT.xml").exists()
    assert (out_dir / "MANIFEST.json").exists()

    res_search = runner.invoke(app, ["search", "CamemBERT", "--vault", str(DEMO_VAULT)])
    assert res_search.exit_code == 0, res_search.output
    assert "tp-nlp-camembert.pdf" in res_search.output


def test_cli_skills_proposals_and_prompts(tmp_path: Path) -> None:
    vault_copy = tmp_path / "vault-copy"
    shutil.copytree(DEMO_VAULT, vault_copy)

    res_skills = runner.invoke(app, ["skills", "list", "--vault", str(vault_copy)])
    assert res_skills.exit_code == 0, res_skills.output
    assert "humanizer" in res_skills.output

    content_file = tmp_path / "addition.txt"
    content_file.write_text("- Nouvel outil maitrise : Docker Compose", encoding="utf-8")

    res_create = runner.invoke(
        app,
        [
            "proposals",
            "create",
            "--vault",
            str(vault_copy),
            "--action",
            "append",
            "--target",
            "profil.md",
            "--rationale",
            "Ajout Docker Compose",
            "--content-file",
            str(content_file),
        ],
    )
    assert res_create.exit_code == 0, res_create.output
    prop_id = res_create.output.strip().split()[-1]

    res_list = runner.invoke(app, ["proposals", "list", "--vault", str(vault_copy)])
    assert res_list.exit_code == 0, res_list.output
    assert prop_id in res_list.output

    res_diff = runner.invoke(app, ["proposals", "diff", prop_id, "--vault", str(vault_copy)])
    assert res_diff.exit_code == 0, res_diff.output
    assert "Docker Compose" in res_diff.output

    res_approve = runner.invoke(app, ["proposals", "approve", prop_id, "--vault", str(vault_copy)])
    assert res_approve.exit_code == 0, res_approve.output
    assert "Docker Compose" in (vault_copy / "profil.md").read_text(encoding="utf-8")

    res_prompt = runner.invoke(app, ["prompts", "bootstrap", "--vault", str(vault_copy)])
    assert res_prompt.exit_code == 0, res_prompt.output
    assert "CONPER" in res_prompt.output
