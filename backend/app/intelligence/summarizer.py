"""Bottom-up hierarchical FILE -> MODULE -> REPOSITORY summarizer with checkpoints."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from app.contracts.models import (
    Chunk,
    EdgeKind,
    EntityId,
    GraphResult,
    ImportRef,
    LLMMessage,
    LLMMessageRole,
    Repository,
    Snapshot,
    SourceFile,
    SummaryEvidence,
    SummaryRecord,
    SummaryScopeKind,
    Symbol,
    new_entity_id,
)
from app.contracts.protocols import (
    ChunkStore,
    FileStore,
    GraphQuery,
    LLMProvider,
    RepositoryStore,
    SummaryStore,
    SymbolStore,
)
from app.core.errors import InvalidInputError, ProviderUnavailableError
from app.intelligence.budgets import (
    ExecutionBudgetTracker,
    escape_untrusted_text,
)
from app.intelligence.prompts import (
    FILE_SUMMARY_SYSTEM_PROMPT,
    MODULE_SUMMARY_SYSTEM_PROMPT,
    REPOSITORY_SUMMARY_SYSTEM_PROMPT,
    SUMMARY_RESPONSE_SCHEMA,
    EvidenceRefPayload,
    SummaryDraftPayload,
    build_model_version_key,
    generate_validated_json,
)

ROOT_MODULE_SCOPE_ID = "."
DEFAULT_SUMMARIZABLE_LANGUAGES: frozenset[str] = frozenset({"python"})
MAX_FILE_CHUNKS_BATCHES = 4


def canonical_module_scope_id(relative_posix_path: str) -> str:
    """Return canonical directory-based module ID (`.` for root-level files).

    Note: Directory grouping is a static layout heuristic and does not always correspond
    to runtime Python package exports or namespace packages.
    """
    parent = PurePosixPath(relative_posix_path).parent.as_posix()
    return ROOT_MODULE_SCOPE_ID if parent in ("", ".") else parent


@dataclass(frozen=True)
class SummaryCoverageStats:
    """Coverage metrics disclosed cleanly in repository summaries and reports."""

    eligible_files: int
    summarized_files: int
    skipped_or_truncated_files: tuple[str, ...]
    unsupported_language_files: tuple[str, ...]
    unresolved_references_count: int
    reused_cached_summaries: int
    partial_coverage: bool


@dataclass(frozen=True)
class HierarchicalSummaryResult:
    """Outputs and verified evidence produced by bottom-up snapshot summarization."""

    file_summaries: dict[EntityId, SummaryRecord]
    module_summaries: dict[str, SummaryRecord]
    repository_summary: SummaryRecord
    verified_evidence_pool: list[SummaryEvidence]
    coverage: SummaryCoverageStats
    graph_result: GraphResult
    model_version_key: str


class HierarchicalSummarySummarizer:
    """Deterministic map-reduce FILE -> MODULE -> REPOSITORY summarizer with caching."""

    def __init__(
        self,
        *,
        repositories: RepositoryStore,
        files: FileStore,
        symbols: SymbolStore,
        chunks: ChunkStore,
        graph_query: GraphQuery,
        summaries: SummaryStore,
        llm_provider: LLMProvider,
        model_name: str,
        prompt_version: str = "p06-v1",
        max_batch_chars: int = 10_000,
        max_batches_per_file: int = MAX_FILE_CHUNKS_BATCHES,
        summarizable_languages: frozenset[str] = DEFAULT_SUMMARIZABLE_LANGUAGES,
    ) -> None:
        if max_batch_chars < 1000:
            raise InvalidInputError("max_summary_batch_chars must be >= 1000.")
        if max_batches_per_file < 1:
            raise InvalidInputError("max_batches_per_file must be >= 1.")

        self._repositories = repositories
        self._files = files
        self._symbols = symbols
        self._chunks = chunks
        self._graph_query = graph_query
        self._summaries = summaries
        self._llm_provider = llm_provider
        self._model_version_key = build_model_version_key(model_name, prompt_version)
        self._max_batch_chars = max_batch_chars
        self._max_batches_per_file = max_batches_per_file
        self._summarizable_languages = summarizable_languages

    @property
    def model_version_key(self) -> str:
        """Return canonical `<model>@<prompt_version>` cache identity."""
        return self._model_version_key

    def _assert_consent_still_enabled(self, repo_id: EntityId) -> None:
        repo = self._repositories.get(repo_id)
        if repo is None or not repo.allow_external_llm:
            raise ProviderUnavailableError(
                "External LLM consent is disabled or revoked for this repository.",
                details={"repo_id": repo_id},
            )

    def summarize_snapshot(
        self,
        *,
        repo: Repository,
        snapshot: Snapshot,
        budget: ExecutionBudgetTracker,
        reserve_for_report_tokens: int = 1200,
    ) -> HierarchicalSummaryResult:
        """Execute bottom-up FILE -> MODULE -> REPOSITORY summarization with checkpointing."""
        all_files = self._load_all_files_sorted(snapshot.id)
        try:
            graph_result = self._graph_query.get_graph(snapshot.id, limit=200)
        except Exception:
            graph_result = GraphResult(nodes=[], edges=[], unresolved=[])

        eligible_files: list[SourceFile] = []
        unsupported_files: list[str] = []
        skipped_or_truncated: list[str] = []

        for sf in all_files:
            if sf.language not in self._summarizable_languages:
                unsupported_files.append(sf.path)
                continue
            if not sf.content.strip():
                skipped_or_truncated.append(sf.path)
                continue
            eligible_files.append(sf)

        files_by_id = {sf.id: sf for sf in all_files}
        files_by_path = {sf.path: sf for sf in all_files}
        reused_cache = 0
        regenerated_file_ids: set[EntityId] = set()
        file_summaries: dict[EntityId, SummaryRecord] = {}

        # 1. File-level pass (with checkpoint reuse on identical model@version)
        for sf in eligible_files:
            cached = self._summaries.get(snapshot.id, SummaryScopeKind.FILE, sf.id)
            if self._is_valid_cached_summary(cached, files_by_id):
                assert cached is not None
                file_summaries[sf.id] = cached
                reused_cache += 1
                continue

            self._assert_consent_still_enabled(repo.id)
            record, was_truncated = self._summarize_file(
                snapshot_id=snapshot.id,
                source_file=sf,
                budget=budget,
                reserve_tokens=reserve_for_report_tokens,
            )
            file_summaries[sf.id] = record
            regenerated_file_ids.add(sf.id)
            if was_truncated:
                skipped_or_truncated.append(sf.path)

        # 2. Module-level pass grouped deterministically by directory heuristic (`.` for root)
        grouped_files: dict[str, list[SourceFile]] = defaultdict(list)
        for sf in eligible_files:
            grouped_files[canonical_module_scope_id(sf.path)].append(sf)

        module_summaries: dict[str, SummaryRecord] = {}
        regenerated_modules = False
        for mod_id in sorted(grouped_files):
            children = grouped_files[mod_id]
            child_ids = {sf.id for sf in children}
            child_changed = any(fid in regenerated_file_ids for fid in child_ids)
            cached_mod = self._summaries.get(snapshot.id, SummaryScopeKind.MODULE, mod_id)
            if not child_changed and self._is_valid_cached_summary(cached_mod, files_by_id):
                assert cached_mod is not None
                module_summaries[mod_id] = cached_mod
                reused_cache += 1
                continue

            self._assert_consent_still_enabled(repo.id)
            mod_record = self._summarize_module(
                snapshot_id=snapshot.id,
                module_id=mod_id,
                child_records=[file_summaries[sf.id] for sf in children],
                files_by_id=files_by_id,
                files_by_path=files_by_path,
                graph_result=graph_result,
                budget=budget,
                reserve_tokens=reserve_for_report_tokens,
            )
            module_summaries[mod_id] = mod_record
            regenerated_modules = True

        # 3. Repository-level pass
        coverage = SummaryCoverageStats(
            eligible_files=len(eligible_files),
            summarized_files=len(file_summaries),
            skipped_or_truncated_files=tuple(sorted(set(skipped_or_truncated))),
            unsupported_language_files=tuple(sorted(unsupported_files)),
            unresolved_references_count=len(graph_result.unresolved),
            reused_cached_summaries=reused_cache,
            partial_coverage=(
                len(skipped_or_truncated) > 0
                or len(unsupported_files) > 0
                or len(file_summaries) < len(eligible_files)
            ),
        )

        cached_repo = self._summaries.get(snapshot.id, SummaryScopeKind.REPOSITORY, repo.id)
        if not regenerated_modules and self._is_valid_cached_summary(cached_repo, files_by_id):
            assert cached_repo is not None
            repo_summary = cached_repo
            reused_cache += 1
        else:
            self._assert_consent_still_enabled(repo.id)
            repo_summary = self._summarize_repository(
                snapshot_id=snapshot.id,
                repo=repo,
                snapshot=snapshot,
                module_records=[module_summaries[k] for k in sorted(module_summaries)],
                files_by_id=files_by_id,
                files_by_path=files_by_path,
                graph_result=graph_result,
                coverage=coverage,
                budget=budget,
                reserve_tokens=reserve_for_report_tokens,
            )

        coverage = SummaryCoverageStats(
            eligible_files=coverage.eligible_files,
            summarized_files=coverage.summarized_files,
            skipped_or_truncated_files=coverage.skipped_or_truncated_files,
            unsupported_language_files=coverage.unsupported_language_files,
            unresolved_references_count=coverage.unresolved_references_count,
            reused_cached_summaries=reused_cache,
            partial_coverage=coverage.partial_coverage,
        )

        verified_pool = self._collect_verified_pool(
            list(file_summaries.values())
            + list(module_summaries.values())
            + [repo_summary]
        )
        return HierarchicalSummaryResult(
            file_summaries=file_summaries,
            module_summaries=module_summaries,
            repository_summary=repo_summary,
            verified_evidence_pool=verified_pool,
            coverage=coverage,
            graph_result=graph_result,
            model_version_key=self._model_version_key,
        )

    def _load_all_files_sorted(self, snapshot_id: EntityId) -> list[SourceFile]:
        collected: list[SourceFile] = []
        offset = 0
        limit = 200
        while True:
            page, total = self._files.list_by_snapshot(snapshot_id, limit=limit, offset=offset)
            collected.extend(page)
            offset += len(page)
            if not page or offset >= total:
                break
        return sorted(collected, key=lambda item: item.path)

    def _is_valid_cached_summary(
        self, record: SummaryRecord | None, files_by_id: dict[EntityId, SourceFile]
    ) -> bool:
        if record is None or record.model != self._model_version_key:
            return False
        if not record.markdown.strip():
            return False
        for ev in record.evidence:
            if ev.file_id not in files_by_id:
                return False
        return True

    def _summarize_file(
        self,
        *,
        snapshot_id: EntityId,
        source_file: SourceFile,
        budget: ExecutionBudgetTracker,
        reserve_tokens: int,
    ) -> tuple[SummaryRecord, bool]:
        file_chunks = self._chunks.list_by_snapshot(snapshot_id, file_id=source_file.id)
        if not file_chunks:
            fallback_lines = source_file.content.splitlines()
            end_ln = max(1, len(fallback_lines))
            file_chunks = [
                Chunk(
                    id=new_entity_id(),
                    snapshot_id=snapshot_id,
                    file_id=source_file.id,
                    path=source_file.path,
                    start_line=1,
                    end_line=end_ln,
                    text=source_file.content,
                    content_hash=source_file.content_hash,
                )
            ]

        file_symbols, _total_syms = self._symbols.list_by_snapshot(
            snapshot_id, source_file.id, limit=200, offset=0
        )
        file_imports = self._symbols.list_imports_by_file(source_file.id)

        batches = self._partition_chunks(file_chunks)
        truncated = len(batches) > self._max_batches_per_file
        active_batches = batches[: self._max_batches_per_file]

        if len(active_batches) == 1:
            draft, allowed_spans = self._call_file_chunk_batch(
                source_file=source_file,
                symbols=file_symbols,
                imports=file_imports,
                chunk_batch=active_batches[0],
                batch_index=1,
                batch_count=1,
                budget=budget,
                reserve_tokens=reserve_tokens,
            )
        else:
            batch_records: list[tuple[str, list[SummaryEvidence]]] = []
            allowed_spans = []
            for idx, chunk_batch in enumerate(active_batches, start=1):
                part_draft, part_spans = self._call_file_chunk_batch(
                    source_file=source_file,
                    symbols=file_symbols,
                    imports=file_imports,
                    chunk_batch=chunk_batch,
                    batch_index=idx,
                    batch_count=len(active_batches),
                    budget=budget,
                    reserve_tokens=reserve_tokens,
                )
                allowed_spans.extend(part_spans)
                part_ev = self._validate_evidence_list(
                    part_draft.evidence,
                    part_draft.claims,
                    allowed_spans=part_spans,
                )
                batch_records.append((part_draft.summary, part_ev))

            draft = self._reduce_file_batches(
                source_file=source_file,
                batch_records=batch_records,
                allowed_spans=allowed_spans,
                budget=budget,
                reserve_tokens=reserve_tokens,
            )

        verified_evidence, rendered_md = self._finalize_summary_content(
            draft=draft,
            allowed_spans=allowed_spans,
            extra_notes=(
                ["Coverage note: file was truncated at max batch budget."]
                if truncated
                else []
            ),
        )
        saved = self._summaries.save(
            SummaryRecord(
                id=new_entity_id(),
                snapshot_id=snapshot_id,
                scope_kind=SummaryScopeKind.FILE,
                scope_id=source_file.id,
                markdown=rendered_md,
                evidence=verified_evidence,
                model=self._model_version_key,
                created_at=datetime.now(UTC),
            )
        )
        return saved, truncated

    def _partition_chunks(self, chunks: Sequence[Chunk]) -> list[list[Chunk]]:
        batches: list[list[Chunk]] = []
        current: list[Chunk] = []
        current_chars = 0
        for ch in chunks:
            item_chars = len(ch.text) + 120
            if current and current_chars + item_chars > self._max_batch_chars:
                batches.append(current)
                current = []
                current_chars = 0
            current.append(ch)
            current_chars += item_chars
        if current:
            batches.append(current)
        return batches

    def _call_file_chunk_batch(
        self,
        *,
        source_file: SourceFile,
        symbols: Sequence[Symbol],
        imports: Sequence[ImportRef],
        chunk_batch: Sequence[Chunk],
        batch_index: int,
        batch_count: int,
        budget: ExecutionBudgetTracker,
        reserve_tokens: int,
    ) -> tuple[SummaryDraftPayload, list[SummaryEvidence]]:
        allowed_spans: list[SummaryEvidence] = []
        chunk_blocks: list[str] = []
        char_budget = self._max_batch_chars

        for ch in chunk_batch:
            lines = ch.text.splitlines()
            if not lines:
                continue
            shown_lines = lines[: min(len(lines), 80)]
            shown_end = ch.start_line + len(shown_lines) - 1
            numbered = "\n".join(
                f"{ch.start_line + idx}: {escape_untrusted_text(line)}"
                for idx, line in enumerate(shown_lines)
            )
            block = (
                f"<untrusted_repo_evidence file_id=\"{source_file.id}\" "
                f"path=\"{escape_untrusted_text(source_file.path)}\" "
                f"start_line=\"{ch.start_line}\" end_line=\"{shown_end}\">\n"
                f"{numbered}\n"
                "</untrusted_repo_evidence>"
            )
            if chunk_blocks and sum(len(b) for b in chunk_blocks) + len(block) > char_budget:
                break
            chunk_blocks.append(block)
            allowed_spans.append(
                SummaryEvidence(
                    file_id=source_file.id,
                    path=source_file.path,
                    start_line=ch.start_line,
                    end_line=shown_end,
                )
            )

        sym_lines = [
            f"- {sym.kind.value} {escape_untrusted_text(sym.qualified_name)} "
            f"(lines {sym.start_line}..{sym.end_line})"
            for sym in symbols[:40]
        ]
        imp_lines = [
            f"- line {imp.line}: {escape_untrusted_text(imp.module)}"
            for imp in imports[:30]
        ]
        user_prompt = (
            f"File metadata (part {batch_index}/{batch_count}):\n"
            f"file_id={source_file.id}\n"
            f"path={escape_untrusted_text(source_file.path)}\n"
            f"language={source_file.language}\n"
            f"line_count={source_file.line_count}\n"
            f"Symbols:\n" + ("\n".join(sym_lines) or "- (none extracted)") + "\n"
            "Imports:\n" + ("\n".join(imp_lines) or "- (none extracted)") + "\n\n"
            "Source excerpts:\n" + ("\n".join(chunk_blocks) or "(empty)")
        )
        messages = [
            LLMMessage(role=LLMMessageRole.SYSTEM, content=FILE_SUMMARY_SYSTEM_PROMPT),
            LLMMessage(role=LLMMessageRole.USER, content=user_prompt),
        ]
        # Account for synthesis reserve strictly when checking remaining budget.
        budget.require_afford(
            len(user_prompt) // 4 + 200,
            min_output_tokens=128,
            reserve_tokens=reserve_tokens,
            reserve_calls=1 if reserve_tokens > 0 else 0,
            operation=f"file_summary({source_file.path})",
        )
        draft = generate_validated_json(
            llm_provider=self._llm_provider,
            messages=messages,
            response_schema=SUMMARY_RESPONSE_SCHEMA,
            model_cls=SummaryDraftPayload,
            budget=budget,
            min_output_tokens=128,
            allow_repair=True,
        )
        return draft, allowed_spans

    def _reduce_file_batches(
        self,
        *,
        source_file: SourceFile,
        batch_records: list[tuple[str, list[SummaryEvidence]]],
        allowed_spans: list[SummaryEvidence],
        budget: ExecutionBudgetTracker,
        reserve_tokens: int,
    ) -> SummaryDraftPayload:
        sections = [
            f"Part {idx}: {escape_untrusted_text(text)}\n"
            f"Evidence: {json.dumps([e.model_dump(mode='json') for e in evs])}"
            for idx, (text, evs) in enumerate(batch_records, start=1)
        ]
        prompt = (
            f"Consolidate partial summaries for file_id={source_file.id} "
            f"path={escape_untrusted_text(source_file.path)}:\n\n"
            + "\n\n".join(sections)[: self._max_batch_chars]
        )
        messages = [
            LLMMessage(role=LLMMessageRole.SYSTEM, content=FILE_SUMMARY_SYSTEM_PROMPT),
            LLMMessage(role=LLMMessageRole.USER, content=prompt),
        ]
        budget.require_afford(
            len(prompt) // 4 + 200,
            min_output_tokens=128,
            reserve_tokens=reserve_tokens,
            reserve_calls=1 if reserve_tokens > 0 else 0,
            operation=f"file_reduce({source_file.path})",
        )
        return generate_validated_json(
            llm_provider=self._llm_provider,
            messages=messages,
            response_schema=SUMMARY_RESPONSE_SCHEMA,
            model_cls=SummaryDraftPayload,
            budget=budget,
            min_output_tokens=128,
            allow_repair=True,
        )

    def _summarize_module(
        self,
        *,
        snapshot_id: EntityId,
        module_id: str,
        child_records: Sequence[SummaryRecord],
        files_by_id: dict[EntityId, SourceFile],
        files_by_path: dict[str, SourceFile],
        graph_result: GraphResult,
        budget: ExecutionBudgetTracker,
        reserve_tokens: int,
    ) -> SummaryRecord:
        allowed_spans: list[SummaryEvidence] = []
        child_blocks: list[str] = []
        for rec in child_records:
            allowed_spans.extend(rec.evidence)
            sf = files_by_id.get(rec.scope_id)
            path_label = sf.path if sf is not None else rec.scope_id
            ev_json = json.dumps([ev.model_dump(mode="json") for ev in rec.evidence])
            child_blocks.append(
                f"File {escape_untrusted_text(path_label)} (file_id={rec.scope_id}):\n"
                f"<untrusted_repo_evidence>\n{escape_untrusted_text(rec.markdown)}\n"
                f"Evidence: {ev_json}\n</untrusted_repo_evidence>"
            )

        mod_file_ids = {rec.scope_id for rec in child_records}
        import_edges = [
            (
                f"{edge.source_id} -> {edge.target_id} "
                f"(file_id={edge.evidence_file_id}:{edge.evidence_line})"
            )
            for edge in graph_result.edges
            if edge.kind == EdgeKind.IMPORTS and edge.evidence_file_id in mod_file_ids
        ][:25]

        # Bounded hierarchical reduction when child summaries exceed max_batch_chars.
        draft = self._reduce_summary_blocks(
            system_prompt=MODULE_SUMMARY_SYSTEM_PROMPT,
            header=(
                f"Module directory (static layout grouping heuristic): "
                f"{escape_untrusted_text(module_id)}\n"
                "Cross-file import edges:\n"
                + ("\n".join(import_edges) or "- (none)")
            ),
            blocks=child_blocks,
            budget=budget,
            reserve_tokens=reserve_tokens,
            operation=f"module_summary({module_id})",
        )
        verified_ev, rendered_md = self._finalize_summary_content(
            draft=draft,
            allowed_spans=allowed_spans,
            extra_notes=[],
        )
        return self._summaries.save(
            SummaryRecord(
                id=new_entity_id(),
                snapshot_id=snapshot_id,
                scope_kind=SummaryScopeKind.MODULE,
                scope_id=module_id,
                markdown=rendered_md,
                evidence=verified_ev,
                model=self._model_version_key,
                created_at=datetime.now(UTC),
            )
        )

    def _summarize_repository(
        self,
        *,
        snapshot_id: EntityId,
        repo: Repository,
        snapshot: Snapshot,
        module_records: Sequence[SummaryRecord],
        files_by_id: dict[EntityId, SourceFile],
        files_by_path: dict[str, SourceFile],
        graph_result: GraphResult,
        coverage: SummaryCoverageStats,
        budget: ExecutionBudgetTracker,
        reserve_tokens: int,
    ) -> SummaryRecord:
        allowed_spans: list[SummaryEvidence] = []
        blocks: list[str] = []
        for mod in module_records:
            allowed_spans.extend(mod.evidence)
            ev_json = json.dumps([ev.model_dump(mode="json") for ev in mod.evidence])
            blocks.append(
                f"Module `{escape_untrusted_text(mod.scope_id)}`:\n"
                f"<untrusted_repo_evidence>\n{escape_untrusted_text(mod.markdown)}\n"
                f"Evidence: {ev_json}\n</untrusted_repo_evidence>"
            )

        header = (
            f"Repository: {escape_untrusted_text(repo.name)} (repo_id={repo.id})\n"
            f"Snapshot: {snapshot.id} (revision={snapshot.revision})\n"
            f"Coverage: summarized {coverage.summarized_files}/{coverage.eligible_files} "
            f"eligible files; unsupported={len(coverage.unsupported_language_files)}; "
            f"truncated_or_skipped={len(coverage.skipped_or_truncated_files)}; "
            f"unresolved_graph_refs={coverage.unresolved_references_count}\n"
            f"Graph totals: nodes={len(graph_result.nodes)}, edges={len(graph_result.edges)}"
        )
        if not blocks:
            return self._summaries.save(
                SummaryRecord(
                    id=new_entity_id(),
                    snapshot_id=snapshot_id,
                    scope_kind=SummaryScopeKind.REPOSITORY,
                    scope_id=repo.id,
                    markdown=(
                        "Insufficient source evidence: no eligible files were summarized in this "
                        "snapshot."
                    ),
                    evidence=[],
                    model=self._model_version_key,
                    created_at=datetime.now(UTC),
                )
            )

        draft = self._reduce_summary_blocks(
            system_prompt=REPOSITORY_SUMMARY_SYSTEM_PROMPT,
            header=header,
            blocks=blocks,
            budget=budget,
            reserve_tokens=reserve_tokens,
            operation="repository_summary",
        )
        verified_ev, rendered_md = self._finalize_summary_content(
            draft=draft,
            allowed_spans=allowed_spans,
            extra_notes=(
                [
                    (
                        f"Partial coverage: {len(coverage.skipped_or_truncated_files)} "
                        "truncated/skipped "
                        f"and {len(coverage.unsupported_language_files)} unsupported files."
                    )
                ]
                if coverage.partial_coverage
                else []
            ),
        )
        return self._summaries.save(
            SummaryRecord(
                id=new_entity_id(),
                snapshot_id=snapshot_id,
                scope_kind=SummaryScopeKind.REPOSITORY,
                scope_id=repo.id,
                markdown=rendered_md,
                evidence=verified_ev,
                model=self._model_version_key,
                created_at=datetime.now(UTC),
            )
        )

    def _reduce_summary_blocks(
        self,
        *,
        system_prompt: str,
        header: str,
        blocks: list[str],
        budget: ExecutionBudgetTracker,
        reserve_tokens: int,
        operation: str,
    ) -> SummaryDraftPayload:
        current_blocks = list(blocks)
        while True:
            batches = self._group_strings_by_budget(current_blocks)
            if len(batches) == 1:
                prompt = f"{header}\n\n" + "\n\n".join(batches[0])
                messages = [
                    LLMMessage(role=LLMMessageRole.SYSTEM, content=system_prompt),
                    LLMMessage(role=LLMMessageRole.USER, content=prompt),
                ]
                budget.require_afford(
                    len(prompt) // 4 + 200,
                    min_output_tokens=128,
                    reserve_tokens=reserve_tokens,
                    reserve_calls=1 if reserve_tokens > 0 else 0,
                    operation=operation,
                )
                return generate_validated_json(
                    llm_provider=self._llm_provider,
                    messages=messages,
                    response_schema=SUMMARY_RESPONSE_SCHEMA,
                    model_cls=SummaryDraftPayload,
                    budget=budget,
                    min_output_tokens=128,
                    allow_repair=True,
                )

            next_blocks: list[str] = []
            for batch_idx, batch in enumerate(batches, start=1):
                if len(batch) == 1 and len(batches) > 1:
                    next_blocks.append(batch[0][: max(500, self._max_batch_chars // 2)])
                    continue
                prompt = (
                    f"{header}\nIntermediate reduction batch {batch_idx}/{len(batches)}:\n\n"
                    + "\n\n".join(batch)
                )
                messages = [
                    LLMMessage(role=LLMMessageRole.SYSTEM, content=system_prompt),
                    LLMMessage(role=LLMMessageRole.USER, content=prompt),
                ]
                budget.require_afford(
                    len(prompt) // 4 + 200,
                    min_output_tokens=128,
                    reserve_tokens=reserve_tokens,
                    reserve_calls=1 if reserve_tokens > 0 else 0,
                    operation=f"{operation}_batch_{batch_idx}",
                )
                part = generate_validated_json(
                    llm_provider=self._llm_provider,
                    messages=messages,
                    response_schema=SUMMARY_RESPONSE_SCHEMA,
                    model_cls=SummaryDraftPayload,
                    budget=budget,
                    min_output_tokens=128,
                    allow_repair=True,
                )
                ev_json = json.dumps([e.model_dump(mode="json") for e in part.evidence])
                next_blocks.append(
                    f"<untrusted_repo_evidence>\n{escape_untrusted_text(part.summary)}\n"
                    f"Evidence: {ev_json}\n</untrusted_repo_evidence>"
                )
            # Guaranteed strict reduction count progress toward single final merge.
            current_blocks = next_blocks

    def _group_strings_by_budget(self, items: Sequence[str]) -> list[list[str]]:
        if not items:
            return [[]]
        batches: list[list[str]] = []
        current: list[str] = []
        current_len = 0
        per_item_cap = max(600, self._max_batch_chars // 2)
        for raw in items:
            item_text = raw
            if len(item_text) > per_item_cap:
                # Truncate cleanly at line boundary rather than chopping structured block endings.
                item_text = item_text[:per_item_cap].rsplit("\n", 1)[0] + "\n...[truncated]"
            if len(current) >= 2 and current_len + len(item_text) > self._max_batch_chars:
                batches.append(current)
                current = []
                current_len = 0
            current.append(item_text)
            current_len += len(item_text) + 4
        if current:
            batches.append(current)
        return batches

    def _validate_evidence_list(
        self,
        top_refs: Sequence[EvidenceRefPayload],
        claims: Sequence[Any],
        *,
        allowed_spans: Sequence[SummaryEvidence],
    ) -> list[SummaryEvidence]:
        candidates = list(top_refs)
        for cl in claims:
            candidates.extend(getattr(cl, "evidence", []))

        verified: list[SummaryEvidence] = []
        seen: set[tuple[str, int, int]] = set()
        for ref in candidates:
            if ref.end_line < ref.start_line:
                continue
            matched = self._match_allowed_span(ref, allowed_spans)
            if matched is None:
                continue
            key = (matched.file_id, matched.start_line, matched.end_line)
            if key in seen:
                continue
            seen.add(key)
            verified.append(matched)
        return verified

    @staticmethod
    def _match_allowed_span(
        ref: EvidenceRefPayload, allowed_spans: Sequence[SummaryEvidence]
    ) -> SummaryEvidence | None:
        for allowed in allowed_spans:
            id_matches = (not ref.file_id) or ref.file_id == allowed.file_id
            path_matches = (not ref.path) or ref.path == allowed.path
            if not (ref.file_id or ref.path):
                continue
            if (
                id_matches
                and path_matches
                and ref.start_line >= allowed.start_line
                and ref.end_line <= allowed.end_line
            ):
                return SummaryEvidence(
                    file_id=allowed.file_id,
                    path=allowed.path,
                    start_line=ref.start_line,
                    end_line=ref.end_line,
                )
        return None

    def _finalize_summary_content(
        self,
        *,
        draft: SummaryDraftPayload,
        allowed_spans: Sequence[SummaryEvidence],
        extra_notes: Sequence[str],
    ) -> tuple[list[SummaryEvidence], str]:
        verified_claims_text: list[str] = []
        used_evidence: list[SummaryEvidence] = []
        seen: set[tuple[str, int, int]] = set()

        for cl in draft.claims:
            matched_list = self._validate_evidence_list(
                [], [cl], allowed_spans=allowed_spans
            )
            if not matched_list:
                continue
            prefix = "[Inferred] " if cl.is_inferred else ""
            verified_claims_text.append(f"- {prefix}{cl.statement.strip()}")
            for ev in matched_list:
                key = (ev.file_id, ev.start_line, ev.end_line)
                if key not in seen:
                    seen.add(key)
                    used_evidence.append(ev)

        top_matched = self._validate_evidence_list(
            draft.evidence, [], allowed_spans=allowed_spans
        )
        for ev in top_matched:
            key = (ev.file_id, ev.start_line, ev.end_line)
            if key not in seen:
                seen.add(key)
                used_evidence.append(ev)

        body_parts: list[str] = []
        if draft.summary.strip() and used_evidence and not draft.insufficient_evidence:
            body_parts.append(draft.summary.strip())
        elif draft.claims and not verified_claims_text:
            body_parts.append(
                "Insufficient verified evidence in supplied excerpts to confirm summary claims."
            )
        elif not used_evidence:
            body_parts.append(
                "Insufficient verified evidence in supplied excerpts to confirm summary."
            )
        elif draft.summary.strip():
            body_parts.append(draft.summary.strip())

        if verified_claims_text:
            body_parts.append("\n".join(verified_claims_text))
        for note in extra_notes:
            body_parts.append(f"_Note: {note}_")

        rendered_md = "\n\n".join(part for part in body_parts if part) or (
            "Insufficient verified evidence."
        )
        return used_evidence, rendered_md

    @staticmethod
    def _collect_verified_pool(records: Sequence[SummaryRecord]) -> list[SummaryEvidence]:
        pool: list[SummaryEvidence] = []
        seen: set[tuple[str, int, int]] = set()
        for rec in records:
            for ev in rec.evidence:
                key = (ev.file_id, ev.start_line, ev.end_line)
                if key not in seen:
                    seen.add(key)
                    pool.append(ev)
        return sorted(pool, key=lambda item: (item.path, item.start_line, item.end_line))
