# `backend/pyproject.toml`

## Purpose
Defines Python package metadata, Python version constraints (`>=3.12,<3.13`), Phase 00 runtime and dev dependencies, `pytest`, `ruff`, and `mypy` strict configuration.

## Key Sections
- `[project]`: `codebase-intelligence-backend` v`0.1.0`, `requires-python = ">=3.12,<3.13"`.
- Runtime dependencies: `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `sqlalchemy`, `psycopg[binary]` (Phase 00), `alembic>=1.14.0,<2.0.0` & `httpx>=0.28.0,<1.0.0` (Phase 05), `chromadb`, `sentence-transformers`, `groq` (Phase 01), and `networkx>=3.3,<4.0` (Phase 02).
- `[[tool.uv.index]]` & `[tool.uv.sources]`: Routes `torch` to `https://download.pytorch.org/whl/cpu` on Windows/Linux so CPU-only PyTorch is installed without unnecessary CUDA GPU packages.
- `[project.optional-dependencies].dev`: `pytest`, `ruff`, `mypy`.
- `[tool.pytest.ini_options]`: sets `pythonpath = ["."]` so `import app...` resolves cleanly without editable hacks.
- `[tool.mypy]`: `strict = true`, `plugins = ["pydantic.mypy"]`, `packages = ["app"]`.
- `[tool.ruff]`: `src = ["."]`, `line-length = 100`, enforces `E`, `F`, `I`, `B`, `UP`, `N`.

## Design Rationale & Limitations
- Uses `uv.lock` (generated via `uv lock`) to pin resolved transitive versions reproducibly without cluttering `pyproject.toml`.
- `rank-bm25` was intentionally omitted in favor of pure-Python `InMemoryBM25KeywordIndex` (Phase 03).

## Interview Questions & Answers
1. **Why pin `requires-python = ">=3.12,<3.13"` when the host machine also has Python 3.13?**
   Native ML and vector-database wheels (added in Phase 01+) historically lag on newer Python minor releases; isolating `backend/.venv` on Python 3.12 via `uv` guarantees reproducible compatibility without altering system Python.
2. **Why include `pydantic.mypy` and `strict = true` in Phase 00?**
   Strict static checking on frozen contracts catches field mismatches and untyped boundaries before parallel phases build on top of `app.contracts`.
