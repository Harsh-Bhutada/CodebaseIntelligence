"""Minimal billing calculation module for multi-file retrieval tests."""

from __future__ import annotations


def calculate_invoice_total(subtotal_cents: int, tax_bps: int) -> int:
    """Compute integer cents total from subtotal and basis-points tax rate."""
    if subtotal_cents < 0 or tax_bps < 0:
        raise ValueError("Amounts must be non-negative.")
    tax_cents = (subtotal_cents * tax_bps) // 10_000
    return subtotal_cents + tax_cents
