# Phase 07 Report — React Dashboard & Codebase Explorer

- **Status:** `VERIFIED` *(2026-12-01 — `npm run typecheck` passed, `18` Vitest tests across `5` files passed, `npm run build` passed in `6.63s`, and all 6 Chrome DevTools Mock API Mode flows + desktop/mobile responsive checks passed).*
- **Authoritative Baseline:** Verified Phase 00–06 workspace (`ae2acec`)
- **Ownership Scope:** `frontend/` and Phase 07 documentation only. Backend Python modules (`backend/app/main.py`, routers, PostgreSQL stores, retrieval, and LLM orchestration) remain untouched for Phase 08.

## 1. File Inventory

### Modified (`REPLACE`)
- `frontend/package.json` & `frontend/package-lock.json` — added `@xyflow/react` (`^13.0.3`), `react-markdown` (`^10.1.0`), `lucide-react` (`^1.85.0`).
- `frontend/src/types/contracts.ts` — appended `SnapshotSummaryDTO` and `RepositoryDetailDTO` mirroring `backend/app/api/schemas.py`.
- `frontend/src/api/client.ts` — added `CodeIntelApiClient` interface and `HttpCodeIntelApiClient` covering all 15 frozen `/api/v1` endpoints with timeout/abort support and zero silent fallback; preserved `fetchHealth`, `mapHealthResponse`, and `ApiClientError`.
- `frontend/src/App.tsx` — built developer intelligence workspace shell, API mode switcher, repository switcher, job poller coordination, keyboard-accessible `tablist`, and shared source-navigation handler.
- `frontend/src/index.css` — dark-slate 3-layer CSS token system and responsive workspace/panel styles.
- `frontend/tests/setup.ts` — added jsdom `ResizeObserver` stub for `@xyflow/react`.

### Created (`CREATE`)
- `frontend/src/api/mockFixtures.ts` — contract-exact deterministic mock fixtures (repos, files, symbols, graph nodes/edges/unresolved refs, search hits, grounded & insufficient-evidence Q&A answers, detached `delete` job with `repo_id=null`, Phase 06 CommonMark report).
- `frontend/src/api/mockClient.ts` — stateful `MockCodeIntelApiClient`.
- `frontend/src/api/index.ts` — explicit `createApiClient(mode)` factory (`VITE_USE_MOCK_API=true` for mock; `"http"` default).
- `frontend/src/hooks/useJobPoller.ts` — sequential timeout-based polling hook with `AbortController` cleanup and `Resume status check`.
- `frontend/src/utils/fileTree.ts` — deterministic directory-first POSIX tree builder.
- `frontend/src/utils/safeMarkdown.tsx` — hardened `ReactMarkdown` wrapper blocking raw HTML, `javascript:`/`data:` links, and remote image loads.
- `frontend/src/components/StatusBadge.tsx` — accessible text+color status badge.
- `frontend/src/features/repositories/RepositoryModal.tsx` — local/GitHub submission modal with default-unchecked `allow_external_llm` consent.
- `frontend/src/features/repositories/JobProgressBanner.tsx` — live job status/stage/progress bar + interrupted-poll resume banner.
- `frontend/src/features/overview/OverviewPanel.tsx` — repository/snapshot summary, derived stats, language breakdown, confirmed delete, quick links, and dependency health panel.
- `frontend/src/features/explorer/CodeExplorerPanel.tsx` — file tree, read-only line-numbered source viewer with span highlight, and symbol outline.
- `frontend/src/features/graph/GraphExplorerPanel.tsx` — bounded `@xyflow/react` dependency/call graph with deterministic column layout, legend, focus/filter controls, and unresolved references.
- `frontend/src/features/search/SearchPanel.tsx` — hybrid search bar, filters, ranking score display, and jump-to-source actions.
- `frontend/src/features/chat/ChatPanel.tsx` — snapshot-isolated Q&A chat enforcing max 20 history messages and 4000-char caps, `insufficient_evidence` indicators, warnings, and clickable citations.
- `frontend/src/features/report/ReportPanel.tsx` — report viewer, async `POST /report` job polling integration, safe Markdown display, and sanitized `.md` file download export.
- `frontend/tests/{apiClientAndMock.test.ts,repositoryAndJobs.test.tsx,explorerAndGraph.test.tsx,searchChatAndReport.test.tsx}` + 1:1 mirrored `documentation/code/frontend/...` files.

## 2. Explicit Mock Mode Usage
- **Real HTTP Mode (Default):** Leaving `VITE_USE_MOCK_API` unset (or `"false"`) defaults `App` to `HttpCodeIntelApiClient` targeting `/api/v1` (proxied by Vite dev server to `http://127.0.0.1:8000`). HTTP errors never silently fall back to mock data.
- **Enabling Mock API Mode:** Start Vite with `VITE_USE_MOCK_API=true npm run dev` (or use the header **Live HTTP / Mock API** mode switch, which cancels active polls/fetches and clears incompatible state).

## 3. Verification Status & Checklist
- `npm run typecheck` (`tsc -b --noEmit`): **PASSED** (`0` errors on `2026-12-01`).
- `npx vitest run`: **PASSED** (**5 files / 18 tests passed** in `5.48s` on `2026-12-01`).
- `npm run build` (`tsc -b && vite build`): **PASSED** (built `2408` modules in `6.63s` on `2026-12-01`).
- Manual Browser Checklist (`$env:VITE_USE_MOCK_API="true"; npm run dev` at `http://127.0.0.1:5173`): **PASSED** (verified all 6 flows via Chrome DevTools MCP on `2026-12-01`: header/mode switching & clean HTTP error on unreachable un-wired port 8000, repo submission + validation + failed/succeeded polling + detached `delete` confirmation, overview stats/health, Code Explorer `14–22` highlight, React Flow graph filtering/node select/`hmac.new` `View Line 14` jump, Search + Grounded Q&A citations/insufficient-evidence + Report `.md` export, plus `1280x800` desktop & `390x844` mobile layout checks with 0 JS runtime errors; minor non-blocking note: DevTools flagged optional `id`/`name` attributes on auxiliary inputs and long node labels sit close to node right borders).

## 4. Known Limitations
- Phase 08 backend `/api/v1` feature routes (beyond `/api/v1/health`) are not yet wired; live HTTP verification belongs to Phases 08–09.
- `GraphExplorerPanel` uses a deterministic column layout by node kind (`file` -> `module` -> `symbol`); dense graphs may benefit from edge bundling or hierarchical layout later if needed.
- Client-side token/char guards in `ChatPanel` mirror backend caps (20 messages / 4000 chars per history entry, 2000 chars per question); authoritative enforcement remains in FastAPI Pydantic schemas.

## 5. Context Required for Next Phase
- **Next eligible phase:** Phase 08 (`prompts/08-api.md`) — wire FastAPI endpoints under `/api/v1` matching `backend/app/api/schemas.py` and `frontend/src/types/contracts.ts`.
- **Frontend handoff files:** `frontend/src/types/contracts.ts`, `frontend/src/api/{client.ts,mockClient.ts,mockFixtures.ts,index.ts}`, `frontend/src/App.tsx`, `frontend/src/features/**/*`, `documentation/phases/07-frontend.md`, `project_manifest.md`.
