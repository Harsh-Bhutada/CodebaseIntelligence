# `compose.yaml`

## Purpose
Optional Docker Compose specification providing a local PostgreSQL 16 service for Phase 05+ persistence development and integration testing.

## Configuration & Services
- Service `postgres`: `postgres:16-alpine`, container `codeintel-postgres`.
- Port binding: `127.0.0.1:${POSTGRES_PORT:-5432}:5432` (loopback-only exposure).
- Environment variables: `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` (defaulting to local dev-only placeholders, overridden via `backend/.env`).
- Volume: `codeintel_pgdata` for persistent local database storage across container restarts.
- Healthcheck: `pg_isready` polling every 5s.

## Design Rationale & Security
- Binds strictly to `127.0.0.1` instead of `0.0.0.0` so local development databases are never exposed on LAN interfaces.
- Unused in Phase 00; Docker and PostgreSQL are not prerequisites for Phase 00 verification.

## Interview Questions & Answers
1. **Why bind PostgreSQL to `127.0.0.1:5432` instead of `5432:5432`?**
   Docker's `5432:5432` binds `0.0.0.0` by default, exposing the database port to external network interfaces; `127.0.0.1` restricts access to the local machine.
