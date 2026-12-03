import { useEffect, useRef, useState, type FormEvent } from "react";
import { ExternalLink, Search } from "lucide-react";
import { ApiClientError, type CodeIntelApiClient } from "../../api/client";
import { StatusBadge, type BadgeTone } from "../../components/StatusBadge";
import type {
  EntityId,
  RetrievalMethod,
  SearchHitDTO,
  SymbolKind,
} from "../../types/contracts";
import type { SourceNavigationTarget } from "../explorer/CodeExplorerPanel";

export interface SearchPanelProps {
  client: CodeIntelApiClient;
  snapshotId: EntityId | null;
  onNavigateSource: (target: SourceNavigationTarget) => void;
}

function toneForMethod(method: RetrievalMethod): BadgeTone {
  switch (method) {
    case "hybrid":
      return "accent";
    case "keyword":
      return "success";
    case "graph_expansion":
      return "warning";
    case "vector":
      return "neutral";
  }
}

export function SearchPanel({
  client,
  snapshotId,
  onNavigateSource,
}: SearchPanelProps) {
  const [query, setQuery] = useState("");
  const [language, setLanguage] = useState("");
  const [pathPrefix, setPathPrefix] = useState("");
  const [symbolKind, setSymbolKind] = useState<SymbolKind | "">("");
  const [limit, setLimit] = useState<number>(10);

  const [hits, setHits] = useState<SearchHitDTO[]>([]);
  const [hasSearched, setHasSearched] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const abortRef = useRef<AbortController | null>(null);

  // Reset search results and cancel in-flight search whenever snapshot changes.
  useEffect(() => {
    abortRef.current?.abort();
    abortRef.current = null;
    setHits([]);
    setHasSearched(false);
    setError(null);
    setLoading(false);
  }, [snapshotId, client]);

  if (!snapshotId) {
    return (
      <section className="panel empty-panel">
        <h2>Hybrid Search Unavailable</h2>
        <p className="muted-text">Select a READY repository snapshot to search indexed code chunks.</p>
      </section>
    );
  }

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const cleaned = query.trim();
    if (!cleaned) {
      setError("Enter a search query or symbol name.");
      return;
    }

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setLoading(true);
    setError(null);

    try {
      const response = await client.searchSnapshot(
        snapshotId,
        {
          query: cleaned,
          limit,
          filters: {
            language: language || null,
            path_prefix: pathPrefix.trim() || null,
            symbol_kind: symbolKind || null,
          },
        },
        controller.signal,
      );

      if (!controller.signal.aborted) {
        setHits(response.hits);
        setHasSearched(true);
        setLoading(false);
      }
    } catch (err) {
      if (controller.signal.aborted) {
        return;
      }
      if (err instanceof DOMException && err.name === "AbortError") {
        return;
      }
      const message =
        err instanceof ApiClientError
          ? `${err.code}: ${err.message}`
          : "Search request failed.";
      setError(message);
      setLoading(false);
    }
  };

  return (
    <div className="stack-lg">
      <section className="panel">
        <h3>Hybrid Code Search</h3>
        <form onSubmit={(e) => void handleSubmit(e)} className="stack-md">
          <div className="search-bar-row">
            <input
              id="search-query"
              name="query"
              type="search"
              aria-label="Search query"
              className="text-input"
              placeholder="Search code, symbols, or concepts (e.g. authenticate token)"
              value={query}
              maxLength={1000}
              onChange={(e) => setQuery(e.target.value)}
            />
            <button type="submit" className="btn-primary" disabled={loading}>
              <Search size={15} aria-hidden="true" />
              <span>{loading ? "Searching…" : "Search"}</span>
            </button>
          </div>

          <div className="filter-grid">
            <label className="field-group">
              <span>Language</span>
              <select
                id="search-language"
                name="language"
                aria-label="Filter by language"
                className="select-input"
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
              >
                <option value="">Any language</option>
                <option value="python">python</option>
                <option value="markdown">markdown</option>
              </select>
            </label>

            <label className="field-group">
              <span>Path Prefix</span>
              <input
                id="search-path-prefix"
                name="pathPrefix"
                type="text"
                aria-label="Filter by path prefix"
                className="text-input mono-input"
                placeholder="pkg/core/"
                value={pathPrefix}
                onChange={(e) => setPathPrefix(e.target.value)}
              />
            </label>

            <label className="field-group">
              <span>Symbol Kind</span>
              <select
                id="search-symbol-kind"
                name="symbolKind"
                aria-label="Filter by symbol kind"
                className="select-input"
                value={symbolKind}
                onChange={(e) => setSymbolKind(e.target.value as SymbolKind | "")}
              >
                <option value="">Any symbol kind</option>
                <option value="class">class</option>
                <option value="function">function</option>
                <option value="method">method</option>
                <option value="async_function">async_function</option>
                <option value="async_method">async_method</option>
                <option value="variable">variable</option>
                <option value="module">module</option>
              </select>
            </label>

            <label className="field-group">
              <span>Result Limit</span>
              <select
                id="search-limit"
                name="limit"
                aria-label="Search result limit"
                className="select-input"
                value={limit}
                onChange={(e) => setLimit(Number(e.target.value))}
              >
                <option value={5}>5</option>
                <option value={10}>10</option>
                <option value={20}>20</option>
              </select>
            </label>
          </div>
        </form>

        {error && (
          <div role="alert" className="alert-banner alert-banner--error">
            {error}
          </div>
        )}
      </section>

      <section className="panel" aria-label="Search results">
        <div className="panel-header">
          <h3>Results {hasSearched ? `(${hits.length})` : ""}</h3>
          <span className="muted-text small-text">
            Scores reflect backend ranking metrics (not calibrated probabilities).
          </span>
        </div>

        {!hasSearched && !loading && (
          <p className="muted-text">Run a query above to retrieve ranked code snippets.</p>
        )}

        {hasSearched && !loading && hits.length === 0 && (
          <p className="muted-text">No code chunks matched the query and filters.</p>
        )}

        <ul className="search-hit-list">
          {hits.map((hit) => (
            <li key={hit.chunk.id} className="search-hit-card">
              <div className="search-hit-card__header">
                <div className="title-with-badges">
                  <span className="mono-text">{hit.chunk.path}</span>
                  <span className="mono-text small-text muted-text">
                    lines {hit.chunk.start_line}–{hit.chunk.end_line}
                  </span>
                  <StatusBadge
                    label={hit.retrieval_method}
                    tone={toneForMethod(hit.retrieval_method)}
                  />
                  <span className="mono-text small-text muted-text">
                    Ranking score: {hit.score.toFixed(4)}
                  </span>
                </div>
                <button
                  type="button"
                  className="btn-secondary btn-sm"
                  onClick={() =>
                    onNavigateSource({
                      snapshotId,
                      fileId: hit.chunk.file_id,
                      path: hit.chunk.path,
                      startLine: hit.chunk.start_line,
                      endLine: hit.chunk.end_line,
                    })
                  }
                >
                  <ExternalLink size={14} aria-hidden="true" />
                  <span>Open in Viewer</span>
                </button>
              </div>
              <pre className="search-snippet">{hit.chunk.text}</pre>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
