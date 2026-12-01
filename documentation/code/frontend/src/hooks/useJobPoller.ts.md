# `frontend/src/hooks/useJobPoller.ts`

## Purpose
Bounded React hook polling `client.getJob(jobId, signal)` for asynchronous background jobs (`ingest`, `reindex`, `delete`, `report`).

## Flow & Safeguards
- **No Overlapping Requests:** Uses chained `globalThis.setTimeout` guarded by `inFlightRef` rather than `setInterval`.
- **Termination & Cleanup:** Stops immediately on `succeeded` / `failed`, component unmount, or `client` mode switch via `AbortController` + `clearTimeout`.
- **Bounded Failures & Resume:** Caps `maxPolls` (default 120) and `maxConsecutiveErrors` (default 3); upon interruption sets `interrupted = true` and exposes `resumePolling()` without assuming the backend job was cancelled.

## Interview Q&A
- **Q:** Why use chained `setTimeout` instead of `setInterval` for job polling?
  **A:** Slow HTTP responses would overlap under fixed `setInterval`; chained `setTimeout` waits until the current response settles (or aborts) before scheduling the next poll.
