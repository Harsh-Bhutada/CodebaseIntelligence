import { useEffect, useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronRight, Code2, FileCode2, Folder, FolderOpen } from "lucide-react";
import { ApiClientError, type CodeIntelApiClient } from "../../api/client";
import { StatusBadge } from "../../components/StatusBadge";
import type {
  EntityId,
  FileContentDTO,
  FileSummaryDTO,
  SymbolDTO,
} from "../../types/contracts";
import { buildFileTree, collectDirectoryPaths, type TreeNode } from "../../utils/fileTree";

export interface SourceNavigationTarget {
  snapshotId: EntityId;
  fileId: EntityId;
  path?: string;
  startLine?: number;
  endLine?: number;
}

export interface CodeExplorerPanelProps {
  client: CodeIntelApiClient;
  snapshotId: EntityId | null;
  files: FileSummaryDTO[];
  symbols: SymbolDTO[];
  selectedTarget: SourceNavigationTarget | null;
  onSelectSource: (target: SourceNavigationTarget) => void;
}

export function CodeExplorerPanel({
  client,
  snapshotId,
  files,
  symbols,
  selectedTarget,
  onSelectSource,
}: CodeExplorerPanelProps) {
  const tree = useMemo(() => buildFileTree(files), [files]);
  const [expandedDirs, setExpandedDirs] = useState<Set<string>>(() => new Set());
  const [fileContent, setFileContent] = useState<FileContentDTO | null>(null);
  const [loadingFile, setLoadingFile] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);
  const [symbolScope, setSymbolScope] = useState<"file" | "all">("file");
  const [fileSymbols, setFileSymbols] = useState<SymbolDTO[] | null>(null);

  const highlightRef = useRef<HTMLDivElement | null>(null);

  const selectedFileId =
    selectedTarget && selectedTarget.snapshotId === snapshotId
      ? selectedTarget.fileId
      : (files[0]?.id ?? null);

  const highlightStart =
    selectedTarget &&
    selectedTarget.snapshotId === snapshotId &&
    selectedTarget.fileId === selectedFileId
      ? (selectedTarget.startLine ?? null)
      : null;
  const highlightEnd =
    selectedTarget &&
    selectedTarget.snapshotId === snapshotId &&
    selectedTarget.fileId === selectedFileId
      ? (selectedTarget.endLine ?? selectedTarget.startLine ?? null)
      : null;

  // Expand top-level directories automatically whenever file list changes.
  useEffect(() => {
    setExpandedDirs(new Set(collectDirectoryPaths(tree, 2)));
  }, [tree]);

  // Expand parent directories when navigating directly to a nested file.
  useEffect(() => {
    if (!selectedFileId) {
      return;
    }
    const targetFile = files.find((f) => f.id === selectedFileId);
    if (!targetFile) {
      return;
    }
    const parts = targetFile.path.split("/");
    if (parts.length <= 1) {
      return;
    }
    setExpandedDirs((prev) => {
      const next = new Set(prev);
      let acc = "";
      for (let i = 0; i < parts.length - 1; i += 1) {
        acc = acc ? `${acc}/${parts[i]}` : parts[i]!;
        next.add(acc);
      }
      return next;
    });
  }, [files, selectedFileId]);

  // Fetch file source whenever snapshot or selected file changes; abort stale calls.
  useEffect(() => {
    if (!snapshotId || !selectedFileId) {
      setFileContent(null);
      setFileError(null);
      setLoadingFile(false);
      return;
    }

    const controller = new AbortController();
    setLoadingFile(true);
    setFileError(null);

    client
      .getFileContent(snapshotId, selectedFileId, {}, controller.signal)
      .then((content) => {
        if (!controller.signal.aborted) {
          setFileContent(content);
          setLoadingFile(false);
        }
      })
      .catch((err) => {
        if (controller.signal.aborted) {
          return;
        }
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        const message =
          err instanceof ApiClientError
            ? `${err.code}: ${err.message}`
            : "Unable to load source file content.";
        setFileContent(null);
        setFileError(message);
        setLoadingFile(false);
      });

    return () => {
      controller.abort();
    };
  }, [client, selectedFileId, snapshotId]);

  // Scroll highlighted source line into view smoothly when target changes.
  useEffect(() => {
    if (highlightStart !== null && fileContent && highlightRef.current) {
      highlightRef.current.scrollIntoView?.({ block: "center", behavior: "smooth" });
    }
  }, [fileContent, highlightStart, highlightEnd]);

  // Fetch file-scoped symbols so large snapshots (>200 total symbols) still show file outline.
  useEffect(() => {
    if (!snapshotId || !selectedFileId || symbolScope !== "file") {
      setFileSymbols(null);
      return;
    }

    const controller = new AbortController();
    client
      .listSymbols(snapshotId, { file_id: selectedFileId, limit: 200 }, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) {
          setFileSymbols(res.items);
        }
      })
      .catch((err) => {
        if (controller.signal.aborted) {
          return;
        }
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        setFileSymbols(null);
      });

    return () => {
      controller.abort();
    };
  }, [client, selectedFileId, snapshotId, symbolScope]);

  const displayedSymbols = useMemo(() => {
    if (symbolScope === "all" || !selectedFileId) {
      return symbols;
    }
    if (fileSymbols !== null) {
      return fileSymbols;
    }
    return symbols.filter((s) => s.file_id === selectedFileId);
  }, [fileSymbols, selectedFileId, symbolScope, symbols]);

  const toggleDirectory = (dirPath: string) => {
    setExpandedDirs((prev) => {
      const next = new Set(prev);
      if (next.has(dirPath)) {
        next.delete(dirPath);
      } else {
        next.add(dirPath);
      }
      return next;
    });
  };

  const renderTreeNodes = (nodes: TreeNode[], depth: number) =>
    nodes.map((node) => {
      if (node.kind === "directory") {
        const isOpen = expandedDirs.has(node.path);
        return (
          <div key={`dir:${node.path}`}>
            <button
              type="button"
              className="tree-row tree-row--dir"
              style={{ paddingLeft: `${0.5 + depth * 0.9}rem` }}
              aria-expanded={isOpen}
              onClick={() => toggleDirectory(node.path)}
            >
              {isOpen ? (
                <ChevronDown size={14} aria-hidden="true" />
              ) : (
                <ChevronRight size={14} aria-hidden="true" />
              )}
              {isOpen ? (
                <FolderOpen size={14} aria-hidden="true" />
              ) : (
                <Folder size={14} aria-hidden="true" />
              )}
              <span className="tree-label">{node.name}</span>
              <span className="tree-meta">{node.fileCount}</span>
            </button>
            {isOpen && <div>{renderTreeNodes(node.children, depth + 1)}</div>}
          </div>
        );
      }

      const isSelected = node.file.id === selectedFileId;
      return (
        <button
          key={`file:${node.file.id}`}
          type="button"
          className={`tree-row tree-row--file ${isSelected ? "tree-row--selected" : ""}`}
          style={{ paddingLeft: `${1.35 + depth * 0.9}rem` }}
          aria-current={isSelected ? "page" : undefined}
          onClick={() => {
            if (snapshotId) {
              onSelectSource({ snapshotId, fileId: node.file.id, path: node.file.path });
            }
          }}
        >
          <FileCode2 size={14} aria-hidden="true" />
          <span className="tree-label mono-text">{node.name}</span>
          <span className="tree-meta">{node.file.line_count}L</span>
        </button>
      );
    });

  if (!snapshotId) {
    return (
      <section className="panel empty-panel">
        <h2>Code Explorer Unavailable</h2>
        <p className="muted-text">Select or analyze a repository snapshot to browse files and symbols.</p>
      </section>
    );
  }

  const sourceLines = fileContent ? fileContent.content.split("\n") : [];

  return (
    <div className="explorer-layout">
      <aside className="panel explorer-sidebar" aria-label="Snapshot file tree">
        <div className="panel-header">
          <h3>Files ({files.length})</h3>
        </div>
        {files.length === 0 ? (
          <p className="muted-text small-text">No files recorded in this snapshot.</p>
        ) : (
          <nav className="file-tree" aria-label="Repository files">
            {renderTreeNodes(tree, 0)}
          </nav>
        )}
      </aside>

      <section className="panel explorer-viewer" aria-label="Source code viewer">
        {fileContent ? (
          <div className="viewer-header">
            <div>
              <h3 className="mono-text">{fileContent.path}</h3>
              <p className="muted-text small-text">
                {fileContent.language} · {fileContent.line_count} lines · showing lines{" "}
                {fileContent.start_line}–{fileContent.end_line}
                {highlightStart !== null
                  ? ` · highlighted span ${highlightStart}–${highlightEnd ?? highlightStart}`
                  : ""}
              </p>
            </div>
            <StatusBadge label="Read-Only" tone="neutral" />
          </div>
        ) : (
          <div className="viewer-header">
            <h3>Source Viewer</h3>
          </div>
        )}

        {loadingFile && <p className="muted-text">Loading source file…</p>}

        {!loadingFile && fileError && (
          <div role="alert" className="alert-banner alert-banner--error">
            {fileError}
          </div>
        )}

        {!loadingFile && !fileError && fileContent && (
          <div className="code-scroll-container" tabIndex={0} aria-label={`Source code of ${fileContent.path}`}>
            {sourceLines.map((lineText, idx) => {
              const lineNum = fileContent.start_line + idx;
              const isHighlighted =
                highlightStart !== null &&
                lineNum >= highlightStart &&
                lineNum <= (highlightEnd ?? highlightStart);
              const isFirstHighlight = isHighlighted && lineNum === highlightStart;
              return (
                <div
                  key={lineNum}
                  ref={isFirstHighlight ? highlightRef : undefined}
                  data-line-number={lineNum}
                  data-highlighted={isHighlighted ? "true" : "false"}
                  className={`code-line ${isHighlighted ? "code-line--highlighted" : ""}`}
                >
                  <span className="code-line__num" aria-hidden="true">
                    {lineNum}
                  </span>
                  <span className="code-line__text">{lineText || " "}</span>
                </div>
              );
            })}
          </div>
        )}
      </section>

      <aside className="panel explorer-symbols" aria-label="Symbol outline">
        <div className="panel-header">
          <h3>Symbols ({displayedSymbols.length})</h3>
          <div className="segmented-toggle" role="group" aria-label="Symbol scope filter">
            <button
              type="button"
              className={`seg-btn ${symbolScope === "file" ? "seg-btn--active" : ""}`}
              onClick={() => setSymbolScope("file")}
            >
              File
            </button>
            <button
              type="button"
              className={`seg-btn ${symbolScope === "all" ? "seg-btn--active" : ""}`}
              onClick={() => setSymbolScope("all")}
            >
              Snapshot
            </button>
          </div>
        </div>

        {displayedSymbols.length === 0 ? (
          <p className="muted-text small-text">
            No AST symbols extracted for this {symbolScope === "file" ? "file" : "snapshot"}.
          </p>
        ) : (
          <ul className="symbol-list">
            {displayedSymbols.map((sym) => (
              <li key={sym.id}>
                <button
                  type="button"
                  className="symbol-item"
                  onClick={() =>
                    onSelectSource({
                      snapshotId,
                      fileId: sym.file_id,
                      startLine: sym.start_line,
                      endLine: sym.end_line,
                    })
                  }
                >
                  <div className="symbol-item__top">
                    <Code2 size={13} aria-hidden="true" />
                    <span className="mono-text small-text symbol-name">{sym.qualified_name}</span>
                  </div>
                  <div className="symbol-item__meta">
                    <StatusBadge label={sym.kind} tone="accent" />
                    <span className="mono-text small-text muted-text">
                      L{sym.start_line}–{sym.end_line}
                    </span>
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </aside>
    </div>
  );
}
