"""Cycle module B importing and calling cycle module A."""

from .cycle_a import ping_a


def pong_b(depth: int) -> int:
    if depth <= 0:
        return 1
    return ping_a(depth - 1)
