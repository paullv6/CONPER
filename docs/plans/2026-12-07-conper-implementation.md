# CONPER — Complete Implementation Plan

- **Goal:** Build CONPER (`/home/paullv/CONPER`), a local-first, Git-versioned personal context & centralized skills engine in Python 3.12 with deterministic multi-LLM compilation (`claude`, `chatgpt`, `chatgpt-custom-instructions`, `gemini`, `mcp`), progressive-disclosure 1-line catalogs, PDF text caching, `humanizer` (EN+FR) skill, GitHub README sync, human-approved `proposals/` inbox, a FastMCP server (`conper_mcp`), and a lightweight local FastAPI web workbench.
- **Architecture:** Strict separation between public/portfolio engine (`/home/paullv/CONPER` + `examples/demo-vault/`) and private user vault (`~/.conper/vault` by default). Profiles are lightweight YAML manifests routing to arbitrary vault folders with `always` / `catalog` / `on_demand` loading modes.
- **Tech Stack:** Python 3.12 (`.venv`), `pydantic>=2.6`, `pyyaml>=6.0`, `typer>=0.12`, `pypdf>=4.0`, `mcp>=1.2`, `fastapi>=0.115`, `uvicorn>=0.30`, `httpx>=0.27`, `pytest>=8.0`.
- **Increments:**
  1. Core Engine, Vault, Skills (`humanizer` EN+FR), Multi-Target Compiler, GitHub Sync, Proposals & Meta-Prompts, Demo Vault & Typer CLI.
  2. FastMCP Local Server (`conper_mcp`) & Local FastAPI Web Workbench.
