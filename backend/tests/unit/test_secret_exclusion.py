"""
Purpose:
    Verify secret exclusion safeguards across .gitignore, .env.example, and test fixtures.

Coverage:
    - .gitignore excludes .env, .env.*, keys, .venv, node_modules, and chroma/data dirs.
    - backend/.env.example leaves GROQ_API_KEY empty and ALLOW_EXTERNAL_LLM=false.
    - No real API token patterns appear in backend/tests/fixtures/.

Prerequisites:
    - Python 3.12 virtual environment at backend/.venv.

Working Directory:
    c:/Users/nitin/Projects/CodebaseIntelligence/backend

Exact Commands:
    .venv\\Scripts\\python.exe -m pytest tests/unit/test_secret_exclusion.py -v

Expected Results:
    All tests pass with exit code 0.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[3]
BACKEND_DIR = ROOT_DIR / "backend"


def test_gitignore_excludes_sensitive_and_generated_paths() -> None:
    gitignore = (ROOT_DIR / ".gitignore").read_text(encoding="utf-8")
    for pattern in (".env", ".venv/", "node_modules/", "chroma/", "data/", "*.key"):
        assert pattern in gitignore


def test_env_example_has_empty_secret_and_llm_disabled() -> None:
    env_example = (BACKEND_DIR / ".env.example").read_text(encoding="utf-8")
    lines = dict(
        line.split("=", 1)
        for line in env_example.splitlines()
        if line.strip() and not line.strip().startswith("#") and "=" in line
    )
    assert lines["GROQ_API_KEY"] == ""
    assert lines["ALLOW_EXTERNAL_LLM"].lower() == "false"
    assert lines["EMBEDDING_MODEL"] == "BAAI/bge-small-en-v1.5"
    assert lines["EMBEDDING_DIMENSION"] == "384"
    assert lines["GROQ_MODEL"] == "openai/gpt-oss-120b"


def test_fixtures_contain_no_real_secret_tokens() -> None:
    token_pattern = re.compile(r"\b(?:gsk|sk|ghp)_[A-Za-z0-9]{16,}\b")
    fixtures_dir = BACKEND_DIR / "tests" / "fixtures"
    for path in fixtures_dir.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            content = path.read_text(encoding="utf-8")
            assert not token_pattern.search(content), f"Suspicious token pattern in {path}"
