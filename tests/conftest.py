"""Shared pytest fixtures and helpers for CONPER tests."""

from __future__ import annotations

from pathlib import Path
import pytest
from pypdf import PdfWriter
from pypdf.generic import (
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
)


def make_pdf(path: Path, text: str) -> Path:
    """Create a minimal valid single-page PDF containing extractable text."""
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)

    font_dict = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
            NameObject("/Encoding"): NameObject("/WinAnsiEncoding"),
        }
    )
    font_ref = writer._add_object(font_dict)
    resources = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref}),
        }
    )
    page[NameObject("/Resources")] = resources

    lines = text.splitlines() or [""]
    commands = ["BT", "/F1 12 Tf", "72 720 Td"]
    for idx, line in enumerate(lines):
        escaped = (
            line.replace("\\", "\\\\")
            .replace("(", "\\(")
            .replace(")", "\\)")
        )
        if idx > 0:
            commands.append("0 -16 Td")
        commands.append(f"({escaped}) Tj")
    commands.append("ET")

    stream = DecodedStreamObject()
    stream.set_data("\n".join(commands).encode("latin-1", errors="replace"))
    stream_ref = writer._add_object(stream)
    page[NameObject("/Contents")] = stream_ref

    with path.open("wb") as f:
        writer.write(f)
    return path


@pytest.fixture()
def sample_vault(tmp_path: Path) -> Path:
    """Create an isolated, realistic mini-vault under tmp_path."""
    vault = tmp_path / "vault"
    for d in [
        "cvs",
        "lettres-motivation",
        "cours",
        "projets-github",
        "style",
        "skills/humanizer",
        "profiles",
        "proposals",
    ]:
        (vault / d).mkdir(parents=True, exist_ok=True)

    (vault / "profil.md").write_text(
        """---
id: profil
title: Profil personnel
summary: Etudiant M1 Data & IA cherchant un stage de 4 a 6 mois.
tags: [profil, identite]
sensitivity: public
priority: 100
---
# Profil

Etudiant en Master 1 Informatique & Data Science.
Email: camille.moreau@example.com
Telephone: 06 12 34 56 78
Adresse: 12 rue des Lilas, 75011 Paris
Projets realises en Python, FastAPI et PyTorch.
""",
        encoding="utf-8",
    )

    (vault / "criteres-stage.md").write_text(
        """---
id: criteres-stage
title: Criteres de recherche de stage
summary: Stage 4-6 mois des avril 2027 en ML/Backend a Paris ou remote.
tags: [stage, criteres]
sensitivity: standard
priority: 95
---
# Criteres de stage

- Duree: 4 a 6 mois a partir d'avril 2027
- Domaine: Backend Python, NLP, Data Engineering
- Localisation: Paris, Lyon ou full-remote
""",
        encoding="utf-8",
    )

    (vault / "notes-privees.md").write_text(
        """---
id: notes-privees
title: Notes confidentielles
summary: Notes salariales et avis personnels sur des entreprises.
tags: [prive, stage]
sensitivity: private
priority: 40
---
# Notes privees

Ne pas partager cette liste de pretentions salariales.
""",
        encoding="utf-8",
    )

    # CVs: FR markdown + EN pdf
    (vault / "cvs/cv-data-fr.md").write_text(
        """---
title: CV Data & Backend (FR)
summary: CV en francais oriente Data Engineering et Python.
tags: [cv, data]
lang: fr
variant: data
sensitivity: standard
priority: 90
---
# CV Camille Moreau (FR)

Formation M1 Data Science. Stages et projets NLP.
""",
        encoding="utf-8",
    )
    make_pdf(
        vault / "cvs/cv-data-en.pdf",
        "Camille Moreau Resume EN - Master Data Science Python PyTorch",
    )
    (vault / "cvs/_index.yaml").write_text(
        """cv-data-en.pdf:
  title: CV Data & Backend (EN)
  summary: Resume in English focused on Data Engineering and ML.
  tags: [cv, data]
  lang: en
  variant: data
  sensitivity: standard
  priority: 90
""",
        encoding="utf-8",
    )

    # Cours: 1 PDF + 1 MD + _index.yaml
    make_pdf(
        vault / "cours/tp-nlp-camembert.pdf",
        "TP NLP CamemBERT: fine-tuning sur corpus francais, F1=0.89 avec PyTorch.",
    )
    (vault / "cours/systemes-distribues.md").write_text(
        """---
title: Cours Systemes Distribues
summary: Raft, consensus, files Kafka et architecture microservices.
tags: [cours, backend]
sensitivity: public
priority: 70
---
# Systemes Distribues

Implementation d'un protocole de consensus Raft en Python et tests de partitions reseau.
""",
        encoding="utf-8",
    )
    (vault / "cours/_index.yaml").write_text(
        """tp-nlp-camembert.pdf:
  title: TP NLP CamemBERT
  summary: Fine-tuning de CamemBERT sur tache de classification en francais (F1=0.89).
  tags: [nlp, pytorch, cours]
  sensitivity: public
  priority: 85
""",
        encoding="utf-8",
    )

    # Projets GitHub
    (vault / "projets-github/skill-router.md").write_text(
        """---
title: skill-router
summary: Routeur de skills CLI en Python reduisant de 80% la taille des prompts.
tags: [python, cli, llm]
sensitivity: public
priority: 88
---
# skill-router

Outil CLI Python pour charger dynamiquement les skills pertinents.
""",
        encoding="utf-8",
    )

    # Lettres de motivation
    (vault / "lettres-motivation/lettre-mistral-fr.md").write_text(
        """---
title: Lettre type IA France
summary: Lettre de motivation courte orientee projet NLP et backend.
tags: [lettre, nlp]
lang: fr
sensitivity: standard
priority: 75
---
# Lettre de motivation

Madame, Monsieur, lors de mon TP sur CamemBERT j'ai construit un pipeline reproductible.
""",
        encoding="utf-8",
    )

    # Style examples
    (vault / "style/email-recruteur.md").write_text(
        """---
title: Exemple email recruteur
summary: Exemple reel de prise de contact directe et sans blabla.
tags: [style, email_recruteur]
lang: fr
sensitivity: public
priority: 80
---
Bonjour Claire,

J'ai vu votre offre de stage Python/NLP. J'ai recemment fine-tune CamemBERT sur un corpus metier et maintiens un routeur CLI open-source en Python. Seriez-vous disponible pour un echange de 15 minutes cette semaine ?
""",
        encoding="utf-8",
    )

    # Skill humanizer
    (vault / "skills/humanizer/SKILL.md").write_text(
        """---
name: humanizer
description: Remove AI writing tells in English and French applications.
---
# Humanizer (EN + FR)

- Eviter: "force de proposition", "vivement interesse", "passionne par", "n'hesitez pas a".
- Avoid: "delve", "tapestry", forced triads, and inflated claims.
""",
        encoding="utf-8",
    )

    # Light router profile
    (vault / "profiles/recherche-de-stage.yaml").write_text(
        """id: recherche-de-stage
name: Recherche de stage
description: Profil routeur pour candidatures, lettres, CV et preparation d'entretiens.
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
        encoding="utf-8",
    )

    return vault
