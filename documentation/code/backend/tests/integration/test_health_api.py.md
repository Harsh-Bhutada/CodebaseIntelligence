# `backend/tests/integration/test_health_api.py`

## Purpose
FastAPI `TestClient` integration smoke tests for `/api/v1/health`, dependency probe overrides, secret non-disclosure, CORS headers, 404 error envelope formatting, and OpenAPI schema generation.

## Test Cases
- `test_health_defaults_report_not_configured_without_active_services`
- `test_health_configured_without_verified_probe_reports_unavailable_not_ready`
- `test_health_reports_ok_when_required_probes_verify_ready`
- `test_unknown_route_returns_standard_error_envelope_and_cors`
- `test_openapi_schema_generates_cleanly`
