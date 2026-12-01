export type EntityId = string;
export type UtcIsoTimestamp = string;

export type RepoSourceKind = "local" | "github";
export type SnapshotStatus = "staging" | "ready" | "failed" | "deleting";
export type JobKind = "ingest" | "reindex" | "delete" | "report";
export type JobStatus = "queued" | "running" | "succeeded" | "failed";
export type JobStage =
  | "queued"
  | "validating"
  | "fetching"
  | "parsing"
  | "graphing"
  | "embedding"
  | "finalizing"
  | "reporting"
  | "deleting";

export type SymbolKind =
  | "module"
  | "class"
  | "function"
  | "method"
  | "async_function"
  | "async_method"
  | "variable";

export type GraphNodeKind = "file" | "module" | "symbol";
export type EdgeKind = "imports" | "defines" | "calls" | "inherits";
export type RetrievalMethod = "vector" | "keyword" | "hybrid" | "graph_expansion";
export type ReportStatus = "queued" | "running" | "ready" | "failed";
export type DependencyState = "ready" | "unavailable" | "not_configured";

export interface ErrorDetailDTO {
  code: string;
  message: string;
  details: Record<string, unknown>;
}

export interface ErrorEnvelopeDTO {
  error: ErrorDetailDTO;
}

export interface HealthDependenciesDTO {
  database: DependencyState;
  vector_store: DependencyState;
  llm_provider: DependencyState;
}

export interface HealthResponseDTO {
  status: "ok" | "degraded";
  version: string;
  environment: string;
  dependencies: HealthDependenciesDTO;
}

export interface PaginatedResponseDTO<T> {
  items: T[];
  total: number;
  limit: number;
  offset: number;
}

export interface RepoInputDTO {
  kind: RepoSourceKind;
  location: string;
}

export interface CreateRepositoryRequestDTO {
  source: RepoInputDTO;
  allow_external_llm: boolean;
}

export interface RepositoryJobAcceptedResponseDTO {
  repo_id: EntityId;
  snapshot_id: EntityId | null;
  job_id: EntityId;
}

export interface RepositorySummaryDTO {
  id: EntityId;
  name: string;
  source_kind: RepoSourceKind;
  source_location: string;
  allow_external_llm: boolean;
  active_snapshot_id: EntityId | null;
  created_at: UtcIsoTimestamp;
}

export interface JobStatusDTO {
  id: EntityId;
  repo_id: EntityId | null;
  snapshot_id: EntityId | null;
  kind: JobKind;
  status: JobStatus;
  stage: JobStage;
  progress: number | null;
  error_code: string | null;
  error_message: string | null;
  created_at: UtcIsoTimestamp;
  updated_at: UtcIsoTimestamp;
}

export interface FileSummaryDTO {
  id: EntityId;
  snapshot_id: EntityId;
  path: string;
  content_hash: string;
  language: string;
  line_count: number;
}

export interface FileContentDTO {
  id: EntityId;
  snapshot_id: EntityId;
  path: string;
  language: string;
  line_count: number;
  start_line: number;
  end_line: number;
  content: string;
}

export interface SymbolDTO {
  id: EntityId;
  file_id: EntityId;
  qualified_name: string;
  kind: SymbolKind;
  start_line: number;
  end_line: number;
  parent_id: EntityId | null;
}

export interface GraphNodeDTO {
  id: EntityId;
  snapshot_id: EntityId;
  file_id: EntityId | null;
  symbol_id: EntityId | null;
  kind: GraphNodeKind;
  label: string;
}

export interface GraphEdgeDTO {
  id: EntityId;
  snapshot_id: EntityId;
  source_id: EntityId;
  target_id: EntityId;
  kind: EdgeKind;
  confidence: number;
  evidence_file_id: EntityId;
  evidence_line: number;
}

export interface UnresolvedReferenceDTO {
  id: EntityId;
  snapshot_id: EntityId;
  evidence_file_id: EntityId;
  evidence_line: number;
  target_name: string;
  kind: EdgeKind;
  reason: string;
}

export interface GraphResponseDTO {
  nodes: GraphNodeDTO[];
  edges: GraphEdgeDTO[];
  unresolved: UnresolvedReferenceDTO[];
}

export interface SearchFiltersDTO {
  language?: string | null;
  path_prefix?: string | null;
  symbol_kind?: SymbolKind | null;
}

export interface SearchRequestDTO {
  query: string;
  limit?: number;
  filters?: SearchFiltersDTO | null;
}

export interface ChunkDTO {
  id: EntityId;
  snapshot_id: EntityId;
  file_id: EntityId;
  path: string;
  start_line: number;
  end_line: number;
  text: string;
  symbol_id: EntityId | null;
  content_hash: string;
}

export interface SearchHitDTO {
  chunk: ChunkDTO;
  score: number;
  retrieval_method: RetrievalMethod;
}

export interface SearchResponseDTO {
  hits: SearchHitDTO[];
}

export interface ChatMessageDTO {
  role: "user" | "assistant";
  content: string;
}

export interface ChatRequestDTO {
  question: string;
  history: ChatMessageDTO[];
}

export interface CitationDTO {
  file_id: EntityId;
  path: string;
  start_line: number;
  end_line: number;
  chunk_id: EntityId;
}

export interface ChatResponseDTO {
  text: string;
  citations: CitationDTO[];
  insufficient_evidence: boolean;
  warnings: string[];
}

export interface ReportResponseDTO {
  id: EntityId;
  snapshot_id: EntityId;
  status: ReportStatus;
  markdown: string | null;
  model: string | null;
  created_at: UtcIsoTimestamp;
}

export interface SnapshotSummaryDTO {
  id: EntityId;
  repo_id: EntityId;
  revision: string;
  status: SnapshotStatus;
  parser_version: string;
  embedding_model: string;
  embedding_model_revision: string;
  embedding_dimension: number;
  embedding_normalize: boolean;
  created_at: UtcIsoTimestamp;
}

export interface RepositoryDetailDTO extends RepositorySummaryDTO {
  active_snapshot: SnapshotSummaryDTO | null;
}

/** Internal camelCase view model mapped from HealthResponseDTO. */
export interface HealthViewModel {
  status: "ok" | "degraded";
  version: string;
  environment: string;
  dependencies: {
    database: DependencyState;
    vectorStore: DependencyState;
    llmProvider: DependencyState;
  };
}
