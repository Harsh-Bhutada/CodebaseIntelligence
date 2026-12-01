# `backend/app/core/config.py`

## Purpose
Loads, validates, and caches typed runtime configuration via `pydantic-settings`.

## Classes & Functions
- `_split_csv(value: object) -> list[str]`: Normalizes comma-separated environment strings or sequences into stripped non-empty string lists.
- `Settings(BaseSettings)`:
  - Stores app metadata, network/CORS limits, `allowed_local_roots`, `database_url: SecretStr`, `test_database_url: SecretStr`, `db_pool_size` (`5`), `db_max_overflow` (`2`), Chroma paths, embedding configuration (`BAAI/bge-small-en-v1.5`, `384` dims, `cpu`, normalized), Groq settings (`openai/gpt-oss-120b`, `groq_api_key: SecretStr`, `allow_external_llm=False`), operational caps, bounded worker caps (`max_concurrent_jobs=1`, `max_queued_jobs=10`), GitHub archive caps (`github_request_timeout_seconds=60`, `github_max_archive_bytes=52_428_800`), and Phase 06 LLM/summary/tool budget caps (`llm_max_retries=2`, `llm_max_retry_delay_seconds=10`, `llm_max_output_tokens=2048`, `max_tool_calls_per_turn=12`, `max_consecutive_invalid_tool_calls=3`, `max_tool_response_chars=4000`, `max_qa_context_chars=16_000`, `max_qa_turn_tokens=24_000`, `max_summary_batch_chars=10_000`, `max_summary_llm_calls=50`, `max_summary_total_tokens=200_000`, `summary_prompt_version="p06-v1"`).
  - `_validate_default_hits`: Ensures `default_search_hits <= max_search_hits`.
  - `secret_values() -> list[str]`: Extracts non-empty secret strings (`groq_api_key`, `database_url`, `test_database_url`) for scrubber registration.
  - `safe_summary() -> dict[str, object]`: Returns non-sensitive flags and configuration metadata (including `test_database_configured`, `max_concurrent_jobs`, `max_queued_jobs`) without exposing secrets.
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
