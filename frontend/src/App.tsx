import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  FileCode2,
  FileText,
  GitFork,
  Layers,
  MessageSquare,
  Plus,
  Search,
  Server,
} from "lucide-react";
import { ApiClientError } from "./api/client";
import { createApiClient, getInitialApiMode, type ApiMode } from "./api";
import { StatusBadge } from "./components/StatusBadge";
import { ChatPanel } from "./features/chat/ChatPanel";
import {
  CodeExplorerPanel,
  type SourceNavigationTarget,
} from "./features/explorer/CodeExplorerPanel";
import { GraphExplorerPanel } from "./features/graph/GraphExplorerPanel";
import { OverviewPanel, type WorkspaceTab } from "./features/overview/OverviewPanel";
import { ReportPanel } from "./features/report/ReportPanel";
import { JobProgressBanner } from "./features/repositories/JobProgressBanner";
import { RepositoryModal } from "./features/repositories/RepositoryModal";
import { SearchPanel } from "./features/search/SearchPanel";
import { useJobPoller } from "./hooks/useJobPoller";
import type {
  CreateRepositoryRequestDTO,
  EntityId,
  FileSummaryDTO,
  GraphResponseDTO,
  HealthViewModel,
  JobStatusDTO,
  ReportResponseDTO,
  RepositoryDetailDTO,
  RepositorySummaryDTO,
  SymbolDTO,
} from "./types/contracts";

export interface AppProps {
  initialApiMode?: ApiMode;
}

interface SnapshotArtifacts {
  files: FileSummaryDTO[];
  symbols: SymbolDTO[];
  graph: GraphResponseDTO | null;
  report: ReportResponseDTO | null;
  loading: boolean;
  error: string | null;
}

const EMPTY_ARTIFACTS: SnapshotArtifacts = {
  files: [],
  symbols: [],
  graph: null,
  report: null,
  loading: false,
  error: null,
};

const WORKSPACE_TABS: ReadonlyArray<{
  id: WorkspaceTab;
  label: string;
}> = [
  { id: "overview", label: "Overview" },
  { id: "explorer", label: "Code Explorer" },
  { id: "graph", label: "Call & Dep Graph" },
  { id: "search", label: "Search" },
  { id: "chat", label: "Grounded Q&A" },
  { id: "report", label: "Report" },
];

function renderTabIcon(tab: WorkspaceTab) {
  switch (tab) {
    case "overview":
      return <Layers size={15} aria-hidden="true" />;
    case "explorer":
      return <FileCode2 size={15} aria-hidden="true" />;
    case "graph":
      return <GitFork size={15} aria-hidden="true" />;
    case "search":
      return <Search size={15} aria-hidden="true" />;
    case "chat":
      return <MessageSquare size={15} aria-hidden="true" />;
    case "report":
      return <FileText size={15} aria-hidden="true" />;
  }
}

export function App({ initialApiMode }: AppProps) {
  const [apiMode, setApiMode] = useState<ApiMode>(
    () => initialApiMode ?? getInitialApiMode(),
  );
  const client = useMemo(() => createApiClient(apiMode), [apiMode]);

  const [activeTab, setActiveTab] = useState<WorkspaceTab>("overview");
  const [health, setHealth] = useState<HealthViewModel | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);

  const [repositories, setRepositories] = useState<RepositorySummaryDTO[]>([]);
  const [selectedRepoId, setSelectedRepoId] = useState<EntityId | null>(null);
  const [repoDetail, setRepoDetail] = useState<RepositoryDetailDTO | null>(null);
  const [artifacts, setArtifacts] = useState<SnapshotArtifacts>(EMPTY_ARTIFACTS);
  const [repoLoadError, setRepoLoadError] = useState<string | null>(null);

  const [selectedSource, setSelectedSource] =
    useState<SourceNavigationTarget | null>(null);

  const [submitModalOpen, setSubmitModalOpen] = useState(false);
  const [submittingRepo, setSubmittingRepo] = useState(false);
  const [submitServerError, setSubmitServerError] = useState<string | null>(null);
  const [mutatingRepo, setMutatingRepo] = useState(false);

  const selectedRepoIdRef = useRef<EntityId | null>(null);
  selectedRepoIdRef.current = selectedRepoId;
  const activeSnapshotIdRef = useRef<EntityId | null>(null);
  activeSnapshotIdRef.current = repoDetail?.active_snapshot_id ?? null;

  const pendingJobActionRef = useRef<{
    kind: "ingest" | "reindex" | "delete";
    repoId: EntityId;
  } | null>(null);
  const manualRefreshAbortRef = useRef<AbortController | null>(null);

  const loadHealth = useCallback(
    async (signal?: AbortSignal) => {
      setHealthError(null);
      try {
        const data = await client.health(signal);
        if (!signal?.aborted) {
          setHealth(data);
        }
      } catch (err) {
        if (signal?.aborted) {
          return;
        }
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        const message =
          err instanceof ApiClientError
            ? `${err.code}: ${err.message}`
            : "Backend health endpoint unreachable.";
        setHealth(null);
        setHealthError(message);
      }
    },
    [client],
  );

  const loadRepositories = useCallback(
    async (preferredRepoId?: EntityId | null, signal?: AbortSignal) => {
      setRepoLoadError(null);
      try {
        const page = await client.listRepositories({ limit: 50, offset: 0 }, signal);
        if (signal?.aborted) {
          return;
        }
        setRepositories(page.items);
        setSelectedRepoId((current) => {
          if (preferredRepoId && page.items.some((r) => r.id === preferredRepoId)) {
            return preferredRepoId;
          }
          if (current && page.items.some((r) => r.id === current)) {
            return current;
          }
          return page.items[0]?.id ?? null;
        });
      } catch (err) {
        if (signal?.aborted) {
          return;
        }
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        // Preserve repositories empty state cleanly on initial un-wired HTTP backend.
        if (err instanceof ApiClientError && err.status === 404) {
          setRepositories([]);
          setSelectedRepoId(null);
          return;
        }
        const message =
          err instanceof ApiClientError
            ? `${err.code}: ${err.message}`
            : "Failed to load repositories.";
        setRepoLoadError(message);
      }
    },
    [client],
  );

  const loadSelectedRepoAndSnapshot = useCallback(
    async (repoId: EntityId | null, signal?: AbortSignal) => {
      if (!repoId) {
        setRepoDetail(null);
        setArtifacts(EMPTY_ARTIFACTS);
        return;
      }

      setArtifacts((prev) => ({ ...prev, loading: true, error: null }));

      try {
        const detail = await client.getRepository(repoId, signal);
        if (signal?.aborted || selectedRepoIdRef.current !== repoId) {
          return;
        }
        setRepoDetail(detail);

        const snapId = detail.active_snapshot_id;
        if (!snapId) {
          setArtifacts({ ...EMPTY_ARTIFACTS, loading: false });
          return;
        }

        const [filesRes, symbolsRes, graphRes, reportRes] = await Promise.all([
          client.listFiles(snapId, { limit: 200, offset: 0 }, signal),
          client.listSymbols(snapId, { limit: 200, offset: 0 }, signal),
          client.getGraph(snapId, { limit: 50 }, signal),
          client.getReport(snapId, signal).catch((err) => {
            if (err instanceof ApiClientError && err.status === 404) {
              return null;
            }
            throw err;
          }),
        ]);

        if (signal?.aborted || selectedRepoIdRef.current !== repoId) {
          return;
        }

        setArtifacts({
          files: filesRes.items,
          symbols: symbolsRes.items,
          graph: graphRes,
          report: reportRes,
          loading: false,
          error: null,
        });
      } catch (err) {
        if (signal?.aborted || selectedRepoIdRef.current !== repoId) {
          return;
        }
        if (err instanceof DOMException && err.name === "AbortError") {
          return;
        }
        const message =
          err instanceof ApiClientError
            ? `${err.code}: ${err.message}`
            : "Failed to load repository snapshot artifacts.";
        setArtifacts({ ...EMPTY_ARTIFACTS, loading: false, error: message });
      }
    },
    [client],
  );

  const handleTerminalJob = useCallback(
    (job: JobStatusDTO) => {
      const pending = pendingJobActionRef.current;
      pendingJobActionRef.current = null;
      if (job.status !== "succeeded") {
        return;
      }

      const currentSelected = selectedRepoIdRef.current;
      if (job.kind === "delete") {
        const deletedRepoId = pending?.repoId ?? null;
        if (deletedRepoId !== null && currentSelected === deletedRepoId) {
          manualRefreshAbortRef.current?.abort();
          setSelectedSource(null);
          void loadRepositories(null);
        } else {
          void loadRepositories(currentSelected);
        }
        return;
      }

      const targetRepoId = job.repo_id ?? pending?.repoId ?? null;
      const shouldFocusTarget =
        currentSelected === null || currentSelected === targetRepoId;
      void loadRepositories(shouldFocusTarget ? targetRepoId : currentSelected);

      if (targetRepoId && currentSelected === targetRepoId) {
        manualRefreshAbortRef.current?.abort();
        const controller = new AbortController();
        manualRefreshAbortRef.current = controller;
        setSelectedSource(null);
        void loadSelectedRepoAndSnapshot(targetRepoId, controller.signal);
      }
    },
    [loadRepositories, loadSelectedRepoAndSnapshot],
  );

  const jobPoller = useJobPoller({
    client,
    pollIntervalMs: client.mode === "mock" ? 500 : 2500,
    maxPolls: 360,
    onTerminal: handleTerminalJob,
  });

  // Reset incompatible state and fetch fresh health + repo list on mode change.
  useEffect(() => {
    manualRefreshAbortRef.current?.abort();
    manualRefreshAbortRef.current = null;
    const controller = new AbortController();
    setHealth(null);
    setHealthError(null);
    setRepositories([]);
    setSelectedRepoId(null);
    setRepoDetail(null);
    setArtifacts(EMPTY_ARTIFACTS);
    setSelectedSource(null);
    setRepoLoadError(null);
    setSubmitServerError(null);

    void loadHealth(controller.signal);
    void loadRepositories(null, controller.signal);

    return () => {
      controller.abort();
    };
  }, [client, loadHealth, loadRepositories]);

  // Reload active repository detail & snapshot artifacts whenever selectedRepoId changes.
  useEffect(() => {
    manualRefreshAbortRef.current?.abort();
    manualRefreshAbortRef.current = null;
    const controller = new AbortController();
    void loadSelectedRepoAndSnapshot(selectedRepoId, controller.signal);

    return () => {
      controller.abort();
    };
  }, [loadSelectedRepoAndSnapshot, selectedRepoId]);

  const handleModeChange = (nextMode: ApiMode) => {
    if (nextMode === apiMode) {
      return;
    }
    manualRefreshAbortRef.current?.abort();
    jobPoller.reset();
    pendingJobActionRef.current = null;
    setApiMode(nextMode);
  };

  const handleCreateRepository = async (payload: CreateRepositoryRequestDTO) => {
    setSubmittingRepo(true);
    setSubmitServerError(null);
    try {
      const accepted = await client.createRepository(payload);
      pendingJobActionRef.current = { kind: "ingest", repoId: accepted.repo_id };
      setSubmitModalOpen(false);
      jobPoller.startPolling(accepted.job_id);
      await loadRepositories(accepted.repo_id);
    } catch (err) {
      const message =
        err instanceof ApiClientError
          ? `${err.code}: ${err.message}`
          : "Failed to submit repository.";
      setSubmitServerError(message);
    } finally {
      setSubmittingRepo(false);
    }
  };

  const handleReindex = async () => {
    if (!selectedRepoId || mutatingRepo) {
      return;
    }
    setMutatingRepo(true);
    setRepoLoadError(null);
    try {
      const accepted = await client.reindexRepository(selectedRepoId);
      pendingJobActionRef.current = { kind: "reindex", repoId: accepted.repo_id };
      jobPoller.startPolling(accepted.job_id);
    } catch (err) {
      const message =
        err instanceof ApiClientError
          ? `${err.code}: ${err.message}`
          : "Failed to start repository reindex.";
      setRepoLoadError(message);
    } finally {
      setMutatingRepo(false);
    }
  };

  const handleDelete = async () => {
    if (!selectedRepoId || mutatingRepo) {
      return;
    }
    const targetRepoId = selectedRepoId;
    setMutatingRepo(true);
    setRepoLoadError(null);
    try {
      const accepted = await client.deleteRepository(targetRepoId);
      pendingJobActionRef.current = { kind: "delete", repoId: targetRepoId };
      jobPoller.startPolling(accepted.job_id);
    } catch (err) {
      const message =
        err instanceof ApiClientError
          ? `${err.code}: ${err.message}`
          : "Failed to start repository deletion.";
      setRepoLoadError(message);
    } finally {
      setMutatingRepo(false);
    }
  };

  const handleReportSynced = useCallback(
    (reportSnapshotId: EntityId, report: ReportResponseDTO | null) => {
      if (activeSnapshotIdRef.current !== reportSnapshotId) {
        return;
      }
      setArtifacts((prev) => ({ ...prev, report }));
    },
    [],
  );

  const navigateToSource = useCallback((target: SourceNavigationTarget) => {
    setSelectedSource(target);
    setActiveTab("explorer");
  }, []);

  const activeSnapshotId = repoDetail?.active_snapshot_id ?? null;

  return (
    <div className="workspace-root">
      <header className="workspace-header">
        <div className="workspace-header__brand">
          <div className="brand-title-row">
            <h1>Codebase Intelligence</h1>
            <StatusBadge
              label={apiMode === "mock" ? "Mock API Mode" : "Live HTTP Mode"}
              tone={apiMode === "mock" ? "warning" : "accent"}
              icon={<Server size={13} />}
              testId="api-mode-badge"
            />
            {health && (
              <StatusBadge
                label={`API: ${health.status}`}
                tone={health.status === "ok" ? "success" : "warning"}
                icon={<Activity size={13} />}
              />
            )}
          </div>
          <p className="muted-text small-text">
            Evidence-backed static analysis, dependency graphing, hybrid retrieval, and cited Q&amp;A.
          </p>
        </div>

        <div className="workspace-header__controls">
          <label className="inline-control">
            <span className="small-text muted-text">Repository</span>
            <select
              id="active-repository-select"
              name="repository"
              aria-label="Active repository selector"
              className="select-input"
              value={selectedRepoId ?? ""}
              onChange={(e) => {
                setSelectedSource(null);
                setSelectedRepoId(e.target.value || null);
              }}
            >
              {repositories.length === 0 && <option value="">No repositories</option>}
              {repositories.map((repo) => (
                <option key={repo.id} value={repo.id}>
                  {repo.name} ({repo.source_kind})
                </option>
              ))}
            </select>
          </label>

          {repoDetail?.active_snapshot && (
            <span className="snapshot-pill mono-text" title={repoDetail.active_snapshot.id}>
              rev: {repoDetail.active_snapshot.revision.slice(0, 12)}
            </span>
          )}

          <button
            type="button"
            className="btn-primary btn-sm"
            onClick={() => {
              setSubmitServerError(null);
              setSubmitModalOpen(true);
            }}
          >
            <Plus size={15} aria-hidden="true" />
            <span>Submit Repo</span>
          </button>

          <div className="segmented-toggle" role="group" aria-label="API client mode switch">
            <button
              type="button"
              className={`seg-btn ${apiMode === "http" ? "seg-btn--active" : ""}`}
              onClick={() => handleModeChange("http")}
            >
              Live HTTP
            </button>
            <button
              type="button"
              className={`seg-btn ${apiMode === "mock" ? "seg-btn--active" : ""}`}
              onClick={() => handleModeChange("mock")}
            >
              Mock API
            </button>
          </div>
        </div>
      </header>

      <div className="workspace-container">
        <JobProgressBanner
          job={jobPoller.job}
          polling={jobPoller.polling}
          interrupted={jobPoller.interrupted}
          error={jobPoller.error}
          onResume={jobPoller.resumePolling}
          onDismiss={jobPoller.reset}
        />

        <nav
          className="workspace-tabs"
          role="tablist"
          aria-label="Workspace views"
          onKeyDown={(e) => {
            const currentIndex = WORKSPACE_TABS.findIndex((t) => t.id === activeTab);
            if (e.key === "ArrowRight") {
              const next = WORKSPACE_TABS[(currentIndex + 1) % WORKSPACE_TABS.length];
              if (next) setActiveTab(next.id);
            } else if (e.key === "ArrowLeft") {
              const prev =
                WORKSPACE_TABS[
                  (currentIndex - 1 + WORKSPACE_TABS.length) % WORKSPACE_TABS.length
                ];
              if (prev) setActiveTab(prev.id);
            }
          }}
        >
          {WORKSPACE_TABS.map((tab) => {
            const isSelected = tab.id === activeTab;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                id={`tab-${tab.id}`}
                aria-selected={isSelected}
                aria-controls={`panel-${tab.id}`}
                className={`tab-btn ${isSelected ? "tab-btn--active" : ""}`}
                onClick={() => setActiveTab(tab.id)}
              >
                {renderTabIcon(tab.id)}
                <span>{tab.label}</span>
              </button>
            );
          })}
        </nav>

        <main
          id={`panel-${activeTab}`}
          role="tabpanel"
          aria-labelledby={`tab-${activeTab}`}
          className="workspace-main"
        >
          {activeTab === "overview" && (
            <OverviewPanel
              repository={repoDetail}
              files={artifacts.files}
              symbols={artifacts.symbols}
              graph={artifacts.graph}
              report={artifacts.report}
              health={health}
              healthError={healthError}
              loading={artifacts.loading}
              error={repoLoadError ?? artifacts.error}
              mutating={mutatingRepo}
              onRefreshHealth={() => void loadHealth()}
              onReindex={handleReindex}
              onDelete={handleDelete}
              onNavigateTab={setActiveTab}
              onOpenSubmitModal={() => {
                setSubmitServerError(null);
                setSubmitModalOpen(true);
              }}
            />
          )}

          {activeTab === "explorer" && (
            <CodeExplorerPanel
              client={client}
              snapshotId={activeSnapshotId}
              files={artifacts.files}
              symbols={artifacts.symbols}
              selectedTarget={selectedSource}
              onSelectSource={(target) => setSelectedSource(target)}
            />
          )}

          {activeTab === "graph" && (
            <GraphExplorerPanel
              client={client}
              snapshotId={activeSnapshotId}
              onNavigateSource={navigateToSource}
            />
          )}

          <div hidden={activeTab !== "search"}>
            <SearchPanel
              client={client}
              snapshotId={activeSnapshotId}
              onNavigateSource={navigateToSource}
            />
          </div>

          <div hidden={activeTab !== "chat"}>
            <ChatPanel
              client={client}
              snapshotId={activeSnapshotId}
              allowExternalLlm={repoDetail?.allow_external_llm ?? false}
              onNavigateSource={navigateToSource}
            />
          </div>

          <div hidden={activeTab !== "report"}>
            <ReportPanel
              client={client}
              snapshotId={activeSnapshotId}
              repoName={repoDetail?.name ?? null}
              allowExternalLlm={repoDetail?.allow_external_llm ?? false}
              onReportSynced={handleReportSynced}
            />
          </div>
        </main>
      </div>

      <RepositoryModal
        open={submitModalOpen}
        submitting={submittingRepo}
        serverError={submitServerError}
        onClose={() => setSubmitModalOpen(false)}
        onSubmit={handleCreateRepository}
      />
    </div>
  );
}

export default App;
