# Phase 10 — Evaluation, hardening and portfolio release
## Assignment
Use MASTER_PROMPT.md and AI_DEVELOPMENT_RULES.md as mandatory instructions. This prompt is standalone with the shared context files; do not assume prior chat history.
## Prerequisites and coordination
Dependencies: 09. Execution mode: ONE AI; sequential. Verify prerequisite manifest and actual files. If not verified, stop and identify missing evidence. Shared architecture: FastAPI modular monolith, Python AST, NetworkX, local embeddings, Chroma derived index, PostgreSQL authoritative storage, Groq provider adapter, React TypeScript Vite. Preserve frozen domain contracts, snapshot scope and inclusive source spans. Read relevant API/database specifications and preceding phase reports. Parallel tasks use same baseline and cannot edit shared contracts or manifest; propose deltas instead.
## File ownership
tests/evaluation, documentation, README; scoped fixes with regression tests. Outside scope, propose changes rather than editing without approval. Inspect existing files; reuse exact frozen names and interfaces. Do not overwrite unrelated work.
## Implementation requirements
Build versioned benchmark; measure recall@k, MRR, citation validity, evidence support, abstention and latency. Compare baseline/hybrid/graph configurations with same dataset. Audit limits, secrets, source consent, injection, safe rendering, cleanup, dependency versions and logs. Document architecture, demo script, setup, limitations, interview questions and truthful resume bullets. No fabricated metrics.
## Integration requirements
List exact imports, public signatures, adapter initialization, config/dependency additions and consumers. Demonstrate compatibility with frozen contracts and prior fixtures. For parallel work, use protocol fakes, supply dependency/manifest deltas and explicit integration steps; no production mock substitution. For sequential work update composition only within scope. Preserve existing functionality and identify blockers before coding.
## Mandatory testing
Run complete suite, clean installation, restart/reindex, failure cases, opt-in live provider check and manual end-to-end.
Create actual test files with header comments/docstrings giving purpose, coverage, prerequisites, working directory, exact commands and expected results. Include normal, boundary and error cases. Developer executes commands and shares output with you; review, fix and request rerun. No mandatory autonomous execution. Initially mark NOT RUN; never fabricate results. Provide manual verification steps and concise report based on actual output.
## Mandatory documentation
Create documentation/code/<relative source path>.md for every authored code/test/config file, with functions/classes, variables, logic, flow, rationale, alternatives, complexity where relevant, limitations, relationships, security and interview Q&A. Highlight crucial code. Create documentation/phases/10-evaluation-release.md with implementation, integration, tests and manual checks. Update manifest or provide delta if parallel. Update setup docs if needed.
## Completion gate
Release report with actual results, unresolved limitations and reproducible demo.
Return complete changed files with paths (chat) or scoped workspace edits (IDE), file list, integration instructions, dependency changes, test commands/status, docs, manifest update/delta and known limitations. Stop at this boundary. Do not mark verified until developer supplies results and required checks are satisfied.

## Mandatory file delivery and handover
Follow the manual file delivery and manifest lifecycle sections of AI_DEVELOPMENT_RULES.md. Confirm current baseline and actual source before coding. Return CREATE/REPLACE/PROPOSED CHANGE/DELETE inventory with exact paths, complete authorized chat files, separate cross-ownership proposals and ordered application steps. Record implementation and testing status separately; after developer test review provide updated phase report and manifest update (parallel tasks: delta only, regardless of tool). End with Context Required for Next Phase: exact actual source, contract, test, report and shared-document paths for each successor, baseline, pending changes and blockers. For Phase 10 provide maintenance/reproduction context. Do not assume delivered files are applied.
