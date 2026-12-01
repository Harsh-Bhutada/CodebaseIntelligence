import {
  ApiClientError,
  type CodeIntelApiClient,
  type FileSpanParams,
  type GraphQueryParams,
  type PaginationParams,
  type SymbolQueryParams,
} from "./client";
import {
  buildMockChatAnswer,
  MOCK_COMPLETED_DETACHED_DELETE_JOB,
  MOCK_FILES_BY_SNAPSHOT,
  MOCK_GRAPH_BY_SNAPSHOT,
  MOCK_HEALTH,
  MOCK_REPORT_BY_SNAPSHOT,
  MOCK_REPOSITORIES,
  MOCK_SEARCH_HITS_BY_SNAPSHOT,
  MOCK_SYMBOLS_BY_SNAPSHOT,
  toFileSummaryList,
} from "./mockFixtures";
import type {
  ChatRequestDTO,
  ChatResponseDTO,
  CreateRepositoryRequestDTO,
  EntityId,
  FileContentDTO,
  FileSummaryDTO,
  GraphEdgeDTO,
  GraphNodeDTO,
  GraphResponseDTO,
  HealthViewModel,
  JobKind,
  JobStage,
  JobStatusDTO,
  PaginatedResponseDTO,
  ReportResponseDTO,
  RepositoryDetailDTO,
  RepositoryJobAcceptedResponseDTO,
  RepositorySummaryDTO,
  SearchRequestDTO,
  SearchResponseDTO,
  SymbolDTO,
} from "../types/contracts";

function cloneData<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function checkAborted(signal?: AbortSignal): void {
  if (signal?.aborted) {
    throw new DOMException("Aborted", "AbortError");
  }
}

interface MockJobTracker {
  job: JobStatusDTO;
  pollCount: number;
  shouldFail: boolean;
  onComplete?: () => void;
}

const INGEST_STAGES: readonly JobStage[] = [
  "queued",
  "validating",
  "fetching",
  "parsing",
  "graphing",
  "embedding",
  "finalizing",
];

/**
 * Explicit in-memory mock implementation of `CodeIntelApiClient` backed by
 * deterministic Phase 07 fixtures. Never runs automatically on real HTTP failures.
 */
export class MockCodeIntelApiClient implements CodeIntelApiClient {
  readonly mode = "mock" as const;
  private repos: RepositoryDetailDTO[];
  private filesBySnapshot: Record<string, FileContentDTO[]>;
  private symbolsBySnapshot: Record<string, SymbolDTO[]>;
  private graphBySnapshot: Record<string, GraphResponseDTO>;
  private searchHitsBySnapshot: typeof MOCK_SEARCH_HITS_BY_SNAPSHOT;
  private reportsBySnapshot: Record<string, ReportResponseDTO>;
  private jobs = new Map<string, MockJobTracker>();
  private idCounter = 1;

  constructor() {
    this.repos = cloneData(MOCK_REPOSITORIES);
    this.filesBySnapshot = cloneData(MOCK_FILES_BY_SNAPSHOT);
    this.symbolsBySnapshot = cloneData(MOCK_SYMBOLS_BY_SNAPSHOT);
    this.graphBySnapshot = cloneData(MOCK_GRAPH_BY_SNAPSHOT);
    this.searchHitsBySnapshot = cloneData(MOCK_SEARCH_HITS_BY_SNAPSHOT);
    this.reportsBySnapshot = cloneData(MOCK_REPORT_BY_SNAPSHOT);

    this.jobs.set(MOCK_COMPLETED_DETACHED_DELETE_JOB.id, {
      job: cloneData(MOCK_COMPLETED_DETACHED_DELETE_JOB),
      pollCount: 99,
      shouldFail: false,
    });
  }

  private nextId(prefix: string): string {
    const suffix = String(this.idCounter).padStart(12, "0");
    this.idCounter += 1;
    return `${prefix}-0000-4000-8000-${suffix}`;
  }

  private cloneSnapshotArtifacts(sourceSnapId: string, targetSnapId: string): void {
    const srcFiles = this.filesBySnapshot[sourceSnapId] ?? [];
    const fileIdMap = new Map<string, string>();
    const clonedFiles: FileContentDTO[] = srcFiles.map((file) => {
      const nextFileId = this.nextId("f0000000");
      fileIdMap.set(file.id, nextFileId);
      return { ...cloneData(file), id: nextFileId, snapshot_id: targetSnapId };
    });
    this.filesBySnapshot[targetSnapId] = clonedFiles;

    const srcSymbols = this.symbolsBySnapshot[sourceSnapId] ?? [];
    const symbolIdMap = new Map<string, string>();
    for (const sym of srcSymbols) {
      symbolIdMap.set(sym.id, this.nextId("s0000000"));
    }
    this.symbolsBySnapshot[targetSnapId] = srcSymbols.map((sym) => ({
      ...cloneData(sym),
      id: symbolIdMap.get(sym.id) ?? sym.id,
      file_id: fileIdMap.get(sym.file_id) ?? sym.file_id,
      parent_id: sym.parent_id ? (symbolIdMap.get(sym.parent_id) ?? null) : null,
    }));

    const srcGraph = this.graphBySnapshot[sourceSnapId] ?? { nodes: [], edges: [], unresolved: [] };
    const nodeIdMap = new Map<string, string>();
    for (const node of srcGraph.nodes) {
      nodeIdMap.set(node.id, this.nextId("n0000000"));
    }
    this.graphBySnapshot[targetSnapId] = {
      nodes: srcGraph.nodes.map((node) => ({
        ...cloneData(node),
        id: nodeIdMap.get(node.id) ?? node.id,
        snapshot_id: targetSnapId,
        file_id: node.file_id ? (fileIdMap.get(node.file_id) ?? null) : null,
        symbol_id: node.symbol_id ? (symbolIdMap.get(node.symbol_id) ?? null) : null,
      })),
      edges: srcGraph.edges.map((edge) => ({
        ...cloneData(edge),
        id: this.nextId("e0000000"),
        snapshot_id: targetSnapId,
        source_id: nodeIdMap.get(edge.source_id) ?? edge.source_id,
        target_id: nodeIdMap.get(edge.target_id) ?? edge.target_id,
        evidence_file_id: fileIdMap.get(edge.evidence_file_id) ?? edge.evidence_file_id,
      })),
      unresolved: srcGraph.unresolved.map((u) => ({
        ...cloneData(u),
        id: this.nextId("u0000000"),
        snapshot_id: targetSnapId,
        evidence_file_id: fileIdMap.get(u.evidence_file_id) ?? u.evidence_file_id,
      })),
    };

    const srcHits = this.searchHitsBySnapshot[sourceSnapId] ?? [];
    this.searchHitsBySnapshot[targetSnapId] = srcHits.map((hit) => ({
      ...cloneData(hit),
      chunk: {
        ...cloneData(hit.chunk),
        id: this.nextId("c0000000"),
        snapshot_id: targetSnapId,
        file_id: fileIdMap.get(hit.chunk.file_id) ?? hit.chunk.file_id,
        symbol_id: hit.chunk.symbol_id
          ? (symbolIdMap.get(hit.chunk.symbol_id) ?? null)
          : null,
      },
    }));
  }

  private registerJob(
    kind: JobKind,
    repoId: EntityId | null,
    snapshotId: EntityId | null,
    initialStage: JobStage,
    shouldFail: boolean,
    onComplete?: () => void,
  ): JobStatusDTO {
    const now = new Date().toISOString();
    const job: JobStatusDTO = {
      id: this.nextId("j0000000"),
      repo_id: repoId,
      snapshot_id: snapshotId,
      kind,
      status: "queued",
      stage: initialStage,
      progress: 0.0,
      error_code: null,
      error_message: null,
      created_at: now,
      updated_at: now,
    };
    this.jobs.set(job.id, { job, pollCount: 0, shouldFail, onComplete });
    return cloneData(job);
  }

  async health(signal?: AbortSignal): Promise<HealthViewModel> {
    checkAborted(signal);
    return cloneData(MOCK_HEALTH);
  }

  async listRepositories(
    params: PaginationParams = {},
    signal?: AbortSignal,
  ): Promise<PaginatedResponseDTO<RepositorySummaryDTO>> {
    checkAborted(signal);
    const limit = params.limit ?? 50;
    const offset = params.offset ?? 0;
    const sliced = this.repos.slice(offset, offset + limit).map(({ active_snapshot: _, ...summary }) => summary);
    return cloneData({
      items: sliced,
      total: this.repos.length,
      limit,
      offset,
    });
  }

  async createRepository(
    payload: CreateRepositoryRequestDTO,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO> {
    checkAborted(signal);
    const location = payload.source.location.trim();
    if (!location) {
      throw new ApiClientError(400, "invalid_input", "Repository location cannot be empty.", {
        field: "location",
      });
    }
    if (payload.source.kind === "github" && !/^https:\/\/github\.com\/[^/\s]+\/[^/\s]+$/.test(location)) {
      throw new ApiClientError(
        400,
        "invalid_input",
        "GitHub location must be a public https://github.com/<owner>/<repo> URL.",
        { field: "location" },
      );
    }

    const repoId = this.nextId("r0000000");
    const snapshotId = this.nextId("20000000");
    const name =
      payload.source.kind === "github"
        ? location.replace("https://github.com/", "")
        : location.split(/[\\/]/).filter(Boolean).pop() ?? "local-repo";
    const shouldFail = location.toLowerCase().includes("fail");

    const newRepo: RepositoryDetailDTO = {
      id: repoId,
      name,
      source_kind: payload.source.kind,
      source_location: location,
      allow_external_llm: payload.allow_external_llm,
      active_snapshot_id: null,
      created_at: new Date().toISOString(),
      active_snapshot: null,
    };
    this.repos.unshift(newRepo);

    const templateSnapId = this.repos[1]?.active_snapshot_id ?? MOCK_REPOSITORIES[0]!.active_snapshot_id!;
    const job = this.registerJob("ingest", repoId, snapshotId, "queued", shouldFail, () => {
      this.cloneSnapshotArtifacts(templateSnapId, snapshotId);
      const target = this.repos.find((r) => r.id === repoId);
      if (target) {
        target.active_snapshot_id = snapshotId;
        target.active_snapshot = {
          id: snapshotId,
          repo_id: repoId,
          revision: `mock-rev-${snapshotId.slice(-4)}`,
          status: "ready",
          parser_version: "python-ast-v1",
          embedding_model: "BAAI/bge-small-en-v1.5",
          embedding_model_revision: "5c38ec7",
          embedding_dimension: 384,
          embedding_normalize: true,
          created_at: new Date().toISOString(),
        };
      }
    });

    return { repo_id: repoId, snapshot_id: snapshotId, job_id: job.id };
  }

  async getRepository(repoId: EntityId, signal?: AbortSignal): Promise<RepositoryDetailDTO> {
    checkAborted(signal);
    const repo = this.repos.find((r) => r.id === repoId);
    if (!repo) {
      throw new ApiClientError(404, "not_found", "Repository not found.", { repo_id: repoId });
    }
    return cloneData(repo);
  }

  async reindexRepository(
    repoId: EntityId,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO> {
    checkAborted(signal);
    const repo = this.repos.find((r) => r.id === repoId);
    if (!repo) {
      throw new ApiClientError(404, "not_found", "Repository not found.", { repo_id: repoId });
    }
    const nextSnapId = this.nextId("20000000");
    const sourceSnapId = repo.active_snapshot_id ?? MOCK_REPOSITORIES[0]!.active_snapshot_id!;
    const job = this.registerJob("reindex", repoId, nextSnapId, "queued", false, () => {
      this.cloneSnapshotArtifacts(sourceSnapId, nextSnapId);
      repo.active_snapshot_id = nextSnapId;
      repo.active_snapshot = {
        id: nextSnapId,
        repo_id: repoId,
        revision: `reindexed-${nextSnapId.slice(-4)}`,
        status: "ready",
        parser_version: "python-ast-v1",
        embedding_model: "BAAI/bge-small-en-v1.5",
        embedding_model_revision: "5c38ec7",
        embedding_dimension: 384,
        embedding_normalize: true,
        created_at: new Date().toISOString(),
      };
    });

    return { repo_id: repoId, snapshot_id: nextSnapId, job_id: job.id };
  }

  async deleteRepository(
    repoId: EntityId,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO> {
    checkAborted(signal);
    const repo = this.repos.find((r) => r.id === repoId);
    if (!repo) {
      throw new ApiClientError(404, "not_found", "Repository not found.", { repo_id: repoId });
    }

    const job = this.registerJob("delete", repoId, repo.active_snapshot_id, "deleting", false, () => {
      this.repos = this.repos.filter((r) => r.id !== repoId);
      // Mirror Phase 05 Decision 3: detached completed deletion job sets repo_id = null.
      const tracker = this.jobs.get(job.id);
      if (tracker) {
        tracker.job.repo_id = null;
        tracker.job.snapshot_id = null;
      }
    });

    return { repo_id: repoId, snapshot_id: repo.active_snapshot_id, job_id: job.id };
  }

  async getJob(jobId: EntityId, signal?: AbortSignal): Promise<JobStatusDTO> {
    checkAborted(signal);
    const tracker = this.jobs.get(jobId);
    if (!tracker) {
      throw new ApiClientError(404, "not_found", "Background job not found.", { job_id: jobId });
    }

    const { job } = tracker;
    if (job.status === "succeeded" || job.status === "failed") {
      return cloneData(job);
    }

    tracker.pollCount += 1;
    job.updated_at = new Date().toISOString();

    if (tracker.shouldFail && tracker.pollCount >= 2) {
      job.status = "failed";
      job.stage = "parsing";
      job.progress = 0.35;
      job.error_code = "invalid_input";
      job.error_message = "Simulated ingestion failure: unsupported or unreadable source target.";
      return cloneData(job);
    }

    if (job.kind === "delete" || job.kind === "report") {
      if (tracker.pollCount === 1) {
        job.status = "running";
        job.progress = 0.5;
      } else {
        job.status = "succeeded";
        job.progress = 1.0;
        tracker.onComplete?.();
      }
      return cloneData(job);
    }

    const stepIndex = Math.min(tracker.pollCount, INGEST_STAGES.length - 1);
    job.stage = INGEST_STAGES[stepIndex]!;
    if (tracker.pollCount >= 3) {
      job.status = "succeeded";
      job.stage = "finalizing";
      job.progress = 1.0;
      tracker.onComplete?.();
    } else {
      job.status = "running";
      job.progress = Number((tracker.pollCount / 3).toFixed(2));
    }

    return cloneData(job);
  }

  async listFiles(
    snapshotId: EntityId,
    params: PaginationParams = {},
    signal?: AbortSignal,
  ): Promise<PaginatedResponseDTO<FileSummaryDTO>> {
    checkAborted(signal);
    const files = this.filesBySnapshot[snapshotId];
    if (!files) {
      throw new ApiClientError(404, "not_found", "Snapshot files not found.", {
        snapshot_id: snapshotId,
      });
    }
    const summaries = toFileSummaryList(files);
    const limit = params.limit ?? 50;
    const offset = params.offset ?? 0;
    return cloneData({
      items: summaries.slice(offset, offset + limit),
      total: summaries.length,
      limit,
      offset,
    });
  }

  async getFileContent(
    snapshotId: EntityId,
    fileId: EntityId,
    params: FileSpanParams = {},
    signal?: AbortSignal,
  ): Promise<FileContentDTO> {
    checkAborted(signal);
    const files = this.filesBySnapshot[snapshotId];
    const file = files?.find((f) => f.id === fileId);
    if (!file) {
      throw new ApiClientError(404, "not_found", "File not found in snapshot.", {
        snapshot_id: snapshotId,
        file_id: fileId,
      });
    }
    const lines = file.content.split("\n");
    const start = Math.max(1, params.start_line ?? 1);
    const end = Math.min(lines.length, params.end_line ?? lines.length);
    const slicedContent = lines.slice(start - 1, end).join("\n");
    return cloneData({
      ...file,
      start_line: start,
      end_line: Math.max(start, end),
      content: slicedContent,
    });
  }

  async listSymbols(
    snapshotId: EntityId,
    params: SymbolQueryParams = {},
    signal?: AbortSignal,
  ): Promise<PaginatedResponseDTO<SymbolDTO>> {
    checkAborted(signal);
    const symbols = this.symbolsBySnapshot[snapshotId];
    if (!symbols) {
      throw new ApiClientError(404, "not_found", "Snapshot symbols not found.", {
        snapshot_id: snapshotId,
      });
    }
    const filtered = params.file_id
      ? symbols.filter((s) => s.file_id === params.file_id)
      : symbols;
    const limit = params.limit ?? 50;
    const offset = params.offset ?? 0;
    return cloneData({
      items: filtered.slice(offset, offset + limit),
      total: filtered.length,
      limit,
      offset,
    });
  }

  async getGraph(
    snapshotId: EntityId,
    params: GraphQueryParams = {},
    signal?: AbortSignal,
  ): Promise<GraphResponseDTO> {
    checkAborted(signal);
    const graph = this.graphBySnapshot[snapshotId];
    if (!graph) {
      throw new ApiClientError(404, "not_found", "Snapshot graph not found.", {
        snapshot_id: snapshotId,
      });
    }

    let candidateNodes: GraphNodeDTO[] = cloneData(graph.nodes);
    let candidateEdges: GraphEdgeDTO[] = cloneData(graph.edges);

    if (params.node_id) {
      const depth = Math.max(1, Math.min(params.depth ?? 2, 4));
      const visited = new Set<string>([params.node_id]);
      let frontier = new Set<string>([params.node_id]);
      for (let d = 0; d < depth; d += 1) {
        const nextFrontier = new Set<string>();
        for (const edge of candidateEdges) {
          if (frontier.has(edge.source_id) && !visited.has(edge.target_id)) {
            visited.add(edge.target_id);
            nextFrontier.add(edge.target_id);
          }
          if (frontier.has(edge.target_id) && !visited.has(edge.source_id)) {
            visited.add(edge.source_id);
            nextFrontier.add(edge.source_id);
          }
        }
        frontier = nextFrontier;
      }
      candidateNodes = candidateNodes.filter((n) => visited.has(n.id));
    }

    if (params.kind) {
      candidateNodes = candidateNodes.filter((n) => n.kind === params.kind);
    }

    const limit = Math.max(1, params.limit ?? 100);
    candidateNodes = candidateNodes.slice(0, limit);
    const allowedIds = new Set(candidateNodes.map((n) => n.id));
    candidateEdges = candidateEdges.filter(
      (e) => allowedIds.has(e.source_id) && allowedIds.has(e.target_id),
    );

    return {
      nodes: candidateNodes,
      edges: candidateEdges,
      unresolved: cloneData(graph.unresolved),
    };
  }

  async searchSnapshot(
    snapshotId: EntityId,
    payload: SearchRequestDTO,
    signal?: AbortSignal,
  ): Promise<SearchResponseDTO> {
    checkAborted(signal);
    const allHits = this.searchHitsBySnapshot[snapshotId];
    if (!allHits) {
      throw new ApiClientError(404, "not_found", "Snapshot search index not found.", {
        snapshot_id: snapshotId,
      });
    }

    const q = payload.query.trim().toLowerCase();
    const files = this.filesBySnapshot[snapshotId] ?? [];
    const symbols = this.symbolsBySnapshot[snapshotId] ?? [];
    const fileMap = new Map(files.map((f) => [f.id, f]));
    const symMap = new Map(symbols.map((s) => [s.id, s]));

    const filtered = allHits.filter((hit) => {
      const file = fileMap.get(hit.chunk.file_id);
      const sym = hit.chunk.symbol_id ? symMap.get(hit.chunk.symbol_id) : undefined;
      if (payload.filters?.language && file?.language !== payload.filters.language) {
        return false;
      }
      if (
        payload.filters?.path_prefix &&
        !hit.chunk.path.startsWith(payload.filters.path_prefix)
      ) {
        return false;
      }
      if (payload.filters?.symbol_kind && sym?.kind !== payload.filters.symbol_kind) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        hit.chunk.text.toLowerCase().includes(q) ||
        hit.chunk.path.toLowerCase().includes(q) ||
        (sym?.qualified_name.toLowerCase().includes(q) ?? false)
      );
    });

    const limit = payload.limit ?? 10;
    return cloneData({ hits: filtered.slice(0, limit) });
  }

  async chatSnapshot(
    snapshotId: EntityId,
    payload: ChatRequestDTO,
    signal?: AbortSignal,
  ): Promise<ChatResponseDTO> {
    checkAborted(signal);
    if (!this.filesBySnapshot[snapshotId]) {
      throw new ApiClientError(404, "not_found", "Snapshot not found.", {
        snapshot_id: snapshotId,
      });
    }
    if (payload.history.length > 20) {
      throw new ApiClientError(422, "validation_error", "Chat history exceeds max 20 messages.");
    }
    return cloneData(buildMockChatAnswer(snapshotId, payload.question));
  }

  async getReport(snapshotId: EntityId, signal?: AbortSignal): Promise<ReportResponseDTO> {
    checkAborted(signal);
    const report = this.reportsBySnapshot[snapshotId];
    if (!report) {
      throw new ApiClientError(404, "not_found", "No report found for this snapshot yet.", {
        snapshot_id: snapshotId,
      });
    }
    return cloneData(report);
  }

  async generateReport(
    snapshotId: EntityId,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO> {
    checkAborted(signal);
    const repo = this.repos.find((r) => r.active_snapshot_id === snapshotId);
    if (!repo) {
      throw new ApiClientError(404, "not_found", "Ready snapshot not found.", {
        snapshot_id: snapshotId,
      });
    }
    if (!repo.allow_external_llm) {
      throw new ApiClientError(
        503,
        "provider_unavailable",
        "External LLM consent is disabled for this repository.",
        { repo_id: repo.id },
      );
    }

    const job = this.registerJob("report", repo.id, snapshotId, "reporting", false, () => {
      const existing = this.reportsBySnapshot[snapshotId];
      this.reportsBySnapshot[snapshotId] = {
        id: this.nextId("d0000000"),
        snapshot_id: snapshotId,
        status: "ready",
        model: "llama-3.3-70b-versatile@p06-v1",
        created_at: new Date().toISOString(),
        markdown:
          existing?.markdown ??
          [
            `# Codebase Intelligence Report — ${repo.name}`,
            "",
            `- **Snapshot ID:** \`${snapshotId}\``,
            `- **Revision:** \`${repo.active_snapshot?.revision ?? "unknown"}\``,
            "",
            "## Executive Overview",
            `Generated mock architecture summary for **${repo.name}** after explicit repository external LLM authorization.`,
          ].join("\n"),
      };
    });

    return {
      repo_id: repo.id,
      snapshot_id: snapshotId,
      job_id: job.id,
    };
  }
}
