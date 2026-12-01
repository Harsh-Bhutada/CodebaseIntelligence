# `frontend/src/features/graph/GraphExplorerPanel.tsx`

## Purpose
Interactive read-only React Flow (`@xyflow/react`) viewer for snapshot dependency and call graphs alongside a separate Unresolved Static References list.

## Layout, Bounds & Limitations
- `layoutGraphNodes`: Deterministic column layout grouping `file` -> `module` -> `symbol` sorted alphabetically so nodes never overlap at `(0, 0)`.
- Enforces bounded query parameters (`kind`, `depth` when focused on `node_id`, and `limit` 25/50/100) and displays truncation notice when node count hits `limit`.
- Clicking a node reveals `Focus Subgraph` and `Open Source File` (shared `onNavigateSource`); unresolved references offer `View Line N`.
- Explicitly notes that edges reflect static AST relationships rather than verified runtime execution traces.
