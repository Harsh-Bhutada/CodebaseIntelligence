# `backend/app/storage/schema.py`

## Purpose
Defines the SQLAlchemy 2 declarative table specification matching `DATABASE_SCHEMA.md`. Alembic migrations are implemented in `backend/migrations/`.

## Tables & Constraints
- `repositories` (`RepositoryRow`): UUID PK, `name`, `source_kind`, `source_location`, `allow_external_llm`, nullable `active_snapshot_id` FK (`use_alter=True`, `ondelete="SET NULL"`), UTC `created_at`.
- `snapshots` (`SnapshotRow`): UUID PK, `repo_id` FK, `revision`, `status`, `parser_version`, `embedding_model`, `embedding_model_revision`, `embedding_dimension`, `embedding_normalize`, `created_at`; index `ix_snapshots_repo_id_status`.
- `jobs` (`JobRow`): UUID PK, nullable `repo_id` FK (`ondelete="SET NULL"` so completed deletion jobs remain queryable after repository removal), nullable `snapshot_id` FK (`ondelete="SET NULL"`), `kind`, `status`, `stage`, `progress` (`[0.0, 1.0]` check), `error_code`, `error_message`, `created_at`, `updated_at`; index `ix_jobs_repo_id_status`.
- `files` (`FileRow`): UUID PK, `snapshot_id` FK, `path`, `content`, `content_hash`, `language`, `line_count`; `uq_files_snapshot_path`, `ck_files_line_count_nonneg`.
- `symbols` (`SymbolRow`): UUID PK, `file_id` FK, `qualified_name`, `kind`, `start_line`, `end_line`, `parent_id` self-FK; `ck_symbols_positive_line_span`, `ix_symbols_file_id_qualified_name`.
- `imports` (`ImportRow`): UUID PK, `file_id` FK, `module`, `imported_name`, `alias`, `line`; `ck_imports_positive_line`.
- `graph_nodes` (`GraphNodeRow`), `graph_edges` (`GraphEdgeRow`), `unresolved_references` (`UnresolvedReferenceRow`): snapshot-scoped graph storage with confidence `[0.0, 1.0]` and positive evidence line checks.
- `chunks` (`ChunkRow`): UUID PK, `snapshot_id` FK, `file_id` FK, nullable `symbol_id` FK, `start_line`, `end_line`, `text`, `content_hash`; `ck_chunks_positive_line_span`, `ix_chunks_snapshot_id_file_id`.
- `summaries` (`SummaryRow`): uses `JSONBVariant` (`JSONB` on PostgreSQL, `JSON` fallback); `uq_summaries_snapshot_scope`.
- `reports` (`ReportRow`): UUID PK, `snapshot_id` FK, `status`, `markdown`, `model`, `created_at`.

## Crucial Code Highlight
`RepositoryRow.active_snapshot_id` uses `ForeignKey("snapshots.id", ..., use_alter=True)` to break the circular dependency between `repositories` and `snapshots` during DDL generation and Alembic migrations.

## Testing & Limitations
- Verified offline (without a live DB) via `backend/tests/unit/test_db_schema.py` using PostgreSQL dialect DDL compilation.

## Interview Questions & Answers
1. **Why use `Uuid(as_uuid=False)` instead of `String(36)`?**
   PostgreSQL stores native 16-byte `UUID` values efficiently and enforces UUID syntax at the DB layer, while `as_uuid=False` keeps Python values as `str` matching `EntityId`.
2. **Why separate `Base`/ORM rows from Pydantic `app/contracts/models.py`?**
   Keeping database persistence mappings independent of domain/API models prevents ORM session state or lazy-loading quirks from leaking across service boundaries.
