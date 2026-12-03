"""Controlled single-loop tool-calling Q&A orchestrator implementing Orchestrator."""

from __future__ import annotations

from collections.abc import Sequence

from app.contracts.models import (
    Answer,
    Chunk,
    Citation,
    EntityId,
    LLMMessage,
    LLMMessageRole,
    SnapshotStatus,
)
from app.contracts.protocols import (
    ChunkStore,
    FileStore,
    GraphQuery,
    LLMProvider,
    RepositoryStore,
    Retriever,
    SnapshotStore,
    SummaryStore,
    SymbolStore,
)
from app.core.errors import (
    BudgetExceededError,
    InvalidInputError,
    NotFoundError,
    ProviderUnavailableError,
    SnapshotNotReadyError,
)
from app.intelligence.budgets import (
    ExecutionBudgetTracker,
    escape_untrusted_text,
    estimate_messages_tokens,
    sanitize_chat_history,
)
from app.intelligence.prompts import (
    QA_ANSWER_RESPONSE_SCHEMA,
    QA_EXPLORATION_SYSTEM_PROMPT,
    QA_FINAL_SYNTHESIS_INSTRUCTION,
    QAAnswerPayload,
    QACitationRefPayload,
    generate_validated_json,
    validate_structured_json,
)
from app.intelligence.tools import ObservedSpanTracker, SnapshotToolRegistry


class ToolCallingOrchestrator:
    """Bounded tool-calling Q&A orchestrator with strict snapshot and span grounding."""

    def __init__(
        self,
        *,
        repositories: RepositoryStore,
        snapshots: SnapshotStore,
        retriever: Retriever,
        files: FileStore,
        symbols: SymbolStore,
        graph_query: GraphQuery,
        chunks: ChunkStore,
        summaries: SummaryStore,
        llm_provider: LLMProvider,
        max_tool_rounds: int = 6,
        max_tool_calls_per_turn: int = 12,
        max_consecutive_invalid_tool_calls: int = 3,
        max_tool_response_chars: int = 4000,
        max_context_chars: int = 16_000,
        max_turn_tokens: int = 24_000,
        reserved_synthesis_tokens: int = 1024,
        max_history_messages: int = 20,
        max_history_message_chars: int = 4000,
        seed_initial_search: bool = False,
        seed_top_k: int = 4,
    ) -> None:
        if max_tool_rounds < 1:
            raise InvalidInputError("max_tool_rounds must be >= 1.")
        if max_tool_calls_per_turn < 1:
            raise InvalidInputError("max_tool_calls_per_turn must be >= 1.")
        if max_consecutive_invalid_tool_calls < 1:
            raise InvalidInputError("max_consecutive_invalid_tool_calls must be >= 1.")
        if max_context_chars < 1000:
            raise InvalidInputError("max_context_chars must be >= 1000.")
        if max_turn_tokens < 500:
            raise InvalidInputError("max_turn_tokens must be >= 500.")
        if reserved_synthesis_tokens < 128 or reserved_synthesis_tokens >= max_turn_tokens:
            raise InvalidInputError("reserved_synthesis_tokens must be in [128, max_turn_tokens).")

        self._repositories = repositories
        self._snapshots = snapshots
        self._files = files
        self._chunks = chunks
        self._retriever = retriever
        self._llm_provider = llm_provider
        self._max_tool_rounds = max_tool_rounds
        self._max_tool_calls_per_turn = max_tool_calls_per_turn
        self._max_consecutive_invalid_tool_calls = max_consecutive_invalid_tool_calls
        self._max_context_chars = max_context_chars
        self._max_turn_tokens = max_turn_tokens
        self._reserved_synthesis_tokens = reserved_synthesis_tokens
        self._max_history_messages = max_history_messages
        self._max_history_message_chars = max_history_message_chars
        self._seed_initial_search = seed_initial_search
        self._seed_top_k = seed_top_k

        self._registry = SnapshotToolRegistry(
            retriever=retriever,
            files=files,
            symbols=symbols,
            graph_query=graph_query,
            chunks=chunks,
            summaries=summaries,
            max_tool_response_chars=max_tool_response_chars,
        )

    @property
    def registry(self) -> SnapshotToolRegistry:
        """Expose read-only tool definitions for inspection and testing."""
        return self._registry

    def answer(
        self,
        snapshot_id: EntityId,
        question: str,
        history: Sequence[LLMMessage] | None = None,
    ) -> Answer:
        """Answer a repository question using allowlisted read-only tools and strict citations."""
        clean_question = question.strip()
        if not clean_question:
            raise InvalidInputError("Question must be non-empty.")

        snapshot = self._snapshots.get(snapshot_id)
        if snapshot is None:
            raise NotFoundError("Snapshot not found.", details={"snapshot_id": snapshot_id})
        if snapshot.status != SnapshotStatus.READY:
            raise SnapshotNotReadyError(
                "Snapshot is not ready for queries.",
                details={"snapshot_id": snapshot_id, "status": snapshot.status.value},
            )

        repo = self._repositories.get(snapshot.repo_id)
        if repo is None:
            raise NotFoundError("Repository not found.", details={"repo_id": snapshot.repo_id})
        if not repo.allow_external_llm:
            raise ProviderUnavailableError(
                "External LLM access is not permitted for this repository.",
                details={"repo_id": repo.id},
            )

        span_tracker = ObservedSpanTracker()
        budget = ExecutionBudgetTracker(
            max_calls=self._max_tool_rounds + 2,
            max_total_tokens=self._max_turn_tokens,
        )
        warnings: list[str] = []

        safe_history = sanitize_chat_history(
            history,
            max_messages=self._max_history_messages,
            max_message_chars=self._max_history_message_chars,
        )
        messages = self._build_initial_messages(
            snapshot_id=snapshot_id,
            question=clean_question,
            history=safe_history,
            span_tracker=span_tracker,
        )
        question_anchor_index = len(messages) - 1

        total_tool_calls = 0
        invalid_streak = 0
        tool_defs = list(self._registry.definitions)

        for round_idx in range(self._max_tool_rounds):
            est_prompt = estimate_messages_tokens(messages, tools=tool_defs)
            synthesis_reserve = self._reserved_synthesis_tokens
            if round_idx > 0 and span_tracker.has_any_evidence:
                synthesis_reserve += estimate_messages_tokens(
                    self._build_synthesis_messages(messages)
                )
            if not budget.can_afford(
                est_prompt,
                min_output_tokens=256,
                reserve_tokens=synthesis_reserve,
                reserve_calls=1,
            ):
                if budget.calls_used == 0 and not budget.can_afford(
                    est_prompt, min_output_tokens=1
                ):
                    budget.require_afford(est_prompt, operation="initial_qa_turn")
                warnings.append("budget_reserved_for_synthesis")
                break

            result = self._llm_provider.generate(
                messages,
                tools=tool_defs,
                response_schema=None,
            )
            budget.record(
                result.usage,
                estimated_prompt_tokens=est_prompt,
                completion_text=result.text,
            )

            if result.tool_calls:
                remaining_slots = self._max_tool_calls_per_turn - total_tool_calls
                if remaining_slots <= 0:
                    warnings.append("max_tool_calls_reached")
                    break

                batch_calls = list(result.tool_calls[:remaining_slots])
                if len(result.tool_calls) > remaining_slots:
                    warnings.append("tool_batch_truncated_to_limit")

                messages.append(
                    LLMMessage(
                        role=LLMMessageRole.ASSISTANT,
                        content=result.text or "",
                        tool_calls=batch_calls,
                    )
                )

                for tc in batch_calls:
                    total_tool_calls += 1
                    tool_json, is_error = self._registry.execute(
                        snapshot_id=snapshot_id,
                        tool_call=tc,
                        span_tracker=span_tracker,
                    )
                    tool_payload = (
                        f"<untrusted_repo_evidence tool=\"{tc.name}\">\n"
                        f"{tool_json}\n"
                        "</untrusted_repo_evidence>"
                    )
                    messages.append(
                        LLMMessage(
                            role=LLMMessageRole.TOOL,
                            tool_call_id=tc.id,
                            content=tool_payload,
                        )
                    )
                    if is_error:
                        invalid_streak += 1
                        if invalid_streak >= self._max_consecutive_invalid_tool_calls:
                            warnings.append("invalid_tool_loop_halted")
                            break
                    else:
                        invalid_streak = 0

                question_anchor_index = self._trim_conversation_window(
                    messages, question_anchor_index=question_anchor_index
                )
                if invalid_streak >= self._max_consecutive_invalid_tool_calls:
                    break
                if total_tool_calls >= self._max_tool_calls_per_turn:
                    warnings.append("max_tool_calls_reached")
                    break
                if round_idx == self._max_tool_rounds - 1:
                    warnings.append("max_tool_rounds_reached")
                continue

            # No tool calls: attempt direct structured JSON parse from assistant response.
            try:
                payload = validate_structured_json(result.text, QAAnswerPayload)
                return self._build_verified_answer(
                    snapshot_id=snapshot_id,
                    payload=payload,
                    span_tracker=span_tracker,
                    warnings=warnings,
                )
            except InvalidInputError:
                messages.append(
                    LLMMessage(role=LLMMessageRole.ASSISTANT, content=result.text[:2000])
                )
                break

        return self._finalize_without_further_tools(
            snapshot_id=snapshot_id,
            messages=messages,
            span_tracker=span_tracker,
            budget=budget,
            warnings=warnings,
        )

    def _build_initial_messages(
        self,
        *,
        snapshot_id: EntityId,
        question: str,
        history: list[LLMMessage],
        span_tracker: ObservedSpanTracker,
    ) -> list[LLMMessage]:
        seed_block = ""
        if self._seed_initial_search:
            hits = self._retriever.search(snapshot_id, question, self._seed_top_k)
            snippets: list[str] = []
            for hit in hits:
                lines = hit.chunk.text.splitlines()[:30]
                if not lines:
                    continue
                shown_end = hit.chunk.start_line + len(lines) - 1
                span_tracker.record_shown_span(
                    hit.chunk,
                    shown_start_line=hit.chunk.start_line,
                    shown_end_line=shown_end,
                )
                body = "\n".join(
                    f"{hit.chunk.start_line + idx}: {escape_untrusted_text(line)}"
                    for idx, line in enumerate(lines)
                )
                snippets.append(
                    f"<untrusted_repo_evidence chunk_id=\"{hit.chunk.id}\" "
                    f"path=\"{escape_untrusted_text(hit.chunk.path)}\" "
                    f"start_line=\"{hit.chunk.start_line}\" end_line=\"{shown_end}\">\n"
                    f"{body}\n"
                    "</untrusted_repo_evidence>"
                )
            if snippets:
                seed_block = "Initial retrieved snippets:\n" + "\n".join(snippets) + "\n\n"

        user_content = f"{seed_block}Question: {question}"
        messages: list[LLMMessage] = [
            LLMMessage(role=LLMMessageRole.SYSTEM, content=QA_EXPLORATION_SYSTEM_PROMPT),
            *history,
            LLMMessage(role=LLMMessageRole.USER, content=user_content),
        ]
        # Drop oldest history items if combined initial message exceeds max_context_chars.
        while len(messages) > 2 and self._total_chars(messages) > self._max_context_chars:
            messages.pop(1)
        return messages

    @staticmethod
    def _total_chars(messages: Sequence[LLMMessage]) -> int:
        return sum(len(msg.content) for msg in messages)

    def _trim_conversation_window(
        self, messages: list[LLMMessage], *, question_anchor_index: int
    ) -> int:
        """Trim oldest history or complete assistant/tool groups to stay within char budget."""
        anchor = question_anchor_index
        # 1. Trim oldest history turns before the active USER question anchor first.
        while anchor > 1 and self._total_chars(messages) > self._max_context_chars:
            messages.pop(1)
            anchor -= 1

        # 2. Trim oldest complete assistant+tool exchange groups while preserving newest turns.
        while (
            len(messages) > anchor + 3
            and self._total_chars(messages) > self._max_context_chars
        ):
            start = anchor + 1
            if messages[start].role == LLMMessageRole.ASSISTANT:
                end = start + 1
                while end < len(messages) and messages[end].role == LLMMessageRole.TOOL:
                    end += 1
                if end >= len(messages):
                    break
                del messages[start:end]
            else:
                messages.pop(start)
        return anchor

    def _build_synthesis_messages(
        self,
        messages: Sequence[LLMMessage],
        *,
        max_evidence_chars: int | None = None,
    ) -> list[LLMMessage]:
        """Flatten gathered TOOL evidence into a tool-free synthesis conversation."""
        char_limit = self._max_context_chars if max_evidence_chars is None else max_evidence_chars
        tool_evidence = [
            msg.content
            for msg in messages
            if msg.role == LLMMessageRole.TOOL and msg.content.strip()
        ]
        synthesis_messages = [
            msg
            for msg in messages
            if msg.role != LLMMessageRole.TOOL and not msg.tool_calls
        ]
        if tool_evidence:
            # Prefer the most recent detailed evidence chunks when trimming to fit tight budgets.
            selected: list[str] = []
            used_chars = 0
            for snippet in reversed(tool_evidence):
                addition = len(snippet) + (2 if selected else 0)
                if used_chars + addition <= char_limit:
                    selected.append(snippet)
                    used_chars += addition
                elif not selected and char_limit > 0:
                    selected.append(snippet[:char_limit])
                    break
            evidence_blob = "\n\n".join(reversed(selected))
            final_user = (
                f"Collected snapshot evidence:\n{evidence_blob}\n\n"
                f"{QA_FINAL_SYNTHESIS_INSTRUCTION}"
            )
        else:
            final_user = QA_FINAL_SYNTHESIS_INSTRUCTION
        synthesis_messages.append(LLMMessage(role=LLMMessageRole.USER, content=final_user))
        return synthesis_messages

    def _finalize_without_further_tools(
        self,
        *,
        snapshot_id: EntityId,
        messages: list[LLMMessage],
        span_tracker: ObservedSpanTracker,
        budget: ExecutionBudgetTracker,
        warnings: list[str],
    ) -> Answer:
        if not span_tracker.has_any_evidence:
            warnings.append("no_verified_evidence")
            return Answer(
                text="Insufficient verified evidence in the indexed snapshot to answer.",
                citations=[],
                insufficient_evidence=True,
                warnings=sorted(set(warnings)),
            )

        synthesis_messages = self._build_synthesis_messages(messages)
        min_output_tokens = 128
        est_synthesis = estimate_messages_tokens(synthesis_messages)
        if not budget.can_afford(est_synthesis, min_output_tokens=min_output_tokens):
            max_prompt_tokens = budget.remaining_tokens - min_output_tokens
            base_tokens = estimate_messages_tokens(
                self._build_synthesis_messages(messages, max_evidence_chars=0)
            )
            allowed_evidence_tokens = max(0, max_prompt_tokens - base_tokens)
            if allowed_evidence_tokens >= 100:
                synthesis_messages = self._build_synthesis_messages(
                    messages, max_evidence_chars=allowed_evidence_tokens * 3
                )
        try:
            payload = generate_validated_json(
                llm_provider=self._llm_provider,
                messages=synthesis_messages,
                response_schema=QA_ANSWER_RESPONSE_SCHEMA,
                model_cls=QAAnswerPayload,
                budget=budget,
                min_output_tokens=min_output_tokens,
                allow_repair=True,
            )
        except BudgetExceededError:
            warnings.append("token_budget_exhausted")
            return Answer(
                text=(
                    "Insufficient remaining token budget to synthesize a verified answer "
                    "for this query."
                ),
                citations=[],
                insufficient_evidence=True,
                warnings=sorted(set(warnings)),
            )
        except ProviderUnavailableError as exc:
            # Only swallow malformed JSON final-synthesis failures gracefully; re-raise outages.
            if "JSON" in str(exc) or "format repair" in str(exc):
                warnings.append("malformed_llm_response")
                return Answer(
                    text=(
                        "Insufficient verified evidence: model response could not be validated "
                        "against the structured citation schema."
                    ),
                    citations=[],
                    insufficient_evidence=True,
                    warnings=sorted(set(warnings)),
                )
            raise

        return self._build_verified_answer(
            snapshot_id=snapshot_id,
            payload=payload,
            span_tracker=span_tracker,
            warnings=warnings,
        )

    def _validate_citation_refs(
        self,
        *,
        snapshot_id: EntityId,
        refs: Sequence[QACitationRefPayload],
        chunks_by_id: dict[EntityId, Chunk],
        span_tracker: ObservedSpanTracker,
    ) -> tuple[list[Citation], int]:
        valid: list[Citation] = []
        dropped = 0
        seen: set[tuple[str, int, int]] = set()

        for ref in refs:
            if ref.end_line < ref.start_line:
                dropped += 1
                continue
            if not span_tracker.is_span_observed(ref.chunk_id, ref.start_line, ref.end_line):
                dropped += 1
                continue

            chunk = chunks_by_id.get(ref.chunk_id)
            if chunk is None or chunk.snapshot_id != snapshot_id:
                dropped += 1
                continue
            if ref.start_line < chunk.start_line or ref.end_line > chunk.end_line:
                dropped += 1
                continue

            source_file = self._files.get(snapshot_id, chunk.file_id)
            if source_file is None or source_file.path != chunk.path:
                dropped += 1
                continue
            if source_file.line_count > 0 and ref.end_line > source_file.line_count:
                dropped += 1
                continue

            key = (chunk.id, ref.start_line, ref.end_line)
            if key in seen:
                continue
            seen.add(key)
            valid.append(
                Citation(
                    file_id=chunk.file_id,
                    path=chunk.path,
                    start_line=ref.start_line,
                    end_line=ref.end_line,
                    chunk_id=chunk.id,
                )
            )
        return valid, dropped

    def _build_verified_answer(
        self,
        *,
        snapshot_id: EntityId,
        payload: QAAnswerPayload,
        span_tracker: ObservedSpanTracker,
        warnings: list[str],
    ) -> Answer:
        all_refs: list[QACitationRefPayload] = list(payload.citations)
        for claim in payload.claims:
            all_refs.extend(claim.citations)

        cited_ids = list(dict.fromkeys(ref.chunk_id for ref in all_refs))
        chunks_by_id = (
            {ch.id: ch for ch in self._chunks.get_many(snapshot_id, cited_ids)}
            if cited_ids
            else {}
        )

        # Claim-level verification when structured claims are present: drop unsupported statements.
        supported_claims_text: list[str] = []
        collected_citations: list[Citation] = []
        seen_cit: set[tuple[str, int, int]] = set()
        total_dropped = 0
        dropped_claims = 0

        if payload.claims:
            for claim in payload.claims:
                c_valid, c_dropped = self._validate_citation_refs(
                    snapshot_id=snapshot_id,
                    refs=claim.citations,
                    chunks_by_id=chunks_by_id,
                    span_tracker=span_tracker,
                )
                total_dropped += c_dropped
                if not c_valid:
                    dropped_claims += 1
                    continue
                supported_claims_text.append(claim.statement.strip())
                for cit in c_valid:
                    key = (cit.chunk_id, cit.start_line, cit.end_line)
                    if key not in seen_cit:
                        seen_cit.add(key)
                        collected_citations.append(cit)

        top_valid, top_dropped = self._validate_citation_refs(
            snapshot_id=snapshot_id,
            refs=payload.citations,
            chunks_by_id=chunks_by_id,
            span_tracker=span_tracker,
        )
        total_dropped += top_dropped
        for cit in top_valid:
            key = (cit.chunk_id, cit.start_line, cit.end_line)
            if key not in seen_cit:
                seen_cit.add(key)
                collected_citations.append(cit)

        if total_dropped > 0 or dropped_claims > 0:
            warnings.append("dropped_invalid_citation")

        answer_text = payload.answer.strip()
        if payload.claims:
            if supported_claims_text:
                answer_text = " ".join(supported_claims_text)
                if dropped_claims > 0:
                    warnings.append("unsupported_claims_removed")
            else:
                answer_text = (
                    "Insufficient verified source evidence in the indexed snapshot to support "
                    "any factual claim for this question."
                )
                warnings.append("unsupported_claims_removed")

        insufficient = payload.insufficient_evidence or len(collected_citations) == 0
        if not payload.insufficient_evidence and len(collected_citations) == 0:
            warnings.append("no_valid_citations")
            # Do not present unverified prose as a grounded answer when all citations fail.
            answer_text = (
                "Insufficient verified source evidence in the indexed snapshot to substantiate "
                "this answer."
            )
            warnings.append("unsupported_answer_abstained")
        elif total_dropped > 0 and collected_citations:
            warnings.append("partial_unverified_claims_removed")

        if not answer_text:
            answer_text = "Insufficient verified evidence in the indexed snapshot to answer."
            insufficient = True

        return Answer(
            text=answer_text,
            citations=collected_citations,
            insufficient_evidence=insufficient,
            warnings=sorted(set(warnings)),
        )
