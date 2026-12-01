# `backend/tests/unit/test_security_and_hardening_audit.py`

## Purpose
Behavioral Phase 10 security and release-hygiene tests covering local root boundary / symlink / secret-file exclusion (`LocalRepositoryReader`), public HTTPS-only GitHub ingestion + zip-slip archive rejection (`GitHubRepositoryReader`), global/per-repo consent gates + prompt-injection tag escaping + forged citation stripping (`BaselineRAGOrchestrator`, `ToolCallingOrchestrator`), fail-closed `Settings` defaults, secret redaction (`redact_secrets`), `.gitignore` protections, and `.env.example` template hygiene.
