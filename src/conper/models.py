"""Pydantic domain models for CONPER."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, Field

_SENSITIVITY_ORDER = {
    "public": 0,
    "standard": 1,
    "private": 2,
}


class Sensitivity(str, Enum):
    """Visibility tier assigned to documents and targets."""

    PUBLIC = "public"
    STANDARD = "standard"
    PRIVATE = "private"

    def allows(self, max_level: "Sensitivity") -> bool:
        """Return True if a document at this sensitivity is allowed under ``max_level``."""
        return _SENSITIVITY_ORDER[self.value] <= _SENSITIVITY_ORDER[max_level.value]


class LoadMode(str, Enum):
    """How a profile source directory or file is loaded during compilation."""

    ALWAYS = "always"
    CATALOG = "catalog"
    ON_DEMAND = "on_demand"


class Document(BaseModel):
    """Normalized vault document (Markdown, PDF, or plain text)."""

    id: str
    path: Path
    title: str
    summary: str
    content: str
    file_type: Literal["markdown", "pdf", "text"]
    tags: list[str] = Field(default_factory=list)
    lang: str | None = None
    variant: str | None = None
    sensitivity: Sensitivity = Sensitivity.STANDARD
    priority: int = 50
    updated_at: str | None = None
    warnings: list[str] = Field(default_factory=list)


class ProfileSource(BaseModel):
    """One directory or file referenced by a lightweight router profile."""

    path: str
    mode: LoadMode = LoadMode.CATALOG
    tags: list[str] = Field(default_factory=list)
    max_items: int | None = None


class Profile(BaseModel):
    """Lightweight router profile defining which folders and skills to load."""

    id: str
    name: str
    description: str = ""
    sources: list[ProfileSource] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)
    default_sensitivity: Sensitivity = Sensitivity.STANDARD


class TargetPreset(BaseModel):
    """Declarative formatting, size, and privacy target for a specific LLM."""

    id: str
    name: str
    format: Literal["xml", "markdown"]
    max_chars: int | None = None
    max_sensitivity: Sensitivity = Sensitivity.STANDARD
    redact_pii: bool = False
    include_catalog_instructions: bool = True
    default_skills: list[str] = Field(default_factory=list)


class CompiledBundle(BaseModel):
    """Result of compiling a profile for a given target LLM."""

    profile_id: str
    target_id: str
    text: str
    char_count: int
    estimated_tokens: int
    included_always: list[str] = Field(default_factory=list)
    catalog_entries: list[str] = Field(default_factory=list)
    included_skills: list[str] = Field(default_factory=list)
    source_files: list[Path] = Field(default_factory=list)
    truncated: bool = False
    warnings: list[str] = Field(default_factory=list)


class Proposal(BaseModel):
    """Draft context update stored in proposals/ awaiting human review."""

    id: str
    created_at: str
    status: Literal["pending", "approved", "rejected"] = "pending"
    action: Literal["create", "update", "append", "index_entry"]
    target_path: str
    rationale: str
    content: str
    source: str = "manual"
