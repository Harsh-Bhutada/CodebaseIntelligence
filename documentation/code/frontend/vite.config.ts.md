# `frontend/vite.config.ts`

## Purpose
Configures Vite dev server (`127.0.0.1:5173`, proxying `/api` to `http://127.0.0.1:8000`) and Vitest (`jsdom` environment with `tests/setup.ts`).

## Security & Rationale
- Loopback host binding (`127.0.0.1`) matches the backend CORS allowlist and single-user local security model.
