# `backend/tests/unit/test_secret_exclusion.py`

## Purpose
Verifies `.gitignore` rules, `backend/.env.example` safe defaults, and absence of secret token patterns in `backend/tests/fixtures/`.

## Test Cases
- `test_gitignore_excludes_sensitive_and_generated_paths`
- `test_env_example_has_empty_secret_and_llm_disabled`
- `test_fixtures_contain_no_real_secret_tokens`
