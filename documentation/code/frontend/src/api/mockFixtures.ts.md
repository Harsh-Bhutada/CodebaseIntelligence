# `frontend/src/api/mockFixtures.ts`

## Purpose
Contract-exact deterministic mock dataset matching Phase 02–06 concepts (`sample-auth-service` and `acme/task-queue-worker`), Python AST symbols, graph nodes/edges/unresolved references, hybrid search hits, grounded citations, `insufficient_evidence` + `warnings` scenarios, completed detached deletion job (`repo_id: null`), and Phase 06 CommonMark report Markdown.

## Design Rationale & Trade-offs
Fixtures use static immutable UUID constants so unit tests and browser walkthroughs remain reproducible without touching any database, Chroma index, or Groq API.
