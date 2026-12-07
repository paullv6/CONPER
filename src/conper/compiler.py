"""Deterministic multi-target context compiler and bundle folder exporter."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
from xml.sax.saxutils import escape as xml_escape

from conper.models import CompiledBundle, Document, LoadMode, Sensitivity, TargetPreset
from conper.privacy import redact_pii
from conper.skills import SkillInfo, get_skill
from conper.targets import load_targets
from conper.vault import Vault

_CATALOG_INSTRUCTION = (
    "Catalogue 1-ligne : les entrées ci-dessus listent les documents disponibles "
    "(cours, TP, projets GitHub, lettres). Si un ou plusieurs documents semblent pertinents "
    "pour cette tâche, demande explicitement leurs IDs exacts (ex. [cours/tp-nlp-camembert.pdf]) "
    "ou appelle l'outil MCP conper_read_documents avant de rédiger."
)


def _matches_filters(
    doc: Document,
    *,
    lang: str | None,
    variant: str | None,
    required_tags: list[str],
) -> bool:
    if lang and doc.lang and doc.lang.lower() != lang.lower():
        return False
    if variant and doc.variant and doc.variant.lower() != variant.lower():
        return False
    if required_tags and not (set(required_tags) & set(doc.tags)):
        return False
    return True


def _apply_redaction(doc: Document, redact: bool, extra_patterns: list[str]) -> Document:
    if not redact:
        return doc
    return doc.model_copy(
        update={
            "content": redact_pii(doc.content, extra_patterns=extra_patterns),
            "summary": redact_pii(doc.summary, extra_patterns=extra_patterns),
        }
    )


def _render_bundle_text(
    *,
    profile_id: str,
    target: TargetPreset,
    always_docs: list[tuple[Document, bool]],  # (doc, use_summary_only)
    catalog_docs: list[Document],
    skills: list[tuple[SkillInfo, str]],  # (skill, rendered_body)
    ad_hoc_offer: str | None,
) -> str:
    if target.format == "xml":
        parts = [f'<personal_context profile="{xml_escape(profile_id)}" target="{xml_escape(target.id)}">']
        if always_docs:
            parts.append("  <documents>")
            for doc, summary_only in always_docs:
                body = doc.summary if summary_only else doc.content
                parts.append(
                    f'    <document id="{xml_escape(doc.id)}" title="{xml_escape(doc.title)}" '
                    f'sensitivity="{doc.sensitivity.value}">\n{body}\n    </document>'
                )
            parts.append("  </documents>")
        if catalog_docs:
            parts.append("  <catalog>")
            for doc in catalog_docs:
                parts.append(f"    - [{doc.id}] — {doc.summary}")
            if target.include_catalog_instructions:
                parts.append(f"    <instruction>{_CATALOG_INSTRUCTION}</instruction>")
            parts.append("  </catalog>")
        if skills:
            parts.append("  <skills>")
            for skill, body in skills:
                parts.append(f'    <skill name="{xml_escape(skill.name)}">\n{body}\n    </skill>')
            parts.append("  </skills>")
        if ad_hoc_offer:
            parts.append(f"  <job_offer>\n{ad_hoc_offer.strip()}\n  </job_offer>")
        parts.append("</personal_context>")
        return "\n".join(parts)

    # Markdown format (ChatGPT / Gemini / MCP)
    parts = [f"# Personal Context ({profile_id} · {target.id})"]
    if always_docs:
        parts.append("\n## Documents")
        for doc, summary_only in always_docs:
            body = doc.summary if summary_only else doc.content
            parts.append(f"\n### {doc.title} (`{doc.id}`)\n\n{body}")
    if catalog_docs:
        parts.append("\n## Catalogue")
        for doc in catalog_docs:
            parts.append(f"- [{doc.id}] — {doc.summary}")
        if target.include_catalog_instructions:
            parts.append(f"\n> {_CATALOG_INSTRUCTION}")
    if skills:
        parts.append("\n## Skills")
        for skill, body in skills:
            parts.append(f"\n### Skill: {skill.name}\n\n{body}")
    if ad_hoc_offer:
        parts.append(f"\n## Offre ciblée\n\n{ad_hoc_offer.strip()}")
    return "\n".join(parts).strip() + "\n"


def compile_profile(
    vault: Vault,
    profile_id: str,
    target_id: str = "claude",
    *,
    lang: str | None = None,
    variant: str | None = None,
    extra_doc_ids: list[str] | None = None,
    ad_hoc_offer: str | None = None,
    max_sensitivity: Sensitivity | None = None,
    redact_pii: bool | None = None,
) -> CompiledBundle:
    """Compile a vault profile deterministically for a target LLM."""
    targets = load_targets(vault.root)
    if target_id not in targets:
        raise ValueError(f"Unknown target '{target_id}'. Available: {sorted(targets)}")
    target = targets[target_id]
    profile = vault.get_profile(profile_id)

    eff_sensitivity = max_sensitivity or target.max_sensitivity
    eff_redact = target.redact_pii if redact_pii is None else redact_pii
    extra_pii = vault.extra_pii_patterns() if eff_redact else []

    always_docs: list[Document] = []
    catalog_docs: list[Document] = []
    seen_ids: set[str] = set()
    warnings: list[str] = []

    for source in profile.sources:
        docs = vault.list_documents(folder=source.path, max_sensitivity=eff_sensitivity)
        filtered = [
            d
            for d in docs
            if _matches_filters(d, lang=lang, variant=variant, required_tags=source.tags)
        ]
        if source.max_items is not None:
            filtered = filtered[: source.max_items]

        for doc in filtered:
            warnings.extend(doc.warnings)
            clean_doc = _apply_redaction(doc, eff_redact, extra_pii)
            if source.mode == LoadMode.ALWAYS:
                if clean_doc.id not in seen_ids:
                    always_docs.append(clean_doc)
                    seen_ids.add(clean_doc.id)
            elif source.mode == LoadMode.CATALOG:
                if clean_doc.id not in seen_ids:
                    catalog_docs.append(clean_doc)
                    seen_ids.add(clean_doc.id)

    if extra_doc_ids:
        fetched_docs, fetch_warnings = vault.read_documents(
            extra_doc_ids,
            max_sensitivity=eff_sensitivity,
            redact=eff_redact,
        )
        warnings.extend(fetch_warnings)
        existing_always = {d.id for d in always_docs}
        for doc in fetched_docs:
            if doc.id not in existing_always:
                always_docs.append(doc)
                existing_always.add(doc.id)
            catalog_docs = [c for c in catalog_docs if c.id != doc.id]

    skill_names = list(dict.fromkeys([*profile.skills, *target.default_skills]))
    skills: list[SkillInfo] = []
    for s_name in skill_names:
        try:
            skills.append(get_skill(vault.root, s_name))
        except FileNotFoundError as exc:
            warnings.append(str(exc))

    always_state: list[tuple[Document, bool]] = [(d, False) for d in always_docs]
    skill_state: list[tuple[SkillInfo, str]] = [(s, s.body) for s in skills]
    active_catalog = list(catalog_docs)

    rendered = _render_bundle_text(
        profile_id=profile.id,
        target=target,
        always_docs=always_state,
        catalog_docs=active_catalog,
        skills=skill_state,
        ad_hoc_offer=ad_hoc_offer,
    )

    truncated = False
    budget = target.max_chars
    if budget is not None and len(rendered) > budget:
        # 1. Compress skill bodies to 1-line descriptions
        skill_state = [(s, s.description or s.name) for s in skills]
        rendered = _render_bundle_text(
            profile_id=profile.id,
            target=target,
            always_docs=always_state,
            catalog_docs=active_catalog,
            skills=skill_state,
            ad_hoc_offer=ad_hoc_offer,
        )

    if budget is not None and len(rendered) > budget:
        # 2. Switch always docs from full body to summary (lowest priority first)
        order_low_to_high = sorted(
            range(len(always_state)),
            key=lambda idx: (always_state[idx][0].priority, always_state[idx][0].id),
        )
        for idx in order_low_to_high:
            doc, is_sum = always_state[idx]
            if not is_sum:
                always_state[idx] = (doc, True)
                rendered = _render_bundle_text(
                    profile_id=profile.id,
                    target=target,
                    always_docs=always_state,
                    catalog_docs=active_catalog,
                    skills=skill_state,
                    ad_hoc_offer=ad_hoc_offer,
                )
                if len(rendered) <= budget:
                    break

    if budget is not None and len(rendered) > budget and active_catalog:
        # 3. Trim catalog entries from lowest priority
        active_catalog.sort(key=lambda d: (-d.priority, d.id))
        while active_catalog and len(rendered) > budget:
            active_catalog.pop()
            rendered = _render_bundle_text(
                profile_id=profile.id,
                target=target,
                always_docs=always_state,
                catalog_docs=active_catalog,
                skills=skill_state,
                ad_hoc_offer=ad_hoc_offer,
            )

    if budget is not None and len(rendered) > budget:
        # 4. Drop skills completely if still tight, then hard cap
        skill_state = []
        rendered = _render_bundle_text(
            profile_id=profile.id,
            target=target,
            always_docs=always_state,
            catalog_docs=active_catalog,
            skills=skill_state,
            ad_hoc_offer=ad_hoc_offer,
        )
        if len(rendered) > budget:
            suffix = "\n[...tronque]"
            keep = max(0, budget - len(suffix))
            rendered = rendered[:keep].rstrip() + suffix
            rendered = rendered[:budget]
            truncated = True

    source_files = [d.path for d, _ in always_state]
    return CompiledBundle(
        profile_id=profile.id,
        target_id=target.id,
        text=rendered,
        char_count=len(rendered),
        estimated_tokens=max(1, len(rendered) // 4),
        included_always=[d.id for d, _ in always_state],
        catalog_entries=[d.id for d in active_catalog],
        included_skills=[s.name for s, _ in skill_state],
        source_files=source_files,
        truncated=truncated,
        warnings=list(dict.fromkeys(warnings)),
    )


def format_fetched_documents(docs: list[Document], target: TargetPreset) -> str:
    """Format expanded documents in XML or Markdown for pasting back into a web LLM."""
    if not docs:
        return "Aucun document trouvé."

    if target.format == "xml":
        blocks = ["<requested_documents>"]
        for doc in docs:
            blocks.append(
                f'  <document id="{xml_escape(doc.id)}" title="{xml_escape(doc.title)}">\n'
                f"{doc.content}\n  </document>"
            )
        blocks.append("</requested_documents>")
        return "\n".join(blocks)

    blocks = ["# Requested Documents"]
    for doc in docs:
        blocks.append(f"\n## {doc.title} (`{doc.id}`)\n\n{doc.content}")
    return "\n".join(blocks).strip() + "\n"


def export_bundle_folder(
    bundle: CompiledBundle,
    vault: Vault,
    output_dir: Path,
    include_raw_pdfs: bool = True,
) -> Path:
    """Write compiled context, manifest JSON, and raw attachments ready for Projects/Gems."""
    out = output_dir.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)
    targets = load_targets(vault.root)
    target = targets.get(bundle.target_id)
    ext = "xml" if (target and target.format == "xml") else "md"

    (out / f"CONTEXT.{ext}").write_text(bundle.text, encoding="utf-8")

    copied_attachments: list[str] = []
    if include_raw_pdfs:
        attach_dir = out / "attachments"
        attach_dir.mkdir(parents=True, exist_ok=True)
        for src in bundle.source_files:
            if not src.exists():
                continue
            rel = src.resolve().relative_to(vault.root.resolve()).as_posix()
            flat_name = rel.replace("/", "__")
            shutil.copy2(src, attach_dir / flat_name)
            copied_attachments.append(flat_name)

    manifest = {
        "profile_id": bundle.profile_id,
        "target_id": bundle.target_id,
        "char_count": bundle.char_count,
        "estimated_tokens": bundle.estimated_tokens,
        "included_always": bundle.included_always,
        "catalog_entries": bundle.catalog_entries,
        "included_skills": bundle.included_skills,
        "attachments": copied_attachments,
        "truncated": bundle.truncated,
        "warnings": bundle.warnings,
    }
    (out / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return out
