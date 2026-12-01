# `frontend/src/api/mockClient.ts`

## Purpose
Implements `MockCodeIntelApiClient` (`CodeIntelApiClient`, `mode = "mock"`) using in-memory deep-cloned fixtures from `mockFixtures.ts`.

## Stateful Simulation & Isolation
- `createRepository`: Validates local/GitHub input; clones snapshot artifacts upon simulated multi-poll completion (`queued` -> `validating` -> ... -> `succeeded`) or simulates an `invalid_input` failure when location includes `"fail"`.
- `reindexRepository`: Generates a new isolated snapshot ID while cloning/updating repository `active_snapshot_id`.
- `deleteRepository`: Simulates deletion job completion setting `job.repo_id = null` and `job.snapshot_id = null` to mirror Phase 05 Decision 3.
- `getGraph` & `searchSnapshot`: Enforce `node_id`/`depth`/`kind`/`limit` and `language`/`path_prefix`/`symbol_kind`/`limit` bounds locally; respect `AbortSignal`.
- `generateReport`: Checks `allow_external_llm` consent before queueing a `report` job.

## Limitations
In-memory state resets on page reload or client re-instantiation; does not run Python AST parsing or real vector embeddings.
