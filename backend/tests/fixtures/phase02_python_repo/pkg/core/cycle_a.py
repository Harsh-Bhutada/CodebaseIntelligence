"""Cycle module A importing and calling cycle module B."""

from . import cycle_b


def ping_a(depth: int) -> int:
    if depth <= 0:
        return 0
    return cycle_b.pong_b(depth - 1)
