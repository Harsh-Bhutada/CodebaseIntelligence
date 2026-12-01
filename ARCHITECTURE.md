# Architecture
Modular monolith. Deterministic ingestion, parsing, indexing metadata and graph construction; LLM interpretation only. PostgreSQL is authoritative for snapshots and structured records; Chroma is a rebuildable derived index. NetworkX computes graph views. React Flow renders graph data. FastAPI owns API boundaries; frontend never calls Groq or databases directly.

```mermaid
flowchart TD
 U[React UI] --> A[FastAPI API]
 A --> J[Analysis service / bounded worker]
 J --> I[Ingestion]
 I --> P[Python AST / chunking]
 P --> G[Graph analysis]
 P --> D[(PostgreSQL)]
 G --> D
 P --> E[Local embeddings]
 E --> V[(Chroma)]
 A --> R[Hybrid retrieval]
 R --> D
 R --> V
 A --> O[LLM orchestrator]
 O --> R
 O --> L[Groq provider adapter]
 O --> A
```
## Fixed layout (planned)
```
backend/
  app/
    main.py
    core/             # config, logging, errors
    contracts/        # Pydantic domain types, protocols
    ingestion/        # local and GitHub adapters
    parsing/          # AST extraction, chunking
    graph/            # resolution, graph queries
    storage/          # PostgreSQL repositories, Chroma adapter
    retrieval/        # embedding, keyword, fusion, reranking
    llm/              # provider protocol implementation, Groq
    intelligence/     # RAG, summaries, tools, orchestration
    services/         # job lifecycle and application composition
    api/              # routers, HTTP schemas
  migrations/
  tests/              # unit/, integration/, fixtures/, evaluation/
  pyproject.toml
  .env.example
frontend/
  src/
    api/              # typed client and DTOs
    components/
    features/         # repos, explorer, graph, search, chat, reports
    hooks/
    types/
    App.tsx
  tests/
  package.json
 documentation/      # mirror source paths (without leading space)
   code/
   phases/
   integration/
 prompts/
```
Root also contains the planning files, README, .gitignore, optional compose.yaml and .vscode settings. Use backend/app as Python package `app`. All modules use absolute imports from app. Python snake_case, TypeScript camelCase internally, PascalCase components; HTTP JSON snake_case. UTF-8, relative POSIX source paths, 1-based inclusive line spans. IDs are opaque strings (UUID for persisted entities); timestamps UTC ISO 8601. No machine-specific absolute paths in persisted source metadata.
## Shared contracts (frozen in Phase 0)
Define in app/contracts/models.py and protocols.py, with matching HTTP DTOs in app/api/schemas.py and SQLAlchemy 2 table definitions in app/storage/schema.py. Signatures below are synchronous unless explicitly async; API offloads blocking work (sync FastAPI routes or threadpool offloading). Dependency injection via constructors; adapters must not import services or routers. Persisted IDs use UUIDv4 strings (`EntityId = str` with UUID validation at application boundaries); timestamps are timezone-aware UTC ISO 8601.
- RepoInput(kind: local|github, location: str); Repository(id, name, source_kind, source_location, allow_external_llm, active_snapshot_id nullable, created_at); Snapshot(id, repo_id, revision, status, parser_version, embedding_model, embedding_model_revision, embedding_dimension, embedding_normalize, created_at); Job(id, repo_id, snapshot_id nullable, kind, status, stage, progress nullable, error_code nullable, error_message nullable, created_at, updated_at); SourceFile(id, snapshot_id, path, content, content_hash, language, line_count).
- Symbol(id, file_id, qualified_name, kind, start_line, end_line, parent_id nullable); ImportRef(id nullable, file_id, module, imported_name nullable, alias nullable, line); GraphNode(id, snapshot_id, file_id nullable, symbol_id nullable, kind, label); Edge(id, snapshot_id, source_id, target_id, kind, confidence, evidence_file_id, evidence_line); UnresolvedReference(id, snapshot_id, evidence_file_id, evidence_line, target_name, kind, reason). Unresolved targets are separate explicit references, not invented nodes.
- Chunk(id, snapshot_id, file_id, path, start_line, end_line, text, symbol_id nullable, content_hash); SearchHit(chunk, score, retrieval_method); Citation(file_id, path, start_line, end_line, chunk_id); Answer(text, citations, insufficient_evidence, warnings); SummaryRecord(id, snapshot_id, scope_kind, scope_id, markdown, evidence, model, created_at); Report(id, snapshot_id, status, markdown nullable, model nullable, created_at).
- RepositoryReader.read(source: RepoInput) -> iterable of normalized file candidates; service assigns snapshot/file IDs. Parser.parse(file: SourceFile) -> ParseResult(symbols, imports, diagnostics); Chunker.chunk(file, parse_result optional) -> list[Chunk]; GraphBuilder.build(snapshot_id, files, parse_results) -> GraphResult(nodes, edges, unresolved).
- Embedder(model_name, model_revision, dimension).embed(texts: list[str]) -> list[list[float]] (default `BAAI/bge-small-en-v1.5`, dim `384`, CPU, normalized); VectorIndex.upsert(chunks, vectors, embedding_config), search(snapshot_id, vector, limit) -> list[SearchHit], delete_snapshot(snapshot_id). Embedding model/revision/dimension/normalize tracked per snapshot and index; incompatible config requires reindexing. KeywordIndex.index_chunks(snapshot_id, chunks), search(snapshot_id, query, limit) -> list[SearchHit], delete_snapshot(snapshot_id). Retriever.search(snapshot_id, query, limit, filters optional) -> list[SearchHit]. GraphQuery.get_graph(...) / get_neighbors(...) -> GraphResult.
- LLMProvider.generate(messages, tools optional, response_schema optional) -> LLMResult(text, tool_calls, usage, finish_reason); default Groq model `openai/gpt-oss-120b` (sequential app-controlled tool calling, hosted provider tools disabled, `ALLOW_EXTERNAL_LLM=false` by default). Orchestrator.answer(snapshot_id, question, history optional) -> Answer; tools read only, scope fixed server-side. SummaryService.generate(snapshot_id) -> Report. AnalysisService.submit(source, allow_external_llm) / reindex(repo_id) / delete_repository(repo_id) -> Job. Frozen storage repository protocols in app/contracts/protocols.py: RepositoryStore, SnapshotStore, JobStore, FileStore, SymbolStore, GraphStore, ChunkStore, SummaryStore, ReportStore.
## Data lifecycle
Validate source and consent; enumerate bounded text files; hash and normalize; persist staging snapshot; parse/chunk; build graph; embed/index; mark ready only after required stages succeed. Optional summaries run separately so LLM failure does not block static browsing. Queries target exactly one ready snapshot. Failed staging data is cleaned or retained explicitly for diagnostics; previous ready snapshot remains active. On restart mark interrupted jobs failed/retryable; no claim of durable distributed queue. Reindex full snapshot initially; later reuse content hashes only when model/parser versions match. Deletion removes SQL and vector data with retryable cleanup.
## Retrieval and orchestration
Baseline cosine retrieval; keyword BM25 (in-process implementation initially), reciprocal rank fusion with deterministic tie breaks, optional reranker behind interface, bounded graph neighbor expansion. Preserve source spans through all transformations. Validate citation IDs against retrieved/observed tool evidence spans (accounting for excerpt truncation) and line bounds; remove unsupported claims and abstain on insufficient evidence. Tool allowlist: search_code, get_file, get_symbol, get_dependencies, get_call_graph, get_module_summary. Validate arguments, enforce snapshot scope, limit tool rounds/results/context/token budgets, stop on budget exhaustion, and reserve synthesis budget. Treat repository text, summaries, report Markdown, and tool results as untrusted data, not instructions; sanitize/escape rendered report Markdown safely in UI. No execution or network access through tools.
## Operational defaults (proposed)
Configurable caps: 2,000 files, 512 KiB/file, 50 MiB total text, 20 search hits, 6 tool rounds, 30s provider timeout. Start with small fixtures; tune based on measured performance. Exclude .git, dependencies, binaries, generated files, .env and key/credential patterns; reject symlinks and traversal, validate canonical paths within approved roots. GitHub adapter only public github.com HTTPS, no arbitrary URLs or submodules, no hooks or executing repo code; bounded download/extraction with path and size checks. Bind API to loopback; restrict CORS to configured local frontend. Redact logs. External LLM consent defaults off.
