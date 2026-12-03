# `backend/tests/unit/test_openai_compatible_provider.py`

## Purpose
Offline unit tests verifying `OpenAICompatibleLLMProvider` consent/config validation, tool calling and JSON object response modes, bounded `Retry-After` handling, secret redaction, and `Settings`/`build_llm_provider` switching between Groq and OpenAI-compatible providers.
