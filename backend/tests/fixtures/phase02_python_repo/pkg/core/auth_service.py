"""Core service module exercising decorators, async methods, inheritance, and calls."""

from __future__ import annotations

from ..shared.utils import normalize_name as norm


def trace_call(fn):
    """Simple pass-through decorator."""
    return fn


class BaseService:
    """Base service class."""

    def audit(self, label: str) -> str:
        return norm(label)


class AuthService(BaseService):
    """Auth service demonstrating methods, async methods, nested fn, and dynamic calls."""

    @trace_call
    def authenticate(self, username: str) -> bool:
        def _is_nonempty(val: str) -> bool:
            return len(val) > 0

        cleaned = norm(username)
        return _is_nonempty(cleaned) and self._check_format(cleaned)

    def _check_format(self, value: str) -> bool:
        return ":" not in value

    async def refresh_async(self, token: str) -> str:
        return norm(token)


def dispatch_dynamic(handlers: dict[str, object], key: str) -> object:
    """Dynamic call that must be marked unresolved rather than fabricated."""
    return handlers[key]()  # type: ignore[operator]
