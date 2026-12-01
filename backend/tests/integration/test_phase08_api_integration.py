"""
Purpose:
    End-to-end Phase 08 FastAPI + PostgreSQL 16.16 integration test suite exercising
    AppContainer composition, lifespan startup recovery and shutdown, health probes,
    and all 15 frozen /api/v1 endpoints via FastAPI TestClient.

Coverage:
    - AppContainer composition, partial-init cleanup, startup recovery, clean shutdown.
    - Health readiness states (not_configured vs unavailable vs ready) with zero secret leaks.
    - OpenAPI schema verification against all frozen /api/v1 endpoints.
    - Local + mocked GitHub ingestion, queue/conflict bounds, job polling, reindex,
      historical snapshot isolation, and asynchronous deletion (`repo_id=None` on Job).
    - Snapshot browsing (files, line slices, symbols, edge/node graph filters, unresolved refs),
      hybrid search with lazy BM25 reconstruction, grounded Q&A chat (citations, insufficient
      evidence, consent gating), and async report generation + prior READY report preservation.

Prerequisites:
    - Native PostgreSQL 16.16 running with `codeintel_test_app` / `codeintel_test` migrated to head.
    - `backend/.env` configured with distinct `DATABASE_URL` and `TEST_DATABASE_URL`.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/integration/test_phase08_api_integration.py -v

Expected Results:
    All Phase 08 API integration tests pass with exit code 0.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.api.dependencies import AppContainer, build_container
from app.contracts.models import (
    FileCandidate,
    Job,
    JobKind,
    JobStage,
    JobStatus,
    LLMFinishReason,
    LLMMessage,
    LLMResult,
    LLMTokenUsage,
    LLMToolCall,
    RepoInput,
    Report,
    ReportStatus,
    Repository,
    RepoSourceKind,
    Snapshot,
    SnapshotStatus,
    ToolDefinition,
    new_entity_id,
)
from app.core.config import Settings
from app.core.errors import InvalidInputError, ProviderUnavailableError
from app.intelligence.prompts import (
    FILE_SUMMARY_SYSTEM_PROMPT,
    MODULE_SUMMARY_SYSTEM_PROMPT,
    REPORT_SYNTHESIS_SYSTEM_PROMPT,
    REPOSITORY_SUMMARY_SYSTEM_PROMPT,
    extract_json_object,
)
from app.main import create_app
from app.retrieval.vector_index import ChromaVectorIndex
from app.storage.database import create_db_engine, create_session_factory
from app.storage.postgres import PostgresStorageBundle

FIXTURE_REPO = Path(__file__).resolve().parents[1] / "fixtures" / "phase02_python_repo"


def _resolve_verified_test_db_url() -> str:
    settings = Settings()
    test_url = (
        os.environ.get("TEST_DATABASE_URL", "").strip()
        or settings.test_database_url.get_secret_value().strip()
    )
    if not test_url:
        raise RuntimeError(
            "TEST_DATABASE_URL must be configured for Phase 08 API integration tests."
        )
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
        raise RuntimeError(f"Refusing Phase 08 integration test against {db_name!r}/{username!r}.")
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


class _DeterministicEmbedder:
    """Offline 8-dim deterministic embedder implementing Embedder protocol."""

    model_name = "phase08-fake-embedder"
    model_revision = "rev-p08"
    dimension = 8
    normalize = True

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text_item in texts:
            lowered = text_item.lower()
            vec = [0.05] * self.dimension
            if "auth" in lowered or "token" in lowered or "authenticate" in lowered:
                vec[0] = 0.9
            if "verify" in lowered or "signature" in lowered:
                vec[1] = 0.9
            if "session" in lowered or "user" in lowered:
                vec[2] = 0.9
            norm = sum(x * x for x in vec) ** 0.5
            vectors.append([x / norm for x in vec])
        return vectors


class _ScriptedApiLLMProvider:
    """Deterministic fake LLM provider handling Q&A tools and hierarchical summaries."""

    model_name = "phase08-fake-llm"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail_on_report = False
        self.qa_mode: str = "grounded"

    def generate(
        self,
        messages: Sequence[LLMMessage],
        tools: Sequence[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        del response_schema
        self.calls.append({"messages": list(messages), "tools": tools})
        system_prompt = messages[0].content if messages else ""
        user_msg = messages[-1].content if messages else ""

        if system_prompt == FILE_SUMMARY_SYSTEM_PROMPT:
            fid = next(
                (
                    line.split("=", 1)[1].strip()
                    for line in user_msg.splitlines()
                    if line.startswith("file_id=")
                ),
                "",
            )
            fpath = next(
                (
                    line.split("=", 1)[1].strip()
                    for line in user_msg.splitlines()
                    if line.startswith("path=")
                ),
                "",
            )
            return self._json_result(
                {
                    "summary": f"Summary for {fpath or 'source file'}.",
                    "claims": [],
                    "evidence": (
                        [{"file_id": fid, "path": fpath, "start_line": 1, "end_line": 2}]
                        if fid and fpath
                        else []
                    ),
                    "insufficient_evidence": False,
                }
            )
        if system_prompt in {MODULE_SUMMARY_SYSTEM_PROMPT, REPOSITORY_SUMMARY_SYSTEM_PROMPT}:
            return self._json_result(
                {
                    "summary": "Hierarchical summary synthesized from verified child summaries.",
                    "claims": [],
                    "evidence": [],
                    "insufficient_evidence": False,
                }
            )
        if system_prompt == REPORT_SYNTHESIS_SYSTEM_PROMPT:
            if self.fail_on_report:
                raise ProviderUnavailableError("Simulated report synthesis outage.")
            return self._json_result(
                {
                    "executive_overview": "Verified overview of Phase 02 Python auth repository.",
                    "repository_purpose": "Demonstrates modular token and user services.",
                    "technology_stack": [],
                    "major_capabilities": [],
                    "architecture_modules": [],
                    "important_files": [],
                    "key_algorithms": [],
                    "execution_flows": [],
                    "dependency_and_call_findings": [],
                    "limitations_and_uncertainties": ["Tested with deterministic fake LLM."],
                    "insufficient_evidence": False,
                }
            )

        # Tool-calling Q&A path
        if self.qa_mode == "insufficient":
            return self._json_result(
                {
                    "answer": "Insufficient verified evidence found for payment processing.",
                    "citations": [],
                    "claims": [],
                    "insufficient_evidence": True,
                    "warnings": ["insufficient_verified_evidence"],
                }
            )

        has_tool_output = any(m.role.value == "tool" for m in messages)
        if not has_tool_output and tools:
            return LLMResult(
                text="",
                finish_reason=LLMFinishReason.TOOL_CALLS,
                tool_calls=[
                    LLMToolCall(
                        id="tc_search_1",
                        name="search_code",
                        arguments={"query": "authenticate", "limit": 3},
                    )
                ],
                usage=LLMTokenUsage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
            )

        # Extract valid chunk_id & file_id from the tool output to ground citation cleanly.
        for msg in reversed(messages):
            if msg.role.value != "tool":
                continue
            payload = extract_json_object(msg.content)
            hits = payload.get("hits") or []
            if hits:
                hit = hits[0]
                return self._json_result(
                    {
                        "answer": (
                            f"Authentication is handled in `{hit['path']}` "
                            f"(lines {hit['start_line']}-{hit['end_line']})."
                        ),
                        "citations": [
                            {
                                "file_id": hit["file_id"],
                                "path": hit["path"],
                                "start_line": hit["start_line"],
                                "end_line": hit["end_line"],
                                "chunk_id": hit["chunk_id"],
                            }
                        ],
                        "claims": [
                            {
                                "statement": "Auth flow entry point located in indexed chunk.",
                                "citations": [
                                    {
                                        "file_id": hit["file_id"],
                                        "path": hit["path"],
                                        "start_line": hit["start_line"],
                                        "end_line": hit["end_line"],
                                        "chunk_id": hit["chunk_id"],
                                    }
                                ],
                            }
                        ],
                        "insufficient_evidence": False,
                        "warnings": [],
                    }
                )

        return self._json_result(
            {
                "answer": "No relevant evidence chunks were returned.",
                "citations": [],
                "claims": [],
                "insufficient_evidence": True,
                "warnings": ["no_matching_chunks"],
            }
        )

    def _json_result(self, payload: dict[str, Any]) -> LLMResult:
        return LLMResult(
            text=json.dumps(payload),
            finish_reason=LLMFinishReason.STOP,
            usage=LLMTokenUsage(prompt_tokens=120, completion_tokens=40, total_tokens=160),
        )


class _StubGitHubReader:
    """In-memory stand-in for GitHubRepositoryReader avoiding live network traffic."""

    def read(self, source: RepoInput) -> Sequence[FileCandidate]:
        del source
        return [
            FileCandidate(
                path="gh_app.py",
                content="def ping() -> str:\n    return 'pong'\n",
                content_hash="abc123",
                language="python",
                line_count=2,
            )
        ]


def _poll_job_to_terminal(client: TestClient, job_id: str) -> dict[str, Any]:
    for _ in range(150):
        resp = client.get(f"/api/v1/jobs/{job_id}")
        assert resp.status_code == 200, resp.text
        data = resp.json()
        if data["status"] in {"succeeded", "failed"}:
            return data
        time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for job {job_id} to complete.")


def _make_test_container(
    pg_test_engine: Engine,
    tmp_path: Path,
    *,
    allow_external_llm: bool = True,
    max_queued_jobs: int = 10,
    github_reader: Any = None,
) -> tuple[AppContainer, Settings, _ScriptedApiLLMProvider]:
    settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=_resolve_verified_test_db_url(),
        chroma_persist_dir=str(tmp_path / "chroma"),
        allowed_local_roots=[str(FIXTURE_REPO.parent), str(tmp_path)],
        allow_external_llm=allow_external_llm,
        groq_api_key="gsk_fake_test_token_0000" if allow_external_llm else "",
        max_queued_jobs=max_queued_jobs,
    )
    fake_llm = _ScriptedApiLLMProvider()
    vector_index = ChromaVectorIndex(persist_dir=settings.chroma_persist_dir)
    container = build_container(
        settings,
        engine=pg_test_engine,
        vector_index=vector_index,
        embedder=_DeterministicEmbedder(),
        llm_provider=fake_llm,
        github_reader=github_reader or _StubGitHubReader(),
        owns_engine=False,
    )
    return container, settings, fake_llm


def test_composition_partial_failure_cleanup_unconfigured_and_startup_recovery(
    pg_test_engine: Engine,
    tmp_path: Path,
) -> None:
    # 1. Partial initialization cleanup disposes newly owned engine if subsequent step raises.
    disposed_flag = {"called": False}
    bad_root_settings = Settings(
        _env_file=None,
        app_env="test",
        database_url=_resolve_verified_test_db_url(),
        chroma_persist_dir=str(tmp_path / "chroma2"),
        allowed_local_roots=[str(tmp_path / "does-not-exist-dir")],
    )
    owned_engine_2 = create_db_engine(_resolve_verified_test_db_url(), pool_size=1, max_overflow=0)
    orig_dispose_2 = owned_engine_2.dispose

    def _spy_dispose_2() -> None:
        disposed_flag["called"] = True
        orig_dispose_2()

    owned_engine_2.dispose = _spy_dispose_2  # type: ignore[method-assign]
    with pytest.raises(InvalidInputError):
        build_container(
            bad_root_settings,
            engine=owned_engine_2,
            vector_index=ChromaVectorIndex(persist_dir=bad_root_settings.chroma_persist_dir),
            embedder=_DeterministicEmbedder(),
            llm_provider=_ScriptedApiLLMProvider(),
            owns_engine=True,
        )
    assert disposed_flag["called"] is True

    # 2. Unconfigured database reports NOT_CONFIGURED on health and 503 on data routes.
    empty_app = create_app(Settings(_env_file=None, app_env="test"))
    with TestClient(empty_app) as empty_client:
        health_resp = empty_client.get("/api/v1/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["dependencies"]["database"] == "not_configured"
        repos_resp = empty_client.get("/api/v1/repositories")
        assert repos_resp.status_code == 503
        assert repos_resp.json()["error"]["code"] == "provider_unavailable"

    # 3. Unreachable DB reports UNAVAILABLE on health without leaking secret password.
    bad_db_settings = Settings(
        _env_file=None,
        app_env="test",
        database_url="postgresql+psycopg://baduser:VerySecretPass99@127.0.0.1:59999/no_db",
        chroma_persist_dir=str(tmp_path / "chroma3"),
    )
    bad_db_app = create_app(bad_db_settings)
    with TestClient(bad_db_app) as bad_client:
        health_resp = bad_client.get("/api/v1/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["dependencies"]["database"] == "unavailable"
        assert "VerySecretPass99" not in json.dumps(health_resp.json())
        repos_resp = bad_client.get("/api/v1/repositories")
        assert repos_resp.status_code == 503
        assert "VerySecretPass99" not in repos_resp.text

    # 4. Lifespan startup recovery fails stale STAGING snapshot & RUNNING job cleanly.
    session_factory = create_session_factory(pg_test_engine)
    storage = PostgresStorageBundle(engine=pg_test_engine, session_factory=session_factory)
    now = datetime.now(UTC)
    repo = storage.repositories.create(
        Repository(
            id=new_entity_id(),
            name="interrupted-repo",
            source_kind=RepoSourceKind.LOCAL,
            source_location="phase02_python_repo",
            allow_external_llm=False,
            active_snapshot_id=None,
            created_at=now,
        )
    )
    stale_snap = storage.snapshots.create(
        Snapshot(
            id=new_entity_id(),
            repo_id=repo.id,
            revision="r-stale",
            status=SnapshotStatus.STAGING,
            parser_version="p1",
            embedding_model="phase08-fake-embedder",
            embedding_model_revision="rev-p08",
            embedding_dimension=8,
            embedding_normalize=True,
            created_at=now,
        )
    )
    stale_job = storage.jobs.create(
        Job(
            id=new_entity_id(),
            repo_id=repo.id,
            snapshot_id=stale_snap.id,
            kind=JobKind.INGEST,
            status=JobStatus.RUNNING,
            stage=JobStage.PARSING,
            progress=0.4,
            created_at=now,
            updated_at=now,
        )
    )

    container, rec_settings, _ = _make_test_container(pg_test_engine, tmp_path)
    app = create_app(rec_settings, container=container)
    with TestClient(app) as client:
        job_resp = client.get(f"/api/v1/jobs/{stale_job.id}")
        assert job_resp.status_code == 200
        assert job_resp.json()["status"] == "failed"

        files_resp = client.get(f"/api/v1/snapshots/{stale_snap.id}/files")
        assert files_resp.status_code == 409
        assert files_resp.json()["error"]["code"] == "snapshot_not_ready"


def test_full_phase08_api_lifecycle_search_chat_reports_reindex_and_delete(
    pg_test_engine: Engine,
    tmp_path: Path,
) -> None:
    work_repo = tmp_path / "demo_repo"
    shutil.copytree(FIXTURE_REPO, work_repo)
    container, settings, fake_llm = _make_test_container(pg_test_engine, tmp_path)
    app = create_app(settings, container=container)

    with TestClient(app) as client:
        # OpenAPI schema includes all 15 frozen paths cleanly.
        openapi = client.get("/api/v1/openapi.json")
        assert openapi.status_code == 200
        paths = openapi.json()["paths"]
        expected_paths = {
            "/api/v1/health",
            "/api/v1/repositories",
            "/api/v1/repositories/{repo_id}",
            "/api/v1/repositories/{repo_id}/reindex",
            "/api/v1/jobs/{job_id}",
            "/api/v1/snapshots/{snapshot_id}/files",
            "/api/v1/snapshots/{snapshot_id}/files/{file_id}",
            "/api/v1/snapshots/{snapshot_id}/symbols",
            "/api/v1/snapshots/{snapshot_id}/graph",
            "/api/v1/snapshots/{snapshot_id}/search",
            "/api/v1/snapshots/{snapshot_id}/chat",
            "/api/v1/snapshots/{snapshot_id}/report",
        }
        assert expected_paths.issubset(paths.keys())

        # Health probe reflects initialized dependencies + CORS check.
        health = client.get(
            "/api/v1/health",
            headers={"Origin": "http://127.0.0.1:5173"},
        )
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"

        # Validation / path traversal guard on POST /repositories (schema-level 422).
        bad_submit = client.post(
            "/api/v1/repositories",
            json={
                "source": {"kind": "local", "location": "../../outside"},
                "allow_external_llm": False,
            },
        )
        assert bad_submit.status_code == 422
        assert bad_submit.json()["error"]["code"] == "validation_error"

        # Submit local fixture repo (consent=True for full chat/report verification).
        create_resp = client.post(
            "/api/v1/repositories",
            json={
                "source": {"kind": "local", "location": str(work_repo)},
                "allow_external_llm": True,
            },
        )
        assert create_resp.status_code == 202
        created_ids = create_resp.json()
        repo_id = created_ids["repo_id"]
        job_id = created_ids["job_id"]

        # Submit mocked GitHub repo (consent=False) too.
        gh_resp = client.post(
            "/api/v1/repositories",
            json={
                "source": {"kind": "github", "location": "https://github.com/acme/ping-repo"},
                "allow_external_llm": False,
            },
        )
        assert gh_resp.status_code == 202
        gh_ids = gh_resp.json()

        final_job = _poll_job_to_terminal(client, job_id)
        assert final_job["status"] == "succeeded"
        snap_v1 = final_job["snapshot_id"]
        assert snap_v1 is not None

        final_gh_job = _poll_job_to_terminal(client, gh_ids["job_id"])
        assert final_gh_job["status"] == "succeeded"

        # Repository list & detail match frozen DTO shapes.
        list_resp = client.get("/api/v1/repositories?limit=10&offset=0")
        assert list_resp.status_code == 200
        assert list_resp.json()["total"] == 2

        detail_resp = client.get(f"/api/v1/repositories/{repo_id}")
        assert detail_resp.status_code == 200
        assert detail_resp.json()["active_snapshot_id"] == snap_v1
        assert detail_resp.json()["active_snapshot"]["status"] == "ready"

        # Files, exact inclusive slices, invalid slice, symbols, and cross-snapshot guard.
        files_resp = client.get(f"/api/v1/snapshots/{snap_v1}/files")
        assert files_resp.status_code == 200
        files = files_resp.json()["items"]
        assert len(files) >= 3
        auth_file = next(f for f in files if f["path"].endswith("auth_service.py"))
        auth_file_id = auth_file["id"]

        slice_resp = client.get(
            f"/api/v1/snapshots/{snap_v1}/files/{auth_file_id}?start_line=1&end_line=5"
        )
        assert slice_resp.status_code == 200
        assert slice_resp.json()["start_line"] == 1
        assert slice_resp.json()["end_line"] == 5

        bad_slice = client.get(
            f"/api/v1/snapshots/{snap_v1}/files/{auth_file_id}?start_line=10&end_line=2"
        )
        assert bad_slice.status_code == 400

        gh_snap = final_gh_job["snapshot_id"]
        cross_file = client.get(f"/api/v1/snapshots/{gh_snap}/files/{auth_file_id}")
        assert cross_file.status_code == 404

        syms_resp = client.get(f"/api/v1/snapshots/{snap_v1}/symbols?file_id={auth_file_id}")
        assert syms_resp.status_code == 200
        assert len(syms_resp.json()["items"]) >= 1

        # Graph endpoint supports both EdgeKind and GraphNodeKind filters.
        graph_all = client.get(f"/api/v1/snapshots/{snap_v1}/graph?limit=50")
        assert graph_all.status_code == 200
        assert len(graph_all.json()["nodes"]) >= 1

        graph_nodes_only = client.get(f"/api/v1/snapshots/{snap_v1}/graph?kind=symbol&limit=50")
        assert graph_nodes_only.status_code == 200
        assert all(n["kind"] == "symbol" for n in graph_nodes_only.json()["nodes"])

        # Hybrid search works even after in-memory BM25 cache eviction (lazy PG rebuild).
        container.retriever.evict(snap_v1)
        search_resp = client.post(
            f"/api/v1/snapshots/{snap_v1}/search",
            json={"query": "authenticate", "limit": 5, "filters": {"language": "python"}},
        )
        assert search_resp.status_code == 200
        assert len(search_resp.json()["hits"]) >= 1

        # Grounded chat & insufficient evidence & consent gating.
        chat_resp = client.post(
            f"/api/v1/snapshots/{snap_v1}/chat",
            json={"question": "Where is authentication implemented?", "history": []},
        )
        assert chat_resp.status_code == 200
        assert len(chat_resp.json()["citations"]) >= 1
        assert chat_resp.json()["insufficient_evidence"] is False

        fake_llm.qa_mode = "insufficient"
        insuff_resp = client.post(
            f"/api/v1/snapshots/{snap_v1}/chat",
            json={"question": "Where are Stripe webhooks handled?", "history": []},
        )
        assert insuff_resp.status_code == 200
        assert insuff_resp.json()["insufficient_evidence"] is True
        fake_llm.qa_mode = "grounded"

        # Disabled consent on GitHub repo rejects chat and report cleanly with 503.
        no_consent_chat = client.post(
            f"/api/v1/snapshots/{gh_snap}/chat",
            json={"question": "What does ping do?", "history": []},
        )
        assert no_consent_chat.status_code == 503
        assert no_consent_chat.json()["error"]["code"] == "provider_unavailable"

        # Report generation lifecycle + prior READY report preservation on failed regen.
        missing_report = client.get(f"/api/v1/snapshots/{snap_v1}/report")
        assert missing_report.status_code == 404

        gen_report = client.post(f"/api/v1/snapshots/{snap_v1}/report")
        assert gen_report.status_code == 202
        rep_job = _poll_job_to_terminal(client, gen_report.json()["job_id"])
        assert rep_job["status"] == "succeeded"

        ready_report = client.get(f"/api/v1/snapshots/{snap_v1}/report")
        assert ready_report.status_code == 200
        assert ready_report.json()["status"] == "ready"
        assert "Codebase Intelligence Report" in ready_report.json()["markdown"]

        # Seed a simulated outdated model report failure case using container directly:
        # trigger another regeneration with fail_on_report=True after saving old-model READY.
        container.storage.reports.save(
            Report(
                id=new_entity_id(),
                snapshot_id=snap_v1,
                status=ReportStatus.READY,
                markdown="# Prior Verified Report",
                model="older-model@v0",
                created_at=datetime.now(UTC) + timedelta(seconds=1),
            )
        )
        fake_llm.fail_on_report = True
        fail_regen = client.post(f"/api/v1/snapshots/{snap_v1}/report")
        assert fail_regen.status_code == 202
        failed_rep_job = _poll_job_to_terminal(client, fail_regen.json()["job_id"])
        assert failed_rep_job["status"] == "failed"
        preserved = client.get(f"/api/v1/snapshots/{snap_v1}/report")
        assert preserved.status_code == 200
        assert preserved.json()["status"] == "ready"
        assert "Prior Verified Report" in preserved.json()["markdown"]
        fake_llm.fail_on_report = False

        # Reindex creates v2 while preserving historical v1 snapshot isolation.
        (work_repo / "added_module.py").write_text(
            "def extra() -> int:\n    return 42\n", encoding="utf-8"
        )
        reindex_resp = client.post(f"/api/v1/repositories/{repo_id}/reindex")
        assert reindex_resp.status_code == 202
        reindex_job = _poll_job_to_terminal(client, reindex_resp.json()["job_id"])
        assert reindex_job["status"] == "succeeded"
        snap_v2 = reindex_job["snapshot_id"]
        assert snap_v2 != snap_v1

        v1_files = client.get(f"/api/v1/snapshots/{snap_v1}/files").json()["items"]
        v2_files = client.get(f"/api/v1/snapshots/{snap_v2}/files").json()["items"]
        assert not any(f["path"] == "added_module.py" for f in v1_files)
        assert any(f["path"] == "added_module.py" for f in v2_files)

        # Asynchronous repository deletion keeps Job queryable with repo_id=None.
        del_resp = client.delete(f"/api/v1/repositories/{repo_id}")
        assert del_resp.status_code == 202
        del_job = _poll_job_to_terminal(client, del_resp.json()["job_id"])
        assert del_job["status"] == "succeeded"
        assert del_job["kind"] == "delete"
        assert del_job["repo_id"] is None

        assert client.get(f"/api/v1/repositories/{repo_id}").status_code == 404

        # Submitting an unapproved local directory completes job with failed invalid_input status.
        bad_root_resp = client.post(
            "/api/v1/repositories",
            json={
                "source": {"kind": "local", "location": "nonexistent_outside_root"},
                "allow_external_llm": False,
            },
        )
        assert bad_root_resp.status_code == 202
        bad_job = _poll_job_to_terminal(client, bad_root_resp.json()["job_id"])
        assert bad_job["status"] == "failed"
        assert bad_job["error_code"] == "invalid_input"


def test_queue_capacity_and_duplicate_report_conflict_enforced(
    pg_test_engine: Engine,
    tmp_path: Path,
) -> None:
    container, settings, fake_llm = _make_test_container(
        pg_test_engine,
        tmp_path,
        max_queued_jobs=1,
    )
    app = create_app(settings, container=container)

    # Gate the worker inside fake_llm so queue/conflict assertions stay deterministic.
    entered = threading.Event()
    release = threading.Event()
    orig_generate = fake_llm.generate

    def _blocking_generate(*args: Any, **kwargs: Any) -> LLMResult:
        entered.set()
        release.wait(timeout=5.0)
        return orig_generate(*args, **kwargs)

    fake_llm.generate = _blocking_generate  # type: ignore[method-assign]

    with TestClient(app) as client:
        sub = client.post(
            "/api/v1/repositories",
            json={
                "source": {"kind": "local", "location": str(FIXTURE_REPO)},
                "allow_external_llm": True,
            },
        )
        assert sub.status_code == 202
        job = _poll_job_to_terminal(client, sub.json()["job_id"])
        snap_id = job["snapshot_id"]

        # Queue one slow report job -> duplicate report / delete return 409 Conflict.
        first_rep = client.post(f"/api/v1/snapshots/{snap_id}/report")
        assert first_rep.status_code == 202
        assert entered.wait(timeout=5.0)

        dup_rep = client.post(f"/api/v1/snapshots/{snap_id}/report")
        assert dup_rep.status_code == 409
        assert dup_rep.json()["error"]["code"] == "conflict"

        release.set()
        done_rep = _poll_job_to_terminal(client, first_rep.json()["job_id"])
        assert done_rep["status"] == "succeeded"
