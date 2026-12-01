"""
Purpose:
    Verify Phase 06 bottom-up FILE -> MODULE -> REPOSITORY hierarchical summarization,
    canonical `.` root-module identity, multi-batch reduction, evidence preservation, summary
    checkpoint reuse on partial failure, call/token budgets, READY report preservation on failed
    regeneration, HTML escaping, partial coverage disclosures, concurrency locking, and consent.

Coverage:
    - Canonical `.` root-module grouping vs directory modules.
    - Verified evidence traceability from child files -> modules -> repository -> Report Markdown.
    - Stripping unsupported report facts lacking verified citations and disclosing gaps.
    - Disclosing partial coverage, skipped/truncated files, unsupported languages, unresolved refs.
    - Cache reuse on identical `model@prompt_version` and invalidation on version/snapshot change.
    - Partial failure preserving FILE checkpoints for reuse on retry without overwriting prior READY
      reports (`get_latest` keeps returning the valid READY report).
    - Cumulative summary call budget and total token budget enforcement.
    - Duplicate concurrent `generate(snapshot_id)` prevention via per-snapshot lock.
    - Double consent check rejecting disabled repositories before persistence/LLM calls.
    - HTML `<script>` escaping in rendered Markdown.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_hierarchical_summarizer_and_reports.py -v

Expected Results:
    All tests pass offline with exit code 0.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import pytest

from app.contracts.models import (
    Chunk,
    LLMMessage,
    LLMResult,
    LLMTokenUsage,
    ReportStatus,
    Repository,
    RepoSourceKind,
    Snapshot,
    SnapshotStatus,
    SourceFile,
    SummaryScopeKind,
    ToolDefinition,
    new_entity_id,
)
from app.core.errors import BudgetExceededError, ProviderUnavailableError, SnapshotNotReadyError
from app.graph.builder import StaticGraphBuilder
from app.intelligence.prompts import (
    REPORT_SYNTHESIS_SYSTEM_PROMPT,
    REPOSITORY_SUMMARY_SYSTEM_PROMPT,
)
from app.intelligence.reporter import HierarchicalSummaryService
from app.parsing.ast_parser import PythonASTParser
from app.parsing.symbol_chunker import SymbolAwareChunker
from app.storage.memory import InMemoryStorageBundle


class _SmartFakeSummaryLLM:
    def __init__(
        self,
        *,
        fail_on_call: int | None = None,
        delay_seconds: float = 0.0,
        inject_fake_citation: bool = False,
        inject_script_tag: bool = False,
        tokens_per_call: int = 120,
    ) -> None:
        self.calls: int = 0
        self.fail_on_call = fail_on_call
        self.delay_seconds = delay_seconds
        self.inject_fake_citation = inject_fake_citation
        self.inject_script_tag = inject_script_tag
        self.tokens_per_call = tokens_per_call
        self.model_name = "fake-summary-model"

    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        self.calls += 1
        if self.delay_seconds > 0.0:
            time.sleep(self.delay_seconds)
        if self.fail_on_call is not None and self.calls >= self.fail_on_call:
            raise ProviderUnavailableError("Simulated transient outage mid-summarization.")

        sys_prompt = messages[0].content
        user_prompt = messages[-1].content
        usage = LLMTokenUsage(
            prompt_tokens=self.tokens_per_call - 20,
            completion_tokens=20,
            total_tokens=self.tokens_per_call,
        )

        # Report synthesis call
        if sys_prompt == REPORT_SYNTHESIS_SYSTEM_PROMPT:
            # Extract first verified file evidence reference from prompt
            ev_list = self._extract_any_evidence(user_prompt)
            script_note = " <script>alert(1)</script>" if self.inject_script_tag else ""
            tech_stack = [
                {
                    "title": "Python Core",
                    "detail": f"Implemented in Python modules.{script_note}",
                    "is_static_inference": False,
                    "evidence": ev_list[:1],
                }
            ]
            if self.inject_fake_citation:
                tech_stack.append(
                    {
                        "title": "Fabricated Blockchain Layer",
                        "detail": "Hallucinated framework.",
                        "is_static_inference": False,
                        "evidence": [
                            {
                                "file_id": new_entity_id(),
                                "path": "nonexistent/file.py",
                                "start_line": 1,
                                "end_line": 5,
                            }
                        ],
                    }
                )
            payload = {
                "executive_overview": f"Verified overview.{script_note}",
                "repository_purpose": "Demonstrates hierarchical codebase intelligence.",
                "technology_stack": tech_stack,
                "major_capabilities": [
                    {
                        "title": "Core Entrypoint",
                        "detail": "Runs application boot.",
                        "is_static_inference": False,
                        "evidence": ev_list[:1],
                    }
                ],
                "architecture_modules": [],
                "important_files": [],
                "key_algorithms": [],
                "execution_flows": [],
                "dependency_and_call_findings": [],
                "limitations_and_uncertainties": ["Dynamic imports are unresolved statically."],
                "insufficient_evidence": False,
            }
            return LLMResult(text=json.dumps(payload), usage=usage)

        # Summary call (FILE / MODULE / REPOSITORY)
        if "File metadata" in user_prompt:
            # Extract file_id, path, and actual chunk span cleanly from prompt
            fid = self._line_val(user_prompt, "file_id=")
            fpath = self._line_val(user_prompt, "path=")
            s_start, s_end = self._extract_first_span(user_prompt)
            ev = [{"file_id": fid, "path": fpath, "start_line": s_start, "end_line": s_end}]
            return LLMResult(
                text=json.dumps(
                    {
                        "summary": f"Summary for {fpath}.",
                        "claims": [],
                        "evidence": ev,
                        "insufficient_evidence": False,
                    }
                ),
                usage=usage,
            )

        ev_list = self._extract_any_evidence(user_prompt)
        label = (
            "Repository architectural summary."
            if sys_prompt == REPOSITORY_SUMMARY_SYSTEM_PROMPT
            else "Module architectural summary."
        )
        return LLMResult(
            text=json.dumps(
                {
                    "summary": label,
                    "claims": [],
                    "evidence": ev_list[:2],
                    "insufficient_evidence": False,
                }
            ),
            usage=usage,
        )

    @staticmethod
    def _line_val(prompt: str, prefix: str) -> str:
        for line in prompt.splitlines():
            if line.startswith(prefix):
                return line.split("=", 1)[1].strip()
        return ""

    @staticmethod
    def _extract_first_span(prompt: str) -> tuple[int, int]:
        import re

        m = re.search(r'start_line="(\d+)"\s+end_line="(\d+)"', prompt)
        if m:
            return int(m.group(1)), int(m.group(2))
        return 1, 1

    @staticmethod
    def _extract_any_evidence(prompt: str) -> list[dict[str, Any]]:
        for line in prompt.splitlines():
            if line.startswith("Evidence: "):
                try:
                    parsed = json.loads(line[len("Evidence: ") :])
                    if isinstance(parsed, list) and parsed:
                        return parsed
                except ValueError:
                    continue
        return []


def _create_repo_fixture(
    *, allow_external_llm: bool = True
) -> tuple[InMemoryStorageBundle, Repository, Snapshot]:
    bundle = InMemoryStorageBundle()
    now = datetime.now(UTC)
    repo = bundle.repositories.create(
        Repository(
            id=new_entity_id(),
            name="hier-sample",
            source_kind=RepoSourceKind.LOCAL,
            source_location="hier-sample",
            allow_external_llm=allow_external_llm,
            created_at=now,
        )
    )
    snap = bundle.snapshots.create(
        Snapshot(
            id=new_entity_id(),
            repo_id=repo.id,
            revision="rev-hier-1",
            status=SnapshotStatus.READY,
            parser_version="p06",
            embedding_model="fake",
            embedding_dimension=4,
            created_at=now,
        )
    )
    bundle.repositories.set_active_snapshot(repo.id, snap.id)

    files = [
        SourceFile(
            id=new_entity_id(),
            snapshot_id=snap.id,
            path="main.py",
            content="from pkg.core import run\n\ndef boot():\n    return run()\n",
            content_hash="sha256:main",
            language="python",
            line_count=4,
        ),
        SourceFile(
            id=new_entity_id(),
            snapshot_id=snap.id,
            path="pkg/core.py",
            content="def run():\n    return helper_missing()\n",
            content_hash="sha256:core",
            language="python",
            line_count=2,
        ),
        SourceFile(
            id=new_entity_id(),
            snapshot_id=snap.id,
            path="README.md",
            content="# Sample Readme\n",
            content_hash="sha256:readme",
            language="markdown",
            line_count=1,
        ),
    ]
    bundle.files.save_many(files)

    parser = PythonASTParser()
    chunker = SymbolAwareChunker()
    parse_results = []
    all_chunks: list[Chunk] = []
    for sf in files:
        pr = parser.parse(sf)
        parse_results.append(pr)
        bundle.symbols.save_many(pr.symbols, pr.imports)
        all_chunks.extend(chunker.chunk(sf, pr))

    bundle.chunks.save_many(all_chunks)
    graph = StaticGraphBuilder().build(snap.id, files, parse_results)
    bundle.graphs.save_graph(snap.id, graph)
    return bundle, repo, snap


def test_hierarchical_summaries_root_dot_report_escaping_and_caching() -> None:
    bundle, _repo, snap = _create_repo_fixture()
    llm = _SmartFakeSummaryLLM(inject_fake_citation=True, inject_script_tag=True)
    service = HierarchicalSummaryService(
        repositories=bundle.repositories,
        snapshots=bundle.snapshots,
        files=bundle.files,
        symbols=bundle.symbols,
        chunks=bundle.chunks,
        graph_query=bundle.graphs,
        summaries=bundle.summaries,
        reports=bundle.reports,
        llm_provider=llm,
        prompt_version="p06-v1",
    )

    report = service.generate(snap.id)
    assert report.status == ReportStatus.READY
    assert report.markdown is not None
    # Verify canonical "." module summary exists cleanly in SummaryStore
    root_mod = bundle.summaries.get(snap.id, SummaryScopeKind.MODULE, ".")
    pkg_mod = bundle.summaries.get(snap.id, SummaryScopeKind.MODULE, "pkg")
    assert root_mod is not None and pkg_mod is not None
    assert "main.py" in str([ev.path for ev in root_mod.evidence])

    # Fabricated citation item dropped; coverage & HTML escaping applied cleanly
    assert "Fabricated Blockchain Layer" not in report.markdown
    assert "Removed 1 unsupported item(s)" in report.markdown
    assert "&lt;script&gt;" in report.markdown
    assert "<script>" not in report.markdown
    assert "Unsupported Language Files:** 1" in report.markdown
    assert "Partial coverage" in report.markdown

    # Exact cache hit makes 0 additional LLM calls
    calls_after_first = llm.calls
    cached_report = service.generate(snap.id)
    assert cached_report.id == report.id
    assert llm.calls == calls_after_first

    # Changing prompt_version invalidates cache & regenerates cleanly
    service_v2 = HierarchicalSummaryService(
        repositories=bundle.repositories,
        snapshots=bundle.snapshots,
        files=bundle.files,
        symbols=bundle.symbols,
        chunks=bundle.chunks,
        graph_query=bundle.graphs,
        summaries=bundle.summaries,
        reports=bundle.reports,
        llm_provider=llm,
        prompt_version="p06-v2",
    )
    report_v2 = service_v2.generate(snap.id)
    assert report_v2.id != report.id
    assert report_v2.model == "fake-summary-model@p06-v2"


def test_checkpoint_reuse_preserves_ready_report_and_enforces_budgets() -> None:
    bundle, _repo, snap = _create_repo_fixture()
    # Fail on call 2 (during second FILE summary after main.py succeeds & checkpoints!)
    failing_llm = _SmartFakeSummaryLLM(fail_on_call=2)
    service_fail = HierarchicalSummaryService(
        repositories=bundle.repositories,
        snapshots=bundle.snapshots,
        files=bundle.files,
        symbols=bundle.symbols,
        chunks=bundle.chunks,
        graph_query=bundle.graphs,
        summaries=bundle.summaries,
        reports=bundle.reports,
        llm_provider=failing_llm,
        prompt_version="p06-v1",
    )
    with pytest.raises(ProviderUnavailableError):
        service_fail.generate(snap.id)

    # First failed run persists FAILED report & retains valid FILE checkpoint
    first_latest = bundle.reports.get_latest(snap.id)
    assert first_latest is not None and first_latest.status == ReportStatus.FAILED
    saved_so_far = bundle.summaries.list_by_snapshot(snap.id)
    assert len(saved_so_far) == 1  # main.py checkpoint saved!

    # Retry succeeds using fewer calls by reusing main.py checkpoint
    ok_llm = _SmartFakeSummaryLLM()
    service_ok = HierarchicalSummaryService(
        repositories=bundle.repositories,
        snapshots=bundle.snapshots,
        files=bundle.files,
        symbols=bundle.symbols,
        chunks=bundle.chunks,
        graph_query=bundle.graphs,
        summaries=bundle.summaries,
        reports=bundle.reports,
        llm_provider=ok_llm,
        prompt_version="p06-v1",
    )
    ready_report = service_ok.generate(snap.id)
    assert ready_report.status == ReportStatus.READY
    # Expected calls: skipped main.py! Only pkg/core.py (1) + 2 modules + repo + report = 5 calls
    assert ok_llm.calls == 5

    # Now fail regeneration under a new version -> previous READY report MUST stay visible!
    budget_fail_service = HierarchicalSummaryService(
        repositories=bundle.repositories,
        snapshots=bundle.snapshots,
        files=bundle.files,
        symbols=bundle.symbols,
        chunks=bundle.chunks,
        graph_query=bundle.graphs,
        summaries=bundle.summaries,
        reports=bundle.reports,
        llm_provider=_SmartFakeSummaryLLM(tokens_per_call=800),
        prompt_version="p06-v3",
        max_summary_total_tokens=1500,
    )
    with pytest.raises(BudgetExceededError):
        budget_fail_service.generate(snap.id)

    latest_after_failed_regen = bundle.reports.get_latest(snap.id)
    assert latest_after_failed_regen is not None
    assert latest_after_failed_regen.id == ready_report.id
    assert latest_after_failed_regen.status == ReportStatus.READY


def test_concurrent_duplicate_generation_and_consent_and_call_budget() -> None:
    bundle, repo, snap = _create_repo_fixture()
    slow_llm = _SmartFakeSummaryLLM(delay_seconds=0.05)
    service = HierarchicalSummaryService(
        repositories=bundle.repositories,
        snapshots=bundle.snapshots,
        files=bundle.files,
        symbols=bundle.symbols,
        chunks=bundle.chunks,
        graph_query=bundle.graphs,
        summaries=bundle.summaries,
        reports=bundle.reports,
        llm_provider=slow_llm,
    )

    results = []
    errors = []

    def _run() -> None:
        try:
            results.append(service.generate(snap.id))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    t1 = threading.Thread(target=_run)
    t2 = threading.Thread(target=_run)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert not errors
    assert len(results) == 2
    assert results[0].id == results[1].id
    # Run once (2 files + 2 modules + 1 repo + 1 report = 6 calls), not 12!
    assert slow_llm.calls == 6

    # Call budget cap check on a new snapshot
    tight_calls_llm = _SmartFakeSummaryLLM()
    call_capped_service = HierarchicalSummaryService(
        repositories=bundle.repositories,
        snapshots=bundle.snapshots,
        files=bundle.files,
        symbols=bundle.symbols,
        chunks=bundle.chunks,
        graph_query=bundle.graphs,
        summaries=bundle.summaries,
        reports=bundle.reports,
        llm_provider=tight_calls_llm,
        prompt_version="p06-calls",
        max_summary_llm_calls=3,
    )
    with pytest.raises(BudgetExceededError):
        call_capped_service.generate(snap.id)

    # Consent disabled rejects before reading cache or touching reports
    bundle.repositories.create(repo.model_copy(update={"allow_external_llm": False}))
    with pytest.raises(ProviderUnavailableError):
        service.generate(snap.id)

    # Non-READY snapshot rejects cleanly
    bundle.repositories.create(repo.model_copy(update={"allow_external_llm": True}))
    bundle.snapshots.update_status(snap.id, SnapshotStatus.STAGING)
    with pytest.raises(SnapshotNotReadyError):
        service.generate(snap.id)
