# `frontend/tests/App.test.tsx`

## Purpose
Vitest + React Testing Library test suite verifying DTO mapping, Phase 00 shell rendering, and `ErrorEnvelopeDTO` error parsing.

## Test Cases
- `maps snake_case HealthResponseDTO to camelCase HealthViewModel`
- `renders dependency readiness fetched from /api/v1/health`
- `parses standardized ErrorEnvelope responses into ApiClientError`
