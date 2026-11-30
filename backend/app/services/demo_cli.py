"""Minimal Python CLI demo entrypoint supporting integrated and baseline modes."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.core.config import get_settings
from app.ingestion.local import LocalRepositoryReader
from app.llm.groq_provider import GroqLLMProvider
from app.parsing.chunker import BaselineLineChunker
from app.retrieval.embedder import LocalSentenceTransformerEmbedder
from app.retrieval.vector_index import ChromaVectorIndex
from app.services.analysis_engine import IntegratedAnalysisEngine
from app.services.vertical_slice import VerticalSliceService


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Local ingestion, static analysis, hybrid retrieval, and RAG CLI."
    )
    parser.add_argument("--root", required=True, help="Approved local root directory.")
    parser.add_argument("--repo", required=True, help="Relative repository path under --root.")
    parser.add_argument("--question", required=True, help="Question to ask about the repository.")
    parser.add_argument(
        "--mode",
        choices=("integrated", "baseline"),
        default="integrated",
        help="Pipeline mode: integrated (AST + graph + hybrid) or baseline (Phase 01).",
    )
    parser.add_argument(
        "--allow-external-llm",
        action="store_true",
        help="Explicitly allow sending retrieved code snippets to configured Groq model.",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    root_path = Path(args.root).resolve(strict=True)
    llm_allowed = args.allow_external_llm and settings.allow_external_llm

    reader = LocalRepositoryReader(
        allowed_roots=[root_path],
        max_files=settings.max_files,
        max_file_bytes=settings.max_file_bytes,
        max_total_bytes=settings.max_total_bytes,
    )
    embedder = LocalSentenceTransformerEmbedder(
        model_name=settings.embedding_model,
        expected_dimension=settings.embedding_dimension,
        model_revision=settings.embedding_model_revision,
        normalize=settings.embedding_normalize,
        device=settings.embedding_device,
    )
    vector_index = ChromaVectorIndex(persist_dir=None)
    llm_provider = GroqLLMProvider(
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        allow_external_llm=llm_allowed,
        timeout_seconds=settings.provider_timeout_seconds,
    )

    if args.mode == "baseline":
        service = VerticalSliceService(
            reader=reader,
            chunker=BaselineLineChunker(),
            embedder=embedder,
            vector_index=vector_index,
            llm_provider=llm_provider,
            top_k=settings.default_search_hits,
        )
        repo, snapshot = service.ingest_local(args.repo, allow_external_llm=llm_allowed)
        if not llm_allowed:
            query_vec = embedder.embed([args.question])[0]
            hits = vector_index.search(snapshot.id, query_vec, limit=5)
            print(
                json.dumps(
                    {
                        "mode": "baseline_offline_retrieval_only",
                        "repo_id": repo.id,
                        "snapshot_id": snapshot.id,
                        "hits": [
                            {
                                "path": h.chunk.path,
                                "start_line": h.chunk.start_line,
                                "end_line": h.chunk.end_line,
                                "score": round(h.score, 4),
                            }
                            for h in hits
                        ],
                    },
                    indent=2,
                )
            )
            return 0
        answer = service.ask(snapshot.id, args.question)
        print(json.dumps(answer.model_dump(mode="json"), indent=2))
        return 0

    engine = IntegratedAnalysisEngine.create_in_memory(
        reader=reader,
        embedder=embedder,
        vector_index=vector_index,
        llm_provider=llm_provider,
        top_k=settings.default_search_hits,
    )
    result = engine.ingest_local(args.repo, allow_external_llm=llm_allowed)

    if not llm_allowed:
        hits = engine.search(result.snapshot.id, args.question, limit=5)
        print(
            json.dumps(
                {
                    "mode": "integrated_offline_retrieval_only",
                    "repo_id": result.repository.id,
                    "snapshot_id": result.snapshot.id,
                    "symbols": len(result.symbols),
                    "chunks": len(result.chunks),
                    "edges": len(result.graph.edges),
                    "diagnostics": len(result.diagnostics),
                    "hits": [
                        {
                            "path": h.chunk.path,
                            "start_line": h.chunk.start_line,
                            "end_line": h.chunk.end_line,
                            "method": h.retrieval_method.value,
                            "score": round(h.score, 4),
                        }
                        for h in hits
                    ],
                },
                indent=2,
            )
        )
        return 0

    answer = engine.ask(result.snapshot.id, args.question)
    print(json.dumps(answer.model_dump(mode="json"), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
