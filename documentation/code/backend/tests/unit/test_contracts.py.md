# `backend/tests/unit/test_contracts.py`

## Purpose
Unit tests verifying frozen domain contract serialization, boundary validation, URL/path safety, API DTO bounds, and structural conformance for all 22 frozen protocols via `_FakeImplementation`.

## Test Cases
- `test_new_entity_id_and_domain_round_trip`
- `test_rejects_invalid_uuid_and_naive_datetime`
- `test_rejects_non_relative_or_traversal_paths`
- `test_rejects_invalid_line_spans`
- `test_repo_input_rejects_unsafe_github_urls`
- `test_repo_input_accepts_public_https_github_url`
- `test_api_dto_bounds_and_serialization`
- `test_all_frozen_protocols_are_runtime_checkable`
- `test_detached_deletion_job_contract_allows_nullable_repo_id`
