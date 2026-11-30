"""AST symbol-aware chunker implementing the frozen Chunker protocol."""

from __future__ import annotations

import hashlib
import uuid

from app.contracts.models import Chunk, EntityId, ParseResult, SourceFile, Symbol, SymbolKind
from app.core.errors import InvalidInputError
from app.parsing.chunker import BaselineLineChunker

_SYMBOL_CHUNK_NAMESPACE = uuid.UUID("a29b4d12-3049-47d6-9c24-2c138e046010")


def _chunk_id(
    snapshot_id: str,
    file_id: str,
    start_line: int,
    end_line: int,
    symbol_id: str | None,
    part_index: int,
) -> str:
    seed = f"{snapshot_id}:{file_id}:{start_line}:{end_line}:{symbol_id or ''}:{part_index}"
    return str(uuid.uuid5(_SYMBOL_CHUNK_NAMESPACE, seed))


def _hash_text(text: str) -> str:
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


class SymbolAwareChunker:
    """Produces symbol-aligned chunks plus uncovered top-level spans with safe size bounds."""

    def __init__(
        self,
        *,
        max_chunk_lines: int = 80,
        overlap_lines: int = 20,
        max_chunk_chars: int = 1500,
    ) -> None:
        if max_chunk_lines <= 0:
            raise InvalidInputError("max_chunk_lines must be > 0.")
        if overlap_lines < 0 or overlap_lines >= max_chunk_lines:
            raise InvalidInputError(
                "overlap_lines must satisfy 0 <= overlap_lines < max_chunk_lines."
            )
        if max_chunk_chars < 100:
            raise InvalidInputError("max_chunk_chars must be >= 100.")

        self._max_chunk_lines = max_chunk_lines
        self._overlap_lines = overlap_lines
        self._max_chunk_chars = max_chunk_chars
        self._fallback = BaselineLineChunker(
            chunk_lines=max_chunk_lines,
            overlap_lines=overlap_lines,
            max_chunk_chars=max_chunk_chars,
        )

    def chunk(self, file: SourceFile, parse_result: ParseResult | None = None) -> list[Chunk]:
        """Chunk a SourceFile by AST symbols and uncovered top-level spans."""
        if not file.content or not file.content.strip():
            return []

        has_parse_error = parse_result is not None and any(
            diag.severity == "error" for diag in parse_result.diagnostics
        )
        if (
            file.language.lower() != "python"
            or parse_result is None
            or has_parse_error
            or not parse_result.symbols
        ):
            return self._fallback.chunk(file, parse_result)

        lines = file.content.splitlines()
        total_lines = len(lines)
        if total_lines == 0:
            return []

        symbols_by_parent: dict[EntityId | None, list[Symbol]] = {}
        for sym in parse_result.symbols:
            symbols_by_parent.setdefault(sym.parent_id, []).append(sym)
        for group in symbols_by_parent.values():
            group.sort(key=lambda s: (s.start_line, s.end_line, s.id))

        top_symbols = symbols_by_parent.get(None, [])
        if not top_symbols:
            return self._fallback.chunk(file, parse_result)

        chunks: list[Chunk] = []
        covered_ranges: list[tuple[int, int]] = []

        for sym in top_symbols:
            s_start = max(1, sym.start_line)
            s_end = min(total_lines, sym.end_line)
            if s_start > s_end:
                continue
            covered_ranges.append((s_start, s_end))

            children = symbols_by_parent.get(sym.id, [])
            if sym.kind == SymbolKind.CLASS and children and not self._fits_single_chunk(
                lines, s_start, s_end
            ):
                chunks.extend(
                    self._chunk_large_class(file, lines, sym, s_start, s_end, children)
                )
            else:
                chunks.extend(self._emit_span(file, lines, s_start, s_end, symbol_id=sym.id))

        # Emit uncovered top-level intervals (imports, constants, docstrings, __main__).
        for gap_start, gap_end in self._uncovered_intervals(total_lines, covered_ranges):
            chunks.extend(self._emit_span(file, lines, gap_start, gap_end, symbol_id=None))

        deduped: list[Chunk] = []
        seen: set[tuple[int, int, str | None, str]] = set()
        for ch in sorted(chunks, key=lambda c: (c.start_line, c.end_line, c.id)):
            key = (ch.start_line, ch.end_line, ch.symbol_id, ch.content_hash)
            if key not in seen:
                seen.add(key)
                deduped.append(ch)
        return deduped

    def _fits_single_chunk(self, lines: list[str], start_line: int, end_line: int) -> bool:
        if (end_line - start_line + 1) > self._max_chunk_lines:
            return False
        text = "\n".join(lines[start_line - 1 : end_line])
        return len(text) <= self._max_chunk_chars

    def _chunk_large_class(
        self,
        file: SourceFile,
        lines: list[str],
        class_sym: Symbol,
        class_start: int,
        class_end: int,
        children: list[Symbol],
    ) -> list[Chunk]:
        emitted: list[Chunk] = []
        child_ranges: list[tuple[int, int]] = []
        for child in children:
            c_start = max(class_start, child.start_line)
            c_end = min(class_end, child.end_line)
            if c_start <= c_end:
                child_ranges.append((c_start, c_end))
                emitted.extend(
                    self._emit_span(file, lines, c_start, c_end, symbol_id=child.id)
                )

        # Cover class signature/docstring/attributes not owned by any child method.
        for gap_start, gap_end in self._uncovered_intervals(
            class_end, child_ranges, start_bound=class_start
        ):
            emitted.extend(
                self._emit_span(file, lines, gap_start, gap_end, symbol_id=class_sym.id)
            )
        return emitted

    @staticmethod
    def _uncovered_intervals(
        end_bound: int,
        covered: list[tuple[int, int]],
        *,
        start_bound: int = 1,
    ) -> list[tuple[int, int]]:
        if not covered:
            return [(start_bound, end_bound)] if start_bound <= end_bound else []

        merged: list[tuple[int, int]] = []
        for start, end in sorted(covered):
            if not merged or start > merged[-1][1] + 1:
                merged.append((start, end))
            else:
                merged[-1] = (merged[-1][0], max(merged[-1][1], end))

        gaps: list[tuple[int, int]] = []
        cursor = start_bound
        for start, end in merged:
            if cursor < start:
                gaps.append((cursor, start - 1))
            cursor = max(cursor, end + 1)
        if cursor <= end_bound:
            gaps.append((cursor, end_bound))
        return gaps

    def _emit_span(
        self,
        file: SourceFile,
        lines: list[str],
        span_start: int,
        span_end: int,
        *,
        symbol_id: str | None,
    ) -> list[Chunk]:
        # Trim leading/trailing blank lines so uncovered gaps preserve meaningful bounds.
        while span_start <= span_end and not lines[span_start - 1].strip():
            span_start += 1
        while span_end >= span_start and not lines[span_end - 1].strip():
            span_end -= 1
        if span_start > span_end:
            return []

        emitted: list[Chunk] = []
        idx = span_start - 1
        limit_idx = span_end

        while idx < limit_idx:
            max_end = min(idx + self._max_chunk_lines, limit_idx)
            end_idx = self._fit_char_budget(lines, idx, max_end)

            if end_idx == idx:
                line_num = idx + 1
                long_line = lines[idx]
                if long_line.strip():
                    for part_idx, offset in enumerate(
                        range(0, len(long_line), self._max_chunk_chars)
                    ):
                        segment = long_line[offset : offset + self._max_chunk_chars]
                        if segment.strip():
                            emitted.append(
                                Chunk(
                                    id=_chunk_id(
                                        file.snapshot_id,
                                        file.id,
                                        line_num,
                                        line_num,
                                        symbol_id,
                                        part_idx,
                                    ),
                                    snapshot_id=file.snapshot_id,
                                    file_id=file.id,
                                    path=file.path,
                                    start_line=line_num,
                                    end_line=line_num,
                                    text=segment,
                                    symbol_id=symbol_id,
                                    content_hash=_hash_text(segment),
                                )
                            )
                idx += 1
                continue

            chunk_text = "\n".join(lines[idx:end_idx])
            start_line = idx + 1
            end_line = end_idx
            if chunk_text.strip():
                emitted.append(
                    Chunk(
                        id=_chunk_id(
                            file.snapshot_id,
                            file.id,
                            start_line,
                            end_line,
                            symbol_id,
                            0,
                        ),
                        snapshot_id=file.snapshot_id,
                        file_id=file.id,
                        path=file.path,
                        start_line=start_line,
                        end_line=end_line,
                        text=chunk_text,
                        symbol_id=symbol_id,
                        content_hash=_hash_text(chunk_text),
                    )
                )

            if end_idx >= limit_idx:
                break

            covered_lines = end_idx - idx
            step = max(1, covered_lines - min(self._overlap_lines, covered_lines - 1))
            idx += step

        return emitted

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
