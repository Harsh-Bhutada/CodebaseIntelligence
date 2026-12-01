# `frontend/tests/searchChatAndReport.test.tsx`

## Purpose
Component and security tests for `SearchPanel` filter submission + ranking score disclosure + source open, `ChatPanel` bounded history + snapshot isolation + `insufficient_evidence` + citation jump, `SafeMarkdown` XSS/link/remote-image blocking, and `ReportPanel` sanitized `.md` export with `URL.revokeObjectURL`.

## Execution & Status
- Run from `frontend/`: `npm test -- --run tests/searchChatAndReport.test.tsx`
- **Current status:** `PASSED` (4 tests passed as part of `18 passed` across 5 files on `2026-12-01`).
