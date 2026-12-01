"""Repository ingestion adapters and shared filtering helpers (Phases 01 and 05)."""

from app.ingestion.common import (
    DEFAULT_ALLOWED_EXTENSIONS,
    EXCLUDED_DIRS,
    EXCLUDED_SECRET_PATTERNS,
    LANGUAGE_BY_EXT,
)
from app.ingestion.github import (
    GitHubRepoCoordinates,
    GitHubRepositoryReader,
    parse_public_github_url,
)
from app.ingestion.local import LocalRepositoryReader

__all__ = [
    "DEFAULT_ALLOWED_EXTENSIONS",
    "EXCLUDED_DIRS",
    "EXCLUDED_SECRET_PATTERNS",
    "GitHubRepoCoordinates",
    "GitHubRepositoryReader",
    "LANGUAGE_BY_EXT",
    "LocalRepositoryReader",
    "parse_public_github_url",
]
