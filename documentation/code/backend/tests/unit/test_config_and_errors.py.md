# `backend/tests/unit/test_config_and_errors.py`

## Purpose
Unit tests verifying `Settings` defaults, CSV list parsing, operational bounds, `AppError` HTTP/code mapping, and secret redaction across error envelopes and JSON logs.

## Test Cases
- `test_settings_defaults_match_approved_phase_00_decisions`
- `test_settings_csv_parsing_and_safe_summary`
- `test_settings_rejects_default_hits_exceeding_max_hits`
- `test_app_errors_map_to_frozen_status_and_envelope`
- `test_secret_redaction_in_envelopes_and_json_logs`
