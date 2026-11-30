# `backend/tests/fixtures/contracts_fixtures.py`

## Purpose
Provides synthetic, secret-free fixture factories (`build_sample_*`) for all frozen domain models in `app.contracts.models`.

## Functions
- Deterministic UUID constants (`REPO_ID`, `SNAPSHOT_ID`, `JOB_ID`, `FILE_ID`, `SYMBOL_ID`, `NODE_FILE_ID`, `NODE_SYMBOL_ID`, `EDGE_ID`, `UNRESOLVED_ID`, `CHUNK_ID`, `SUMMARY_ID`, `REPORT_ID`) and `FIXTURE_NOW` (UTC).
- Factory helpers: `build_sample_repo_input`, `build_sample_repository`, `build_sample_snapshot`, `build_sample_job`, `build_sample_file_candidate`, `build_sample_source_file`, `build_sample_parse_result`, `build_sample_graph_result`, `build_sample_chunk`, `build_sample_answer`, `build_sample_search_hit`, `build_sample_summary`, `build_sample_report`, `build_sample_embedding_config`.

## Security & Testing
- Verified by `backend/tests/unit/test_secret_exclusion.py` to contain zero real API tokens or credentials.
