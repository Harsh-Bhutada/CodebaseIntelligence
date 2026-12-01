# `frontend/src/features/explorer/CodeExplorerPanel.tsx`

## Purpose
Three-pane code explorer uniting a collapsible POSIX directory tree (`buildFileTree`), a read-only line-numbered source viewer, and a file/snapshot symbol outline.

## Navigation & Security
- Accepts shared `SourceNavigationTarget` (`{ snapshotId, fileId, path?, startLine?, endLine? }`) from file selection, symbol clicks, search hits, graph nodes, and chat citations.
- Marks inclusive spans with `data-highlighted="true"` and scrolls the start line into view via `scrollIntoView`.
- Renders repository source strictly as inert plain text inside React JSX (`<span>`) with horizontal scroll overflow for long lines—never `dangerouslySetInnerHTML`.
- Cancels stale `getFileContent` requests via `AbortController`.
