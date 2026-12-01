"""Evidence-grounded Markdown report generator implementing frozen SummaryService."""

from __future__ import annotations

import html
import json
import threading
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from app.contracts.models import (
    EntityId,
    LLMMessage,
    LLMMessageRole,
    Report,
    ReportStatus,
    Repository,
    Snapshot,
    SnapshotStatus,
    SummaryEvidence,
    new_entity_id,
)
from app.contracts.protocols import (
    ChunkStore,
    FileStore,
    GraphQuery,
    LLMProvider,
    ReportStore,
    RepositoryStore,
    SnapshotStore,
    SummaryStore,
    SymbolStore,
)
from app.core.errors import (
    AppError,
    InvalidInputError,
    NotFoundError,
    ProviderUnavailableError,
    SnapshotNotReadyError,
)
from app.intelligence.budgets import ExecutionBudgetTracker, escape_untrusted_text
from app.intelligence.prompts import (
    REPORT_RESPONSE_SCHEMA,
    REPORT_SYNTHESIS_SYSTEM_PROMPT,
    EvidenceRefPayload,
    ReportDraftPayload,
    ReportSectionFactPayload,
    build_model_version_key,
    generate_validated_json,
)
from app.intelligence.summarizer import (
    DEFAULT_SUMMARIZABLE_LANGUAGES,
    MAX_FILE_CHUNKS_BATCHES,
    HierarchicalSummaryResult,
    HierarchicalSummarySummarizer,
)


def _safe_markdown_text(text: str) -> str:
    """Escape raw HTML tags inside untrusted LLM prose before rendering Markdown."""
    return html.escape(text.strip(), quote=False)


class HierarchicalSummaryService:
    """SummaryService running bottom-up summaries and verified Markdown report synthesis."""

    def __init__(
        self,
        *,
        repositories: RepositoryStore,
        snapshots: SnapshotStore,
        files: FileStore,
        symbols: SymbolStore,
        chunks: ChunkStore,
        graph_query: GraphQuery,
        summaries: SummaryStore,
        reports: ReportStore,
        llm_provider: LLMProvider,
        model_name: str = "",
        prompt_version: str = "p06-v1",
        max_summary_batch_chars: int = 10_000,
        max_summary_llm_calls: int = 50,
        max_summary_total_tokens: int = 200_000,
        max_batches_per_file: int = MAX_FILE_CHUNKS_BATCHES,
        summarizable_languages: frozenset[str] = DEFAULT_SUMMARIZABLE_LANGUAGES,
    ) -> None:
        if max_summary_llm_calls < 1 or max_summary_total_tokens < 1000:
            raise InvalidInputError("Summary budget limits must be strictly positive.")

        resolved_model = model_name.strip() or str(
            getattr(llm_provider, "model_name", "configured-llm")
        )
        self._repositories = repositories
        self._snapshots = snapshots
        self._reports = reports
        self._llm_provider = llm_provider
        self._max_summary_llm_calls = max_summary_llm_calls
        self._max_summary_total_tokens = max_summary_total_tokens
        self._model_version_key = build_model_version_key(resolved_model, prompt_version)

        self._summarizer = HierarchicalSummarySummarizer(
            repositories=repositories,
            files=files,
            symbols=symbols,
            chunks=chunks,
            graph_query=graph_query,
            summaries=summaries,
            llm_provider=llm_provider,
            model_name=resolved_model,
            prompt_version=prompt_version,
            max_batch_chars=max_summary_batch_chars,
            max_batches_per_file=max_batches_per_file,
            summarizable_languages=summarizable_languages,
        )
        self._locks_guard = threading.Lock()
        self._snapshot_locks: dict[EntityId, threading.Lock] = {}

    @property
    def model_version_key(self) -> str:
        """Return canonical `<model>@<prompt_version>` cache identity."""
        return self._model_version_key

    def _lock_for_snapshot(self, snapshot_id: EntityId) -> threading.Lock:
        with self._locks_guard:
            lock = self._snapshot_locks.get(snapshot_id)
            if lock is None:
                lock = threading.Lock()
                self._snapshot_locks[snapshot_id] = lock
            return lock

    def _preflight(self, snapshot_id: EntityId) -> tuple[Repository, Snapshot]:
        snapshot = self._snapshots.get(snapshot_id)
        if snapshot is None:
            raise NotFoundError("Snapshot not found.", details={"snapshot_id": snapshot_id})
        if snapshot.status != SnapshotStatus.READY:
            raise SnapshotNotReadyError(
                "Snapshot is not ready for report generation.",
                details={"snapshot_id": snapshot_id, "status": snapshot.status.value},
            )

        repo = self._repositories.get(snapshot.repo_id)
        if repo is None:
            raise NotFoundError("Repository not found.", details={"repo_id": snapshot.repo_id})
        if not repo.allow_external_llm:
            raise ProviderUnavailableError(
                "External LLM access is not permitted for this repository.",
                details={"repo_id": repo.id},
            )
        return repo, snapshot

    def generate(self, snapshot_id: EntityId) -> Report:
        """Generate or reuse a snapshot-isolated verified Markdown intelligence Report."""
        self._preflight(snapshot_id)
        snap_lock = self._lock_for_snapshot(snapshot_id)
        with snap_lock:
            repo, snapshot = self._preflight(snapshot_id)
            latest = self._reports.get_latest(snapshot_id)
            prior_ready_report = (
                latest
                if (
                    latest is not None
                    and latest.status == ReportStatus.READY
                    and bool((latest.markdown or "").strip())
                )
                else None
            )
            if (
                prior_ready_report is not None
                and prior_ready_report.model == self._model_version_key
            ):
                return prior_ready_report

            budget = ExecutionBudgetTracker(
                max_calls=self._max_summary_llm_calls,
                max_total_tokens=self._max_summary_total_tokens,
            )

            try:
                summary_result = self._summarizer.summarize_snapshot(
                    repo=repo,
                    snapshot=snapshot,
                    budget=budget,
                    reserve_for_report_tokens=1200,
                )
                self._preflight(snapshot_id)

                report_draft = self._generate_report_draft(
                    repo=repo,
                    snapshot=snapshot,
                    summary_result=summary_result,
                    budget=budget,
                )
                markdown = self._render_verified_markdown(
                    repo=repo,
                    snapshot=snapshot,
                    summary_result=summary_result,
                    draft=report_draft,
                )
                report_now = datetime.now(UTC)
                if latest is not None and report_now <= latest.created_at:
                    report_now = latest.created_at + timedelta(microseconds=1)
                return self._reports.save(
                    Report(
                        id=new_entity_id(),
                        snapshot_id=snapshot_id,
                        status=ReportStatus.READY,
                        markdown=markdown,
                        model=self._model_version_key,
                        created_at=report_now,
                    )
                )
            except Exception as exc:
                # Preserve prior READY report intact so failed regeneration never hides it.
                if prior_ready_report is None:
                    fail_now = datetime.now(UTC)
                    if latest is not None and fail_now <= latest.created_at:
                        fail_now = latest.created_at + timedelta(microseconds=1)
                    self._reports.save(
                        Report(
                            id=new_entity_id(),
                            snapshot_id=snapshot_id,
                            status=ReportStatus.FAILED,
                            markdown=None,
                            model=self._model_version_key,
                            created_at=fail_now,
                        )
                    )
                if isinstance(exc, AppError):
                    raise
                raise ProviderUnavailableError(
                    f"Report generation failed unexpectedly: {type(exc).__name__}"
                ) from exc

    def _generate_report_draft(
        self,
        *,
        repo: Repository,
        snapshot: Snapshot,
        summary_result: HierarchicalSummaryResult,
        budget: ExecutionBudgetTracker,
    ) -> ReportDraftPayload:
        mod_blocks = [
            f"Module `{escape_untrusted_text(mod_id)}`: "
            f"{escape_untrusted_text(rec.markdown)}\n"
            f"Evidence: {json.dumps([e.model_dump(mode='json') for e in rec.evidence])}"
            for mod_id, rec in sorted(summary_result.module_summaries.items())
        ]
        cov = summary_result.coverage
        prompt = (
            f"Repository: {escape_untrusted_text(repo.name)} (source={repo.source_kind.value})\n"
            f"Snapshot ID: {snapshot.id} (revision={snapshot.revision}, "
            f"parser={snapshot.parser_version})\n"
            f"Coverage: summarized={cov.summarized_files}/{cov.eligible_files} eligible files; "
            f"unsupported={list(cov.unsupported_language_files)}; "
            f"skipped_or_truncated={list(cov.skipped_or_truncated_files)}; "
            f"unresolved_graph_refs={cov.unresolved_references_count}\n\n"
            f"Repository Summary:\n<untrusted_repo_evidence>\n"
            f"{escape_untrusted_text(summary_result.repository_summary.markdown)}\n"
            f"</untrusted_repo_evidence>\n\n"
            f"Module Summaries:\n<untrusted_repo_evidence>\n"
            + "\n\n".join(mod_blocks)
            + "\n</untrusted_repo_evidence>"
        )
        messages = [
            LLMMessage(role=LLMMessageRole.SYSTEM, content=REPORT_SYNTHESIS_SYSTEM_PROMPT),
            LLMMessage(role=LLMMessageRole.USER, content=prompt),
        ]
        budget.require_afford(
            len(prompt) // 4 + 250,
            min_output_tokens=256,
            operation="report_synthesis",
        )
        return generate_validated_json(
            llm_provider=self._llm_provider,
            messages=messages,
            response_schema=REPORT_RESPONSE_SCHEMA,
            model_cls=ReportDraftPayload,
            budget=budget,
            min_output_tokens=256,
            allow_repair=True,
        )

    def _validate_fact_items(
        self,
        items: Sequence[ReportSectionFactPayload],
        allowed_spans: Sequence[SummaryEvidence],
    ) -> tuple[list[tuple[ReportSectionFactPayload, list[SummaryEvidence]]], int]:
        verified_items: list[tuple[ReportSectionFactPayload, list[SummaryEvidence]]] = []
        dropped_count = 0
        for item in items:
            matched: list[SummaryEvidence] = []
            seen: set[tuple[str, int, int]] = set()
            for ref in item.evidence:
                ev = self._match_evidence(ref, allowed_spans)
                if ev is None:
                    continue
                key = (ev.file_id, ev.start_line, ev.end_line)
                if key not in seen:
                    seen.add(key)
                    matched.append(ev)
            if not matched:
                dropped_count += 1
                continue
            verified_items.append((item, matched))
        return verified_items, dropped_count

    @staticmethod
    def _match_evidence(
        ref: EvidenceRefPayload, allowed_spans: Sequence[SummaryEvidence]
    ) -> SummaryEvidence | None:
        if ref.end_line < ref.start_line or not (ref.file_id or ref.path):
            return None
        for allowed in allowed_spans:
            id_ok = (not ref.file_id) or ref.file_id == allowed.file_id
            path_ok = (not ref.path) or ref.path == allowed.path
            if (
                id_ok
                and path_ok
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

    def _render_fact_section(
        self,
        title: str,
        raw_items: Sequence[ReportSectionFactPayload],
        allowed_spans: Sequence[SummaryEvidence],
        extra_dropped_notes: list[str],
    ) -> list[str]:
        verified, dropped = self._validate_fact_items(raw_items, allowed_spans)
        if dropped > 0:
            extra_dropped_notes.append(
                f"Removed {dropped} unsupported item(s) from '{title}' lacking verified citations."
            )
        lines = [f"## {title}"]
        if not verified:
            lines.append(
                "_Insufficient verified evidence in analyzed files for this section._"
            )
            return lines

        for fact, ev_list in verified:
            tag = " _(static inference)_" if fact.is_static_inference else ""
            cite_str = ", ".join(
                f"`{_safe_markdown_text(ev.path)}:{ev.start_line}-{ev.end_line}`"
                for ev in ev_list
            )
            lines.append(
                f"- **{_safe_markdown_text(fact.title)}**{tag}: "
                f"{_safe_markdown_text(fact.detail)} ({cite_str})"
            )
        return lines

    def _render_verified_markdown(
        self,
        *,
        repo: Repository,
        snapshot: Snapshot,
        summary_result: HierarchicalSummaryResult,
        draft: ReportDraftPayload,
    ) -> str:
        pool = summary_result.verified_evidence_pool
        cov = summary_result.coverage
        dropped_notes: list[str] = []

        lines: list[str] = [
            f"# Codebase Intelligence Report — {_safe_markdown_text(repo.name)}",
            "",
            f"- **Snapshot ID:** `{snapshot.id}`",
            f"- **Revision:** `{_safe_markdown_text(snapshot.revision)}`",
            f"- **Parser / Model:** `{_safe_markdown_text(snapshot.parser_version)}` / "
            f"`{_safe_markdown_text(self._model_version_key)}`",
            "",
            "## Executive Overview",
            _safe_markdown_text(draft.executive_overview)
            if (draft.executive_overview.strip() and pool and not draft.insufficient_evidence)
            else "_Insufficient verified evidence to produce a full executive overview._",
            "",
            "## Repository Purpose",
            _safe_markdown_text(draft.repository_purpose)
            if (draft.repository_purpose.strip() and pool and not draft.insufficient_evidence)
            else "_Insufficient verified evidence to confirm repository purpose._",
            "",
        ]

        sections = (
            ("Technology Stack", draft.technology_stack),
            ("Major Features and Capabilities", draft.major_capabilities),
            ("Architecture and Major Modules", draft.architecture_modules),
            ("Important Source Files", draft.important_files),
            ("Important Algorithms and Implementation Logic", draft.key_algorithms),
            ("Key Feature Execution Flows", draft.execution_flows),
            ("Dependency and Call Graph Findings", draft.dependency_and_call_findings),
        )
        for sec_title, sec_items in sections:
            lines.extend(self._render_fact_section(sec_title, sec_items, pool, dropped_notes))
            lines.append("")

        lines.append("## Source Evidence and Citations")
        if pool:
            for ev in pool:
                lines.append(
                    f"- `{_safe_markdown_text(ev.path)}` "
                    f"(file_id=`{ev.file_id}`, lines {ev.start_line}..{ev.end_line})"
                )
        else:
            lines.append("- _No verified source evidence spans recorded._")
        lines.append("")

        lines.extend(
            [
                "## Analysis Coverage",
                f"- **Eligible Python Files:** {cov.eligible_files}",
                f"- **Summarized Files:** {cov.summarized_files}",
                f"- **Reused Cached Summaries:** {cov.reused_cached_summaries}",
                f"- **Skipped or Truncated Files:** "
                f"{len(cov.skipped_or_truncated_files)} "
                + (
                    f"({', '.join(_safe_markdown_text(p) for p in cov.skipped_or_truncated_files)})"
                    if cov.skipped_or_truncated_files
                    else ""
                ),
                f"- **Unsupported Language Files:** {len(cov.unsupported_language_files)}",
                f"- **Static Graph Nodes / Edges / Unresolved:** "
                f"{len(summary_result.graph_result.nodes)} / "
                f"{len(summary_result.graph_result.edges)} / "
                f"{cov.unresolved_references_count}",
                "",
                "## Limitations and Uncertainties",
                "- Static AST analysis covers Python source only and does not prove runtime "
                "dynamic dispatch.",
            ]
        )
        for item in draft.limitations_and_uncertainties:
            cleaned = _safe_markdown_text(item)
            if cleaned:
                lines.append(f"- {cleaned}")
        for note in dropped_notes:
            lines.append(f"- {_safe_markdown_text(note)}")
        if cov.partial_coverage:
            lines.append(
                "- Partial coverage: repository coverage is partial due to skipped, "
                "truncated, or unsupported source files."
            )

        return "\n".join(lines)
