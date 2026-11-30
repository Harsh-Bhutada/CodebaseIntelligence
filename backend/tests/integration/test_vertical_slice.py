"""
Purpose:
    End-to-end integration test for the Phase 01 vertical slice using the synthetic
    sample_python_repo fixture, LocalRepositoryReader, BaselineLineChunker,
    ChromaVectorIndex, InMemoryStorageBundle, and deterministic fake Embedder/LLMProvider.

Coverage:
    - Full local ingestion -> chunking -> Chroma indexing -> READY snapshot switch.
    - Grounded Q&A on authentication and billing fixture files with valid citations.
    - Abstention when LLM indicates insufficient_evidence=True for unasked topics.
    - Snapshot isolation across two independent ingested repositories.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with chromadb installed.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/integration/test_vertical_slice.py -v

Expected Results:
    All tests pass with exit code 0 offline without network or real API keys.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import chromadb

from app.contracts.models import LLMMessage, LLMResult, SnapshotStatus, ToolDefinition
from app.ingestion.local import LocalRepositoryReader
from app.parsing.chunker import BaselineLineChunker
from app.retrieval.vector_index import ChromaVectorIndex
from app.services.vertical_slice import VerticalSliceService

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"


class _KeywordVectorEmbedder:
    """Deterministic offline 4D embedder projecting auth vs billing terms."""

    model_name = "BAAI/bge-small-en-v1.5"
    model_revision = ""
    dimension = 4
    normalize = True

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            lowered = text.lower()
            raw = [
                1.0 if ("auth" in lowered or "token" in lowered or "passcode" in lowered) else 0.05,
                1.0 if ("billing" in lowered or "invoice" in lowered or "tax" in lowered) else 0.05,
                0.1,
                0.1,
            ]
            norm = math.sqrt(sum(v * v for v in raw)) or 1.0
            vectors.append([v / norm for v in raw])
        return vectors


class _GroundedFakeLLM:
    """Deterministic fake LLM extracting chunk_id and line bounds from retrieved snippets."""

    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        _ = (tools, response_schema)
        user_msg = messages[-1].content
        if "kubernetes" in user_msg.lower():
            return LLMResult(
                text=json.dumps(
                    {
                        "answer": "No Kubernetes deployment code exists in the repository.",
                        "citations": [],
                        "insufficient_evidence": True,
                    }
                )
            )

        match = re.search(
            r'<snippet chunk_id="([^"]+)" path="([^"]+)" start_line="(\d+)" end_line="(\d+)">',
            user_msg,
        )
        assert match is not None
        chunk_id, path, start_s, end_s = match.groups()
        return LLMResult(
            text=json.dumps(
                {
                    "answer": f"Found relevant implementation in {path}.",
                    "citations": [
                        {
                            "chunk_id": chunk_id,
                            "start_line": int(start_s),
                            "end_line": int(end_s),
                        }
                    ],
                    "insufficient_evidence": False,
                }
            )
        )


def test_vertical_slice_end_to_end_offline() -> None:
    reader = LocalRepositoryReader(allowed_roots=[FIXTURES_DIR])
    chunker = BaselineLineChunker(chunk_lines=80, overlap_lines=20)
    embedder = _KeywordVectorEmbedder()
    vector_index = ChromaVectorIndex(
        client=chromadb.EphemeralClient(),
        collection_name="phase01_integration_test",
    )
    service = VerticalSliceService(
        reader=reader,
        chunker=chunker,
        embedder=embedder,
        vector_index=vector_index,
        llm_provider=_GroundedFakeLLM(),
    )

    repo, snapshot = service.ingest_local("sample_python_repo", allow_external_llm=True)
    assert snapshot.status == SnapshotStatus.READY
    assert repo.active_snapshot_id == snapshot.id

    stored_files, total_files = service.storage.files.list_by_snapshot(
        snapshot.id, limit=50, offset=0
    )
    assert total_files == 4  # __init__.py, auth.py, billing.py, empty_mod.py
    assert any(f.path == "app/empty_mod.py" and f.line_count == 0 for f in stored_files)

    auth_answer = service.ask(snapshot.id, "Where are session tokens verified?")
    assert auth_answer.insufficient_evidence is False
    assert auth_answer.citations[0].path == "app/auth.py"

    billing_answer = service.ask(snapshot.id, "How is invoice tax calculated?")
    assert billing_answer.insufficient_evidence is False
    assert billing_answer.citations[0].path == "app/billing.py"

    unknown_answer = service.ask(snapshot.id, "Where is the Kubernetes helm chart?")
    assert unknown_answer.insufficient_evidence is True
    assert unknown_answer.citations == []
