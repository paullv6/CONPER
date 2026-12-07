"""Declarative LLM target presets and vault target overrides."""

from __future__ import annotations

from pathlib import Path
import yaml

from conper.models import Sensitivity, TargetPreset

BUILTIN_TARGETS: dict[str, TargetPreset] = {
    "claude": TargetPreset(
        id="claude",
        name="Claude (Projects / Web)",
        format="xml",
        max_chars=120_000,
        max_sensitivity=Sensitivity.STANDARD,
        redact_pii=False,
        include_catalog_instructions=True,
    ),
    "chatgpt": TargetPreset(
        id="chatgpt",
        name="ChatGPT (Projects / Web)",
        format="markdown",
        max_chars=60_000,
        max_sensitivity=Sensitivity.STANDARD,
        redact_pii=False,
        include_catalog_instructions=True,
    ),
    "chatgpt-custom-instructions": TargetPreset(
        id="chatgpt-custom-instructions",
        name="ChatGPT Custom Instructions (1500 chars)",
        format="markdown",
        max_chars=1500,
        max_sensitivity=Sensitivity.PUBLIC,
        redact_pii=True,
        include_catalog_instructions=False,
    ),
    "gemini": TargetPreset(
        id="gemini",
        name="Gemini (Gems / Web)",
        format="markdown",
        max_chars=200_000,
        max_sensitivity=Sensitivity.STANDARD,
        redact_pii=False,
        include_catalog_instructions=True,
    ),
    "mcp": TargetPreset(
        id="mcp",
        name="MCP Client (Claude Desktop / Antigravity / Cursor)",
        format="markdown",
        max_chars=80_000,
        max_sensitivity=Sensitivity.PRIVATE,
        redact_pii=False,
        include_catalog_instructions=True,
    ),
}


def load_targets(vault_root: Path | None = None) -> dict[str, TargetPreset]:
    """Return built-in targets merged with optional ``vault_root/targets/*.yaml`` presets."""
    targets = dict(BUILTIN_TARGETS)
    if vault_root is None:
        return targets

    custom_dir = vault_root.expanduser().resolve() / "targets"
    if not custom_dir.exists():
        return targets

    for path in sorted(custom_dir.iterdir()):
        if path.suffix.lower() not in (".yaml", ".yml"):
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            continue
        data.setdefault("id", path.stem)
        data.setdefault("name", path.stem.replace("-", " ").title())
        preset = TargetPreset.model_validate(data)
        targets[preset.id] = preset
    return targets
