"""Configuration resolution and safe path containment helpers."""

from __future__ import annotations

import os
from pathlib import Path
import yaml

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "conper" / "config.yaml"
DEFAULT_VAULT_PATH = Path.home() / ".conper" / "vault"


def resolve_vault_path(
    cli_vault: Path | None = None,
    config_file: Path | None = None,
) -> Path:
    """Resolve the active vault directory following strict precedence.

    Precedence:
    1. Explicit ``cli_vault`` path
    2. ``CONPER_VAULT`` environment variable
    3. ``vault_path`` key in ``config_file`` (defaults to ``~/.config/conper/config.yaml``)
    4. Default ``~/.conper/vault``
    """
    if cli_vault is not None:
        return cli_vault.expanduser().resolve()

    env_vault = os.environ.get("CONPER_VAULT")
    if env_vault:
        return Path(env_vault).expanduser().resolve()

    cfg_path = config_file if config_file is not None else DEFAULT_CONFIG_PATH
    if cfg_path.exists():
        try:
            data = yaml.safe_load(cfg_path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            data = {}
        if isinstance(data, dict) and data.get("vault_path"):
            return Path(str(data["vault_path"])).expanduser().resolve()

    return DEFAULT_VAULT_PATH.expanduser().resolve()


def safe_resolve_under(root: Path, rel_path: str) -> Path:
    """Resolve ``rel_path`` strictly inside ``root``, rejecting traversal or escapes."""
    if not rel_path or "\x00" in rel_path:
        raise ValueError("Invalid empty or null-byte path.")

    candidate_input = Path(rel_path)
    if candidate_input.is_absolute():
        raise ValueError(f"Absolute path not allowed inside vault: {rel_path}")

    root_resolved = root.resolve()
    candidate = (root_resolved / candidate_input).resolve()

    try:
        candidate.relative_to(root_resolved)
    except ValueError as exc:
        raise ValueError(f"Path escapes vault root: {rel_path}") from exc

    return candidate
