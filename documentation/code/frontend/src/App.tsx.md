# `frontend/src/App.tsx`

## Purpose
Primary Phase 07 React developer workspace shell orchestrating API client mode selection, repository lifecycle actions, job polling, health readiness, keyboard-accessible tab navigation, and shared source-range navigation.

## Component Hierarchy & Data Flow
`App` owns the active `apiMode` (`"http"` default unless `VITE_USE_MOCK_API === "true"`), `CodeIntelApiClient` instance, `selectedRepoId`, `repoDetail`, snapshot artifacts (`files`, `symbols`, `graph`, `report`), `selectedSource`, and `useJobPoller`. Switching API mode or snapshot aborts all in-flight requests (`AbortController`) and clears incompatible state so mock and HTTP responses never mix and real HTTP errors never silently fall back to mock data.

## Phase 09 Race & Synchronization Fixes
- Tracks live `selectedRepoIdRef`, `activeSnapshotIdRef`, `pendingJobActionRef`, and `manualRefreshAbortRef` to prevent stale closures from fetching deleted repositories (`delete` with `repo_id=null`) or overwriting a newly selected repository while an unrelated job finishes.
- Checks `signal.aborted || selectedRepoIdRef.current !== repoId` before committing `repoDetail` or `artifacts`.
- Exposes `handleReportSynced` so `ReportPanel` updates `OverviewPanel`'s report badge strictly for matching `snapshotId`.

## Child Views
1. `OverviewPanel` (includes Phase 00 preserved `data-testid="overall-status"` dependency health cards)
2. `CodeExplorerPanel`
3. `GraphExplorerPanel`
4. `SearchPanel`
5. `ChatPanel`
6. `ReportPanel`
plus `JobProgressBanner` and `RepositoryModal`.
