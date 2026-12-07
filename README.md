# CONPER — Moteur local-first de contexte personnel & skills centralisés

**CONPER** résout la fragmentation de contexte quand on alterne entre plusieurs LLMs (**ChatGPT**, **Claude**, **Gemini** et clients **MCP** comme Claude Desktop, Antigravity ou Cursor) — conçu en priorité pour un workflow concret de **recherche de stage**, tout en restant extensible à n'importe quel domaine (`scolarite/`, `logement/`, etc.) par simple ajout de dossier et de profil YAML.

---

## Principes d'architecture

1. **Séparation stricte moteur / données privées**
   - Ce dépôt contient le moteur Python générique et un coffre fictif de démonstration (`examples/demo-vault/`).
   - Ton vrai coffre vit en dehors du repo (par défaut `~/.conper/vault`, surchargeable via `--vault`, `CONPER_VAULT`, ou `~/.config/conper/config.yaml`) et peut être versionné dans ton propre dépôt Git privé.
2. **Profils légers comme routeurs (`profiles/*.yaml`)**
   - Un profil indique simplement quels fichiers ou dossiers charger selon 3 modes :
     - `always` : injecté intégralement (`profil.md`, `criteres-stage.md`, variante de CV filtrée, exemples de `style/`) ;
     - `catalog` : injecte un **catalogue complet sur 1 ligne par document** (`[cours/tp-nlp-camembert.pdf] — ...`) afin que le LLM identifie les cours, TP ou projets GitHub pertinents puis demande uniquement ceux-là ;
     - `on_demand` : consultable à la demande via MCP ou cochable dans l'interface web.
3. **PDF & pièces jointes sans friction**
   - Extraction texte automatique des PDF mise en cache localement dans `.conper-cache/` (sans jamais modifier les PDF originaux).
   - Métadonnées optionnelles via `_index.yaml` par dossier ou sidecar `.meta.yaml`.
   - Export prêt à glisser-déposer (`CONTEXT` + `MANIFEST.json` + dossier `attachments/` ou archive `.zip`) pour **Claude Projects**, **ChatGPT Projects** et **Gemini Gems**.
4. **Cibles déclaratives & confidentialité**
   - Presets prêts à l'emploi : `claude` (XML), `chatgpt` (Markdown), `chatgpt-custom-instructions` (≤ 1 500 caractères, sensibilité `public`, masquage PII automatique), `gemini` (Markdown), `mcp`.
   - 3 niveaux de sensibilité (`public`, `standard`, `private`) et masquage PII activable (email, téléphone, adresse postale, littéraux personnalisés).
5. **Style humain & skills centralisés (`humanizer` EN+FR)**
   - Inclut le skill `humanizer` adapté au français (anti-tics IA de candidatures : *« force de proposition »*, *« vivement intéressé »*, *« passionné par »*, etc.) et à l'anglais, combiné à tes vrais exemples dans `style/`.
   - Import et synchronisation par symlinks (`conper skills import` / `conper skills sync`) vers Antigravity, Claude Code, Cursor, Codex et Gemini CLI, **100 % compatible avec `skill-advisor`** (préserve `skill-gate.md`, `skill-advisor/` et les flags `disable-model-invocation`).
6. **Zéro clé API requise en v1**
   - Méta-prompts de bootstrap, de capture et d'indexation PDF + boîte de réception `proposals/` validée par diff unifié avant toute écriture dans le vault.

---

## Démarrage rapide

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Tester immédiatement sur le coffre fictif de démonstration
.venv/bin/conper status --vault examples/demo-vault
.venv/bin/conper compile recherche-de-stage --vault examples/demo-vault --target claude
.venv/bin/conper compile recherche-de-stage --vault examples/demo-vault --target chatgpt-custom-instructions

# Initialiser ton vrai coffre privé (~/.conper/vault)
.venv/bin/conper init
```

### Lancer l'interface web locale

```bash
.venv/bin/conper ui --vault examples/demo-vault
# Ouvre http://127.0.0.1:8765
```

L'atelier web permet de :
- sélectionner profil, langue (`fr`/`en`), variante, niveau de confidentialité et coller une offre de stage à la volée ;
- suivre la jauge caractères/tokens en direct, copier le contexte en 1 clic ou télécharger le `.zip` complet avec pièces jointes PDF ;
- coller la réponse d'un LLM web demandant `[cours/tp-nlp-camembert.pdf]` pour extraire automatiquement les documents demandés ;
- relire les diffs colorés dans `proposals/` (Approuver / Rejeter) et parcourir les skills.

---

## Progressive Disclosure (Chats Web & MCP)

1. **Via chat web (Claude / ChatGPT / Gemini)** :
   - Compile avec `conper compile recherche-de-stage --target claude --lang fr` (ou via l'UI).
   - Le LLM voit ton profil, ton style (`humanizer` + exemples) et le catalogue 1-ligne de tes ~20 cours/TP, projets GitHub et lettres.
   - S'il répond qu'il veut consulter `[cours/tp-nlp-camembert.pdf]` et `[projets-github/pulse-api.md]`, passe sa réponse à :
     ```bash
     conper fetch --from-text reponse_llm.txt
     ```
     ou colle-la dans le **Détecteur de demandes LLM** de l'UI locale.
2. **Via serveur MCP (`conper_mcp`)** :
   - Le LLM appelle `conper_compile_context`, repère les IDs utiles dans le catalogue, puis appelle directement `conper_read_documents` ou `conper_search_context`.

### Exemple de configuration MCP (Claude Desktop / Antigravity / Cursor)

```json
{
  "mcpServers": {
    "conper": {
      "command": "/home/paullv/CONPER/.venv/bin/conper",
      "args": ["mcp", "--vault", "/home/paullv/.conper/vault"]
    }
  }
}
```

Outils MCP exposés :
- `conper_list_profiles`
- `conper_compile_context`
- `conper_read_documents`
- `conper_search_context` (avec pagination)
- `conper_list_skills` / `conper_get_skill`
- `conper_propose_update` (écrit uniquement dans `proposals/`, jamais directement dans tes fichiers)

---

## Commandes CLI principales

```bash
conper init [--vault PATH]
conper status
conper profiles
conper compile <profile> --target claude --lang fr --variant data --offer-file offre.txt
conper fetch <id>... [--from-text fichier.txt]
conper export <profile> --out ./bundle-claude
conper search "CamemBERT" --folder cours

# Skills centralisés (dry-run recommandé avant sync)
conper skills list
conper skills install-humanizer
conper skills import --from-cli antigravity --dry-run
conper skills sync --to-cli antigravity --dry-run

# Synchronisation des READMEs GitHub (via gh CLI)
conper sync github

# Boucle de mise à jour par validation humaine
conper proposals list --status pending
conper proposals diff <id>
conper proposals approve <id>
conper prompts bootstrap | capture | index-pdfs
```

---

## Tests

```bash
.venv/bin/pytest -v
```
