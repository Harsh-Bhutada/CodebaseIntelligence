"""Tests verifying Phase 10 evaluation metrics, cross-chunker span mapping, and Track A/B runs."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

import pytest

from app.contracts.models import (
    Answer,
    Chunk,
    Citation,
    RetrievalMethod,
    SearchHit,
    SourceFile,
)
from app.parsing.chunker import BaselineLineChunker
from app.parsing.symbol_chunker import SymbolAwareChunker
from tests.evaluation.benchmark_dataset import (
    BENCHMARK_QUESTIONS,
    DATASET_VERSION,
    EVAL_CORPUS_FILES,
    BenchmarkQuestion,
    EvidenceSpan,
)
from tests.evaluation.runner import (
    DeterministicConceptEmbedder,
    DeterministicEvalLLM,
    build_eval_workspace,
    compute_mrr,
    compute_recall_at_k,
    evaluate_answer_evidence_support,
    format_markdown_report,
    main,
    run_benchmark,
    spans_overlap,
)


def _hit(chunk_key: str, path: str, start_line: int, end_line: int, score: float) -> SearchHit:
    ns = uuid.UUID("d2222222-2222-4222-8222-222222222222")
    cid = str(uuid.uuid5(ns, chunk_key))
    sid = str(uuid.uuid5(ns, "snap-test"))
    fid = str(uuid.uuid5(ns, "file-test"))
    return SearchHit(
        chunk=Chunk(
            id=cid,
            snapshot_id=sid,
            file_id=fid,
            path=path,
            start_line=start_line,
            end_line=end_line,
            text=f"# span {start_line}-{end_line}",
            symbol_id=None,
            content_hash=f"sha256:{cid}",
        ),
        score=score,
        retrieval_method=RetrievalMethod.HYBRID,
    )


def test_benchmark_dataset_integrity_and_span_bounds() -> None:
    """Dataset spans must resolve within corpus bounds and keep answerable/unanswerable pure."""
    assert DATASET_VERSION == "eval-p10-v1"
    assert len(BENCHMARK_QUESTIONS) == 42

    ids = {q.id for q in BENCHMARK_QUESTIONS}
    assert len(ids) == 42

    answerable = [q for q in BENCHMARK_QUESTIONS if q.answerable]
    unanswerable = [q for q in BENCHMARK_QUESTIONS if not q.answerable]
    assert len(answerable) == 36
    assert len(unanswerable) == 6

    for q in answerable:
        assert not q.expected_abstention
        assert len(q.expected_spans) >= 1
        assert len(q.required_claims) >= 1
        for span in q.expected_spans:
            assert span.path in EVAL_CORPUS_FILES
            total_lines = len(EVAL_CORPUS_FILES[span.path].splitlines())
            assert 1 <= span.start_line <= span.end_line <= total_lines

    for q in unanswerable:
        assert q.expected_abstention is True
        assert q.expected_spans == ()
        assert q.expected_files == ()


def test_recall_at_k_deduplicates_multiple_hits_in_same_expected_span() -> None:
    """Multiple overlapping chunks matching one ground-truth span count only once."""
    expected = (
        EvidenceSpan(path="sentinel/rate_limiter.py", start_line=15, end_line=35),
        EvidenceSpan(path="sentinel/crypto_tokens.py", start_line=30, end_line=55),
    )
    hits = [
        _hit("c1", "sentinel/rate_limiter.py", 15, 25, 0.9),
        _hit("c2", "sentinel/rate_limiter.py", 22, 35, 0.8),
        _hit("c3", "sentinel/rate_limiter.py", 18, 30, 0.7),
    ]
    recall = compute_recall_at_k(hits, expected, 3)
    assert recall == pytest.approx(0.5)
    assert 0.0 <= recall <= 1.0
    assert compute_mrr(hits, expected, 3) == pytest.approx(1.0)


def test_canonical_span_matching_across_line_and_symbol_chunkers() -> None:
    """Cross-chunker comparison must align on canonical source line spans, not chunk IDs."""
    ws_sym = build_eval_workspace(
        embedder=DeterministicConceptEmbedder(),
        chunker=SymbolAwareChunker(),
        suffix="sym",
    )
    ws_line = build_eval_workspace(
        embedder=DeterministicConceptEmbedder(),
        chunker=BaselineLineChunker(),
        suffix="line",
    )
    target = EvidenceSpan(path="sentinel/transfer_service.py", start_line=35, end_line=70)
    sym_hits = [
        c
        for c in ws_sym.chunks
        if spans_overlap(
            c.path, c.start_line, c.end_line, target.path, target.start_line, target.end_line
        )
    ]
    line_hits = [
        c
        for c in ws_line.chunks
        if spans_overlap(
            c.path, c.start_line, c.end_line, target.path, target.start_line, target.end_line
        )
    ]
    assert sym_hits and line_hits
    assert {c.id for c in sym_hits}.isdisjoint({c.id for c in line_hits})


def test_deterministic_benchmark_track_a_and_track_b_end_to_end() -> None:
    """Execute full Track A + Track B benchmark and validate structural metrics and abstention."""
    report = run_benchmark(mode="deterministic")
    assert report["dataset_version"] == DATASET_VERSION
    assert report["question_counts"] == {"total": 42, "answerable": 36, "unanswerable": 6}

    track_a = report["track_a_retrieval"]["strategies"]
    expected_strategies = {
        "baseline_vector",
        "keyword_bm25",
        "hybrid_rrf_noop",
        "hybrid_rrf_rerank",
        "hybrid_graph_expanded",
    }
    assert set(track_a.keys()) == expected_strategies
    for metrics in track_a.values():
        assert metrics["answerable_queries"] == 36
        assert 0.0 < metrics["recall_at_3"] <= metrics["recall_at_5"] <= 1.0
        assert 0.0 < metrics["mrr"] <= 1.0
        assert metrics["unanswerable_diagnostic"]["queries"] == 6
        assert metrics["latency"]["p95_ms"] >= metrics["latency"]["median_ms"] >= 0.0

    # Hybrid retrieval should not trail pure vector baseline in deterministic concept/symbol mix.
    assert track_a["hybrid_rrf_rerank"]["recall_at_5"] >= track_a["baseline_vector"]["recall_at_5"]

    track_b = report["track_b_answer_generation"]["systems"]
    assert set(track_b.keys()) == {
        "baseline_vector_rag",
        "hybrid_rag",
        "agentic_tool_orchestrator",
    }
    for name, sys_metrics in track_b.items():
        assert sys_metrics["overall_citation_validity"] == 1.0, f"{name} broke citation validity"
        assert sys_metrics["answerable"]["queries"] == 36
        assert sys_metrics["unanswerable"]["queries"] == 6
        assert sys_metrics["unanswerable"]["abstention_accuracy"] == 1.0
        assert sys_metrics["unanswerable"]["hallucinated_answer_rate"] == 0.0

    agentic = track_b["agentic_tool_orchestrator"]
    baseline_b = track_b["baseline_vector_rag"]
    assert agentic["answerable"]["response_rate"] >= 0.8
    assert (
        agentic["answerable"]["response_rate"] >= baseline_b["answerable"]["response_rate"]
    )
    assert agentic["answerable"]["evidence_support_score"] >= 0.5
    assert agentic["usage"]["avg_tool_calls"] >= 1.0
    assert agentic["usage"]["avg_llm_calls"] >= 2.0


def test_inappropriate_abstention_and_missing_citation_penalties() -> None:
    """Inappropriate abstention and ungrounded citations must lower support score."""
    q = BenchmarkQuestion(
        id="q_check",
        question="Inspect check_allowance.",
        category="exact_symbol_lookup",
        answerable=True,
        expected_spans=(EvidenceSpan(path="sentinel/rate_limiter.py", start_line=15, end_line=25),),
        expected_files=("sentinel/rate_limiter.py",),
        expected_symbols=("SlidingWindowLimiter.check_allowance",),
        required_claims=("prune", "RateLimitExceededError"),
        expected_abstention=False,
    )
    abstained = Answer(
        text="Insufficient evidence",
        citations=[],
        insufficient_evidence=True,
    )
    assert evaluate_answer_evidence_support(abstained, q) == 0.0

    wrong_span_answer = Answer(
        text="Prune raises RateLimitExceededError.",
        citations=[
            Citation(
                file_id=str(uuid.uuid5(uuid.UUID("d2222222-2222-4222-8222-222222222222"), "f1")),
                path="sentinel/errors.py",
                start_line=1,
                end_line=5,
                chunk_id=str(uuid.uuid5(uuid.UUID("d2222222-2222-4222-8222-222222222222"), "c1")),
            )
        ],
        insufficient_evidence=False,
    )
    assert evaluate_answer_evidence_support(wrong_span_answer, q) == 0.0


def test_snapshot_isolation_and_live_llm_consent_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Retrieval across two snapshots never leaks hits, and --mode live-llm refuses opt-out."""
    ws_a = build_eval_workspace(embedder=DeterministicConceptEmbedder(), suffix="iso_a")
    ws_b = build_eval_workspace(embedder=DeterministicConceptEmbedder(), suffix="iso_b")

    from app.retrieval.hybrid import HybridRetriever

    retriever = HybridRetriever(
        embedder=ws_a.embedder,
        vector_index=ws_a.vector_index,
        keyword_index=ws_a.keyword_index,
        file_store=ws_a.storage.files,
    )
    hits_a = retriever.search(ws_a.snapshot.id, "SlidingWindowLimiter", 5)
    assert hits_a and all(h.chunk.snapshot_id == ws_a.snapshot.id for h in hits_a)
    assert retriever.search(ws_b.snapshot.id, "SlidingWindowLimiter", 5) == []

    monkeypatch.setenv("ALLOW_EXTERNAL_LLM", "false")
    monkeypatch.setenv("GROQ_API_KEY", "")
    with pytest.raises(RuntimeError, match="confirm-external-llm"):
        run_benchmark(mode="live-llm", confirm_external_llm=False)
    with pytest.raises(RuntimeError, match="ALLOW_EXTERNAL_LLM=true"):
        run_benchmark(mode="live-llm", confirm_external_llm=True)


def test_runner_cli_outputs_clean_markdown_and_json_without_secrets(tmp_path: Path) -> None:
    """Runner CLI writes valid JSON and Markdown reports containing zero secret/path leakage."""
    json_out = tmp_path / "bench.json"
    md_out = tmp_path / "bench.md"
    exit_code = main(
        [
            "--mode",
            "deterministic",
            "--json-out",
            str(json_out),
            "--markdown-out",
            str(md_out),
        ]
    )
    assert exit_code == 0
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    md = md_out.read_text(encoding="utf-8")
    assert format_markdown_report(payload).strip() in md
    assert "Track A — Retrieval Evaluation" in md
    assert "Track B — Answer-Generation Evaluation" in md
    assert not re.search(r"(gsk_[A-Za-z0-9]+|sk-[A-Za-z0-9]+|postgresql\+psycopg://)", md)

    # Confirm SourceFile model compatibility used inside verification.
    assert isinstance(EVAL_CORPUS_FILES["sentinel/config.py"], str)
    _ = DeterministicEvalLLM()
    _ = SourceFile
