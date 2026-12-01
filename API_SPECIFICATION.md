# API contract — frozen in Phase 0
Prefix /api/v1; JSON snake_case. Error envelope {error:{code,message,details}} with no secrets. 400 invalid input (`invalid_input`), 404 unknown ID (`not_found`), 409 snapshot not ready (`snapshot_not_ready`), 422 schema validation (`validation_error`), 429 budget/rate limit (`budget_exceeded`), 503 provider unavailable (`provider_unavailable`). Pagination limit/offset, default 50 max 200 (search default 10 max 20). All source queries scoped by snapshot ID. No streaming initially.

| Method/path | Request / response |
|---|---|
| GET /health | `{status: ok\|degraded, version, environment, dependencies: {database, vector_store, llm_provider}}` with states `ready \| unavailable \| not_configured` (no secrets) |
| POST /repositories | RepoInput + allow_external_llm boolean; 202 {repo_id,snapshot_id,job_id} |
| GET /repositories | paginated Repository summaries |
| GET /repositories/{repo_id} | repository + active_snapshot_id + active_snapshot |
| POST /repositories/{repo_id}/reindex | 202 job identifiers |
| DELETE /repositories/{repo_id} | 202 cleanup job |
| GET /jobs/{job_id} | status, stage, progress nullable, safe error_code/error_message; `repo_id` may be `null` after a `delete` job removes the repository |
| GET /snapshots/{snapshot_id}/files | paginated file metadata/tree paths |
| GET /snapshots/{snapshot_id}/files/{file_id} | content, path, line_count, start_line, end_line; optional start_line/end_line |
| GET /snapshots/{snapshot_id}/symbols | paginated symbols; optional file_id |
| GET /snapshots/{snapshot_id}/graph | nodes, edges, unresolved; optional node_id, depth, kind, limit |
| POST /snapshots/{snapshot_id}/search | {query,limit,filters} -> {hits:SearchHit[]} |
| POST /snapshots/{snapshot_id}/chat | {question,history:bounded message array (max 20)} -> Answer |
| GET /snapshots/{snapshot_id}/report | report status + Markdown if ready |
| POST /snapshots/{snapshot_id}/report | 202 report job |

Job status queued/running/succeeded/failed; snapshot staging/ready/failed/deleting. Frozen Pydantic DTOs, filter fields (`language`, `path_prefix`, `symbol_kind`), graph node DTO, history bounds (max 20 messages, 4000 chars/message) and OpenAPI examples are defined in `backend/app/api/schemas.py` and mirrored in `frontend/src/types/contracts.ts`. Phase 00 implements `GET /api/v1/health` only; remaining endpoints are implemented in Phase 08. Local paths limited to configured roots; GitHub public only. Consent persisted per repository and checked at provider boundary.
