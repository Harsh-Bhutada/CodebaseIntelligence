# `backend/tests/unit/test_groq_provider.py`

## Purpose
Offline unit tests verifying `GroqLLMProvider` consent/API-key gating, sequential tool call serialization, `BudgetExceededError`/`ProviderUnavailableError` mapping, and secret redaction via a fake Groq SDK client.
