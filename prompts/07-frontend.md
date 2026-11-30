# Phase 07 — React dashboard and explorer
## Assignment
Use MASTER_PROMPT.md and AI_DEVELOPMENT_RULES.md as mandatory instructions. This prompt is standalone with the shared context files; do not assume prior chat history.
## Prerequisites and coordination
Dependencies: 04. Execution mode: ONE AI; parallel with 05 and 06. Verify prerequisite manifest and actual files. If not verified, stop and identify missing evidence. Shared architecture: FastAPI modular monolith, Python AST, NetworkX, local embeddings, Chroma derived index, PostgreSQL authoritative storage, Groq provider adapter, React TypeScript Vite. Preserve frozen domain contracts, snapshot scope and inclusive source spans. Read relevant API/database specifications and preceding phase reports. Parallel tasks use same baseline and cannot edit shared contracts or manifest; propose deltas instead.
## File ownership
frontend/ only; tests/docs. Outside scope, propose changes rather than editing without approval. Inspect existing files; reuse exact frozen names and interfaces. Do not overwrite unrelated work.
## Implementation requirements
Build typed API client from frozen DTOs and mock fixtures. Repository submission, progress polling, overview, file tree, line-highlighted source viewer, symbols, React Flow graph with bounded views, search, chat citations and report export. Include loading/empty/error states, keyboard accessibility, responsive layout and safe Markdown rendering (no raw HTML). Mock mode explicit and removable; no direct database or provider calls.
## Integration requirements
List exact imports, public signatures, adapter initialization, config/dependency additions and consumers. Demonstrate compatibility with frozen contracts and prior fixtures. For parallel work, use protocol fakes, supply dependency/manifest deltas and explicit integration steps; no production mock substitution. For sequential work update composition only within scope. Preserve existing functionality and identify blockers before coding.
## Mandatory testing
Component tests for forms, job polling, navigation, citation clicks, errors and mock API; build and manual browser checks.
Create actual test files with header comments/docstrings giving purpose, coverage, prerequisites, working directory, exact commands and expected results. Include normal, boundary and error cases. Developer executes commands and shares output with you; review, fix and request rerun. No mandatory autonomous execution. Initially mark NOT RUN; never fabricate results. Provide manual verification steps and concise report based on actual output.
## Mandatory documentation
Create documentation/code/<relative source path>.md for every authored code/test/config file, with functions/classes, variables, logic, flow, rationale, alternatives, complexity where relevant, limitations, relationships, security and interview Q&A. Highlight crucial code. Create documentation/phases/07-frontend.md with implementation, integration, tests and manual checks. Update manifest or provide delta if parallel. Update setup docs if needed.
## Completion gate
Frontend works against contract mocks; manifest delta.
Return complete changed files with paths (chat) or scoped workspace edits (IDE), file list, integration instructions, dependency changes, test commands/status, docs, manifest update/delta and known limitations. Stop at this boundary. Do not mark verified until developer supplies results and required checks are satisfied.

## Mandatory file delivery and handover
Follow the manual file delivery and manifest lifecycle sections of AI_DEVELOPMENT_RULES.md. Confirm current baseline and actual source before coding. Return CREATE/REPLACE/PROPOSED CHANGE/DELETE inventory with exact paths, complete authorized chat files, separate cross-ownership proposals and ordered application steps. Record implementation and testing status separately; after developer test review provide updated phase report and manifest update (parallel tasks: delta only, regardless of tool). End with Context Required for Next Phase: exact actual source, contract, test, report and shared-document paths for each successor, baseline, pending changes and blockers. For Phase 10 provide maintenance/reproduction context. Do not assume delivered files are applied.
