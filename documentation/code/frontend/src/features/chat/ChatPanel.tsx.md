# `frontend/src/features/chat/ChatPanel.tsx`

## Purpose
Multi-turn grounded Q&A workspace bound strictly to the active `snapshotId`.

## Safeguards & Citations
- Stores client-local history keyed by `snapshotId` and clears on API mode changes to prevent cross-snapshot history leakage.
- Enforces frozen history bounds (`MAX_HISTORY_MESSAGES = 20`, `MAX_HISTORY_CHARS = 4000`) and validates `MAX_QUESTION_CHARS = 2000` without silently truncating user questions.
- Prevents duplicate sends while in flight; renders assistant prose with `SafeMarkdown`, displays `insufficient_evidence` + `warnings`, and turns `CitationDTO[]` into clickable source-navigation chips.
- Never fabricates citations, streaming, or external LLM availability when `allowExternalLlm` is `false`.
