"""FastAPI routers and frozen HTTP API DTO schemas."""

from app.api.health import router as health_router
from app.api.schemas import API_V1_PREFIX

__all__ = ["API_V1_PREFIX", "health_router"]
