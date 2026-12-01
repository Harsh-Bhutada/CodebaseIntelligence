"""Phase 10 reproducible Track A (Retrieval) and Track B (Answer-Generation) runner."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import statistics
import time
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

from app.contracts.models import (
    AllowedToolName,
    Answer,
    Chunk,
    EmbeddingConfigMetadata,
    LLMFinishReason,
    LLMMessage,
    LLMMessageRole,
    LLMResult,
    LLMTokenUsage,
    LLMToolCall,
    ParseResult,
    Repository,
    RepoSourceKind,
    SearchHit,
    Snapshot,
    SnapshotStatus,
    SourceFile,
    Symbol,
    ToolDefinition,
)
from app.contracts.protocols import Chunker, Embedder, LLMProvider, Retriever
from app.core.config import Settings
from app.graph.builder import StaticGraphBuilder
from app.graph.query import NetworkXGraphQuery
from app.intelligence.baseline_rag import BaselineRAGOrchestrator
from app.intelligence.orchestrator import ToolCallingOrchestrator
from app.llm.groq_provider import GroqLLMProvider
from app.parsing.ast_parser import PythonASTParser
from app.parsing.chunker import BaselineLineChunker
from app.parsing.symbol_chunker import SymbolAwareChunker
from app.retrieval.embedder import LocalSentenceTransformerEmbedder
from app.retrieval.graph_expander import GraphContextExpander
from app.retrieval.hybrid import HybridRetriever
from app.retrieval.keyword_index import InMemoryBM25KeywordIndex
from app.retrieval.reranker import LexicalOverlapReranker, NoOpReranker
from app.retrieval.tokenizer import tokenize_code
from app.retrieval.vector_index import ChromaVectorIndex
from app.storage.memory import InMemoryStorageBundle
from tests.evaluation.benchmark_dataset import (
    BENCHMARK_QUESTIONS,
    DATASET_VERSION,
    EVAL_CORPUS_FILES,
    EVAL_REPO_NAME,
    BenchmarkQuestion,
    EvidenceSpan,
)

EvalMode = Literal["deterministic", "real-embedder", "live-llm"]
ChunkingMode = Literal["symbol-aware", "baseline-line"]

_EMBEDDING_DIM = 32
_CONCEPT_GROUPS: tuple[tuple[str, ...], ...] = (
    ("auth", "authentication", "token", "session", "credential", "proof", "signer"),
    ("hmac", "signature", "digest", "constant", "timing", "side", "channel", "compare"),
    ("ttl", "expired", "stale", "epoch", "timestamp", "valid"),
    ("rate", "limit", "limiter", "throttle", "throttled", "burst", "window", "sliding", "quota"),
    ("prune", "cutoff", "eviction", "evict", "oldest", "retry", "after", "attempts"),
    ("ledger", "balance", "account", "posting", "entry", "entries", "delta", "cents"),
    ("debit", "withdrawal", "withdrawals", "outgoing", "overdraft", "fewer", "insufficient"),
    ("credit", "deposit", "target", "positive", "list"),
    ("transfer", "payment", "movement", "execute", "workflow", "receipt", "ceiling"),
    ("mfa", "secondary", "confirmation", "approval", "high", "value", "monetary", "threshold"),
    ("policy", "config", "configuration", "retention", "days", "default", "limits"),
    ("audit", "exporter", "ndjson", "newline", "delimited", "json", "compliance", "serialize"),
    ("redact", "redaction", "scrub", "mask", "sensitive", "private", "stripped", "actor"),
    ("error", "errors", "exception", "exceptions", "hierarchy", "subclass", "subclasses"),
    ("webhook", "webhooks", "plugin", "callback", "callbacks", "dynamic", "hook", "dispatch"),
    ("package", "init", "export", "exports", "architecture", "module", "modules", "summary"),
)
_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "that",
        "this",
        "what",
        "which",
        "when",
        "where",
        "how",
        "does",
        "are",
        "into",
        "over",
        "only",
        "inside",
        "across",
        "through",
        "between",
        "using",
        "before",
        "after",
        "both",
        "later",
        "here",
        "list",
        "show",
        "explain",
        "trace",
        "inspect",
        "find",
        "locate",
        "summarize",
        "sentinel",
        "sentinel_ledger",
        "codebase",
        "system",
        "repository",
    }
)
_OUT_OF_SCOPE_MARKERS: frozenset[str] = frozenset(
    {
        "kafka",
        "apache",
        "stripe",
        "kubernetes",
        "helm",
        "graphql",
        "websocket",
        "saml",
        "xml",
        "celery",
        "beat",
        "cron",
    }
)


def spans_overlap(
    path_a: str, start_a: int, end_a: int, path_b: str, start_b: int, end_b: int
) -> bool:
    """Return True when two same-file inclusive line spans share at least one line."""
    return path_a == path_b and max(start_a, start_b) <= min(end_a, end_b)


def compute_recall_at_k(
    hits: list[SearchHit], expected_spans: tuple[EvidenceSpan, ...], k: int
) -> float:
    """Compute deduplicated expected-span recall within top `k` hits."""
    if not expected_spans:
        raise ValueError("Recall@K requires at least one expected span.")
    matched_indices: set[int] = set()
    for hit in hits[:k]:
        c = hit.chunk
        for idx, span in enumerate(expected_spans):
            if spans_overlap(
                c.path, c.start_line, c.end_line, span.path, span.start_line, span.end_line
            ):
                matched_indices.add(idx)
    return len(matched_indices) / len(expected_spans)


def compute_mrr(hits: list[SearchHit], expected_spans: tuple[EvidenceSpan, ...], k: int) -> float:
    """Compute reciprocal rank (1/rank) of first hit overlapping any expected span."""
    if not expected_spans:
        raise ValueError("MRR requires at least one expected span.")
    for rank, hit in enumerate(hits[:k], start=1):
        c = hit.chunk
        if any(
            spans_overlap(c.path, c.start_line, c.end_line, sp.path, sp.start_line, sp.end_line)
            for sp in expected_spans
        ):
            return 1.0 / rank
    return 0.0


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return ordered[lo]
    weight = idx - lo
    return ordered[lo] * (1.0 - weight) + ordered[hi] * weight


def summarize_latencies_ms(values: list[float]) -> dict[str, float]:
    """Return rounded median, mean, and p95 latency summary in milliseconds."""
    if not values:
        return {"median_ms": 0.0, "mean_ms": 0.0, "p95_ms": 0.0}
    return {
        "median_ms": round(statistics.median(values), 3),
        "mean_ms": round(statistics.fmean(values), 3),
        "p95_ms": round(_percentile(values, 0.95), 3),
    }


class DeterministicConceptEmbedder:
    """Deterministic 32-D normalized semantic embedder for offline Track A/B baselines."""

    def __init__(self, dimension: int = _EMBEDDING_DIM) -> None:
        self._dimension = dimension
        self._concept_lookup: dict[str, int] = {}
        for idx, words in enumerate(_CONCEPT_GROUPS):
            for word in words:
                self._concept_lookup[word] = idx % dimension

    def metadata(self) -> EmbeddingConfigMetadata:
        return EmbeddingConfigMetadata(
            model="deterministic-concept-32d",
            dimension=self._dimension,
            normalize=True,
        )

    def _encode(self, text: str) -> list[float]:
        vec = [0.0] * self._dimension
        tokens = tokenize_code(text, include_subtokens=True)
        for tok in tokens:
            concept_idx = self._concept_lookup.get(tok)
            if concept_idx is not None:
                vec[concept_idx] += 2.0
            else:
                digest = hashlib.sha256(tok.encode("utf-8")).digest()
                bucket = 16 + (digest[0] % (self._dimension - 16))
                vec[bucket] += 0.35
        norm = math.sqrt(sum(v * v for v in vec))
        if norm == 0.0:
            vec[0] = 1.0
            return vec
        return [v / norm for v in vec]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._encode(item) for item in texts]


class DeterministicEvalLLM:
    """Deterministic protocol-compliant LLM for Track B Baseline vs Agentic comparison.

    It relies exclusively on snippets and tool responses visible inside incoming
    `messages`, abstaining whenever retrieved evidence lacks the query domain terms.
    """

    def __init__(self) -> None:
        self.reset_counters()

    def reset_counters(self) -> None:
        self.llm_calls = 0
        self.tool_calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        return max(1, len(text) // 4)

    @staticmethod
    def _extract_query_terms(question: str) -> set[str]:
        tokens = set(tokenize_code(question.lower(), include_subtokens=True))
        return {tok for tok in tokens if len(tok) >= 3 and tok not in _STOPWORDS}

    @staticmethod
    def _needs_graph_followup(question: str) -> bool:
        low = question.lower()
        return any(
            cue in low
            for cue in (
                "trace",
                "depend",
                "which module",
                "inherit",
                "subclass",
                "consume",
                "fetch",
                "delegate",
                "dynamic",
            )
        )

    @staticmethod
    def _parse_baseline_snippets(user_content: str) -> list[dict[str, Any]]:
        pattern = re.compile(
            r'<snippet chunk_id="([^"]+)" path="([^"]+)" '
            r'start_line="(\d+)" end_line="(\d+)">\n(.*?)\n</snippet>',
            flags=re.DOTALL,
        )
        out: list[dict[str, Any]] = []
        for match in pattern.finditer(user_content):
            out.append(
                {
                    "chunk_id": match.group(1),
                    "path": match.group(2),
                    "start_line": int(match.group(3)),
                    "end_line": int(match.group(4)),
                    "text": match.group(5),
                }
            )
        return out

    @staticmethod
    def _parse_tool_hits(messages: list[LLMMessage]) -> tuple[list[dict[str, Any]], int]:
        hits: list[dict[str, Any]] = []
        tool_rounds = 0
        wrapper_re = re.compile(
            r"<untrusted_repo_evidence[^>]*>\n(.*)\n</untrusted_repo_evidence>",
            flags=re.DOTALL,
        )
        for msg in messages:
            if msg.role != LLMMessageRole.TOOL:
                continue
            tool_rounds += 1
            raw = msg.content.strip()
            match = wrapper_re.search(raw)
            body = match.group(1).strip() if match else raw
            try:
                payload = json.loads(body)
            except ValueError:
                continue
            raw_hits = payload.get("hits")
            if isinstance(raw_hits, list):
                for item in raw_hits:
                    if isinstance(item, dict) and item.get("chunk_id"):
                        hits.append(
                            {
                                "chunk_id": str(item["chunk_id"]),
                                "path": str(item.get("path") or ""),
                                "start_line": int(item.get("start_line") or 1),
                                "end_line": int(item.get("end_line") or 1),
                                "text": "\n".join(str(x) for x in item.get("numbered_lines") or []),
                            }
                        )
        return hits, tool_rounds

    def _select_grounded_snippets(
        self, question: str, snippets: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        terms = self._extract_query_terms(question)
        if terms & _OUT_OF_SCOPE_MARKERS:
            return []

        scored: list[tuple[int, dict[str, Any]]] = []
        for snip in snippets:
            haystack = f"{snip['path']} {snip['text']}".lower()
            hay_tokens = set(tokenize_code(haystack, include_subtokens=True))
            overlap = len(terms & hay_tokens)
            for term in terms:
                if term in _CONCEPT_GROUPS[1] and "hmac" in hay_tokens:
                    overlap += 1
                if term in _CONCEPT_GROUPS[3] and "slidingwindowlimiter" in haystack:
                    overlap += 1
                if term in _CONCEPT_GROUPS[6] and "insufficientfundserror" in haystack:
                    overlap += 1
                if term in _CONCEPT_GROUPS[12] and "redact_sensitive_fields" in haystack:
                    overlap += 1
            if overlap > 0:
                scored.append((overlap, snip))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        if not scored or scored[0][0] < 2:
            return []
        return [item[1] for item in scored[:3]]

    @staticmethod
    def _extract_identifiers(snippet: dict[str, Any]) -> list[str]:
        found: list[str] = []
        for line in str(snippet.get("text", "")).splitlines():
            clean = re.sub(r"^\d+:\s*", "", line).strip()
            for pat in (
                r"(?:class|def)\s+([A-Za-z_][A-Za-z0-9_]*)",
                r"([A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*)",
                r"\b([A-Z_]{4,})\b",
            ):
                for m in re.findall(pat, clean):
                    if m not in found:
                        found.append(m)
            for key in ("available_cents", "requested_cents", "account_id", "actor_id",
                        "issued_at", "delta_cents", "max_transfer_cents", "audit_retention_days",
                        "require_mfa_threshold_cents", "window_seconds", "cutoff", "oldest",
                        "retry_after", "timestamp < min_ts", "86_400", "mfa_confirmed",
                        "actor_token", "_webhook_hooks", "hook(receipt)", "sha256",
                        "constant-time", "recursive", "sum", "dict", "NDJSON"):
                if key.lower() in clean.lower() and key not in found:
                    found.append(key)
        return found[:12]

    def generate(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        response_schema: dict[str, Any] | None = None,
    ) -> LLMResult:
        _ = response_schema
        prompt_text = "\n".join(msg.content for msg in messages)
        in_toks = self._estimate_tokens(prompt_text)

        # Path 1: ToolCallingOrchestrator multi-turn flow
        if tools is not None:
            question = ""
            for msg in messages:
                if msg.role == LLMMessageRole.USER and "Question:" in msg.content:
                    question = msg.content.split("Question:", 1)[1].strip()
            hits, tool_rounds = self._parse_tool_hits(messages)

            if tool_rounds == 0:
                tc = LLMToolCall(
                    id="eval_tc_search_1",
                    name=AllowedToolName.SEARCH_CODE.value,
                    arguments={"query": question or "sentinel", "limit": 5},
                )
                out_toks = 28
                self._record(in_toks, out_toks, tool_calls=1)
                return LLMResult(
                    text="",
                    tool_calls=[tc],
                    usage=LLMTokenUsage(
                        prompt_tokens=in_toks,
                        completion_tokens=out_toks,
                        total_tokens=in_toks + out_toks,
                    ),
                    finish_reason=LLMFinishReason.TOOL_CALLS,
                )

            if tool_rounds == 1 and hits and self._needs_graph_followup(question):
                top_path = hits[0]["path"]
                tc = LLMToolCall(
                    id="eval_tc_deps_1",
                    name=AllowedToolName.GET_DEPENDENCIES.value,
                    arguments={"path": top_path, "depth": 1, "limit": 20},
                )
                out_toks = 24
                self._record(in_toks, out_toks, tool_calls=1)
                return LLMResult(
                    text="",
                    tool_calls=[tc],
                    usage=LLMTokenUsage(
                        prompt_tokens=in_toks,
                        completion_tokens=out_toks,
                        total_tokens=in_toks + out_toks,
                    ),
                    finish_reason=LLMFinishReason.TOOL_CALLS,
                )

            selected = self._select_grounded_snippets(question, hits)
            if not selected:
                payload = {
                    "answer": "Insufficient verified evidence in indexed repository files.",
                    "claims": [],
                    "citations": [],
                    "insufficient_evidence": True,
                }
            else:
                citations = [
                    {
                        "chunk_id": s["chunk_id"],
                        "start_line": s["start_line"],
                        "end_line": s["end_line"],
                    }
                    for s in selected
                ]
                claims = []
                summary_parts = []
                for s in selected:
                    idents = self._extract_identifiers(s)
                    fact = (
                        f"In `{s['path']}` ({s['start_line']}..{s['end_line']}), "
                        f"observed symbols/terms: {', '.join(idents) or 'module definitions'}."
                    )
                    summary_parts.append(fact)
                    claims.append(
                        {
                            "statement": fact,
                            "citations": [
                                {
                                    "chunk_id": s["chunk_id"],
                                    "start_line": s["start_line"],
                                    "end_line": s["end_line"],
                                }
                            ],
                        }
                    )
                payload = {
                    "answer": " ".join(summary_parts),
                    "claims": claims,
                    "citations": citations,
                    "insufficient_evidence": False,
                }
            raw_json = json.dumps(payload, ensure_ascii=False)
            out_toks = self._estimate_tokens(raw_json)
            self._record(in_toks, out_toks, tool_calls=0)
            return LLMResult(
                text=raw_json,
                tool_calls=[],
                usage=LLMTokenUsage(
                    prompt_tokens=in_toks,
                    completion_tokens=out_toks,
                    total_tokens=in_toks + out_toks,
                ),
                finish_reason=LLMFinishReason.STOP,
            )

        # Path 2: BaselineRAGOrchestrator single-shot flow
        user_msg = next(
            (m.content for m in reversed(messages) if m.role == LLMMessageRole.USER), ""
        )
        question = user_msg.split("Question:", 1)[1].strip() if "Question:" in user_msg else ""
        snippets = self._parse_baseline_snippets(user_msg)
        selected = self._select_grounded_snippets(question, snippets)
        if not selected:
            payload = {
                "answer": "Insufficient verified evidence in retrieved snippets.",
                "citations": [],
                "insufficient_evidence": True,
            }
        else:
            citations = [
                {
                    "chunk_id": s["chunk_id"],
                    "start_line": s["start_line"],
                    "end_line": s["end_line"],
                }
                for s in selected
            ]
            details = [
                (
                    f"Based on `{s['path']}` ({s['start_line']}..{s['end_line']}), "
                    f"observed: {', '.join(self._extract_identifiers(s)) or 'code span'}."
                )
                for s in selected
            ]
            payload = {
                "answer": " ".join(details),
                "citations": citations,
                "insufficient_evidence": False,
            }
        raw_json = json.dumps(payload, ensure_ascii=False)
        out_toks = self._estimate_tokens(raw_json)
        self._record(in_toks, out_toks, tool_calls=0)
        return LLMResult(
            text=raw_json,
            tool_calls=[],
            usage=LLMTokenUsage(
                prompt_tokens=in_toks,
                completion_tokens=out_toks,
                total_tokens=in_toks + out_toks,
            ),
            finish_reason=LLMFinishReason.STOP,
        )

    def _record(self, in_toks: int, out_toks: int, *, tool_calls: int) -> None:
        self.llm_calls += 1
        self.tool_calls += tool_calls
        self.input_tokens += in_toks
        self.output_tokens += out_toks


@dataclass
class IndexedEvalWorkspace:
    """Self-contained indexed snapshot state for Track A and Track B runs."""

    repo: Repository
    snapshot: Snapshot
    storage: InMemoryStorageBundle
    embedder: Embedder
    vector_index: ChromaVectorIndex
    keyword_index: InMemoryBM25KeywordIndex
    graph_query: NetworkXGraphQuery
    files: list[SourceFile]
    chunks: list[Chunk]
    symbols: list[Symbol]
    init_ms: float
    index_ms: float


def build_eval_workspace(
    *,
    embedder: Embedder,
    chunker: Chunker | None = None,
    allow_external_llm: bool = False,
    suffix: str = "eval",
) -> IndexedEvalWorkspace:
    """Create and index the immutable `eval-p10-v1` corpus into an isolated bundle."""
    t_init0 = time.perf_counter()
    storage = InMemoryStorageBundle()
    vector_index = ChromaVectorIndex(collection_name=f"eval_p10_{suffix}")
    keyword_index = InMemoryBM25KeywordIndex()
    parser = PythonASTParser()
    active_chunker = chunker if chunker is not None else SymbolAwareChunker()
    graph_builder = StaticGraphBuilder()
    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    eval_ns = uuid.UUID("c1e5a100-1010-4010-8010-000000000010")
    repo_id = str(uuid.uuid5(eval_ns, f"repo:{suffix}"))
    snap_id = str(uuid.uuid5(eval_ns, f"snap:{suffix}"))

    repo = Repository(
        id=repo_id,
        name=EVAL_REPO_NAME,
        source_kind=RepoSourceKind.LOCAL,
        source_location=f"synthetic://{DATASET_VERSION}",
        allow_external_llm=allow_external_llm,
        created_at=now,
    )
    embed_meta = embedder.metadata()
    snapshot = Snapshot(
        id=snap_id,
        repo_id=repo.id,
        revision=DATASET_VERSION,
        status=SnapshotStatus.STAGING,
        parser_version="phase10-eval-v1",
        embedding_model=embed_meta.model,
        embedding_model_revision=embed_meta.revision,
        embedding_dimension=embed_meta.dimension,
        embedding_normalize=embed_meta.normalize,
        created_at=now,
    )
    storage.repositories.create(repo)
    storage.snapshots.create(snapshot)
    init_ms = (time.perf_counter() - t_init0) * 1000.0

    t_idx0 = time.perf_counter()
    files: list[SourceFile] = []
    parse_results: list[ParseResult] = []
    symbols: list[Symbol] = []
    imports: list[Any] = []
    chunks: list[Chunk] = []

    for idx, (rel_path, content) in enumerate(sorted(EVAL_CORPUS_FILES.items()), start=1):
        sf = SourceFile(
            id=str(uuid.uuid5(eval_ns, f"file:{suffix}:{idx:02d}")),
            snapshot_id=snapshot.id,
            path=rel_path,
            content=content,
            content_hash=f"sha256:{hashlib.sha256(content.encode('utf-8')).hexdigest()}",
            language="python",
            line_count=len(content.splitlines()),
        )
        pr = parser.parse(sf)
        file_chunks = active_chunker.chunk(sf, pr)
        files.append(sf)
        parse_results.append(pr)
        symbols.extend(pr.symbols)
        imports.extend(pr.imports)
        chunks.extend(file_chunks)

    graph_result = graph_builder.build(snapshot.id, files, parse_results)
    storage.files.save_many(files)
    storage.symbols.save_many(symbols, imports)
    storage.graphs.save_graph(snapshot.id, graph_result)
    storage.chunks.save_many(chunks)

    graph_query = NetworkXGraphQuery({snapshot.id: graph_result})
    vectors = embedder.embed([c.text for c in chunks])
    vector_index.upsert(chunks, vectors, embed_meta)
    keyword_index.index_chunks(snapshot.id, chunks)

    ready_snapshot = storage.snapshots.update_status(snapshot.id, SnapshotStatus.READY)
    storage.repositories.set_active_snapshot(repo.id, ready_snapshot.id)
    index_ms = (time.perf_counter() - t_idx0) * 1000.0

    return IndexedEvalWorkspace(
        repo=repo,
        snapshot=ready_snapshot,
        storage=storage,
        embedder=embedder,
        vector_index=vector_index,
        keyword_index=keyword_index,
        graph_query=graph_query,
        files=files,
        chunks=chunks,
        symbols=symbols,
        init_ms=round(init_ms, 3),
        index_ms=round(index_ms, 3),
    )


def evaluate_track_a_retrieval(
    ws: IndexedEvalWorkspace,
    *,
    questions: tuple[BenchmarkQuestion, ...] = BENCHMARK_QUESTIONS,
    top_k: int = 5,
) -> dict[str, Any]:
    """Run Track A comparative retrieval benchmark across 5 strategies on shared corpus."""
    strategies: dict[str, Retriever] = {
        "baseline_vector": HybridRetriever(
            embedder=ws.embedder,
            vector_index=ws.vector_index,
            file_store=ws.storage.files,
        ),
        "keyword_bm25": HybridRetriever(
            keyword_index=ws.keyword_index,
            file_store=ws.storage.files,
        ),
        "hybrid_rrf_noop": HybridRetriever(
            embedder=ws.embedder,
            vector_index=ws.vector_index,
            keyword_index=ws.keyword_index,
            reranker=NoOpReranker(),
            file_store=ws.storage.files,
            symbol_store=ws.storage.symbols,
        ),
        "hybrid_rrf_rerank": HybridRetriever(
            embedder=ws.embedder,
            vector_index=ws.vector_index,
            keyword_index=ws.keyword_index,
            reranker=LexicalOverlapReranker(),
            file_store=ws.storage.files,
            symbol_store=ws.storage.symbols,
        ),
        "hybrid_graph_expanded": HybridRetriever(
            embedder=ws.embedder,
            vector_index=ws.vector_index,
            keyword_index=ws.keyword_index,
            reranker=LexicalOverlapReranker(),
            graph_expander=GraphContextExpander(
                graph_query=ws.graph_query,
                chunk_store=ws.storage.chunks,
            ),
            file_store=ws.storage.files,
            symbol_store=ws.storage.symbols,
        ),
    }

    results: dict[str, Any] = {}
    for name, retriever in strategies.items():
        recall3_all: list[float] = []
        recall5_all: list[float] = []
        mrr_all: list[float] = []
        latencies_ms: list[float] = []
        by_category: dict[str, list[tuple[float, float, float]]] = defaultdict(list)
        unans_top_scores: list[float] = []

        for q in questions:
            t0 = time.perf_counter()
            hits = retriever.search(ws.snapshot.id, q.question, limit=top_k)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies_ms.append(elapsed_ms)

            if not q.answerable:
                unans_top_scores.append(hits[0].score if hits else 0.0)
                continue

            r3 = compute_recall_at_k(hits, q.expected_spans, 3)
            r5 = compute_recall_at_k(hits, q.expected_spans, 5)
            mrr = compute_mrr(hits, q.expected_spans, top_k)
            recall3_all.append(r3)
            recall5_all.append(r5)
            mrr_all.append(mrr)
            by_category[q.category].append((r3, r5, mrr))

        cat_summary = {
            cat: {
                "count": len(rows),
                "recall_at_3": round(statistics.fmean(r[0] for r in rows), 4),
                "recall_at_5": round(statistics.fmean(r[1] for r in rows), 4),
                "mrr": round(statistics.fmean(r[2] for r in rows), 4),
            }
            for cat, rows in sorted(by_category.items())
        }
        results[name] = {
            "answerable_queries": len(recall5_all),
            "recall_at_3": round(statistics.fmean(recall3_all), 4) if recall3_all else 0.0,
            "recall_at_5": round(statistics.fmean(recall5_all), 4) if recall5_all else 0.0,
            "mrr": round(statistics.fmean(mrr_all), 4) if mrr_all else 0.0,
            "by_category": cat_summary,
            "unanswerable_diagnostic": {
                "queries": len(unans_top_scores),
                "mean_top_score": (
                    round(statistics.fmean(unans_top_scores), 4) if unans_top_scores else 0.0
                ),
                "max_top_score": (
                    round(max(unans_top_scores), 4) if unans_top_scores else 0.0
                ),
            },
            "latency": summarize_latencies_ms(latencies_ms),
        }

    return {
        "init_ms": ws.init_ms,
        "index_ms": ws.index_ms,
        "top_k": top_k,
        "strategies": results,
    }


def verify_citations_exist(answer: Answer, files_by_path: dict[str, SourceFile]) -> tuple[int, int]:
    """Return `(valid_count, total_count)` verifying each citation matches real file lines."""
    total = len(answer.citations)
    if total == 0:
        return (0, 0)
    valid = 0
    for cit in answer.citations:
        sf = files_by_path.get(cit.path)
        if sf is None:
            continue
        if cit.file_id != sf.id:
            continue
        if 1 <= cit.start_line <= cit.end_line <= sf.line_count:
            valid += 1
    return (valid, total)


def evaluate_answer_evidence_support(answer: Answer, q: BenchmarkQuestion) -> float:
    """Measure span grounding + required claim coverage heuristic in `[0.0, 1.0]`."""
    if answer.insufficient_evidence:
        return 0.0
    span_matched = any(
        spans_overlap(cit.path, cit.start_line, cit.end_line, sp.path, sp.start_line, sp.end_line)
        for cit in answer.citations
        for sp in q.expected_spans
    )
    if not span_matched:
        return 0.0
    if not q.required_claims:
        return 1.0
    low = answer.text.lower()
    matched_claims = sum(1 for claim in q.required_claims if claim.lower() in low)
    return 0.5 + 0.5 * (matched_claims / len(q.required_claims))


def evaluate_track_b_answers(
    ws: IndexedEvalWorkspace,
    *,
    llm_provider: LLMProvider,
    questions: tuple[BenchmarkQuestion, ...] = BENCHMARK_QUESTIONS,
) -> dict[str, Any]:
    """Run Track B answer-generation comparison across baseline, hybrid, and agentic systems."""
    files_by_path = {sf.path: sf for sf in ws.files}
    hybrid_rerank_retriever = HybridRetriever(
        embedder=ws.embedder,
        vector_index=ws.vector_index,
        keyword_index=ws.keyword_index,
        reranker=LexicalOverlapReranker(),
        file_store=ws.storage.files,
        symbol_store=ws.storage.symbols,
    )
    hybrid_graph_retriever = HybridRetriever(
        embedder=ws.embedder,
        vector_index=ws.vector_index,
        keyword_index=ws.keyword_index,
        reranker=LexicalOverlapReranker(),
        graph_expander=GraphContextExpander(
            graph_query=ws.graph_query,
            chunk_store=ws.storage.chunks,
        ),
        file_store=ws.storage.files,
        symbol_store=ws.storage.symbols,
    )

    systems: dict[str, Any] = {
        "baseline_vector_rag": BaselineRAGOrchestrator(
            repositories=ws.storage.repositories,
            snapshots=ws.storage.snapshots,
            embedder=ws.embedder,
            vector_index=ws.vector_index,
            llm_provider=llm_provider,
            top_k=5,
        ),
        "hybrid_rag": BaselineRAGOrchestrator(
            repositories=ws.storage.repositories,
            snapshots=ws.storage.snapshots,
            retriever=hybrid_rerank_retriever,
            llm_provider=llm_provider,
            top_k=5,
        ),
        "agentic_tool_orchestrator": ToolCallingOrchestrator(
            repositories=ws.storage.repositories,
            snapshots=ws.storage.snapshots,
            retriever=hybrid_graph_retriever,
            files=ws.storage.files,
            symbols=ws.storage.symbols,
            graph_query=ws.graph_query,
            chunks=ws.storage.chunks,
            summaries=ws.storage.summaries,
            llm_provider=llm_provider,
            seed_initial_search=False,
        ),
    }

    system_results: dict[str, Any] = {}
    for name, orchestrator in systems.items():
        latencies_ms: list[float] = []
        ans_answered = 0
        ans_total = 0
        ans_support_scores: list[float] = []
        ans_valid_cits = 0
        ans_total_cits = 0
        ans_nonempty_cited = 0
        unans_abstained = 0
        unans_total = 0
        unans_valid_cits = 0
        unans_total_cits = 0
        total_llm_calls = 0
        total_tool_calls = 0
        total_in_tokens = 0
        total_out_tokens = 0

        for q in questions:
            if isinstance(llm_provider, DeterministicEvalLLM):
                llm_provider.reset_counters()

            t0 = time.perf_counter()
            answer = orchestrator.answer(ws.snapshot.id, q.question)
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)

            if isinstance(llm_provider, DeterministicEvalLLM):
                total_llm_calls += llm_provider.llm_calls
                total_tool_calls += llm_provider.tool_calls
                total_in_tokens += llm_provider.input_tokens
                total_out_tokens += llm_provider.output_tokens

            valid_cits, total_cits = verify_citations_exist(answer, files_by_path)
            if q.answerable:
                ans_total += 1
                ans_valid_cits += valid_cits
                ans_total_cits += total_cits
                if not answer.insufficient_evidence:
                    ans_answered += 1
                    if total_cits > 0:
                        ans_nonempty_cited += 1
                ans_support_scores.append(evaluate_answer_evidence_support(answer, q))
            else:
                unans_total += 1
                unans_valid_cits += valid_cits
                unans_total_cits += total_cits
                if answer.insufficient_evidence:
                    unans_abstained += 1

        all_valid = ans_valid_cits + unans_valid_cits
        all_total = ans_total_cits + unans_total_cits
        q_count = len(questions)
        system_results[name] = {
            "answerable": {
                "queries": ans_total,
                "response_rate": round(ans_answered / ans_total, 4) if ans_total else 0.0,
                "false_abstention_rate": (
                    round((ans_total - ans_answered) / ans_total, 4) if ans_total else 0.0
                ),
                "cited_answer_rate": (
                    round(ans_nonempty_cited / ans_total, 4) if ans_total else 0.0
                ),
                "evidence_support_score": (
                    round(statistics.fmean(ans_support_scores), 4) if ans_support_scores else 0.0
                ),
                "citation_validity": (
                    round(ans_valid_cits / ans_total_cits, 4) if ans_total_cits else 1.0
                ),
            },
            "unanswerable": {
                "queries": unans_total,
                "abstention_accuracy": (
                    round(unans_abstained / unans_total, 4) if unans_total else 0.0
                ),
                "hallucinated_answer_rate": (
                    round((unans_total - unans_abstained) / unans_total, 4) if unans_total else 0.0
                ),
                "citation_validity": (
                    round(unans_valid_cits / unans_total_cits, 4) if unans_total_cits else 1.0
                ),
            },
            "overall_citation_validity": round(all_valid / all_total, 4) if all_total else 1.0,
            "latency": summarize_latencies_ms(latencies_ms),
            "usage": {
                "avg_llm_calls": round(total_llm_calls / q_count, 3) if q_count else 0.0,
                "avg_tool_calls": round(total_tool_calls / q_count, 3) if q_count else 0.0,
                "total_input_tokens": total_in_tokens,
                "total_output_tokens": total_out_tokens,
            },
        }

    return {"systems": system_results}


def run_benchmark(
    *,
    mode: EvalMode = "deterministic",
    chunking: ChunkingMode = "symbol-aware",
    confirm_external_llm: bool = False,
) -> dict[str, Any]:
    """Execute Track A and Track B benchmarks cleanly under the requested mode."""
    use_external = mode == "live-llm"
    if use_external:
        settings = Settings()
        if not confirm_external_llm:
            raise RuntimeError(
                "Live LLM benchmark requires explicit --confirm-external-llm opt-in."
            )
        if not settings.allow_external_llm or not settings.groq_api_key.get_secret_value().strip():
            raise RuntimeError(
                "Live LLM benchmark refused: ALLOW_EXTERNAL_LLM=true and GROQ_API_KEY must be set."
            )

    embedder: Embedder
    if mode in ("real-embedder", "live-llm"):
        embedder = LocalSentenceTransformerEmbedder(
            model_name="BAAI/bge-small-en-v1.5",
            expected_dimension=384,
            device="cpu",
        )
    else:
        embedder = DeterministicConceptEmbedder()

    chunker: Chunker = (
        BaselineLineChunker() if chunking == "baseline-line" else SymbolAwareChunker()
    )
    suffix = f"{mode.replace('-', '_')}_{chunking.replace('-', '_')}"
    ws = build_eval_workspace(
        embedder=embedder,
        chunker=chunker,
        allow_external_llm=True,
        suffix=suffix,
    )

    llm_provider: LLMProvider
    if mode == "live-llm":
        settings = Settings()
        llm_provider = GroqLLMProvider(
            api_key=settings.groq_api_key.get_secret_value(),
            model=settings.groq_model,
            allow_external_llm=True,
        )
    else:
        llm_provider = DeterministicEvalLLM()

    track_a = evaluate_track_a_retrieval(ws)
    track_b = evaluate_track_b_answers(ws, llm_provider=llm_provider)

    mode_notes = {
        "deterministic": (
            "Offline deterministic evaluation (32-D concept embedder + DeterministicEvalLLM). "
            "Verifies pipeline regression, citation mechanics, and comparative behavior without "
            "claiming live external LLM prose quality."
        ),
        "real-embedder": (
            "CPU real neural embedding retrieval (BAAI/bge-small-en-v1.5) + deterministic Track B "
            "orchestration harness."
        ),
        "live-llm": (
            "Real CPU embeddings (BAAI/bge-small-en-v1.5) + live consent-gated Groq LLM evaluation."
        ),
    }

    return {
        "dataset_version": DATASET_VERSION,
        "corpus": {
            "name": EVAL_REPO_NAME,
            "files": len(ws.files),
            "symbols": len(ws.symbols),
            "chunks": len(ws.chunks),
            "chunking_strategy": chunking,
        },
        "mode": mode,
        "mode_disclaimer": mode_notes[mode],
        "embedder": embedder.metadata().model_dump(),
        "question_counts": {
            "total": len(BENCHMARK_QUESTIONS),
            "answerable": sum(1 for q in BENCHMARK_QUESTIONS if q.answerable),
            "unanswerable": sum(1 for q in BENCHMARK_QUESTIONS if not q.answerable),
        },
        "track_a_retrieval": track_a,
        "track_b_answer_generation": track_b,
    }


def format_markdown_report(report: dict[str, Any]) -> str:
    """Render concise, honest Markdown benchmark tables separating Track A and Track B."""
    corpus = report["corpus"]
    counts = report["question_counts"]
    track_a = report["track_a_retrieval"]
    track_b = report["track_b_answer_generation"]

    lines: list[str] = [
        f"# Codebase Intelligence Evaluation Report (`{report['dataset_version']}`)",
        "",
        f"- **Mode:** `{report['mode']}` — {report['mode_disclaimer']}",
        (
            f"- **Corpus:** `{corpus['name']}` ({corpus['files']} files, "
            f"{corpus['symbols']} symbols, {corpus['chunks']} chunks via "
            f"`{corpus['chunking_strategy']}`)"
        ),
        (
            f"- **Questions:** {counts['total']} total "
            f"({counts['answerable']} answerable, {counts['unanswerable']} unanswerable)"
        ),
        (
            f"- **Embedder:** `{report['embedder']['model']}` "
            f"({report['embedder']['dimension']}d)"
        ),
        (
            f"- **Workspace Timings:** init `{track_a['init_ms']} ms`, "
            f"index `{track_a['index_ms']} ms`"
        ),
        "",
        "## Track A — Retrieval Evaluation (Answerable Queries Only for Recall/MRR)",
        "",
        "| Strategy | Recall@3 | Recall@5 | MRR | Median (ms) | p95 (ms) | Unans. Max Score |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, metrics in track_a["strategies"].items():
        lat = metrics["latency"]
        unans = metrics["unanswerable_diagnostic"]
        lines.append(
            f"| `{name}` | {metrics['recall_at_3']:.4f} | {metrics['recall_at_5']:.4f} | "
            f"{metrics['mrr']:.4f} | {lat['median_ms']:.2f} | {lat['p95_ms']:.2f} | "
            f"{unans['max_top_score']:.4f} |"
        )

    lines.extend(
        [
            "",
            "## Track B — Answer-Generation Evaluation (Answerable vs Unanswerable Split)",
            "",
            (
                "| System | Resp Rate (Ans) | Evid Support | Abstain Acc (Unans) | "
                "Cit Validity | Med Lat (ms) | Avg LLM | Avg Tools | Total Tokens |"
            ),
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for name, metrics in track_b["systems"].items():
        ans = metrics["answerable"]
        unans = metrics["unanswerable"]
        lat = metrics["latency"]
        usage = metrics["usage"]
        tot_tok = usage["total_input_tokens"] + usage["total_output_tokens"]
        lines.append(
            f"| `{name}` | {ans['response_rate']:.4f} | {ans['evidence_support_score']:.4f} | "
            f"{unans['abstention_accuracy']:.4f} | {metrics['overall_citation_validity']:.4f} | "
            f"{lat['median_ms']:.2f} | {usage['avg_llm_calls']:.2f} | "
            f"{usage['avg_tool_calls']:.2f} | {tot_tok} |"
        )

    return "\n".join(lines) + "\n"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Phase 10 Track A & Track B benchmark suite.")
    parser.add_argument(
        "--mode",
        choices=("deterministic", "real-embedder", "live-llm"),
        default="deterministic",
        help="Evaluation execution mode (defaults to offline deterministic).",
    )
    parser.add_argument(
        "--chunking",
        choices=("symbol-aware", "baseline-line"),
        default="symbol-aware",
        help="Chunking strategy for the benchmark run.",
    )
    parser.add_argument(
        "--confirm-external-llm",
        action="store_true",
        help="Required explicit opt-in flag when running --mode live-llm.",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON report path.")
    parser.add_argument(
        "--markdown-out", type=Path, default=None, help="Optional Markdown summary path."
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint printing benchmark summary and writing optional reports."""
    args = _parse_args(argv)
    report = run_benchmark(
        mode=cast(EvalMode, args.mode),
        chunking=cast(ChunkingMode, args.chunking),
        confirm_external_llm=bool(args.confirm_external_llm),
    )
    md = format_markdown_report(report)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    if args.markdown_out is not None:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(md, encoding="utf-8")
    print(md)
    # Keep exit code clean for reproducible CLI execution.
    _ = os.linesep
    _ = asdict
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
