# `backend/app/core/config.py`

## Purpose
Loads, validates, and caches typed runtime configuration via `pydantic-settings`.

## Classes & Functions
- `_split_csv(value: object) -> list[str]`: Normalizes comma-separated environment strings or sequences into stripped non-empty string lists.
- `Settings(BaseSettings)`:
  - Stores app metadata, network/CORS limits, `allowed_local_roots`, `database_url: SecretStr`, Chroma paths, embedding configuration (`BAAI/bge-small-en-v1.5`, `384` dims, `cpu`, normalized), Groq settings (`openai/gpt-oss-120b`, `groq_api_key: SecretStr`, `allow_external_llm=False`), and operational caps.
  - `_validate_default_hits`: Ensures `default_search_hits <= max_search_hits`.
  - `secret_values() -> list[str]`: Extracts non-empty secret strings (`groq_api_key`, `database_url`) for scrubber registration.
  - `safe_summary() -> dict[str, object]`: Returns non-sensitive flags and configuration metadata without exposing secrets.
- `get_settings() -> Settings`: `@lru_cache(maxsize=1)` accessor.

## Crucial Code Highlight
Using `Annotated[list[str], NoDecode]` with `_split_csv` allows `.env` values like `CORS_ORIGINS=http://127.0.0.1:5173,http://localhost:5173` without forcing JSON array syntax, while `SecretStr` prevents accidental leakage in `repr()` or JSON dumps.

## Security, Limitations & Testing
- External LLM calls default off (`allow_external_llm = False`).
- Tested in `backend/tests/unit/test_config_and_errors.py`.

## Interview Questions & Answers
1. **Why wrap `database_url` and `groq_api_key` in `SecretStr`?**
   `SecretStr` masks values in tracebacks, logs, and `model_dump()` unless `.get_secret_value()` is explicitly called, reducing accidental credential exposure.
2. **Why validate `default_search_hits <= max_search_hits` at startup?**
   Failing fast on contradictory operational caps prevents runtime 422/500 errors during search requests.
