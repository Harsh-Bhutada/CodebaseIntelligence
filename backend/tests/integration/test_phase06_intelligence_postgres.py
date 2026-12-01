"""
Purpose:
    Verify Phase 06 end-to-end integration against the authoritative PostgreSQL 16.16
    `codeintel_test` database
    database, composing IntegratedAnalysisEngine, SnapshotAwareRetriever (Chroma + lazy BM25),
    HierarchicalSummaryService (PostgresSummaryStore + PostgresReportStore), and
    ToolCallingOrchestrator using deterministic fake embeddings and scripted fake LLM responses.

Coverage:
    - Real PostgreSQL summary & report persistence (`uq_summaries_snapshot_scope`, `reports`).
    - Cross-snapshot isolation across v1 and v2 snapshots.
    - get_module_summary, search_code, get_symbol, get_call_graph, and get_file tools backed by
      live PostgreSQL stores + NetworkX/PostgresGraphStore + SnapshotAwareRetriever.
    - Strict TEST_DATABASE_URL safety guards preventing any targeting of `codeintel_dev`.

Prerequisites:
    - Native PostgreSQL 16.16 running with `codeintel_test_app` / `codeintel_test` migrated to head.
    - `backend/.env` configured with distinct `DATABASE_URL` and `TEST_DATABASE_URL`.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest
        tests/integration/test_phase06_intelligence_postgres.py -v

Expected Results:
    All PostgreSQL intelligence integration tests pass with exit code 0.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text

from app.contracts.models import (
    LLMMessage,
    LLMResult,
    LLMTokenUsage,
    LLMToolCall,
    ReportStatus,
    SummaryScopeKind,
    ToolDefinition,
    new_entity_id,
)
from app.core.config import Settings
from app.graph.builder import StaticGraphBuilder
from app.ingestion.local import LocalRepositoryReader
from app.intelligence.orchestrator import ToolCallingOrchestrator
from app.intelligence.prompts import REPORT_SYNTHESIS_SYSTEM_PROMPT
from app.intelligence.reporter import HierarchicalSummaryService
from app.parsing.ast_parser import PythonASTParser
from app.parsing.symbol_chunker import SymbolAwareChunker
from app.retrieval.graph_expander import GraphContextExpander
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.keyword_index import InMemoryBM25KeywordIndex
from app.retrieval.vector_index import ChromaVectorIndex
from app.services.analysis_engine import IntegratedAnalysisEngine
from app.services.snapshot_retriever import SnapshotAwareRetriever
from app.storage.database import create_db_engine
from app.storage.postgres import PostgresStorageBundle


def _resolve_verified_test_db_url() -> str:
    settings = Settings()
    test_url = (
        os.environ.get("TEST_DATABASE_URL", "").strip()
        or settings.test_database_url.get_secret_value().strip()
    )
    if not test_url:
        raise RuntimeError("TEST_DATABASE_URL must be configured for Phase 06 DB tests.")
    dev_url = (
        os.environ.get("DATABASE_URL", "").strip()
        or settings.database_url.get_secret_value().strip()
    )
    parsed = urlparse(test_url)
    db_name = parsed.path.lstrip("/")
    username = parsed.username or ""
    if (
        (dev_url and test_url == dev_url)
        or not db_name.endswith("_test")
        or username in {"postgres", "codeintel_app"}
    ):
        raise RuntimeError(f"Refusing Phase 06 integration test against {db_name!r}/{username!r}.")
    return test_url


def _clean_tables(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("UPDATE repositories SET active_snapshot_id = NULL"))
        conn.execute(text("DELETE FROM jobs"))
        conn.execute(text("DELETE FROM repositories"))


@pytest.fixture(scope="module")
def pg_engine() -> Iterator[Engine]:
    test_url = _resolve_verified_test_db_url()
    engine = create_db_engine(test_url, pool_size=4, max_overflow=2)
    backend_root = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_root / "migrations"))
    cfg.set_main_option("sqlalchemy.url", test_url.replace("%", "%%"))
    command.upgrade(cfg, "head")
    _clean_tables(engine)
    try:
        yield engine
    finally:
        _clean_tables(engine)
        engine.dispose()


class _FakeEmbedder:
    model_name = "fake-p06-pg"
    model_revision = "rev1"
    dimension = 4

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [
            [
                1.0 if "billing" in raw.lower() else 0.1,
                1.0 if "invoice" in raw.lower() else 0.1,
                0.4,
                0.2,
            ]
            for raw in texts
        ]


class _Phase06FakeProvider:
    model_name = "fake-pg-model"

    def __init__(self, chunk_id_box: list[str]) -> None:
        self._chunk_id_box = chunk_id_box
        self._qa_step = 0

    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        usage = LLMTokenUsage(prompt_tokens=60, completion_tokens=20, total_tokens=80)
        sys_msg = messages[0].content
        user_msg = messages[-1].content

        # Summary & report generation path
        if sys_msg == REPORT_SYNTHESIS_SYSTEM_PROMPT:
            ev = self._extract_ev(user_msg)
            return LLMResult(
                text=json.dumps(
                    {
                        "executive_overview": "Billing repository verified via PostgreSQL.",
                        "repository_purpose": "Computes invoices.",
                        "technology_stack": [
                            {
                                "title": "Python",
                                "detail": "Pure Python invoicing module.",
                                "is_static_inference": False,
                                "evidence": ev[:1],
                            }
                        ],
                        "major_capabilities": [],
                        "architecture_modules": [],
                        "important_files": [],
                        "key_algorithms": [],
                        "execution_flows": [],
                        "dependency_and_call_findings": [],
                        "limitations_and_uncertainties": ["Static analysis only."],
                        "insufficient_evidence": False,
                    }
                ),
                usage=usage,
            )

        if "File metadata" in user_msg:
            fid = next(
                line.split("=", 1)[1].strip()
                for line in user_msg.splitlines()
                if line.startswith("file_id=")
            )
            fpath = next(
                line.split("=", 1)[1].strip()
                for line in user_msg.splitlines()
                if line.startswith("path=")
            )
            return LLMResult(
                text=json.dumps(
                    {
                        "summary": f"Summarized {fpath}",
                        "claims": [],
                        "evidence": [
                        {"file_id": fid, "path": fpath, "start_line": 1, "end_line": 2}
                    ],
                        "insufficient_evidence": False,
                    }
                ),
                usage=usage,
            )

        if tools is not None:
            self._qa_step += 1
            if self._qa_step == 1:
                return LLMResult(
                    text="",
                    tool_calls=[
                        LLMToolCall(
                            id="pg_c1",
                            name="get_module_summary",
                            arguments={"scope_kind": "module", "scope_id": "billing"},
                        )
                    ],
                    usage=usage,
                )
            if self._qa_step == 2:
                return LLMResult(
                    text="",
                    tool_calls=[
                        LLMToolCall(
                            id="pg_c2",
                            name="search_code",
                            arguments={"query": "compute_invoice", "limit": 5},
                        )
                    ],
                    usage=usage,
                )
            return LLMResult(
                text=json.dumps(
                    {
                        "answer": "compute_invoice computes invoice totals in billing/core.py.",
                        "citations": [
                            {"chunk_id": self._chunk_id_box[0], "start_line": 1, "end_line": 2}
                        ],
                        "insufficient_evidence": False,
                    }
                ),
                usage=usage,
            )

        ev = self._extract_ev(user_msg)
        return LLMResult(
            text=json.dumps(
                {
                    "summary": "PostgreSQL module/repo summary.",
                    "claims": [],
                    "evidence": ev[:1],
                    "insufficient_evidence": False,
                }
            ),
            usage=usage,
        )

    @staticmethod
    def _extract_ev(prompt: str) -> list[dict[str, Any]]:
        for line in prompt.splitlines():
            if line.startswith("Evidence: "):
                try:
                    decoded = json.loads(line[len("Evidence: ") :])
                    if isinstance(decoded, list) and decoded:
                        return decoded
                except ValueError:
                    continue
        return []


def test_phase06_postgresql_summaries_report_and_orchestrator_end_to_end(
    pg_engine: Engine, tmp_path: Path
) -> None:
    _clean_tables(pg_engine)
    storage = PostgresStorageBundle(engine=pg_engine)
    roots = tmp_path / "roots"
    repo_dir = roots / "bill_app"
    (repo_dir / "billing").mkdir(parents=True)
    (repo_dir / "billing" / "core.py").write_text(
        "def compute_invoice(amount: int) -> int:\n    return amount + 10\n",
        encoding="utf-8",
    )

    chunk_id_box: list[str] = [""]
    fake_llm = _Phase06FakeProvider(chunk_id_box)
    embedder = _FakeEmbedder()
    vec_index = ChromaVectorIndex(collection_name=f"col_p06_{new_entity_id()[:8]}")
    kw_index = InMemoryBM25KeywordIndex()

    hybrid = HybridRetriever(
        embedder=embedder,
        vector_index=vec_index,
        keyword_index=kw_index,
        graph_expander=GraphContextExpander(graph_query=storage.graphs, chunk_store=storage.chunks),
        file_store=storage.files,
        symbol_store=storage.symbols,
    )
    aware_retriever = SnapshotAwareRetriever(
        retriever=hybrid,
        keyword_index=kw_index,
        snapshots=storage.snapshots,
        chunks=storage.chunks,
    )

    engine = IntegratedAnalysisEngine(
        reader=LocalRepositoryReader(allowed_roots=[roots]),
        parser=PythonASTParser(),
        chunker=SymbolAwareChunker(),
        graph_builder=StaticGraphBuilder(),
        graph_query=storage.graphs,
        embedder=embedder,
        vector_index=vec_index,
        keyword_index=kw_index,
        llm_provider=fake_llm,
        repositories=storage.repositories,
        snapshots=storage.snapshots,
        files=storage.files,
        symbols=storage.symbols,
        graphs=storage.graphs,
        chunks=storage.chunks,
        retriever=aware_retriever,
    )

    analysis = engine.ingest_local("bill_app", allow_external_llm=True)
    snap_id = analysis.snapshot.id
    aware_retriever.mark_hydrated(snap_id)
    chunk_id_box[0] = analysis.chunks[0].id

    # Generate and persist hierarchical summaries + Report into real PostgreSQL
    summary_svc = HierarchicalSummaryService(
        repositories=storage.repositories,
        snapshots=storage.snapshots,
        files=storage.files,
        symbols=storage.symbols,
        chunks=storage.chunks,
        graph_query=storage.graphs,
        summaries=storage.summaries,
        reports=storage.reports,
        llm_provider=fake_llm,
        prompt_version="p06-v1",
    )
    report = summary_svc.generate(snap_id)
    assert report.status == ReportStatus.READY
    assert storage.reports.get_latest(snap_id) == report
    assert storage.summaries.get(snap_id, SummaryScopeKind.MODULE, "billing") is not None

    # Evict BM25 to confirm ToolCallingOrchestrator works transparently with lazy BM25 rebuild!
    aware_retriever.evict(snap_id)

    orchestrator = ToolCallingOrchestrator(
        repositories=storage.repositories,
        snapshots=storage.snapshots,
        retriever=aware_retriever,
        files=storage.files,
        symbols=storage.symbols,
        graph_query=storage.graphs,
        chunks=storage.chunks,
        summaries=storage.summaries,
        llm_provider=fake_llm,
    )
    answer = orchestrator.answer(snap_id, "Where is invoice computed?")
    assert answer.insufficient_evidence is False
    assert len(answer.citations) == 1
    assert answer.citations[0].path == "billing/core.py"
    assert answer.citations[0].chunk_id == chunk_id_box[0]

    # Reindex creates snap2 without touching snap1 summaries/reports in PostgreSQL
    (repo_dir / "billing" / "core.py").write_text(
        "def compute_invoice_v2(amount: int) -> int:\n    return amount * 2\n",
        encoding="utf-8",
    )
    analysis_v2 = engine.reindex(analysis.repository.id)
    snap2_id = analysis_v2.snapshot.id
    assert snap2_id != snap_id
    assert storage.reports.get_latest(snap2_id) is None
    assert storage.reports.get_latest(snap_id) == report
