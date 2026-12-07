"""Tests for the CONPER MCPServer (conper_mcp)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import shutil

from conper.mcp_server import create_mcp_server


def _tool_text(result) -> str:
    return "\n".join(getattr(c, "text", "") for c in result.content)


def test_mcp_progressive_disclosure_and_tools(sample_vault: Path) -> None:
    server = create_mcp_server(sample_vault)
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}
    assert {
        "conper_list_profiles",
        "conper_compile_context",
        "conper_read_documents",
        "conper_search_context",
        "conper_list_skills",
        "conper_get_skill",
        "conper_propose_update",
    }.issubset(names)

    # 1. List profiles
    res_prof = asyncio.run(server.call_tool("conper_list_profiles", {"params": {"response_format": "json"}}))
    prof_data = json.loads(_tool_text(res_prof))
    assert any(p["id"] == "recherche-de-stage" for p in prof_data["profiles"])

    # 2. Compile context (returns catalog without full TP PDF body)
    res_comp = asyncio.run(
        server.call_tool(
            "conper_compile_context",
            {"params": {"profile_id": "recherche-de-stage", "target_id": "mcp"}},
        )
    )
    comp_text = _tool_text(res_comp)
    assert "[cours/tp-nlp-camembert.pdf]" in comp_text
    assert "F1=0.89 avec PyTorch." not in comp_text

    # 3. Read specific catalog document on demand
    res_read = asyncio.run(
        server.call_tool(
            "conper_read_documents",
            {"params": {"doc_ids": ["cours/tp-nlp-camembert.pdf"], "response_format": "markdown"}},
        )
    )
    read_text = _tool_text(res_read)
    assert "CamemBERT" in read_text
    assert "F1=0.89" in read_text

    # 4. Search with pagination JSON
    res_search = asyncio.run(
        server.call_tool(
            "conper_search_context",
            {"params": {"query": "CamemBERT", "limit": 5, "offset": 0, "response_format": "json"}},
        )
    )
    search_data = json.loads(_tool_text(res_search))
    assert search_data["total"] >= 1
    assert "has_more" in search_data
    assert search_data["results"][0]["id"] == "cours/tp-nlp-camembert.pdf"

    # 5. Skills
    res_skills = asyncio.run(server.call_tool("conper_list_skills", {"params": {}}))
    assert "humanizer" in _tool_text(res_skills)
    res_hum = asyncio.run(server.call_tool("conper_get_skill", {"params": {"name": "humanizer"}}))
    assert "force de proposition" in _tool_text(res_hum)


def test_mcp_propose_update_and_path_traversal_guard(sample_vault: Path, tmp_path: Path) -> None:
    vault_copy = tmp_path / "vault-mcp"
    shutil.copytree(sample_vault, vault_copy)
    server = create_mcp_server(vault_copy)

    before_profil = (vault_copy / "profil.md").read_text(encoding="utf-8")

    res_prop = asyncio.run(
        server.call_tool(
            "conper_propose_update",
            {
                "params": {
                    "action": "append",
                    "target_path": "profil.md",
                    "content": "- Competence ajoutee via MCP : FastMCP",
                    "rationale": "Capture session MCP",
                    "response_format": "json",
                }
            },
        )
    )
    prop_data = json.loads(_tool_text(res_prop))
    assert prop_data["status"] == "pending"
    assert "+- Competence ajoutee via MCP : FastMCP" in prop_data["diff"]
    # Target file must remain untouched until human approval
    assert (vault_copy / "profil.md").read_text(encoding="utf-8") == before_profil

    # Path traversal blocked cleanly
    res_bad_read = asyncio.run(
        server.call_tool(
            "conper_read_documents",
            {"params": {"doc_ids": ["../../etc/passwd"]}},
        )
    )
    assert "escapes vault" in _tool_text(res_bad_read).lower() or "error" in _tool_text(res_bad_read).lower()

    res_bad_prop = asyncio.run(
        server.call_tool(
            "conper_propose_update",
            {
                "params": {
                    "action": "create",
                    "target_path": "../../evil.md",
                    "content": "evil",
                    "rationale": "escape",
                }
            },
        )
    )
    assert "error" in _tool_text(res_bad_prop).lower() or "escapes" in _tool_text(res_bad_prop).lower()
