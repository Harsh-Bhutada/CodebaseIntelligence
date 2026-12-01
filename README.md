# Codebase Intelligence Platform
Authoritative planning pack and Phase 00 foundation scaffold. Do not paste secrets into chat or commit `.env` files.

## Prerequisites and environment setup
- **Git**: Initialized locally in `CodebaseIntelligence/` (`git rev-parse --show-toplevel`).
- **Python**: `3.12` (`>=3.12,<3.13`), managed via `uv` inside `backend/.venv` (leaves any system Python 3.13 untouched).
- **Node.js & npm**: Node LTS (`v25.9.0` / `npm 11.1.0` verified) for `frontend/`.
- **PostgreSQL 16**: Native PostgreSQL 16 (`127.0.0.1:5432`) with separate least-privilege `codeintel_app` (`codeintel_dev`) and `codeintel_test_app` (`codeintel_test`) roles/databases for Phase 05+. Optional `compose.yaml` is retained only as an alternative container configuration (Docker and WSL 2 are not required).

### Backend setup (`backend/`)
```powershell
cd backend
uv python install 3.12
uv venv --python 3.12 .venv
uv sync --extra dev
Copy-Item .env.example .env  # configure DATABASE_URL and TEST_DATABASE_URL locally; never commit .env
.venv\Scripts\alembic.exe upgrade head
.venv\Scripts\alembic.exe -x db_env=test upgrade head
.venv\Scripts\python.exe -m pytest tests/unit -v
.venv\Scripts\python.exe -m pytest tests -v
.venv\Scripts\ruff.exe check app tests migrations
.venv\Scripts\mypy.exe app
```

To run the Phase 00 API shell locally:
```powershell
cd backend
.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000 --reload
```

### Frontend setup (`frontend/`)
```powershell
cd frontend
npm install
npm test -- --run
npm run typecheck
npm run build
```

To run the Phase 00 frontend shell locally:
```powershell
cd frontend
npm run dev
```

## Using any coding AI
Give it MASTER_PROMPT.md, the four foundational documents, project_manifest.md, the selected phase prompt, and relevant current source/contracts. Chat-only tools receive files or excerpts and return complete changed files with relative paths; save them yourself. IDE tools may edit the workspace. Neither is assumed to have execution access. Do not attach the entire repository unnecessarily. If context is missing, request it rather than inventing interfaces. For parallel tasks use separate branches or isolated copies based on the same verified commit. Merge only after reviewing changes; if unfamiliar with Git, work sequentially instead. Never have two tools edit the same files concurrently.

Run commands in test-file headers in your IDE terminal, share actual output with the same AI, apply fixes, rerun, and have it update the report and manifest. Use synthetic or public licensed sample repos without secrets. Review commands before executing. Start with small repos. No need for a separate AI CLI.

## Pack contents
PROJECT_SPECIFICATION.md, ARCHITECTURE.md, AI_DEVELOPMENT_RULES.md, PHASE_PLAN.md are authoritative planning documents. project_manifest.md records actual state. API_SPECIFICATION.md and DATABASE_SCHEMA.md are initial contract proposals to freeze in Phase 0. TESTING_STRATEGY.md specifies verification. MASTER_PROMPT.md is the reusable instruction. prompts/ contains independent assignments and integration prompts. Decisions in these files are proposed until verified; changes require explicit approval and synchronized contracts. No implementation or tests have been executed in creating this pack.

## Switching between Antigravity and ordinary chat
1. Finish current phase, run its test-file commands and share results with the same AI. Obtain the report, manifest update and Context Required for Next Phase.
2. Apply any chat-delivered manifest update to the canonical local file; confirm actual files and record a baseline commit or snapshot label.
3. Supply the next AI with shared docs, selected phase prompt and exact source/test/report paths listed in the handover. Supply actual file contents, not just names. Exclude secrets and generated artifacts.
4. Save returned CREATE files and REPLACE authorized files at their exact paths; keep PROPOSED CHANGE items separate until approved, and never delete without approval. Review replacements against current versions. Follow ordered integration checklist.
5. Run tests yourself, return output to the authoring AI, apply fixes and update the report and manifest. For parallel work keep separate deltas until integration; do not replace the canonical manifest with a branch copy.
If starting fresh use this v2 pack. If development already started, merge rule/template changes into existing documents; never replace a populated manifest with the planning-only template.
