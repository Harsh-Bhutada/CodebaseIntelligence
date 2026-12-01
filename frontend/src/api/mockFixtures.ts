import type {
  ChatResponseDTO,
  FileContentDTO,
  FileSummaryDTO,
  GraphResponseDTO,
  HealthViewModel,
  JobStatusDTO,
  ReportResponseDTO,
  RepositoryDetailDTO,
  SearchHitDTO,
  SymbolDTO,
} from "../types/contracts";

export const MOCK_REPO_AUTH_ID = "11111111-1111-4111-8111-111111111111";
export const MOCK_SNAPSHOT_AUTH_V2_ID = "22222222-2222-4222-8222-222222222222";
export const MOCK_SNAPSHOT_AUTH_V1_ID = "22222222-2222-4222-8222-222222222221";

export const MOCK_REPO_WORKER_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
export const MOCK_SNAPSHOT_WORKER_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";

export const MOCK_FILE_IDS = {
  AUTH_SERVICE: "44444444-4444-4444-8444-444444444401",
  TOKENS: "44444444-4444-4444-8444-444444444402",
  SETTINGS: "44444444-4444-4444-8444-444444444403",
  README: "44444444-4444-4444-8444-444444444404",
  WORKER_MAIN: "44444444-4444-4444-8444-444444444501",
} as const;

export const MOCK_HEALTH: HealthViewModel = {
  status: "ok",
  version: "0.1.0-mock",
  environment: "mock-fixture",
  dependencies: {
    database: "ready",
    vectorStore: "ready",
    llmProvider: "ready",
  },
};

export const MOCK_REPOSITORIES: RepositoryDetailDTO[] = [
  {
    id: MOCK_REPO_AUTH_ID,
    name: "sample-auth-service",
    source_kind: "local",
    source_location: "phase02_python_repo",
    allow_external_llm: true,
    active_snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
    created_at: "2026-12-01T09:00:00Z",
    active_snapshot: {
      id: MOCK_SNAPSHOT_AUTH_V2_ID,
      repo_id: MOCK_REPO_AUTH_ID,
      revision: "rev-0002-phase06",
      status: "ready",
      parser_version: "python-ast-v1",
      embedding_model: "BAAI/bge-small-en-v1.5",
      embedding_model_revision: "5c38ec7",
      embedding_dimension: 384,
      embedding_normalize: true,
      created_at: "2026-12-01T09:05:00Z",
    },
  },
  {
    id: MOCK_REPO_WORKER_ID,
    name: "acme/task-queue-worker",
    source_kind: "github",
    source_location: "https://github.com/acme/task-queue-worker",
    allow_external_llm: false,
    active_snapshot_id: MOCK_SNAPSHOT_WORKER_ID,
    created_at: "2026-12-01T08:00:00Z",
    active_snapshot: {
      id: MOCK_SNAPSHOT_WORKER_ID,
      repo_id: MOCK_REPO_WORKER_ID,
      revision: "8df89b5431c90a1b",
      status: "ready",
      parser_version: "python-ast-v1",
      embedding_model: "BAAI/bge-small-en-v1.5",
      embedding_model_revision: "5c38ec7",
      embedding_dimension: 384,
      embedding_normalize: true,
      created_at: "2026-12-01T08:04:00Z",
    },
  },
];

export const MOCK_FILES_BY_SNAPSHOT: Record<string, FileContentDTO[]> = {
  [MOCK_SNAPSHOT_AUTH_V2_ID]: [
    {
      id: MOCK_FILE_IDS.AUTH_SERVICE,
      snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
      path: "pkg/core/auth_service.py",
      language: "python",
      line_count: 28,
      start_line: 1,
      end_line: 28,
      content: [
        '"""Authentication service orchestrating token verification."""',
        "",
        "from pkg.core.tokens import verify_signature",
        "from pkg.config.settings import load_auth_policy",
        "",
        "",
        "class AuthService:",
        '    """Verifies bearer tokens against configured signing policy."""',
        "",
        "    def __init__(self, issuer: str) -> None:",
        "        self.issuer = issuer",
        "        self.policy = load_auth_policy()",
        "",
        "    def authenticate(self, raw_token: str) -> dict[str, str]:",
        '        """Validate token format and cryptographic signature."""',
        "        cleaned = raw_token.strip()",
        "        if not cleaned:",
        '            raise ValueError("Empty bearer token.")',
        "        claims = verify_signature(cleaned, expected_issuer=self.issuer)",
        '        if claims.get("scope") not in self.policy.allowed_scopes:',
        '            raise PermissionError("Insufficient scope.")',
        "        return claims",
        "",
        "",
        "async def refresh_session(session_id: str) -> str:",
        '    """Rotate an active user session identifier."""',
        '    return f"rotated:{session_id}"',
      ].join("\n"),
    },
    {
      id: MOCK_FILE_IDS.TOKENS,
      snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
      path: "pkg/core/tokens.py",
      language: "python",
      line_count: 20,
      start_line: 1,
      end_line: 20,
      content: [
        '"""HMAC token signature verification utilities."""',
        "",
        "import hashlib",
        "import hmac",
        "",
        "DEFAULT_ISSUER = 'codeintel-auth'",
        "",
        "",
        "def verify_signature(token: str, expected_issuer: str = DEFAULT_ISSUER) -> dict[str, str]:",
        '    """Verify structural parts and signature digest of a bearer token."""',
        "    parts = token.split('.')",
        "    if len(parts) != 3:",
        "        raise ValueError('Malformed token envelope.')",
        "    digest = hmac.new(b'mock-key', parts[0].encode(), hashlib.sha256).hexdigest()",
        "    if not hmac.compare_digest(digest[:8], parts[2][:8]):",
        "        raise PermissionError('Signature mismatch.')",
        "    return {'issuer': expected_issuer, 'scope': 'read:code'}",
      ].join("\n"),
    },
    {
      id: MOCK_FILE_IDS.SETTINGS,
      snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
      path: "pkg/config/settings.py",
      language: "python",
      line_count: 14,
      start_line: 1,
      end_line: 14,
      content: [
        '"""Runtime authentication policy settings."""',
        "",
        "from dataclasses import dataclass",
        "",
        "",
        "@dataclass(frozen=True)",
        "class AuthPolicy:",
        "    allowed_scopes: tuple[str, ...]",
        "    token_ttl_seconds: int = 900",
        "",
        "",
        "def load_auth_policy() -> AuthPolicy:",
        "    return AuthPolicy(allowed_scopes=('read:code', 'write:report'))",
      ].join("\n"),
    },
    {
      id: MOCK_FILE_IDS.README,
      snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
      path: "README.md",
      language: "markdown",
      line_count: 6,
      start_line: 1,
      end_line: 6,
      content: [
        "# Sample Auth Service",
        "",
        "Provides stateless bearer verification inside `pkg/core/auth_service.py`.",
        "Note: Markdown files are searchable if allowed, while Python is AST-parsed.",
        "",
        "Run unit checks locally before deployment.",
      ].join("\n"),
    },
  ],
  [MOCK_SNAPSHOT_WORKER_ID]: [
    {
      id: MOCK_FILE_IDS.WORKER_MAIN,
      snapshot_id: MOCK_SNAPSHOT_WORKER_ID,
      path: "worker/runner.py",
      language: "python",
      line_count: 12,
      start_line: 1,
      end_line: 12,
      content: [
        '"""Background task runner loop."""',
        "",
        "def run_once(queue_name: str) -> int:",
        '    """Poll one batch from the configured queue."""',
        "    if not queue_name:",
        '        raise ValueError("queue_name required")',
        "    return 0",
      ].join("\n"),
    },
  ],
};

export function toFileSummaryList(files: readonly FileContentDTO[]): FileSummaryDTO[] {
  return files.map((file) => ({
    id: file.id,
    snapshot_id: file.snapshot_id,
    path: file.path,
    content_hash: `sha256:${file.id.slice(0, 8)}`,
    language: file.language,
    line_count: file.line_count,
  }));
}

export const MOCK_SYMBOLS_BY_SNAPSHOT: Record<string, SymbolDTO[]> = {
  [MOCK_SNAPSHOT_AUTH_V2_ID]: [
    {
      id: "55555555-5555-4555-8555-555555555501",
      file_id: MOCK_FILE_IDS.AUTH_SERVICE,
      qualified_name: "pkg.core.auth_service.AuthService",
      kind: "class",
      start_line: 7,
      end_line: 22,
      parent_id: null,
    },
    {
      id: "55555555-5555-4555-8555-555555555502",
      file_id: MOCK_FILE_IDS.AUTH_SERVICE,
      qualified_name: "pkg.core.auth_service.AuthService.__init__",
      kind: "method",
      start_line: 10,
      end_line: 12,
      parent_id: "55555555-5555-4555-8555-555555555501",
    },
    {
      id: "55555555-5555-4555-8555-555555555503",
      file_id: MOCK_FILE_IDS.AUTH_SERVICE,
      qualified_name: "pkg.core.auth_service.AuthService.authenticate",
      kind: "method",
      start_line: 14,
      end_line: 22,
      parent_id: "55555555-5555-4555-8555-555555555501",
    },
    {
      id: "55555555-5555-4555-8555-555555555504",
      file_id: MOCK_FILE_IDS.AUTH_SERVICE,
      qualified_name: "pkg.core.auth_service.refresh_session",
      kind: "async_function",
      start_line: 25,
      end_line: 27,
      parent_id: null,
    },
    {
      id: "55555555-5555-4555-8555-555555555505",
      file_id: MOCK_FILE_IDS.TOKENS,
      qualified_name: "pkg.core.tokens.DEFAULT_ISSUER",
      kind: "variable",
      start_line: 6,
      end_line: 6,
      parent_id: null,
    },
    {
      id: "55555555-5555-4555-8555-555555555506",
      file_id: MOCK_FILE_IDS.TOKENS,
      qualified_name: "pkg.core.tokens.verify_signature",
      kind: "function",
      start_line: 9,
      end_line: 17,
      parent_id: null,
    },
    {
      id: "55555555-5555-4555-8555-555555555507",
      file_id: MOCK_FILE_IDS.SETTINGS,
      qualified_name: "pkg.config.settings.AuthPolicy",
      kind: "class",
      start_line: 7,
      end_line: 9,
      parent_id: null,
    },
    {
      id: "55555555-5555-4555-8555-555555555508",
      file_id: MOCK_FILE_IDS.SETTINGS,
      qualified_name: "pkg.config.settings.load_auth_policy",
      kind: "function",
      start_line: 12,
      end_line: 13,
      parent_id: null,
    },
  ],
  [MOCK_SNAPSHOT_WORKER_ID]: [
    {
      id: "55555555-5555-4555-8555-555555555601",
      file_id: MOCK_FILE_IDS.WORKER_MAIN,
      qualified_name: "worker.runner.run_once",
      kind: "function",
      start_line: 3,
      end_line: 7,
      parent_id: null,
    },
  ],
};

export const MOCK_GRAPH_BY_SNAPSHOT: Record<string, GraphResponseDTO> = {
  [MOCK_SNAPSHOT_AUTH_V2_ID]: {
    nodes: [
      {
        id: "66666666-6666-4666-8666-666666666601",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        file_id: MOCK_FILE_IDS.AUTH_SERVICE,
        symbol_id: null,
        kind: "module",
        label: "pkg.core.auth_service",
      },
      {
        id: "66666666-6666-4666-8666-666666666602",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        file_id: MOCK_FILE_IDS.TOKENS,
        symbol_id: null,
        kind: "module",
        label: "pkg.core.tokens",
      },
      {
        id: "66666666-6666-4666-8666-666666666603",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        file_id: MOCK_FILE_IDS.SETTINGS,
        symbol_id: null,
        kind: "module",
        label: "pkg.config.settings",
      },
      {
        id: "66666666-6666-4666-8666-666666666604",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        file_id: MOCK_FILE_IDS.AUTH_SERVICE,
        symbol_id: "55555555-5555-4555-8555-555555555503",
        kind: "symbol",
        label: "AuthService.authenticate",
      },
      {
        id: "66666666-6666-4666-8666-666666666605",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        file_id: MOCK_FILE_IDS.TOKENS,
        symbol_id: "55555555-5555-4555-8555-555555555506",
        kind: "symbol",
        label: "verify_signature",
      },
      {
        id: "66666666-6666-4666-8666-666666666606",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        file_id: MOCK_FILE_IDS.SETTINGS,
        symbol_id: "55555555-5555-4555-8555-555555555508",
        kind: "symbol",
        label: "load_auth_policy",
      },
      {
        id: "66666666-6666-4666-8666-666666666607",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        file_id: MOCK_FILE_IDS.AUTH_SERVICE,
        symbol_id: null,
        kind: "file",
        label: "pkg/core/auth_service.py",
      },
    ],
    edges: [
      {
        id: "77777777-7777-4777-8777-777777777701",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        source_id: "66666666-6666-4666-8666-666666666601",
        target_id: "66666666-6666-4666-8666-666666666602",
        kind: "imports",
        confidence: 1.0,
        evidence_file_id: MOCK_FILE_IDS.AUTH_SERVICE,
        evidence_line: 3,
      },
      {
        id: "77777777-7777-4777-8777-777777777702",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        source_id: "66666666-6666-4666-8666-666666666601",
        target_id: "66666666-6666-4666-8666-666666666603",
        kind: "imports",
        confidence: 1.0,
        evidence_file_id: MOCK_FILE_IDS.AUTH_SERVICE,
        evidence_line: 4,
      },
      {
        id: "77777777-7777-4777-8777-777777777703",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        source_id: "66666666-6666-4666-8666-666666666604",
        target_id: "66666666-6666-4666-8666-666666666605",
        kind: "calls",
        confidence: 0.9,
        evidence_file_id: MOCK_FILE_IDS.AUTH_SERVICE,
        evidence_line: 19,
      },
      {
        id: "77777777-7777-4777-8777-777777777704",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        source_id: "66666666-6666-4666-8666-666666666607",
        target_id: "66666666-6666-4666-8666-666666666604",
        kind: "defines",
        confidence: 1.0,
        evidence_file_id: MOCK_FILE_IDS.AUTH_SERVICE,
        evidence_line: 14,
      },
      {
        id: "77777777-7777-4777-8777-777777777705",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        source_id: "66666666-6666-4666-8666-666666666601",
        target_id: "66666666-6666-4666-8666-666666666606",
        kind: "calls",
        confidence: 0.85,
        evidence_file_id: MOCK_FILE_IDS.AUTH_SERVICE,
        evidence_line: 12,
      },
    ],
    unresolved: [
      {
        id: "88888888-8888-4888-8888-888888888801",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        evidence_file_id: MOCK_FILE_IDS.TOKENS,
        evidence_line: 14,
        target_name: "hmac.new",
        kind: "calls",
        reason: "External stdlib attribute call outside repository AST scope.",
      },
    ],
  },
  [MOCK_SNAPSHOT_WORKER_ID]: {
    nodes: [
      {
        id: "66666666-6666-4666-8666-666666666701",
        snapshot_id: MOCK_SNAPSHOT_WORKER_ID,
        file_id: MOCK_FILE_IDS.WORKER_MAIN,
        symbol_id: "55555555-5555-4555-8555-555555555601",
        kind: "symbol",
        label: "worker.runner.run_once",
      },
    ],
    edges: [],
    unresolved: [],
  },
};

export const MOCK_SEARCH_HITS_BY_SNAPSHOT: Record<string, SearchHitDTO[]> = {
  [MOCK_SNAPSHOT_AUTH_V2_ID]: [
    {
      score: 0.0328,
      retrieval_method: "hybrid",
      chunk: {
        id: "99999999-9999-4999-8999-999999999901",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        file_id: MOCK_FILE_IDS.AUTH_SERVICE,
        path: "pkg/core/auth_service.py",
        start_line: 14,
        end_line: 22,
        symbol_id: "55555555-5555-4555-8555-555555555503",
        content_hash: "sha256:chunk1",
        text: [
          "    def authenticate(self, raw_token: str) -> dict[str, str]:",
          '        """Validate token format and cryptographic signature."""',
          "        cleaned = raw_token.strip()",
          "        if not cleaned:",
          '            raise ValueError("Empty bearer token.")',
          "        claims = verify_signature(cleaned, expected_issuer=self.issuer)",
          '        if claims.get("scope") not in self.policy.allowed_scopes:',
          '            raise PermissionError("Insufficient scope.")',
          "        return claims",
        ].join("\n"),
      },
    },
    {
      score: 0.0295,
      retrieval_method: "keyword",
      chunk: {
        id: "99999999-9999-4999-8999-999999999902",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        file_id: MOCK_FILE_IDS.TOKENS,
        path: "pkg/core/tokens.py",
        start_line: 9,
        end_line: 17,
        symbol_id: "55555555-5555-4555-8555-555555555506",
        content_hash: "sha256:chunk2",
        text: [
          "def verify_signature(token: str, expected_issuer: str = DEFAULT_ISSUER) -> dict[str, str]:",
          '    """Verify structural parts and signature digest of a bearer token."""',
          "    parts = token.split('.')",
          "    if len(parts) != 3:",
          "        raise ValueError('Malformed token envelope.')",
          "    digest = hmac.new(b'mock-key', parts[0].encode(), hashlib.sha256).hexdigest()",
          "    if not hmac.compare_digest(digest[:8], parts[2][:8]):",
          "        raise PermissionError('Signature mismatch.')",
          "    return {'issuer': expected_issuer, 'scope': 'read:code'}",
        ].join("\n"),
      },
    },
    {
      score: 0.0161,
      retrieval_method: "graph_expansion",
      chunk: {
        id: "99999999-9999-4999-8999-999999999903",
        snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
        file_id: MOCK_FILE_IDS.SETTINGS,
        path: "pkg/config/settings.py",
        start_line: 12,
        end_line: 13,
        symbol_id: "55555555-5555-4555-8555-555555555508",
        content_hash: "sha256:chunk3",
        text: [
          "def load_auth_policy() -> AuthPolicy:",
          "    return AuthPolicy(allowed_scopes=('read:code', 'write:report'))",
        ].join("\n"),
      },
    },
  ],
  [MOCK_SNAPSHOT_WORKER_ID]: [
    {
      score: 0.0214,
      retrieval_method: "vector",
      chunk: {
        id: "99999999-9999-4999-8999-999999999911",
        snapshot_id: MOCK_SNAPSHOT_WORKER_ID,
        file_id: MOCK_FILE_IDS.WORKER_MAIN,
        path: "worker/runner.py",
        start_line: 3,
        end_line: 7,
        symbol_id: "55555555-5555-4555-8555-555555555601",
        content_hash: "sha256:chunkw1",
        text: "def run_once(queue_name: str) -> int:\n    return 0",
      },
    },
  ],
};

export const MOCK_REPORT_BY_SNAPSHOT: Record<string, ReportResponseDTO> = {
  [MOCK_SNAPSHOT_AUTH_V2_ID]: {
    id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
    snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
    status: "ready",
    model: "llama-3.3-70b-versatile@p06-v1",
    created_at: "2026-12-01T09:06:00Z",
    markdown: [
      "# Codebase Intelligence Report — sample-auth-service",
      "",
      `- **Snapshot ID:** \`${MOCK_SNAPSHOT_AUTH_V2_ID}\``,
      "- **Revision:** `rev-0002-phase06`",
      "- **Parser / Model:** `python-ast-v1` / `llama-3.3-70b-versatile@p06-v1`",
      "",
      "## Executive Overview",
      "The `sample-auth-service` repository implements stateless bearer token validation and scope policy checks across three Python modules under `pkg/`.",
      "",
      "## Architecture and Major Modules",
      "- **`pkg.core.auth_service`**: `AuthService.authenticate` trims bearer tokens, delegates HMAC digest verification to `verify_signature`, and enforces policy scopes (`pkg/core/auth_service.py:14-22`).",
      "- **`pkg.core.tokens`**: `verify_signature` validates three-part token envelopes and constant-time HMAC-SHA256 digests (`pkg/core/tokens.py:9-17`).",
      "- **`pkg.config.settings`**: `load_auth_policy` returns frozen `AuthPolicy` allowed scopes (`pkg/config/settings.py:12-13`).",
      "",
      "## Analysis Coverage",
      "- **Eligible Python Files:** 3",
      "- **Summarized Files:** 3",
      "- **Unsupported Language Files:** 1 (`README.md`)",
      "- **Static Graph Nodes / Edges / Unresolved:** 7 / 5 / 1",
      "",
      "## Limitations and Uncertainties",
      "- Static AST analysis covers Python source only and does not prove runtime dynamic dispatch.",
      "- Partial coverage: `README.md` is not parsed by Python AST.",
    ].join("\n"),
  },
  [MOCK_SNAPSHOT_WORKER_ID]: {
    id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
    snapshot_id: MOCK_SNAPSHOT_WORKER_ID,
    status: "failed",
    model: "llama-3.3-70b-versatile@p06-v1",
    created_at: "2026-12-01T08:05:00Z",
    markdown: null,
  },
};

export function buildMockChatAnswer(snapshotId: string, question: string): ChatResponseDTO {
  const lowered = question.toLowerCase();
  if (snapshotId === MOCK_SNAPSHOT_WORKER_ID) {
    return {
      text: "External LLM access is disabled for `acme/task-queue-worker` (`allow_external_llm=false`), and only local static inspection is available in this mock fixture.",
      citations: [],
      insufficient_evidence: true,
      warnings: ["external_llm_disabled_for_repository"],
    };
  }

  if (
    lowered.includes("billing") ||
    lowered.includes("payment") ||
    lowered.includes("stripe") ||
    lowered.includes("unknown")
  ) {
    return {
      text: "I could not find verified source evidence of billing or payment processing in the analyzed snapshot.",
      citations: [],
      insufficient_evidence: true,
      warnings: ["insufficient_verified_evidence"],
    };
  }

  return {
    text: [
      "Authentication is implemented in `AuthService.authenticate` (`pkg/core/auth_service.py`), which validates non-empty bearer tokens, delegates HMAC digest checking to `verify_signature` (`pkg/core/tokens.py`), and verifies scopes loaded from `load_auth_policy`.",
      "",
      "1. `AuthService.authenticate` strips and validates the token envelope before checking `self.policy.allowed_scopes`.",
      "2. `verify_signature` compares the SHA-256 HMAC digest using `hmac.compare_digest`.",
    ].join("\n"),
    citations: [
      {
        file_id: MOCK_FILE_IDS.AUTH_SERVICE,
        path: "pkg/core/auth_service.py",
        start_line: 14,
        end_line: 22,
        chunk_id: "99999999-9999-4999-8999-999999999901",
      },
      {
        file_id: MOCK_FILE_IDS.TOKENS,
        path: "pkg/core/tokens.py",
        start_line: 9,
        end_line: 17,
        chunk_id: "99999999-9999-4999-8999-999999999902",
      },
    ],
    insufficient_evidence: false,
    warnings: [],
  };
}

export const MOCK_COMPLETED_DETACHED_DELETE_JOB: JobStatusDTO = {
  id: "33333333-3333-4333-8333-333333333999",
  repo_id: null,
  snapshot_id: null,
  kind: "delete",
  status: "succeeded",
  stage: "deleting",
  progress: 1.0,
  error_code: null,
  error_message: null,
  created_at: "2026-12-01T07:50:00Z",
  updated_at: "2026-12-01T07:50:04Z",
};
