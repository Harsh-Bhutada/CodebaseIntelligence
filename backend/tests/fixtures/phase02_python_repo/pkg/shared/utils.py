"""Shared helper utilities for Phase 02 fixture."""

from __future__ import annotations

import json


def normalize_name(raw: str) -> str:
    """Trim and lowercase an identifier."""
    return raw.strip().lower()


def serialize_payload(data: dict[str, str]) -> str:
    """Serialize payload with stdlib json."""
    return json.dumps(data, sort_keys=True)
