# `frontend/src/features/report/ReportPanel.tsx`

## Purpose
Displays persisted snapshot architecture reports (`GET /api/v1/snapshots/{snapshot_id}/report`), triggers asynchronous report generation (`POST /api/v1/snapshots/{snapshot_id}/report` -> `useJobPoller`), renders Markdown via `SafeMarkdown`, and exports `.md` downloads.

## Safety & Lifecycle Details
- `sanitizeDownloadFilename` strips unsafe path/special characters before creating `<repo>-report-<snap8>.md`.
- Calls `URL.revokeObjectURL(url)` immediately after triggering browser download.
- On terminal job completion, re-fetches `getReport` so any previously persisted `READY` report remains visible if regeneration fails.
- Calls `onReportSynced(targetSnapshotId, dto)` (or `null` on `404`) only after authoritative `getReport` resolution so `OverviewPanel` reflects actual persisted report state without prematurely marking `READY` on `202` acceptance.
