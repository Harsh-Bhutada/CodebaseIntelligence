# `frontend/src/features/search/SearchPanel.tsx`

## Purpose
Snapshot-scoped hybrid code search interface supporting query input and frozen `SearchFiltersDTO` filters (`language`, `path_prefix`, `symbol_kind`, `limit`).

## Safeguards
- Cancels in-flight requests and resets results on snapshot/mode changes using `AbortController`.
- Labels numeric scores strictly as backend **ranking scores** (never calibrated probability percentages) alongside `retrieval_method` badges (`hybrid`, `keyword`, `vector`, `graph_expansion`).
- Opens selected chunks directly in `CodeExplorerPanel` highlighted to `[start_line..end_line]`.
