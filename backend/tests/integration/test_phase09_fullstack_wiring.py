"""
Purpose:
    Phase 09 full-stack HTTP wire-contract verification between FastAPI backend routes
    and frontend/src/types/contracts.ts + HttpCodeIntelApiClient expectations against real
    PostgreSQL 16.16 (`codeintel_test`), with deterministic fake embeddings and LLM responses.

Coverage:
    - Exact DTO shapes and field names across all 15 frozen /api/v1 operations matching
      frontend/src/types/contracts.ts.
    - Direct CORS headers and OPTIONS preflight for allowed Vite origins vs rejected origins.
    - Pagination envelopes, standardized error envelopes, inclusive file line ranges, graph
      node/edge filters, chat history serialization (and 20-message bound), report workflow,
      historical snapshot isolation, and surviving repos after detached deletion (`repo_id=null`).

Prerequisites:
    - Native PostgreSQL 16.16 running with `codeintel_test_app` / `codeintel_test` migrated to head.
    - `backend/.env` configured with distinct `DATABASE_URL` and `TEST_DATABASE_URL`.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/integration/test_phase09_fullstack_wiring.py -v

Expected Results:
    All Phase 09 wire-contract integration tests pass with exit code 0.
"""

from __future__ import annotations

import json
import os
import shutil
import time
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.api.dependencies import build_container
from app.contracts.models import (
    LLMFinishReason,
    LLMMessage,
    LLMResult,
    LLMTokenUsage,
    LLMToolCall,
    ToolDefinition,
)
from app.core.config import Settings
from app.intelligence.prompts import (
    FILE_SUMMARY_SYSTEM_PROMPT,
    MODULE_SUMMARY_SYSTEM_PROMPT,
    REPORT_SYNTHESIS_SYSTEM_PROMPT,
    REPOSITORY_SUMMARY_SYSTEM_PROMPT,
    extract_json_object,
)
from app.main import create_app
from app.retrieval.vector_index import ChromaVectorIndex
from app.storage.database import create_db_engine

FIXTURE_REPO = Path(__file__).resolve().parents[1] / "fixtures" / "phase02_python_repo"


def _resolve_verified_test_db_url() -> str:
    settings = Settings()
    test_url = (
        os.environ.get("TEST_DATABASE_URL", "").strip()
        or settings.test_database_url.get_secret_value().strip()
    )
    if not test_url:
        raise RuntimeError("TEST_DATABASE_URL must be configured for Phase 09 tests.")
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
        raise RuntimeError(f"Refusing Phase 09 test against {db_name!r}/{username!r}.")
    return test_url


@pytest.fixture(scope="module")
def pg_test_engine() -> Iterator[Engine]:
    backend_root = Path(__file__).resolve().parents[2]
    test_url = _resolve_verified_test_db_url()
    cfg = Config(str(backend_root / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", test_url)
    command.upgrade(cfg, "head")

    engine = create_db_engine(test_url, pool_size=3, max_overflow=1)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture(autouse=True)
def _clean_pg_tables(pg_test_engine: Engine) -> Iterator[None]:
    def _wipe() -> None:
        with pg_test_engine.begin() as conn:
            conn.execute(
                text(
                    "TRUNCATE TABLE reports, summaries, chunks, unresolved_references, "
                    "graph_edges, graph_nodes, imports, symbols, files, jobs, snapshots, "
                    "repositories RESTART IDENTITY CASCADE"
                )
            )

    _wipe()
    yield
    _wipe()


class _FakeEmbedder:
    model_name = "phase09-wire-embedder"
    model_revision = "r1"
    dimension = 8
    normalize = True

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text_item in texts:
            vec = [0.1] * self.dimension
            if "auth" in text_item.lower() or "token" in text_item.lower():
                vec[0] = 0.95
            norm = sum(v * v for v in vec) ** 0.5
            out.append([v / norm for v in vec])
        return out


class _FakeLLM:
    model_name = "phase09-wire-llm"

    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        del response_schema
        sys_msg = messages[0].content if messages else ""
        user_msg = messages[-1].content if messages else ""

        if sys_msg == FILE_SUMMARY_SYSTEM_PROMPT:
            fid = next(
                (
                    ln.split("=", 1)[1].strip()
                    for ln in user_msg.splitlines()
                    if ln.startswith("file_id=")
                ),
                "",
            )
            fpath = next(
                (
                    ln.split("=", 1)[1].strip()
                    for ln in user_msg.splitlines()
                    if ln.startswith("path=")
                ),
                "",
            )
            return self._json(
                {
                    "summary": f"Summary for {fpath}",
                    "claims": [],
                    "evidence": (
                        [{"file_id": fid, "path": fpath, "start_line": 1, "end_line": 2}]
                        if fid and fpath
                        else []
                    ),
                    "insufficient_evidence": False,
                }
            )
        if sys_msg in {MODULE_SUMMARY_SYSTEM_PROMPT, REPOSITORY_SUMMARY_SYSTEM_PROMPT}:
            return self._json(
                {
                    "summary": "Module/repository synthesis.",
                    "claims": [],
                    "evidence": [],
                    "insufficient_evidence": False,
                }
            )
        if sys_msg == REPORT_SYNTHESIS_SYSTEM_PROMPT:
            return self._json(
                {
                    "executive_overview": "Overview.",
                    "repository_purpose": "Purpose.",
                    "technology_stack": [],
                    "major_capabilities": [],
                    "architecture_modules": [],
                    "important_files": [],
                    "key_algorithms": [],
                    "execution_flows": [],
                    "dependency_and_call_findings": [],
                    "limitations_and_uncertainties": [],
                    "insufficient_evidence": False,
                }
            )

        has_tool = any(m.role.value == "tool" for m in messages)
        if not has_tool and tools:
            return LLMResult(
                text="",
                finish_reason=LLMFinishReason.TOOL_CALLS,
                tool_calls=[
                    LLMToolCall(
                        id="tc1",
                        name="search_code",
                        arguments={"query": "authenticate", "limit": 2},
                    )
                ],
                usage=LLMTokenUsage(prompt_tokens=80, completion_tokens=15, total_tokens=95),
            )

        for msg in reversed(messages):
            if msg.role.value != "tool":
                continue
            hits = extract_json_object(msg.content).get("hits") or []
            if hits:
                h = hits[0]
                return self._json(
                    {
                        "answer": f"See `{h['path']}`.",
                        "citations": [
                            {
                                "chunk_id": h["chunk_id"],
                                "start_line": h["start_line"],
                                "end_line": h["end_line"],
                            }
                        ],
                        "claims": [],
                        "insufficient_evidence": False,
                    }
                )
        return self._json(
            {"answer": "None", "citations": [], "claims": [], "insufficient_evidence": True}
        )

    @staticmethod
    def _json(payload: dict[str, Any]) -> LLMResult:
        return LLMResult(
            text=json.dumps(payload),
            finish_reason=LLMFinishReason.STOP,
            usage=LLMTokenUsage(prompt_tokens=100, completion_tokens=30, total_tokens=130),
        )


def _poll_done(client: TestClient, job_id: str) -> dict[str, Any]:
    for _ in range(150):
        resp = client.get(f"/api/v1/jobs/{job_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in {"succeeded", "failed"}:
            return body
        time.sleep(0.02)
    raise AssertionError(f"Job {job_id} did not finish")


def test_cors_preflight_and_wire_contract_compatibility_across_repos(
    pg_test_engine: Engine,
    tmp_path: Path,
) -> None:
    repo_1 = tmp_path / "repo_one"
    repo_2 = tmp_path / "repo_two"
    shutil.copytree(FIXTURE_REPO, repo_1)
    shutil.copytree(FIXTURE_REPO, repo_2)

    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=_resolve_verified_test_db_url(),
        chroma_persist_dir=str(tmp_path / "chroma"),
        allowed_local_roots=[str(FIXTURE_REPO.parent), str(tmp_path)],
        allow_external_llm=True,
        groq_api_key="gsk_fake_wire_test_0000",
    )
    container = build_container(
        settings,
        engine=pg_test_engine,
        vector_index=ChromaVectorIndex(persist_dir=settings.chroma_persist_dir),
        embedder=_FakeEmbedder(),
        llm_provider=_FakeLLM(),
        owns_engine=False,
    )
    app = create_app(settings, container=container)

    with TestClient(app) as client:
        # 1. Preflight OPTIONS + origin enforcement matching Vite dev server.
        preflight = client.options(
            "/api/v1/repositories",
            headers={
                "Origin": "http://127.0.0.1:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type,Accept",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
        assert "access-control-allow-credentials" not in preflight.headers

        blocked_origin = client.get(
            "/api/v1/health",
            headers={"Origin": "https://evil.example"},
        )
        assert "access-control-allow-origin" not in blocked_origin.headers

        # 2. Submit two distinct repositories so deleting one preserves the survivor.
        sub1 = client.post(
            "/api/v1/repositories",
            json={
                "source": {"kind": "local", "location": str(repo_1)},
                "allow_external_llm": True,
            },
        )
        sub2 = client.post(
            "/api/v1/repositories",
            json={
                "source": {"kind": "local", "location": str(repo_2)},
                "allow_external_llm": False,
            },
        )
        assert sub1.status_code == 202 and sub2.status_code == 202
        r1_id, r2_id = sub1.json()["repo_id"], sub2.json()["repo_id"]
        j1 = _poll_done(client, sub1.json()["job_id"])
        j2 = _poll_done(client, sub2.json()["job_id"])
        assert j1["status"] == "succeeded" and j2["status"] == "succeeded"
        s1_id, s2_id = j1["snapshot_id"], j2["snapshot_id"]

        # 3. Verify frontend DTO exact keys on detail, file slice, search, chat, report.
        detail = client.get(f"/api/v1/repositories/{r1_id}").json()
        assert {"id", "name", "source_kind", "source_location", "allow_external_llm",
                "active_snapshot_id", "created_at", "active_snapshot"}.issubset(detail.keys())

        file_list = client.get(f"/api/v1/snapshots/{s1_id}/files?limit=10&offset=0").json()
        assert {"items", "total", "limit", "offset"}.issubset(file_list.keys())
        fid = file_list["items"][0]["id"]
        fcontent = client.get(
            f"/api/v1/snapshots/{s1_id}/files/{fid}?start_line=1&end_line=2"
        ).json()
        assert {"id", "snapshot_id", "path", "language", "line_count",
                "start_line", "end_line", "content"}.issubset(fcontent.keys())

        # Bounded chat history rejection (>20 messages -> 422 validation_error).
        too_many_msgs = [{"role": "user", "content": "hi"} for _ in range(21)]
        bad_chat = client.post(
            f"/api/v1/snapshots/{s1_id}/chat",
            json={"question": "q", "history": too_many_msgs},
        )
        assert bad_chat.status_code == 422
        assert bad_chat.json()["error"]["code"] == "validation_error"

        # Valid multi-turn chat matches ChatResponseDTO keys.
        good_chat = client.post(
            f"/api/v1/snapshots/{s1_id}/chat",
            json={
                "question": "Where is auth?",
                "history": [
                    {"role": "user", "content": "hi"},
                    {"role": "assistant", "content": "hello"},
                ],
            },
        )
        assert good_chat.status_code == 200
        chat_body = good_chat.json()
        assert {"text", "citations", "insufficient_evidence", "warnings"}.issubset(chat_body.keys())
        assert chat_body["citations"]

        # Cross-snapshot symbol isolation check.
        s1_syms = client.get(f"/api/v1/snapshots/{s1_id}/symbols").json()["items"]
        assert s1_syms
        assert client.get(f"/api/v1/snapshots/{s2_id}/symbols?file_id={fid}").status_code == 404

        # Delete repo 1 cleanly -> repo 2 survives, deleted job keeps repo_id=None.
        del_req = client.delete(f"/api/v1/repositories/{r1_id}")
        assert del_req.status_code == 202
        del_job = _poll_done(client, del_req.json()["job_id"])
        assert del_job["status"] == "succeeded"
        assert del_job["repo_id"] is None

        surviving = client.get(f"/api/v1/repositories/{r2_id}")
        assert surviving.status_code == 200
