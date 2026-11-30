# `backend/app/services/demo_cli.py`

## Purpose
Minimal Phase 01 Python CLI entrypoint (`python -m app.services.demo_cli`) exercising `VerticalSliceService` with real local CPU embeddings/Chroma and opt-in external Groq inference, without introducing a second permanent HTTP API.

## Security
- Defaults to offline retrieval-only preview unless both `--allow-external-llm` and `ALLOW_EXTERNAL_LLM=true` are explicitly enabled.
