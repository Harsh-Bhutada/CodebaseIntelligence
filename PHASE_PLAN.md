# Phase plan
Each phase must satisfy AI_DEVELOPMENT_RULES.md. All statuses initially NOT STARTED. Parallelism optional; sequential is always safe. Phase 00 freezes interfaces before implementation. Phases 02/03 and 05/06/07 use isolated branches and manifest deltas. Do not proceed until prerequisite verification is recorded.
| Phase | Dependencies | Execution | Deliverable |
|---|---|---|---|
| 00 Foundation and contract freeze | None | ONE AI; sequential | Frozen contracts and verified scaffold; no feature implementation. |
| 01 Local ingestion to baseline RAG | 00 | ONE AI; tightly coupled | Working local end-to-end baseline with recorded limitations and reproducible fixture. |
| 02 Python AST, symbols and graph | 01 | ONE AI; parallel with 03 | Graph and chunker pass contract fixtures; return manifest delta, no shared edits. |
| 03 Hybrid search and ranking | 01 | ONE AI; parallel with 02 | Retrieval contract verified independently; return manifest/dependency deltas. |
| 04 Integrate static analysis and retrieval | 02 + 03 | ONE integrator; sequential | Verified integrated analysis engine; no pending contract mismatch. |
| 05 PostgreSQL persistence and jobs | 04 | ONE AI; parallel with 06 and 07 | Persistence and job service verified with test DB; manifest delta. |
| 06 Summaries, reports and tool orchestration | 04 | ONE AI; parallel with 05 and 07 | Orchestrator and report service verified against contracts; manifest delta. |
| 07 React dashboard and explorer | 04 | ONE AI; parallel with 05 and 06 | Frontend works against contract mocks; manifest delta. |
| 08 API and backend integration | 05 + 06 | ONE AI; may overlap unfinished 07 only if contracts unchanged | Backend verified independently; real API ready for UI. |
| 09 Frontend/backend integration | 07 + 08 | ONE integrator; sequential | Working complete local application with verified workflow. |
| 10 Evaluation, hardening and portfolio release | 09 | ONE AI; sequential | Release report with actual results, unresolved limitations and reproducible demo. |

## Dependency diagram
```mermaid
flowchart TD
 P0[00 Foundation] --> P1[01 Baseline]
 P1 --> P2[02 AST and graph]
 P1 --> P3[03 Retrieval]
 P2 --> P4[04 Integration]
 P3 --> P4
 P4 --> P5[05 Persistence]
 P4 --> P6[06 Intelligence]
 P4 --> P7[07 Frontend]
 P5 --> P8[08 Backend integration]
 P6 --> P8
 P7 --> P9[09 Full integration]
 P8 --> P9
 P9 --> P10[10 Release]
```
## Suggested pacing
Weeks 1–2: 00–01; weeks 3–4: 02–04; weeks 5–7: 05–06; weeks 7–9: 07–09; week 10: 10. Estimate only, not a deadline. Use one tool for each tightly coupled phase; choose any AI, not a fixed vendor. Integrator owns shared files.

## Mandatory handover gate
Each phase delivers an operation inventory, ordered application instructions, test evidence, phase report, manifest update/delta and Context Required for Next Phase (exact actual paths for each successor). Chat outputs are not applied until developer confirms transfer; IDE edits are recorded after application. Parallel agents submit deltas only, even in Antigravity. Integration owner reconciles against latest baseline. Update manifest after implementation and after manual test review; verified status requires evidence. Sequential execution remains supported.
