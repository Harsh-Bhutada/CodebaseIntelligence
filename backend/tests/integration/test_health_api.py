"""
Purpose:
    Smoke-test the Phase 00 FastAPI application shell, /api/v1/health endpoint,
    conservative dependency readiness reporting, CORS headers, and standardized error envelopes.

Coverage:
    - GET /api/v1/health returns HTTP 200 with accurate conservative readiness states
      (not_configured/unavailable) without requiring active DB, Chroma, or Groq.
    - Injected readiness probes allow verifying status="ok" only when verified ready.
    - Unknown route returns standardized 404 {error: {code, message, details}}.
    - Response never leaks database credentials or Groq API keys.
    - OpenAPI schema generation succeeds at /api/v1/openapi.json.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv with fastapi and httpx installed.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/integration/test_health_api.py -v

Expected Results:
    All tests pass with exit code 0.
"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.api.schemas import DependencyState
from app.core.config import Settings
from app.main import create_app


def _make_test_settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, app_env="test", **overrides)  # type: ignore[arg-type]


def test_health_defaults_report_not_configured_without_active_services() -> None:
    app = create_app(_make_test_settings())
    client = TestClient(app)

    response = client.get("/api/v1/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "degraded"
    assert payload["dependencies"] == {
        "database": "not_configured",
        "vector_store": "unavailable",
        "llm_provider": "not_configured",
    }


def test_health_configured_without_verified_probe_reports_unavailable_not_ready() -> None:
    settings = _make_test_settings(
        database_url="postgresql+psycopg://user:SuperSecretDb@127.0.0.1:5432/db",
        groq_api_key="gsk_fake_test_value_999999",
        allow_external_llm=True,
    )
    app = create_app(settings)
    client = TestClient(app)

    response = client.get("/api/v1/health")
    assert response.status_code == 200
    serialized = json.dumps(response.json())
    assert "SuperSecretDb" not in serialized
    assert "gsk_fake_test_value_999999" not in serialized
    assert response.json()["dependencies"] == {
        "database": "unavailable",
        "vector_store": "unavailable",
        "llm_provider": "unavailable",
    }


def test_health_reports_ok_when_required_probes_verify_ready() -> None:
    app = create_app(_make_test_settings())
    app.state.database_probe = lambda _s: DependencyState.READY
    app.state.vector_store_probe = lambda _s: DependencyState.READY
    app.state.llm_provider_probe = lambda _s: DependencyState.NOT_CONFIGURED
    client = TestClient(app)

    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_unknown_route_returns_standard_error_envelope_and_cors() -> None:
    app = create_app(_make_test_settings())
    client = TestClient(app)

    response = client.get(
        "/api/v1/does-not-exist",
        headers={"Origin": "http://127.0.0.1:5173"},
    )
    assert response.status_code == 404
    body = response.json()
    assert set(body.keys()) == {"error"}
    assert body["error"]["code"] == "not_found"
    assert response.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"


def test_openapi_schema_generates_cleanly() -> None:
    app = create_app(_make_test_settings())
    client = TestClient(app)

    response = client.get("/api/v1/openapi.json")
    assert response.status_code == 200
    assert "/api/v1/health" in response.json()["paths"]
