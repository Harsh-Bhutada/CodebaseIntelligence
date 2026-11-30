# `backend/app/api/health.py`

## Purpose
Implements `GET /api/v1/health`, returning service version, environment, and conservative dependency readiness states without leaking secrets.

## Functions
- `_get_app_settings(request: Request) -> Settings`: Resolves `Settings` from `request.app.state.settings` (or falls back to `get_settings()`).
- `default_database_probe(settings: Settings) -> DependencyState`: Returns `not_configured` when `database_url` is blank, otherwise `unavailable` until an active DB readiness probe is wired.
- `default_vector_store_probe(settings: Settings) -> DependencyState`: Returns `not_configured` if `chroma_persist_dir` is empty, otherwise `unavailable` until Chroma is initialized.
- `default_llm_provider_probe(settings: Settings) -> DependencyState`: Returns `not_configured` unless `allow_external_llm` is `True` and `groq_api_key` is non-empty; otherwise `unavailable` unless verified.
- `_resolve_probe(request, attr_name, default_probe)`: Allows overriding probes on `app.state` in tests or later phases.
- `get_health(request, settings) -> HealthResponse`: Returns `"ok"` only if both `database` and `vector_store` report `ready`; otherwise `"degraded"`.

## Security & Testing
- Never triggers external network calls or prints DSNs/API keys.
- Tested in `backend/tests/integration/test_health_api.py`.

## Interview Questions & Answers
1. **Why does `GET /api/v1/health` return `"degraded"` when `database` is `"not_configured"`?**
   In Phase 00 there is no active PostgreSQL or Chroma service; reporting `"ok"` without verified storage would give false readiness signals to callers and orchestration scripts.
