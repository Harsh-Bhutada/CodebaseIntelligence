# `frontend/src/utils/fileTree.ts`

## Purpose
Builds a deterministically sorted directory-first tree (`TreeNode[]`) from flat `FileSummaryDTO[]` POSIX relative paths (`buildFileTree`) and collects expandable folder paths (`collectDirectoryPaths`).

## Algorithm & Complexity
Splits each `path` on `/`, constructs nested `Map<string, MutableDir>` folders, aggregates recursive `fileCount` and `totalLines`, and sorts folders before files using `localeCompare`. Runs in `O(N * D + K log K)` where `N` is file count and `D` is path depth.
