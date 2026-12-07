"""Local MCP server (conper_mcp) built with MCPServer (MCP Python SDK v2)."""

from __future__ import annotations

from enum import Enum
import json
import logging
from pathlib import Path
import sys
from typing import Literal, Optional

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from conper.compiler import compile_profile
from conper.config import resolve_vault_path
from conper.models import Sensitivity
from conper.proposals import create_proposal, render_proposal_diff
from conper.skills import get_skill, list_skills
from conper.vault import Vault

logger = logging.getLogger("conper_mcp")
if not logger.handlers:
    _handler = logging.StreamHandler(sys.stderr)
    _handler.setFormatter(logging.Formatter("[%(levelname)s] %(name)s: %(message)s"))
    logger.addHandler(_handler)
logger.setLevel(logging.INFO)


class ResponseFormat(str, Enum):
    """Supported tool response formats."""

    MARKDOWN = "markdown"
    JSON = "json"


class _BaseToolInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class ListProfilesInput(_BaseToolInput):
    """Input for listing available CONPER profiles."""

    response_format: ResponseFormat = Field(
        default=ResponseFormat.MARKDOWN,
        description="Output format: 'markdown' or 'json'.",
    )


class CompileContextInput(_BaseToolInput):
    """Input for compiling a profile into an LLM-ready context bundle."""

    profile_id: str = Field(..., description="Profile ID (e.g. 'recherche-de-stage').", min_length=1)
    target_id: str = Field(default="mcp", description="Target preset ID (e.g. 'mcp', 'claude', 'chatgpt').")
    lang: Optional[str] = Field(default=None, description="Optional language filter ('fr' or 'en').")
    variant: Optional[str] = Field(default=None, description="Optional variant filter (e.g. 'data').")
    extra_doc_ids: list[str] = Field(default_factory=list, description="Catalog document IDs to expand in full.")
    ad_hoc_offer: Optional[str] = Field(default=None, description="Optional job offer text to include.")
    response_format: ResponseFormat = Field(default=ResponseFormat.MARKDOWN, description="Output format.")


class ReadDocumentsInput(_BaseToolInput):
    """Input for reading specific catalog or on-demand documents in full."""

    doc_ids: list[str] = Field(..., description="Exact vault document IDs (e.g. ['cours/tp-nlp-camembert.pdf']).", min_length=1)
    max_sensitivity: Sensitivity = Field(default=Sensitivity.STANDARD, description="Maximum allowed sensitivity tier.")
    redact_pii: bool = Field(default=False, description="Whether to redact PII before returning text.")
    response_format: ResponseFormat = Field(default=ResponseFormat.MARKDOWN, description="Output format.")


class SearchContextInput(_BaseToolInput):
    """Input for full-text search across the vault."""

    query: str = Field(..., description="Search keywords.", min_length=1)
    folder: Optional[str] = Field(default=None, description="Optional folder filter (e.g. 'cours').")
    max_sensitivity: Sensitivity = Field(default=Sensitivity.STANDARD, description="Maximum sensitivity tier.")
    limit: int = Field(default=10, description="Maximum number of results.", ge=1, le=50)
    offset: int = Field(default=0, description="Result offset for pagination.", ge=0)
    response_format: ResponseFormat = Field(default=ResponseFormat.MARKDOWN, description="Output format.")


class ListSkillsInput(_BaseToolInput):
    """Input for listing centralized vault skills."""

    response_format: ResponseFormat = Field(default=ResponseFormat.MARKDOWN, description="Output format.")


class GetSkillInput(_BaseToolInput):
    """Input for loading a centralized skill by name."""

    name: str = Field(..., description="Skill name (e.g. 'humanizer').", min_length=1)
    response_format: ResponseFormat = Field(default=ResponseFormat.MARKDOWN, description="Output format.")


class ProposeUpdateInput(_BaseToolInput):
    """Input for creating a human-reviewed proposal in proposals/."""

    action: Literal["create", "update", "append", "index_entry"] = Field(..., description="Update action.")
    target_path: str = Field(..., description="Relative path inside the vault (e.g. 'profil.md').", min_length=1)
    content: str = Field(..., description="Proposed text or YAML patch.", min_length=1)
    rationale: str = Field(..., description="Why this update should be saved.", min_length=1)
    source: str = Field(default="mcp", description="Originating client/session label.")
    response_format: ResponseFormat = Field(default=ResponseFormat.MARKDOWN, description="Output format.")


def _err(exc: Exception) -> str:
    return f"Error: {exc}"


def create_mcp_server(vault_path: Path | None = None) -> MCPServer:
    """Create and configure the ``conper_mcp`` MCPServer instance."""
    resolved_vault = resolve_vault_path(cli_vault=vault_path)
    mcp = MCPServer(
        "conper_mcp",
        title="CONPER Personal Context & Skills",
        description="Local-first personal context vault with progressive-disclosure catalogs, centralized skills, and human-reviewed update proposals.",
        instructions=(
            "Start with conper_compile_context to read core profile documents and the 1-line catalog. "
            "Whenever catalog entries (cours/, projets-github/, lettres-motivation/) look relevant, call "
            "conper_read_documents on those exact IDs before drafting. Use conper_propose_update to save "
            "durable new facts into proposals/ for human review."
        ),
    )

    def _vault() -> Vault:
        return Vault(resolved_vault)

    @mcp.tool(
        name="conper_list_profiles",
        annotations=ToolAnnotations(
            title="List CONPER Profiles",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def conper_list_profiles(params: ListProfilesInput) -> str:
        """List all lightweight router profiles configured in the CONPER vault."""
        try:
            profiles = _vault().list_profiles()
            if params.response_format == ResponseFormat.JSON:
                return json.dumps(
                    {"profiles": [p.model_dump(mode="json") for p in profiles]},
                    indent=2,
                    ensure_ascii=False,
                )
            if not profiles:
                return "No profiles found in vault. Run `conper init` first."
            lines = ["# CONPER Profiles", ""]
            for p in profiles:
                lines.append(f"- **{p.id}** ({p.name}): {p.description or 'No description'} — skills={p.skills}")
            return "\n".join(lines)
        except Exception as exc:
            logger.error("conper_list_profiles failed: %s", exc)
            return _err(exc)

    @mcp.tool(
        name="conper_compile_context",
        annotations=ToolAnnotations(
            title="Compile Profile Context",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def conper_compile_context(params: CompileContextInput) -> str:
        """Compile a profile into a tailored context bundle with 1-line catalog and active skills."""
        try:
            bundle = compile_profile(
                _vault(),
                params.profile_id,
                target_id=params.target_id,
                lang=params.lang,
                variant=params.variant,
                extra_doc_ids=params.extra_doc_ids or None,
                ad_hoc_offer=params.ad_hoc_offer,
            )
            if params.response_format == ResponseFormat.JSON:
                payload = bundle.model_dump(mode="json")
                payload["source_files"] = [str(p) for p in bundle.source_files]
                return json.dumps(payload, indent=2, ensure_ascii=False)
            return bundle.text
        except Exception as exc:
            logger.error("conper_compile_context failed: %s", exc)
            return _err(exc)

    @mcp.tool(
        name="conper_read_documents",
        annotations=ToolAnnotations(
            title="Read Vault Documents",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def conper_read_documents(params: ReadDocumentsInput) -> str:
        """Read full contents (including cached PDF text) for requested catalog/on-demand document IDs."""
        try:
            docs, warnings = _vault().read_documents(
                params.doc_ids,
                max_sensitivity=params.max_sensitivity,
                redact=params.redact_pii,
            )
            if params.response_format == ResponseFormat.JSON:
                return json.dumps(
                    {
                        "documents": [
                            {
                                "id": d.id,
                                "title": d.title,
                                "summary": d.summary,
                                "file_type": d.file_type,
                                "sensitivity": d.sensitivity.value,
                                "content": d.content,
                            }
                            for d in docs
                        ],
                        "warnings": warnings,
                    },
                    indent=2,
                    ensure_ascii=False,
                )

            if not docs and warnings:
                return "Error: No documents could be read.\n" + "\n".join(f"- {w}" for w in warnings)

            lines = ["# Requested Documents", ""]
            for doc in docs:
                lines.append(f"## {doc.title} (`{doc.id}`)")
                lines.append(doc.content)
                lines.append("")
            if warnings:
                lines.append("## Warnings")
                lines.extend(f"- {w}" for w in warnings)
            return "\n".join(lines).strip()
        except Exception as exc:
            logger.error("conper_read_documents failed: %s", exc)
            return _err(exc)

    @mcp.tool(
        name="conper_search_context",
        annotations=ToolAnnotations(
            title="Search Vault Context",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def conper_search_context(params: SearchContextInput) -> str:
        """Search across vault documents (Markdown and cached PDF text) with pagination."""
        try:
            all_hits = _vault().search(
                params.query,
                folder=params.folder,
                max_sensitivity=params.max_sensitivity,
                limit=100,
            )
            total = len(all_hits)
            page = all_hits[params.offset : params.offset + params.limit]
            has_more = total > params.offset + len(page)
            next_offset = params.offset + len(page) if has_more else None

            if params.response_format == ResponseFormat.JSON:
                return json.dumps(
                    {
                        "total": total,
                        "count": len(page),
                        "offset": params.offset,
                        "has_more": has_more,
                        "next_offset": next_offset,
                        "results": page,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            if not page:
                return f"No documents found matching '{params.query}'."
            lines = [f"# Search Results for '{params.query}' ({total} total)", ""]
            for hit in page:
                lines.append(f"- **[{hit['id']}]** (score={hit['score']}): {hit['summary']}")
                if hit["snippet"]:
                    lines.append(f"  > {hit['snippet']}")
            return "\n".join(lines)
        except Exception as exc:
            logger.error("conper_search_context failed: %s", exc)
            return _err(exc)

    @mcp.tool(
        name="conper_list_skills",
        annotations=ToolAnnotations(
            title="List Centralized Skills",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def conper_list_skills(params: ListSkillsInput) -> str:
        """List all centralized skills stored in the vault."""
        try:
            skills = list_skills(resolved_vault)
            if params.response_format == ResponseFormat.JSON:
                return json.dumps(
                    {
                        "skills": [
                            {"name": s.name, "description": s.description, "path": str(s.path)}
                            for s in skills
                        ]
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            if not skills:
                return "No skills installed in vault/skills/."
            return "\n".join(f"- **{s.name}**: {s.description}" for s in skills)
        except Exception as exc:
            logger.error("conper_list_skills failed: %s", exc)
            return _err(exc)

    @mcp.tool(
        name="conper_get_skill",
        annotations=ToolAnnotations(
            title="Get Centralized Skill",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
    )
    async def conper_get_skill(params: GetSkillInput) -> str:
        """Load the full SKILL.md instructions for a centralized skill (e.g. 'humanizer')."""
        try:
            skill = get_skill(resolved_vault, params.name)
            if params.response_format == ResponseFormat.JSON:
                return json.dumps(
                    {"name": skill.name, "description": skill.description, "body": skill.body},
                    indent=2,
                    ensure_ascii=False,
                )
            return f"# Skill: {skill.name}\n\n{skill.body}"
        except Exception as exc:
            logger.error("conper_get_skill failed: %s", exc)
            return _err(exc)

    @mcp.tool(
        name="conper_propose_update",
        annotations=ToolAnnotations(
            title="Propose Context Update",
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=False,
        ),
    )
    async def conper_propose_update(params: ProposeUpdateInput) -> str:
        """Create a draft update in proposals/ without modifying the vault directly."""
        try:
            prop = create_proposal(
                resolved_vault,
                action=params.action,
                target_path=params.target_path,
                content=params.content,
                rationale=params.rationale,
                source=params.source,
            )
            diff = render_proposal_diff(resolved_vault, prop)
            if params.response_format == ResponseFormat.JSON:
                return json.dumps(
                    {
                        "id": prop.id,
                        "status": prop.status,
                        "action": prop.action,
                        "target_path": prop.target_path,
                        "diff": diff,
                        "next_step": f"Approve via `conper proposals approve {prop.id}` or the local web UI.",
                    },
                    indent=2,
                    ensure_ascii=False,
                )
            return (
                f"Proposal `{prop.id}` created (status: {prop.status}).\n"
                f"Target: `{prop.target_path}`\n\n"
                f"```diff\n{diff}\n```\n\n"
                f"Review and approve with `conper proposals approve {prop.id}` or in the CONPER web UI."
            )
        except Exception as exc:
            logger.error("conper_propose_update failed: %s", exc)
            return _err(exc)

    @mcp.resource("conper://profiles/{profile_id}")
    async def read_profile_resource(profile_id: str) -> str:
        """Read compiled MCP context for a profile as an MCP resource."""
        bundle = compile_profile(_vault(), profile_id, target_id="mcp")
        return bundle.text

    return mcp


if __name__ == "__main__":
    create_mcp_server().run(transport="stdio")
