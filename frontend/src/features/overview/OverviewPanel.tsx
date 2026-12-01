import { useState } from "react";
import {
  AlertTriangle,
  Code2,
  FileCode2,
  FileText,
  GitFork,
  MessageSquare,
  RefreshCw,
  Search,
  Trash2,
} from "lucide-react";
import { StatusBadge } from "../../components/StatusBadge";
import type {
  FileSummaryDTO,
  GraphResponseDTO,
  HealthViewModel,
  ReportResponseDTO,
  RepositoryDetailDTO,
  SymbolDTO,
} from "../../types/contracts";

export type WorkspaceTab =
  | "overview"
  | "explorer"
  | "graph"
  | "search"
  | "chat"
  | "report";

export interface OverviewPanelProps {
  repository: RepositoryDetailDTO | null;
  files: FileSummaryDTO[];
  symbols: SymbolDTO[];
  graph: GraphResponseDTO | null;
  report: ReportResponseDTO | null;
  health: HealthViewModel | null;
  healthError: string | null;
  loading: boolean;
  error: string | null;
  mutating: boolean;
  onRefreshHealth: () => void;
  onReindex: () => Promise<void>;
  onDelete: () => Promise<void>;
  onNavigateTab: (tab: WorkspaceTab) => void;
  onOpenSubmitModal: () => void;
}

export function OverviewPanel({
  repository,
  files,
  symbols,
  graph,
  report,
  health,
  healthError,
  loading,
  error,
  mutating,
  onRefreshHealth,
  onReindex,
  onDelete,
  onNavigateTab,
  onOpenSubmitModal,
}: OverviewPanelProps) {
  const [confirmDelete, setConfirmDelete] = useState(false);

  const languageCounts = files.reduce<Record<string, number>>((acc, file) => {
    acc[file.language] = (acc[file.language] ?? 0) + 1;
    return acc;
  }, {});
  const totalLines = files.reduce((acc, file) => acc + file.line_count, 0);

  return (
    <div className="stack-lg">
      {!repository && !loading && (
        <section className="panel empty-panel">
          <h2>No repository selected</h2>
          <p className="muted-text">
            Submit a local directory or public GitHub repository to start static AST analysis,
            graph construction, hybrid indexing, and evidence-grounded Q&amp;A.
          </p>
          <button type="button" className="btn-primary" onClick={onOpenSubmitModal}>
            Submit Repository
          </button>
        </section>
      )}

      {error && (
        <div role="alert" className="alert-banner alert-banner--error">
          {error}
        </div>
      )}

      {repository && (
        <>
          <section className="panel">
            <div className="panel-header">
              <div>
                <div className="title-with-badges">
                  <h2>{repository.name}</h2>
                  <StatusBadge label={repository.source_kind} tone="accent" />
                  <StatusBadge
                    label={
                      repository.allow_external_llm
                        ? "External LLM Allowed"
                        : "External LLM Disabled"
                    }
                    tone={repository.allow_external_llm ? "success" : "warning"}
                  />
                </div>
                <p className="mono-text muted-text small-text">
                  Source: {repository.source_location}
                </p>
              </div>

              <div className="button-row">
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={mutating}
                  onClick={() => void onReindex()}
                >
                  <RefreshCw size={15} aria-hidden="true" />
                  <span>Reindex Repository</span>
                </button>
                <button
                  type="button"
                  className="btn-danger"
                  disabled={mutating}
                  onClick={() => setConfirmDelete((v) => !v)}
                >
                  <Trash2 size={15} aria-hidden="true" />
                  <span>Delete Repository</span>
                </button>
              </div>
            </div>

            {confirmDelete && (
              <div className="confirm-delete-box" role="region" aria-label="Confirm repository deletion">
                <div className="confirm-delete-box__text">
                  <AlertTriangle size={18} aria-hidden="true" />
                  <div>
                    <strong>Delete {repository.name}?</strong>
                    <p className="small-text muted-text">
                      This permanently removes the repository, all historical analysis snapshots,
                      parsed symbols, graph edges, and derived vector/keyword indexes.
                    </p>
                  </div>
                </div>
                <div className="button-row">
                  <button
                    type="button"
                    className="btn-secondary btn-sm"
                    onClick={() => setConfirmDelete(false)}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className="btn-danger btn-sm"
                    disabled={mutating}
                    onClick={() => {
                      setConfirmDelete(false);
                      void onDelete();
                    }}
                  >
                    Confirm Permanent Delete
                  </button>
                </div>
              </div>
            )}

            {repository.active_snapshot ? (
              <dl className="metadata-grid">
                <div>
                  <dt>Active Snapshot</dt>
                  <dd className="mono-text">{repository.active_snapshot.id}</dd>
                </div>
                <div>
                  <dt>Revision</dt>
                  <dd className="mono-text">{repository.active_snapshot.revision}</dd>
                </div>
                <div>
                  <dt>Snapshot Status</dt>
                  <dd>
                    <StatusBadge
                      label={repository.active_snapshot.status}
                      tone={repository.active_snapshot.status === "ready" ? "success" : "warning"}
                    />
                  </dd>
                </div>
                <div>
                  <dt>Parser &amp; Embedder</dt>
                  <dd className="mono-text small-text">
                    {repository.active_snapshot.parser_version} ·{" "}
                    {repository.active_snapshot.embedding_model} (
                    {repository.active_snapshot.embedding_dimension}d)
                  </dd>
                </div>
              </dl>
            ) : (
              <p className="muted-text">
                No active READY snapshot yet. Waiting for an analysis job to complete.
              </p>
            )}
          </section>

          <section className="metrics-grid" aria-label="Snapshot metrics">
            <article className="metric-card">
              <span className="metric-label">Indexed Files</span>
              <strong className="metric-value">{loading ? "…" : files.length}</strong>
              <span className="muted-text small-text">{totalLines} total lines</span>
            </article>
            <article className="metric-card">
              <span className="metric-label">AST Symbols</span>
              <strong className="metric-value">{loading ? "…" : symbols.length}</strong>
              <span className="muted-text small-text">Classes, functions &amp; variables</span>
            </article>
            <article className="metric-card">
              <span className="metric-label">Graph Relationships</span>
              <strong className="metric-value">
                {loading || !graph ? "…" : `${graph.nodes.length} / ${graph.edges.length}`}
              </strong>
              <span className="muted-text small-text">
                {graph ? `${graph.unresolved.length} unresolved refs` : "Nodes / edges"}
              </span>
            </article>
            <article className="metric-card">
              <span className="metric-label">Architecture Report</span>
              <strong className="metric-value">
                {report ? report.status.toUpperCase() : "NONE"}
              </strong>
              <span className="muted-text small-text">
                {report?.model ? report.model : "Not generated yet"}
              </span>
            </article>
          </section>

          <section className="split-two">
            <div className="panel">
              <h3>Language Breakdown</h3>
              {Object.keys(languageCounts).length === 0 ? (
                <p className="muted-text small-text">No indexed file metadata available.</p>
              ) : (
                <ul className="plain-list">
                  {Object.entries(languageCounts)
                    .sort(([, a], [, b]) => b - a)
                    .map(([lang, count]) => (
                      <li key={lang} className="kv-row">
                        <span className="mono-text">{lang}</span>
                        <span>
                          {count} {count === 1 ? "file" : "files"}
                        </span>
                      </li>
                    ))}
                </ul>
              )}
            </div>

            <div className="panel">
              <h3>Quick Navigation</h3>
              <div className="quick-nav-grid">
                <button
                  type="button"
                  className="quick-nav-btn"
                  onClick={() => onNavigateTab("explorer")}
                >
                  <FileCode2 size={16} aria-hidden="true" />
                  <span>Browse Files &amp; Symbols</span>
                </button>
                <button
                  type="button"
                  className="quick-nav-btn"
                  onClick={() => onNavigateTab("graph")}
                >
                  <GitFork size={16} aria-hidden="true" />
                  <span>Inspect Call &amp; Dep Graph</span>
                </button>
                <button
                  type="button"
                  className="quick-nav-btn"
                  onClick={() => onNavigateTab("search")}
                >
                  <Search size={16} aria-hidden="true" />
                  <span>Hybrid Code Search</span>
                </button>
                <button
                  type="button"
                  className="quick-nav-btn"
                  onClick={() => onNavigateTab("chat")}
                >
                  <MessageSquare size={16} aria-hidden="true" />
                  <span>Grounded Q&amp;A Chat</span>
                </button>
                <button
                  type="button"
                  className="quick-nav-btn"
                  onClick={() => onNavigateTab("report")}
                >
                  <FileText size={16} aria-hidden="true" />
                  <span>View Architecture Report</span>
                </button>
                <div className="quick-nav-note muted-text small-text">
                  <Code2 size={14} aria-hidden="true" />
                  <span>Python is AST-parsed; other allowed text files remain searchable.</span>
                </div>
              </div>
            </div>
          </section>
        </>
      )}

      <section className="panel" aria-labelledby="health-heading">
        <div className="panel-header">
          <h3 id="health-heading">API &amp; Dependency Readiness</h3>
          <button type="button" className="btn-secondary btn-sm" onClick={onRefreshHealth}>
            Refresh Health
          </button>
        </div>

        {healthError && (
          <p role="alert" className="error-text">
            {healthError}
          </p>
        )}

        {health && (
          <>
            <p className="small-text">
              Service status:{" "}
              <strong data-testid="overall-status">{health.status}</strong> · v{health.version} (
              {health.environment})
            </p>
            <div className="dependency-grid">
              <article className="dependency-card">
                <span className="dependency-label">Database (PostgreSQL)</span>
                <span className="dependency-value" data-state={health.dependencies.database}>
                  {health.dependencies.database}
                </span>
              </article>
              <article className="dependency-card">
                <span className="dependency-label">Vector Store (Chroma)</span>
                <span className="dependency-value" data-state={health.dependencies.vectorStore}>
                  {health.dependencies.vectorStore}
                </span>
              </article>
              <article className="dependency-card">
                <span className="dependency-label">LLM Provider (Groq)</span>
                <span className="dependency-value" data-state={health.dependencies.llmProvider}>
                  {health.dependencies.llmProvider}
                </span>
              </article>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
