"""Allowlisted read-only tool registry, snapshot isolation, and observed-span tracking."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.contracts.models import (
    AllowedToolName,
    Chunk,
    EdgeKind,
    EntityId,
    GraphNode,
    GraphResult,
    LLMToolCall,
    SearchFilters,
    SummaryScopeKind,
    Symbol,
    SymbolKind,
    ToolDefinition,
)
from app.contracts.protocols import (
    ChunkStore,
    FileStore,
    GraphQuery,
    Retriever,
    SummaryStore,
    SymbolStore,
)
from app.core.errors import InvalidInputError
from app.intelligence.budgets import escape_untrusted_text
from app.llm.groq_provider import INVALID_TOOL_ARGUMENTS_KEY

MAX_FILE_TOOL_LINES = 120
MAX_GRAPH_TOOL_DEPTH = 3
MAX_GRAPH_TOOL_LIMIT = 50


class _StrictToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SearchCodeArgs(_StrictToolArgs):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=20)
    language: str | None = Field(default=None, max_length=64)
    path_prefix: str | None = Field(default=None, max_length=512)
    symbol_kind: SymbolKind | None = None


class GetFileArgs(_StrictToolArgs):
    file_id: EntityId | None = None
    path: str | None = Field(default=None, min_length=1, max_length=1024)
    start_line: int = Field(default=1, ge=1)
    end_line: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _validate_target_and_range(self) -> GetFileArgs:
        if self.file_id is None and self.path is None:
            raise ValueError("Provide either file_id or path.")
        if self.end_line is not None and self.end_line < self.start_line:
            raise ValueError("end_line must be >= start_line.")
        return self


class GetSymbolArgs(_StrictToolArgs):
    symbol_id: EntityId | None = None
    qualified_name: str | None = Field(default=None, min_length=1, max_length=512)
    file_id: EntityId | None = None
    limit: int = Field(default=10, ge=1, le=15)

    @model_validator(mode="after")
    def _validate_selector(self) -> GetSymbolArgs:
        if self.symbol_id is None and self.qualified_name is None and self.file_id is None:
            raise ValueError("Provide symbol_id, qualified_name, or file_id.")
        return self


class GetDependenciesArgs(_StrictToolArgs):
    node_id: EntityId | None = None
    path: str | None = Field(default=None, min_length=1, max_length=1024)
    depth: int = Field(default=1, ge=1, le=MAX_GRAPH_TOOL_DEPTH)
    limit: int = Field(default=30, ge=1, le=MAX_GRAPH_TOOL_LIMIT)


class GetCallGraphArgs(_StrictToolArgs):
    node_id: EntityId | None = None
    qualified_name: str | None = Field(default=None, min_length=1, max_length=512)
    depth: int = Field(default=1, ge=1, le=MAX_GRAPH_TOOL_DEPTH)
    limit: int = Field(default=30, ge=1, le=MAX_GRAPH_TOOL_LIMIT)


class GetModuleSummaryArgs(_StrictToolArgs):
    scope_kind: SummaryScopeKind | None = None
    scope_id: str | None = Field(default=None, min_length=1, max_length=512)


@dataclass(frozen=True)
class ObservedChunkSpan:
    """Inclusive line span of a Chunk that was verbatim rendered into model evidence."""

    chunk_id: EntityId
    file_id: EntityId
    path: str
    start_line: int
    end_line: int


class ObservedSpanTracker:
    """Tracks exact shown line ranges per chunk_id to prevent over-citing truncated chunks."""

    def __init__(self) -> None:
        self._spans_by_chunk: dict[EntityId, list[tuple[int, int]]] = defaultdict(list)
        self._metadata_by_chunk: dict[EntityId, tuple[EntityId, str, int, int]] = {}

    @property
    def has_any_evidence(self) -> bool:
        """Return True if at least one observed chunk span has been recorded."""
        return len(self._spans_by_chunk) > 0

    def record_shown_span(
        self,
        chunk: Chunk,
        *,
        shown_start_line: int,
        shown_end_line: int,
    ) -> None:
        """Record an exact inclusive line span of `chunk` actually shown to the model."""
        clamped_start = max(chunk.start_line, shown_start_line)
        clamped_end = min(chunk.end_line, shown_end_line)
        if clamped_end < clamped_start:
            return
        self._metadata_by_chunk[chunk.id] = (
            chunk.file_id,
            chunk.path,
            chunk.start_line,
            chunk.end_line,
        )
        intervals = self._spans_by_chunk[chunk.id]
        intervals.append((clamped_start, clamped_end))
        intervals.sort()
        merged: list[tuple[int, int]] = []
        for lo, hi in intervals:
            if not merged or lo > merged[-1][1] + 1:
                merged.append((lo, hi))
            else:
                merged[-1] = (merged[-1][0], max(merged[-1][1], hi))
        self._spans_by_chunk[chunk.id] = merged

    def is_span_observed(self, chunk_id: EntityId, start_line: int, end_line: int) -> bool:
        """Return True strictly when `[start_line, end_line]` was shown inside this session."""
        if end_line < start_line:
            return False
        for lo, hi in self._spans_by_chunk.get(chunk_id, ()):
            if start_line >= lo and end_line <= hi:
                return True
        return False

    def observed_chunks_summary(self) -> list[ObservedChunkSpan]:
        """Return merged observed spans in deterministic order."""
        out: list[ObservedChunkSpan] = []
        for chunk_id in sorted(self._spans_by_chunk):
            file_id, path, _cs, _ce = self._metadata_by_chunk[chunk_id]
            for lo, hi in self._spans_by_chunk[chunk_id]:
                out.append(
                    ObservedChunkSpan(
                        chunk_id=chunk_id,
                        file_id=file_id,
                        path=path,
                        start_line=lo,
                        end_line=hi,
                    )
                )
        return out


def _serialize_bounded_json(
    payload_builder: Callable[[int], dict[str, Any]],
    *,
    total_items: int,
    max_chars: int,
) -> tuple[str, int]:
    """Shrink structured item count cleanly before json.dumps so JSON is always valid and <= cap."""
    limit = total_items
    while limit >= 0:
        payload = payload_builder(limit)
        serialized = json.dumps(payload, ensure_ascii=False)
        if len(serialized) <= max_chars or limit == 0:
            return serialized, limit
        # Shrink proportionally first, guaranteeing strictly smaller count each iteration.
        next_limit = min(limit - 1, max(0, int(limit * max_chars / max(len(serialized), 1))))
        limit = next_limit
    fallback = json.dumps({"truncated": True, "items": []}, ensure_ascii=False)
    return fallback, 0


def _clip_chunk_lines(
    chunk: Chunk, *, max_lines: int
) -> tuple[list[str], int, int, bool]:
    """Return shown numbered lines and exact `[shown_start, shown_end]` inclusive bounds."""
    raw_lines = chunk.text.splitlines()
    if not raw_lines:
        return [], chunk.start_line, chunk.start_line, False
    truncated = len(raw_lines) > max_lines
    kept = raw_lines[:max_lines]
    shown_start = chunk.start_line
    shown_end = chunk.start_line + len(kept) - 1
    numbered = [
        f"{shown_start + idx}: {escape_untrusted_text(line)}"
        for idx, line in enumerate(kept)
    ]
    return numbered, shown_start, shown_end, truncated


class SnapshotToolRegistry:
    """Strict allowlisted read-only tool dispatcher enforcing server-side snapshot scope."""

    def __init__(
        self,
        *,
        retriever: Retriever,
        files: FileStore,
        symbols: SymbolStore,
        graph_query: GraphQuery,
        chunks: ChunkStore,
        summaries: SummaryStore,
        max_tool_response_chars: int = 4000,
    ) -> None:
        if max_tool_response_chars < 500:
            raise InvalidInputError("max_tool_response_chars must be >= 500.")
        self._retriever = retriever
        self._files = files
        self._symbols = symbols
        self._graph_query = graph_query
        self._chunks = chunks
        self._summaries = summaries
        self._max_chars = max_tool_response_chars

        self._arg_models: dict[AllowedToolName, type[BaseModel]] = {
            AllowedToolName.SEARCH_CODE: SearchCodeArgs,
            AllowedToolName.GET_FILE: GetFileArgs,
            AllowedToolName.GET_SYMBOL: GetSymbolArgs,
            AllowedToolName.GET_DEPENDENCIES: GetDependenciesArgs,
            AllowedToolName.GET_CALL_GRAPH: GetCallGraphArgs,
            AllowedToolName.GET_MODULE_SUMMARY: GetModuleSummaryArgs,
        }
        self._definitions: tuple[ToolDefinition, ...] = (
            ToolDefinition(
                name=AllowedToolName.SEARCH_CODE,
                description=(
                    "Hybrid search indexed code snippets in the active snapshot. "
                    "Supports optional language, path_prefix, and symbol_kind filters."
                ),
                parameters_schema=SearchCodeArgs.model_json_schema(),
            ),
            ToolDefinition(
                name=AllowedToolName.GET_FILE,
                description=(
                    "Read a bounded 1-based line range of a snapshot file by file_id or path."
                ),
                parameters_schema=GetFileArgs.model_json_schema(),
            ),
            ToolDefinition(
                name=AllowedToolName.GET_SYMBOL,
                description=(
                    "Look up extracted AST symbols by symbol_id, qualified_name, or file_id."
                ),
                parameters_schema=GetSymbolArgs.model_json_schema(),
            ),
            ToolDefinition(
                name=AllowedToolName.GET_DEPENDENCIES,
                description=(
                    "Query static import dependency edges and unresolved imports from the graph."
                ),
                parameters_schema=GetDependenciesArgs.model_json_schema(),
            ),
            ToolDefinition(
                name=AllowedToolName.GET_CALL_GRAPH,
                description=(
                    "Query conservative static call, definition, and inheritance graph edges."
                ),
                parameters_schema=GetCallGraphArgs.model_json_schema(),
            ),
            ToolDefinition(
                name=AllowedToolName.GET_MODULE_SUMMARY,
                description=(
                    "Read persisted file, module, or repository summaries for the snapshot."
                ),
                parameters_schema=GetModuleSummaryArgs.model_json_schema(),
            ),
        )

    @property
    def definitions(self) -> tuple[ToolDefinition, ...]:
        """Return immutable ToolDefinition tuple passed to LLMProvider."""
        return self._definitions

    def execute(
        self,
        *,
        snapshot_id: EntityId,
        tool_call: LLMToolCall,
        span_tracker: ObservedSpanTracker,
    ) -> tuple[str, bool]:
        """Validate, scope, and run one tool call; return `(valid_json, is_error)`."""
        if tool_call.arguments.get(INVALID_TOOL_ARGUMENTS_KEY):
            return self._error_json(
                code="invalid_tool_arguments",
                message=str(tool_call.arguments.get("error", "Malformed JSON tool arguments.")),
                tool_name=tool_call.name,
            ), True

        try:
            tool_enum = AllowedToolName(tool_call.name)
        except ValueError:
            return self._error_json(
                code="unknown_tool",
                message=f"Tool '{tool_call.name}' is not allowlisted.",
                tool_name=tool_call.name,
            ), True

        arg_model = self._arg_models[tool_enum]
        try:
            validated = arg_model.model_validate(tool_call.arguments)
        except ValidationError as exc:
            return self._error_json(
                code="invalid_tool_arguments",
                message=f"Tool argument validation failed ({exc.error_count()} errors).",
                tool_name=tool_enum.value,
            ), True

        try:
            if tool_enum == AllowedToolName.SEARCH_CODE:
                assert isinstance(validated, SearchCodeArgs)
                return self._run_search_code(snapshot_id, validated, span_tracker)
            if tool_enum == AllowedToolName.GET_FILE:
                assert isinstance(validated, GetFileArgs)
                return self._run_get_file(snapshot_id, validated, span_tracker)
            if tool_enum == AllowedToolName.GET_SYMBOL:
                assert isinstance(validated, GetSymbolArgs)
                return self._run_get_symbol(snapshot_id, validated, span_tracker)
            if tool_enum == AllowedToolName.GET_DEPENDENCIES:
                assert isinstance(validated, GetDependenciesArgs)
                return self._run_get_dependencies(snapshot_id, validated)
            if tool_enum == AllowedToolName.GET_CALL_GRAPH:
                assert isinstance(validated, GetCallGraphArgs)
                return self._run_get_call_graph(snapshot_id, validated)
            assert isinstance(validated, GetModuleSummaryArgs)
            return self._run_get_module_summary(snapshot_id, validated)
        except Exception as exc:
            return self._error_json(
                code="tool_execution_error",
                message=escape_untrusted_text(f"{type(exc).__name__}: {exc}")[:300],
                tool_name=tool_enum.value,
            ), True

    @staticmethod
    def _error_json(*, code: str, message: str, tool_name: str) -> str:
        return json.dumps(
            {
                "ok": False,
                "tool": tool_name,
                "error": {"code": code, "message": message},
            },
            ensure_ascii=False,
        )

    def _run_search_code(
        self,
        snapshot_id: EntityId,
        args: SearchCodeArgs,
        span_tracker: ObservedSpanTracker,
    ) -> tuple[str, bool]:
        filters: SearchFilters | None = None
        if args.language or args.path_prefix or args.symbol_kind:
            filters = SearchFilters(
                language=args.language,
                path_prefix=args.path_prefix,
                symbol_kind=args.symbol_kind,
            )
        hits = self._retriever.search(snapshot_id, args.query, args.limit, filters=filters)
        prepared: list[tuple[Chunk, dict[str, Any], int, int]] = []
        for hit in hits:
            numbered, s_start, s_end, lines_truncated = _clip_chunk_lines(hit.chunk, max_lines=40)
            entry = {
                "chunk_id": hit.chunk.id,
                "file_id": hit.chunk.file_id,
                "path": escape_untrusted_text(hit.chunk.path),
                "start_line": s_start,
                "end_line": s_end,
                "excerpt_truncated": lines_truncated,
                "retrieval_method": hit.retrieval_method.value,
                "score": round(float(hit.score), 6),
                "numbered_lines": numbered,
            }
            prepared.append((hit.chunk, entry, s_start, s_end))

        def _build(keep: int) -> dict[str, Any]:
            return {
                "ok": True,
                "tool": AllowedToolName.SEARCH_CODE.value,
                "total_hits": len(prepared),
                "returned_hits": keep,
                "truncated": keep < len(prepared),
                "hits": [item[1] for item in prepared[:keep]],
            }

        payload_json, kept = _serialize_bounded_json(
            _build, total_items=len(prepared), max_chars=self._max_chars
        )
        for chunk, _entry, s_start, s_end in prepared[:kept]:
            span_tracker.record_shown_span(
                chunk, shown_start_line=s_start, shown_end_line=s_end
            )
        return payload_json, False

    def _run_get_file(
        self,
        snapshot_id: EntityId,
        args: GetFileArgs,
        span_tracker: ObservedSpanTracker,
    ) -> tuple[str, bool]:
        source_file = (
            self._files.get(snapshot_id, args.file_id)
            if args.file_id is not None
            else self._files.get_by_path(snapshot_id, args.path or "")
        )
        if source_file is None:
            return self._error_json(
                code="file_not_found_in_snapshot",
                message="Requested file was not found in the authorized snapshot.",
                tool_name=AllowedToolName.GET_FILE.value,
            ), True

        all_lines = source_file.content.splitlines()
        total_lines = len(all_lines)
        if total_lines > 0 and args.start_line > total_lines:
            return self._error_json(
                code="line_out_of_bounds",
                message=(
                    f"Requested start_line={args.start_line} exceeds file line_count={total_lines}."
                ),
                tool_name=AllowedToolName.GET_FILE.value,
            ), True
        start_line = min(args.start_line, max(1, total_lines))
        requested_end = args.end_line if args.end_line is not None else total_lines
        clamped_end = min(requested_end, start_line + MAX_FILE_TOOL_LINES - 1, max(1, total_lines))

        slice_lines = (
            all_lines[start_line - 1 : clamped_end] if total_lines > 0 else []
        )
        line_entries = [
            f"{start_line + idx}: {escape_untrusted_text(line)}"
            for idx, line in enumerate(slice_lines)
        ]

        file_chunks = self._chunks.list_by_snapshot(snapshot_id, file_id=source_file.id)

        def _build(keep_lines: int) -> dict[str, Any]:
            shown_end = (
                start_line + keep_lines - 1
                if keep_lines > 0
                else start_line - 1
            )
            overlapping = [
                {
                    "chunk_id": ch.id,
                    "start_line": max(ch.start_line, start_line),
                    "end_line": min(ch.end_line, shown_end),
                }
                for ch in file_chunks
                if keep_lines > 0 and ch.end_line >= start_line and ch.start_line <= shown_end
            ]
            return {
                "ok": True,
                "tool": AllowedToolName.GET_FILE.value,
                "file_id": source_file.id,
                "path": escape_untrusted_text(source_file.path),
                "language": source_file.language,
                "total_lines": total_lines,
                "start_line": start_line if keep_lines > 0 else 0,
                "end_line": max(0, shown_end),
                "truncated": shown_end < total_lines,
                "overlapping_chunks": overlapping,
                "numbered_lines": line_entries[:keep_lines],
            }

        payload_json, kept = _serialize_bounded_json(
            _build, total_items=len(line_entries), max_chars=self._max_chars
        )
        if kept > 0:
            actual_end = start_line + kept - 1
            for ch in file_chunks:
                if ch.end_line >= start_line and ch.start_line <= actual_end:
                    span_tracker.record_shown_span(
                        ch, shown_start_line=start_line, shown_end_line=actual_end
                    )
        return payload_json, False

    def _run_get_symbol(
        self,
        snapshot_id: EntityId,
        args: GetSymbolArgs,
        span_tracker: ObservedSpanTracker,
    ) -> tuple[str, bool]:
        matches: list[Symbol] = []
        if args.symbol_id is not None:
            sym = self._symbols.get(snapshot_id, args.symbol_id)
            if sym is not None:
                matches.append(sym)
        else:
            all_syms, _total = self._symbols.list_by_snapshot(
                snapshot_id, args.file_id, limit=200, offset=0
            )
            qname_filter = (args.qualified_name or "").strip().lower()
            for sym in all_syms:
                if qname_filter and sym.qualified_name.lower() != qname_filter:
                    if not sym.qualified_name.lower().endswith(f".{qname_filter}"):
                        continue
                matches.append(sym)
                if len(matches) >= args.limit:
                    break

        if not matches:
            return self._error_json(
                code="symbol_not_found_in_snapshot",
                message="No matching symbols found in the authorized snapshot.",
                tool_name=AllowedToolName.GET_SYMBOL.value,
            ), True

        prepared: list[tuple[dict[str, Any], list[tuple[Chunk, int, int]]]] = []
        for sym in matches[: args.limit]:
            source_file = self._files.get(snapshot_id, sym.file_id)
            if source_file is None:
                continue
            lines = source_file.content.splitlines()
            s_start = sym.start_line
            s_end = min(sym.end_line, s_start + 60 - 1, max(1, len(lines)))
            excerpt = [
                f"{s_start + idx}: {escape_untrusted_text(line)}"
                for idx, line in enumerate(lines[s_start - 1 : s_end])
            ]
            chunks = [
                ch
                for ch in self._chunks.list_by_snapshot(snapshot_id, file_id=source_file.id)
                if ch.end_line >= s_start and ch.start_line <= s_end
            ]
            entry = {
                "symbol_id": sym.id,
                "qualified_name": escape_untrusted_text(sym.qualified_name),
                "kind": sym.kind.value,
                "file_id": sym.file_id,
                "path": escape_untrusted_text(source_file.path),
                "start_line": s_start,
                "end_line": s_end,
                "excerpt_truncated": s_end < sym.end_line,
                "chunk_ids": [ch.id for ch in chunks],
                "numbered_lines": excerpt,
            }
            spans = [(ch, s_start, s_end) for ch in chunks]
            prepared.append((entry, spans))

        def _build(keep: int) -> dict[str, Any]:
            return {
                "ok": True,
                "tool": AllowedToolName.GET_SYMBOL.value,
                "total_matches": len(prepared),
                "returned_matches": keep,
                "truncated": keep < len(prepared),
                "matches": [item[0] for item in prepared[:keep]],
            }

        payload_json, kept = _serialize_bounded_json(
            _build, total_items=len(prepared), max_chars=self._max_chars
        )
        for _entry, spans in prepared[:kept]:
            for ch, lo, hi in spans:
                span_tracker.record_shown_span(ch, shown_start_line=lo, shown_end_line=hi)
        return payload_json, False

    def _run_get_dependencies(
        self, snapshot_id: EntityId, args: GetDependenciesArgs
    ) -> tuple[str, bool]:
        resolved_node_id = args.node_id
        if resolved_node_id is None and args.path is not None:
            full_graph = self._graph_query.get_graph(snapshot_id, limit=200)
            target_path = args.path.strip()
            for node in full_graph.nodes:
                if node.label == target_path or node.label.endswith(f"/{target_path}"):
                    resolved_node_id = node.id
                    break
            if resolved_node_id is None:
                return self._error_json(
                    code="graph_node_not_found",
                    message="Requested path has no node in the snapshot dependency graph.",
                    tool_name=AllowedToolName.GET_DEPENDENCIES.value,
                ), True

        graph = (
            self._graph_query.get_neighbors(
                snapshot_id,
                resolved_node_id,
                depth=args.depth,
                kind=EdgeKind.IMPORTS,
                limit=args.limit,
            )
            if resolved_node_id is not None
            else self._graph_query.get_graph(
                snapshot_id, depth=args.depth, kind=EdgeKind.IMPORTS, limit=args.limit
            )
        )
        return self._serialize_graph_result(
            AllowedToolName.GET_DEPENDENCIES, graph, args.limit
        ), False

    def _run_get_call_graph(
        self, snapshot_id: EntityId, args: GetCallGraphArgs
    ) -> tuple[str, bool]:
        resolved_node_id = args.node_id
        if resolved_node_id is None and args.qualified_name is not None:
            full_graph = self._graph_query.get_graph(snapshot_id, limit=200)
            target_qname = args.qualified_name.strip().lower()
            for node in full_graph.nodes:
                if node.label.lower() == target_qname or node.label.lower().endswith(
                    f".{target_qname}"
                ):
                    resolved_node_id = node.id
                    break
            if resolved_node_id is None:
                return self._error_json(
                    code="graph_node_not_found",
                    message="Requested symbol has no node in the snapshot call graph.",
                    tool_name=AllowedToolName.GET_CALL_GRAPH.value,
                ), True

        raw_graph = (
            self._graph_query.get_neighbors(
                snapshot_id,
                resolved_node_id,
                depth=args.depth,
                kind=None,
                limit=args.limit,
            )
            if resolved_node_id is not None
            else self._graph_query.get_graph(
                snapshot_id, depth=args.depth, kind=None, limit=args.limit
            )
        )
        allowed_kinds = {EdgeKind.CALLS, EdgeKind.DEFINES, EdgeKind.INHERITS}
        filtered_graph = GraphResult(
            nodes=list(raw_graph.nodes),
            edges=[edge for edge in raw_graph.edges if edge.kind in allowed_kinds],
            unresolved=[ref for ref in raw_graph.unresolved if ref.kind in allowed_kinds],
        )
        return self._serialize_graph_result(
            AllowedToolName.GET_CALL_GRAPH, filtered_graph, args.limit
        ), False

    def _serialize_graph_result(
        self, tool_name: AllowedToolName, graph: Any, limit: int
    ) -> str:
        nodes_payload = [
            {
                "id": node.id,
                "kind": node.kind.value,
                "label": escape_untrusted_text(node.label),
                "file_id": node.file_id,
                "symbol_id": node.symbol_id,
            }
            for node in graph.nodes
        ]
        edges_payload = [
            {
                "source_id": edge.source_id,
                "target_id": edge.target_id,
                "kind": edge.kind.value,
                "confidence": edge.confidence,
                "evidence_file_id": edge.evidence_file_id,
                "evidence_line": edge.evidence_line,
            }
            for edge in graph.edges
        ]
        unresolved_payload = [
            {
                "evidence_file_id": ref.evidence_file_id,
                "evidence_line": ref.evidence_line,
                "target_name": escape_untrusted_text(ref.target_name),
                "kind": ref.kind.value,
                "reason": escape_untrusted_text(ref.reason),
            }
            for ref in graph.unresolved
        ]

        total_edges = len(edges_payload)
        max_items = max(total_edges, len(nodes_payload), len(unresolved_payload))

        def _build(keep_items: int) -> dict[str, Any]:
            keep_edges = min(total_edges, keep_items)
            keep_nodes = min(len(nodes_payload), keep_items)
            keep_unresolved = min(len(unresolved_payload), keep_items)
            return {
                "ok": True,
                "tool": tool_name.value,
                "static_analysis_note": (
                    "Edges reflect conservative AST resolution; unresolved calls stay explicit."
                ),
                "truncated": (
                    keep_edges < total_edges
                    or keep_nodes < len(nodes_payload)
                    or keep_unresolved < len(unresolved_payload)
                ),
                "nodes": nodes_payload[:keep_nodes],
                "edges": edges_payload[:keep_edges],
                "unresolved": unresolved_payload[:keep_unresolved],
            }

        serialized, _kept = _serialize_bounded_json(
            _build, total_items=max_items, max_chars=self._max_chars
        )
        return serialized

    def _run_get_module_summary(
        self, snapshot_id: EntityId, args: GetModuleSummaryArgs
    ) -> tuple[str, bool]:
        records = []
        if args.scope_kind is not None and args.scope_id is not None:
            found = self._summaries.get(snapshot_id, args.scope_kind, args.scope_id)
            if found is not None:
                records.append(found)
        else:
            all_records = self._summaries.list_by_snapshot(snapshot_id)
            for rec in all_records:
                if args.scope_kind is not None and rec.scope_kind != args.scope_kind:
                    continue
                if args.scope_id is not None and rec.scope_id != args.scope_id:
                    continue
                records.append(rec)

        serialized_items = [
            {
                "scope_kind": rec.scope_kind.value,
                "scope_id": escape_untrusted_text(rec.scope_id),
                "model": rec.model,
                "markdown": escape_untrusted_text(rec.markdown),
                "evidence": [ev.model_dump(mode="json") for ev in rec.evidence],
            }
            for rec in records
        ]

        def _build(keep: int) -> dict[str, Any]:
            return {
                "ok": True,
                "tool": AllowedToolName.GET_MODULE_SUMMARY.value,
                "total_summaries": len(serialized_items),
                "returned_summaries": keep,
                "truncated": keep < len(serialized_items),
                "summaries": serialized_items[:keep],
            }

        payload_json, _kept = _serialize_bounded_json(
            _build, total_items=len(serialized_items), max_chars=self._max_chars
        )
        return payload_json, False


def build_node_lookup(nodes: Sequence[GraphNode]) -> dict[EntityId, GraphNode]:
    """Build deterministic ID -> GraphNode lookup dictionary."""
    return {node.id: node for node in nodes}
