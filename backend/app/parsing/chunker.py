"""Baseline overlapping line chunker implementing the frozen Chunker protocol."""

from __future__ import annotations

import hashlib
import uuid

from app.contracts.models import Chunk, ParseResult, SourceFile
from app.core.errors import InvalidInputError

_CHUNK_UUID_NAMESPACE = uuid.UUID("7f3d589c-8b5d-4d8c-b41d-5b1f0906d011")


def _deterministic_chunk_id(
    snapshot_id: str,
    file_id: str,
    start_line: int,
    end_line: int,
    part_index: int,
) -> str:
    seed = f"{snapshot_id}:{file_id}:{start_line}:{end_line}:{part_index}"
    return str(uuid.uuid5(_CHUNK_UUID_NAMESPACE, seed))


def _hash_text(text: str) -> str:
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


class BaselineLineChunker:
    """Splits SourceFile content into overlapping line windows with bounded character length."""

    def __init__(
        self,
        *,
        chunk_lines: int = 80,
        overlap_lines: int = 20,
        max_chunk_chars: int = 1500,
    ) -> None:
        if chunk_lines <= 0:
            raise InvalidInputError("chunk_lines must be > 0.")
        if overlap_lines < 0 or overlap_lines >= chunk_lines:
            raise InvalidInputError("overlap_lines must satisfy 0 <= overlap_lines < chunk_lines.")
        if max_chunk_chars < 100:
            raise InvalidInputError("max_chunk_chars must be >= 100.")

        self._chunk_lines = chunk_lines
        self._overlap_lines = overlap_lines
        self._max_chunk_chars = max_chunk_chars

    def chunk(self, file: SourceFile, parse_result: ParseResult | None = None) -> list[Chunk]:
        """Produce bounded 1-based inclusive line chunks without silent embedder truncation."""
        _ = parse_result  # Ignored by Phase 01 line chunker; used by Phase 02 AST chunker.
        if not file.content or not file.content.strip():
            return []

        lines = file.content.splitlines()
        total_lines = len(lines)
        if total_lines == 0:
            return []

        chunks: list[Chunk] = []
        start_idx = 0

        while start_idx < total_lines:
            max_end_idx = min(start_idx + self._chunk_lines, total_lines)
            end_idx = self._fit_char_budget(lines, start_idx, max_end_idx)

            if end_idx == start_idx:
                # Single line exceeds max_chunk_chars: split into bounded slices on same line span.
                line_num = start_idx + 1
                long_line = lines[start_idx]
                if long_line.strip():
                    for part_idx, offset in enumerate(
                        range(0, len(long_line), self._max_chunk_chars)
                    ):
                        segment = long_line[offset : offset + self._max_chunk_chars]
                        if segment.strip():
                            chunks.append(
                                Chunk(
                                    id=_deterministic_chunk_id(
                                        file.snapshot_id, file.id, line_num, line_num, part_idx
                                    ),
                                    snapshot_id=file.snapshot_id,
                                    file_id=file.id,
                                    path=file.path,
                                    start_line=line_num,
                                    end_line=line_num,
                                    text=segment,
                                    symbol_id=None,
                                    content_hash=_hash_text(segment),
                                )
                            )
                start_idx += 1
                continue

            window_text = "\n".join(lines[start_idx:end_idx])
            start_line = start_idx + 1
            end_line = end_idx

            if window_text.strip():
                chunks.append(
                    Chunk(
                        id=_deterministic_chunk_id(
                            file.snapshot_id, file.id, start_line, end_line, 0
                        ),
                        snapshot_id=file.snapshot_id,
                        file_id=file.id,
                        path=file.path,
                        start_line=start_line,
                        end_line=end_line,
                        text=window_text,
                        symbol_id=None,
                        content_hash=_hash_text(window_text),
                    )
                )

            if end_idx >= total_lines:
                # Avoid redundant trailing chunks once the final line is already covered.
                break

            covered_lines = end_idx - start_idx
            step = max(1, covered_lines - min(self._overlap_lines, covered_lines - 1))
            start_idx += step

        return chunks

    def _fit_char_budget(self, lines: list[str], start_idx: int, max_end_idx: int) -> int:
        total_chars = 0
        end_idx = start_idx
        while end_idx < max_end_idx:
            addition = len(lines[end_idx]) + (1 if end_idx > start_idx else 0)
            if total_chars + addition > self._max_chunk_chars:
                break
            total_chars += addition
            end_idx += 1
        return end_idx
