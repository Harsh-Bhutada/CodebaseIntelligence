# `backend/app/contracts/models.py`

## Purpose
Defines all frozen Pydantic v2 domain models, enums, and validated value types shared across ingestion, parsing, graph building, retrieval, storage, LLM orchestration, and API mapping.

## Key Types & Validators
- `EntityId`: `str` validated and normalized as a UUID string (`new_entity_id()` generates UUIDv4 strings).
- `UtcDatetime`: timezone-aware `datetime` normalized to UTC.
- `RelativePosixPath`: non-empty relative POSIX path rejecting `\`, leading `/`, Windows drive letters, `.`, `..`, empty segments, and null bytes.
- `LineNumber`: 1-based positive integer (`ge=1`).
- `FrozenContractModel`: `ConfigDict(frozen=True, extra="forbid")`.
- Enums: `RepoSourceKind`, `SnapshotStatus`, `JobKind`, `JobStatus`, `JobStage`, `SymbolKind`, `GraphNodeKind`, `EdgeKind`, `RetrievalMethod`, `SummaryScopeKind`, `ReportStatus`, `LLMMessageRole`, `LLMFinishReason`, `AllowedToolName`.
- Domain models: `EmbeddingConfigMetadata`, `RepoInput` (validates public `https://github.com/<owner>/<repo>` URLs without credentials/queries/fragments and rejects `..` in local paths), `FileCandidate`, `Repository`, `Snapshot` (includes `parser_version`, `embedding_model`, `embedding_model_revision`, `embedding_dimension`, `embedding_normalize`), `Job` (`repo_id` nullable `EntityId | None` for detached deletion jobs after repository purge), `SourceFile`, `Symbol`, `ImportRef`, `ParseDiagnostic`, `ParseResult`, `GraphNode`, `Edge`, `UnresolvedReference`, `GraphResult`, `Chunk`, `SearchFilters`, `SearchHit`, `Citation`, `Answer`, `SummaryEvidence`, `SummaryRecord`, `Report`, `LLMToolCall`, `LLMMessage`, `LLMTokenUsage`, `LLMResult`, `ToolDefinition`.

## Crucial Code Highlight
Span-bearing models (`Symbol`, `Chunk`, `Citation`, `SummaryEvidence`) enforce `end_line >= start_line` and `start_line >= 1`, guaranteeing 1-based inclusive evidence consistency end-to-end.

## Design Rationale & Alternatives
- **Alternative**: Passing raw `dict` payloads or `uuid.UUID` objects across modules. Using `EntityId = str` with UUID validation ensures identical JSON, PostgreSQL (`Uuid(as_uuid=False)`), and Chroma metadata representation without ad-hoc casting.
- **Limitations**: Semantic cross-entity checks (e.g., whether `Citation.chunk_id` exists in the target snapshot) are enforced at the service/storage boundary rather than single-model validation.

## Integration & Testing
- Re-exported by `backend/app/contracts/__init__.py`.
- Tested in `backend/tests/unit/test_contracts.py` using fixtures from `backend/tests/fixtures/contracts_fixtures.py`.

## Interview Questions & Answers
1. **Why represent `UnresolvedReference` explicitly instead of creating placeholder `GraphNode`s?**
   Inventing graph nodes for external or dynamic calls pollutes dependency metrics and misleads users; explicit unresolved records preserve exact evidence lines and failure reasons honestly.
2. **Why store `embedding_model`, `embedding_model_revision`, `embedding_dimension`, and `embedding_normalize` on `Snapshot`?**
   Changing any of these invalidates vector similarity comparisons; recording them per snapshot enables compatibility checks and enforces reindexing when embeddings change.
