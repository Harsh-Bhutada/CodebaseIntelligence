import type {
  ChatRequestDTO,
  ChatResponseDTO,
  CreateRepositoryRequestDTO,
  EntityId,
  ErrorEnvelopeDTO,
  FileContentDTO,
  FileSummaryDTO,
  GraphNodeKind,
  GraphResponseDTO,
  HealthResponseDTO,
  HealthViewModel,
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

export const DEFAULT_REQUEST_TIMEOUT_MS = 30_000;
export const DEFAULT_CHAT_TIMEOUT_MS = 180_000;

export interface PaginationParams {
  limit?: number;
  offset?: number;
}

export interface SymbolQueryParams extends PaginationParams {
  file_id?: EntityId;
}

export interface FileSpanParams {
  start_line?: number;
  end_line?: number;
}

export interface GraphQueryParams {
  node_id?: EntityId;
  depth?: number;
  kind?: GraphNodeKind;
  limit?: number;
}

/** Unified typed API client contract implemented by HTTP and explicit Mock adapters. */
export interface CodeIntelApiClient {
  readonly mode: "http" | "mock";
  health(signal?: AbortSignal): Promise<HealthViewModel>;
  listRepositories(
    params?: PaginationParams,
    signal?: AbortSignal,
  ): Promise<PaginatedResponseDTO<RepositorySummaryDTO>>;
  createRepository(
    payload: CreateRepositoryRequestDTO,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO>;
  getRepository(repoId: EntityId, signal?: AbortSignal): Promise<RepositoryDetailDTO>;
  reindexRepository(
    repoId: EntityId,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO>;
  deleteRepository(
    repoId: EntityId,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO>;
  getJob(jobId: EntityId, signal?: AbortSignal): Promise<JobStatusDTO>;
  listFiles(
    snapshotId: EntityId,
    params?: PaginationParams,
    signal?: AbortSignal,
  ): Promise<PaginatedResponseDTO<FileSummaryDTO>>;
  getFileContent(
    snapshotId: EntityId,
    fileId: EntityId,
    params?: FileSpanParams,
    signal?: AbortSignal,
  ): Promise<FileContentDTO>;
  listSymbols(
    snapshotId: EntityId,
    params?: SymbolQueryParams,
    signal?: AbortSignal,
  ): Promise<PaginatedResponseDTO<SymbolDTO>>;
  getGraph(
    snapshotId: EntityId,
    params?: GraphQueryParams,
    signal?: AbortSignal,
  ): Promise<GraphResponseDTO>;
  searchSnapshot(
    snapshotId: EntityId,
    payload: SearchRequestDTO,
    signal?: AbortSignal,
  ): Promise<SearchResponseDTO>;
  chatSnapshot(
    snapshotId: EntityId,
    payload: ChatRequestDTO,
    signal?: AbortSignal,
  ): Promise<ChatResponseDTO>;
  getReport(snapshotId: EntityId, signal?: AbortSignal): Promise<ReportResponseDTO>;
  generateReport(
    snapshotId: EntityId,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO>;
}

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function mapHealthResponse(dto: HealthResponseDTO): HealthViewModel {
  return {
    status: dto.status,
    version: dto.version,
    environment: dto.environment,
    dependencies: {
      database: dto.dependencies.database,
      vectorStore: dto.dependencies.vector_store,
      llmProvider: dto.dependencies.llm_provider,
    },
  };
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isErrorEnvelope(payload: unknown): payload is ErrorEnvelopeDTO {
  if (!isPlainObject(payload) || !("error" in payload)) {
    return false;
  }
  const err = payload.error;
  return (
    isPlainObject(err) &&
    typeof err.code === "string" &&
    typeof err.message === "string"
  );
}

function buildQueryString(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) {
      search.set(key, String(value));
    }
  }
  const encoded = search.toString();
  return encoded ? `?${encoded}` : "";
}

function normalizeBaseUrl(baseUrl: string): string {
  return baseUrl.trim().replace(/\/+$/, "");
}

function createTimeoutController(
  timeoutMs: number,
  externalSignal?: AbortSignal,
): { signal: AbortSignal; didTimeout: () => boolean; cleanup: () => void } {
  const controller = new AbortController();
  let timedOut = false;

  const onExternalAbort = () => {
    controller.abort(externalSignal?.reason);
  };

  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort(externalSignal.reason);
    } else {
      externalSignal.addEventListener("abort", onExternalAbort, { once: true });
    }
  }

  const timerId = globalThis.setTimeout(() => {
    timedOut = true;
    controller.abort(new DOMException("Request timed out", "TimeoutError"));
  }, timeoutMs);

  return {
    signal: controller.signal,
    didTimeout: () => timedOut,
    cleanup: () => {
      globalThis.clearTimeout(timerId);
      if (externalSignal) {
        externalSignal.removeEventListener("abort", onExternalAbort);
      }
    },
  };
}

export interface HttpClientOptions {
  baseUrl?: string;
  fetchFn?: typeof fetch;
  timeoutMs?: number;
}

/** Real HTTP client targeting frozen `/api/v1` FastAPI routes with no automatic retries. */
export class HttpCodeIntelApiClient implements CodeIntelApiClient {
  readonly mode = "http" as const;
  private readonly baseUrl: string;
  private readonly fetchFn: typeof fetch;
  private readonly timeoutMs: number;
  private readonly chatTimeoutMs: number;

  constructor(options: HttpClientOptions = {}) {
    this.baseUrl = normalizeBaseUrl(options.baseUrl ?? "");
    this.fetchFn = options.fetchFn ?? globalThis.fetch.bind(globalThis);
    this.timeoutMs = options.timeoutMs ?? DEFAULT_REQUEST_TIMEOUT_MS;
    this.chatTimeoutMs = options.timeoutMs ?? DEFAULT_CHAT_TIMEOUT_MS;
  }

  private async requestJson<T>(
    path: string,
    init: RequestInit,
    validate: (payload: unknown) => payload is T,
    signal?: AbortSignal,
    timeoutOverrideMs?: number,
  ): Promise<T> {
    const activeTimeoutMs = timeoutOverrideMs ?? this.timeoutMs;
    const { signal: boundSignal, didTimeout, cleanup } = createTimeoutController(
      activeTimeoutMs,
      signal,
    );

    let response: Response;
    try {
      response = await this.fetchFn(`${this.baseUrl}${path}`, {
        ...init,
        signal: boundSignal,
        headers: {
          Accept: "application/json",
          ...(init.body ? { "Content-Type": "application/json" } : {}),
          ...init.headers,
        },
      });
    } catch (err) {
      cleanup();
      if (didTimeout()) {
        throw new ApiClientError(
          408,
          "request_timeout",
          `Request timed out after ${activeTimeoutMs}ms.`,
        );
      }
      if (err instanceof DOMException && err.name === "AbortError") {
        throw err;
      }
      throw new ApiClientError(
        503,
        "network_error",
        err instanceof Error ? err.message : "Network request failed.",
      );
    }

    let parsed: unknown = null;
    try {
      parsed = await response.json();
    } catch {
      parsed = null;
    } finally {
      cleanup();
    }

    if (!response.ok) {
      if (isErrorEnvelope(parsed)) {
        throw new ApiClientError(
          response.status,
          parsed.error.code,
          parsed.error.message,
          isPlainObject(parsed.error.details) ? parsed.error.details : {},
        );
      }
      throw new ApiClientError(
        response.status,
        "http_error",
        `Request failed with status ${response.status}`,
      );
    }

    if (!validate(parsed)) {
      throw new ApiClientError(
        response.status,
        "invalid_response",
        "Backend returned an unexpected payload shape.",
      );
    }

    return parsed;
  }

  async health(signal?: AbortSignal): Promise<HealthViewModel> {
    const dto = await this.requestJson<HealthResponseDTO>(
      "/api/v1/health",
      { method: "GET" },
      (p): p is HealthResponseDTO =>
        isPlainObject(p) &&
        (p.status === "ok" || p.status === "degraded") &&
        typeof p.version === "string" &&
        typeof p.environment === "string" &&
        isPlainObject(p.dependencies),
      signal,
    );
    return mapHealthResponse(dto);
  }

  async listRepositories(
    params: PaginationParams = {},
    signal?: AbortSignal,
  ): Promise<PaginatedResponseDTO<RepositorySummaryDTO>> {
    const qs = buildQueryString({ limit: params.limit, offset: params.offset });
    return this.requestJson<PaginatedResponseDTO<RepositorySummaryDTO>>(
      `/api/v1/repositories${qs}`,
      { method: "GET" },
      (p): p is PaginatedResponseDTO<RepositorySummaryDTO> =>
        isPlainObject(p) && Array.isArray(p.items) && typeof p.total === "number",
      signal,
    );
  }

  async createRepository(
    payload: CreateRepositoryRequestDTO,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO> {
    return this.requestJson<RepositoryJobAcceptedResponseDTO>(
      "/api/v1/repositories",
      { method: "POST", body: JSON.stringify(payload) },
      (p): p is RepositoryJobAcceptedResponseDTO =>
        isPlainObject(p) && typeof p.repo_id === "string" && typeof p.job_id === "string",
      signal,
    );
  }

  async getRepository(repoId: EntityId, signal?: AbortSignal): Promise<RepositoryDetailDTO> {
    return this.requestJson<RepositoryDetailDTO>(
      `/api/v1/repositories/${encodeURIComponent(repoId)}`,
      { method: "GET" },
      (p): p is RepositoryDetailDTO =>
        isPlainObject(p) && typeof p.id === "string" && typeof p.name === "string",
      signal,
    );
  }

  async reindexRepository(
    repoId: EntityId,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO> {
    return this.requestJson<RepositoryJobAcceptedResponseDTO>(
      `/api/v1/repositories/${encodeURIComponent(repoId)}/reindex`,
      { method: "POST" },
      (p): p is RepositoryJobAcceptedResponseDTO =>
        isPlainObject(p) && typeof p.repo_id === "string" && typeof p.job_id === "string",
      signal,
    );
  }

  async deleteRepository(
    repoId: EntityId,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO> {
    return this.requestJson<RepositoryJobAcceptedResponseDTO>(
      `/api/v1/repositories/${encodeURIComponent(repoId)}`,
      { method: "DELETE" },
      (p): p is RepositoryJobAcceptedResponseDTO =>
        isPlainObject(p) && typeof p.repo_id === "string" && typeof p.job_id === "string",
      signal,
    );
  }

  async getJob(jobId: EntityId, signal?: AbortSignal): Promise<JobStatusDTO> {
    return this.requestJson<JobStatusDTO>(
      `/api/v1/jobs/${encodeURIComponent(jobId)}`,
      { method: "GET" },
      (p): p is JobStatusDTO =>
        isPlainObject(p) &&
        typeof p.id === "string" &&
        typeof p.status === "string" &&
        typeof p.stage === "string",
      signal,
    );
  }

  async listFiles(
    snapshotId: EntityId,
    params: PaginationParams = {},
    signal?: AbortSignal,
  ): Promise<PaginatedResponseDTO<FileSummaryDTO>> {
    const qs = buildQueryString({ limit: params.limit, offset: params.offset });
    return this.requestJson<PaginatedResponseDTO<FileSummaryDTO>>(
      `/api/v1/snapshots/${encodeURIComponent(snapshotId)}/files${qs}`,
      { method: "GET" },
      (p): p is PaginatedResponseDTO<FileSummaryDTO> =>
        isPlainObject(p) && Array.isArray(p.items) && typeof p.total === "number",
      signal,
    );
  }

  async getFileContent(
    snapshotId: EntityId,
    fileId: EntityId,
    params: FileSpanParams = {},
    signal?: AbortSignal,
  ): Promise<FileContentDTO> {
    const qs = buildQueryString({
      start_line: params.start_line,
      end_line: params.end_line,
    });
    return this.requestJson<FileContentDTO>(
      `/api/v1/snapshots/${encodeURIComponent(snapshotId)}/files/${encodeURIComponent(fileId)}${qs}`,
      { method: "GET" },
      (p): p is FileContentDTO =>
        isPlainObject(p) &&
        typeof p.id === "string" &&
        typeof p.content === "string" &&
        typeof p.start_line === "number" &&
        typeof p.end_line === "number",
      signal,
    );
  }

  async listSymbols(
    snapshotId: EntityId,
    params: SymbolQueryParams = {},
    signal?: AbortSignal,
  ): Promise<PaginatedResponseDTO<SymbolDTO>> {
    const qs = buildQueryString({
      file_id: params.file_id,
      limit: params.limit,
      offset: params.offset,
    });
    return this.requestJson<PaginatedResponseDTO<SymbolDTO>>(
      `/api/v1/snapshots/${encodeURIComponent(snapshotId)}/symbols${qs}`,
      { method: "GET" },
      (p): p is PaginatedResponseDTO<SymbolDTO> =>
        isPlainObject(p) && Array.isArray(p.items) && typeof p.total === "number",
      signal,
    );
  }

  async getGraph(
    snapshotId: EntityId,
    params: GraphQueryParams = {},
    signal?: AbortSignal,
  ): Promise<GraphResponseDTO> {
    const qs = buildQueryString({
      node_id: params.node_id,
      depth: params.depth,
      kind: params.kind,
      limit: params.limit,
    });
    return this.requestJson<GraphResponseDTO>(
      `/api/v1/snapshots/${encodeURIComponent(snapshotId)}/graph${qs}`,
      { method: "GET" },
      (p): p is GraphResponseDTO =>
        isPlainObject(p) &&
        Array.isArray(p.nodes) &&
        Array.isArray(p.edges) &&
        Array.isArray(p.unresolved),
      signal,
    );
  }

  async searchSnapshot(
    snapshotId: EntityId,
    payload: SearchRequestDTO,
    signal?: AbortSignal,
  ): Promise<SearchResponseDTO> {
    return this.requestJson<SearchResponseDTO>(
      `/api/v1/snapshots/${encodeURIComponent(snapshotId)}/search`,
      { method: "POST", body: JSON.stringify(payload) },
      (p): p is SearchResponseDTO => isPlainObject(p) && Array.isArray(p.hits),
      signal,
    );
  }

  async chatSnapshot(
    snapshotId: EntityId,
    payload: ChatRequestDTO,
    signal?: AbortSignal,
  ): Promise<ChatResponseDTO> {
    return this.requestJson<ChatResponseDTO>(
      `/api/v1/snapshots/${encodeURIComponent(snapshotId)}/chat`,
      { method: "POST", body: JSON.stringify(payload) },
      (p): p is ChatResponseDTO =>
        isPlainObject(p) &&
        typeof p.text === "string" &&
        Array.isArray(p.citations) &&
        typeof p.insufficient_evidence === "boolean",
      signal,
      this.chatTimeoutMs,
    );
  }

  async getReport(snapshotId: EntityId, signal?: AbortSignal): Promise<ReportResponseDTO> {
    return this.requestJson<ReportResponseDTO>(
      `/api/v1/snapshots/${encodeURIComponent(snapshotId)}/report`,
      { method: "GET" },
      (p): p is ReportResponseDTO =>
        isPlainObject(p) && typeof p.id === "string" && typeof p.status === "string",
      signal,
    );
  }

  async generateReport(
    snapshotId: EntityId,
    signal?: AbortSignal,
  ): Promise<RepositoryJobAcceptedResponseDTO> {
    return this.requestJson<RepositoryJobAcceptedResponseDTO>(
      `/api/v1/snapshots/${encodeURIComponent(snapshotId)}/report`,
      { method: "POST" },
      (p): p is RepositoryJobAcceptedResponseDTO =>
        isPlainObject(p) && typeof p.repo_id === "string" && typeof p.job_id === "string",
      signal,
    );
  }
}

/** Phase 00 preserved health helper using HttpCodeIntelApiClient. */
export async function fetchHealth(
  baseUrl = "",
  fetchFn: typeof fetch = fetch,
  signal?: AbortSignal,
): Promise<HealthViewModel> {
  const client = new HttpCodeIntelApiClient({ baseUrl, fetchFn });
  return client.health(signal);
}
