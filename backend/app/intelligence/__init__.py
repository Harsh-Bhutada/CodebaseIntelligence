"""Intelligence pipelines: baseline RAG, tool-calling orchestrator, summaries, and reports."""

from app.intelligence.baseline_rag import BaselineRAGOrchestrator
from app.intelligence.budgets import (
    ExecutionBudgetTracker,
    escape_untrusted_text,
    estimate_messages_tokens,
    estimate_text_tokens,
    sanitize_chat_history,
)
from app.intelligence.orchestrator import ToolCallingOrchestrator
from app.intelligence.prompts import (
    DEFAULT_SUMMARY_PROMPT_VERSION,
    build_model_version_key,
)
from app.intelligence.reporter import HierarchicalSummaryService
from app.intelligence.summarizer import (
    ROOT_MODULE_SCOPE_ID,
    HierarchicalSummaryResult,
    HierarchicalSummarySummarizer,
    SummaryCoverageStats,
    canonical_module_scope_id,
)
from app.intelligence.tools import (
    ObservedChunkSpan,
    ObservedSpanTracker,
    SnapshotToolRegistry,
)

__all__ = [
    "BaselineRAGOrchestrator",
    "DEFAULT_SUMMARY_PROMPT_VERSION",
    "ExecutionBudgetTracker",
    "HierarchicalSummaryResult",
    "HierarchicalSummaryService",
    "HierarchicalSummarySummarizer",
    "ObservedChunkSpan",
    "ObservedSpanTracker",
    "ROOT_MODULE_SCOPE_ID",
    "SnapshotToolRegistry",
    "SummaryCoverageStats",
    "ToolCallingOrchestrator",
    "build_model_version_key",
    "canonical_module_scope_id",
    "escape_untrusted_text",
    "estimate_messages_tokens",
    "estimate_text_tokens",
    "sanitize_chat_history",
]
