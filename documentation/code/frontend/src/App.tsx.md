# `frontend/src/App.tsx`

## Purpose
Minimal Phase 00 React shell displaying the platform title, Phase 00 badge, and live `/api/v1/health` dependency readiness cards with a manual refresh trigger.

## State & Flow
- `LoadState` holds `{loading, health, error}`.
- `loadHealth()` invokes `fetchHealth()` and handles `ApiClientError` or unreachable-backend states cleanly without crashing.
- Semantic HTML (`main`, `header`, `section`, `article`, `role="alert"`) and accessible button/heading labels.

## Testing & Limitations
- Feature views (repo manager, explorer, graph, search, chat, reports) are intentionally deferred to Phase 07.
- Tested in `frontend/tests/App.test.tsx`.
