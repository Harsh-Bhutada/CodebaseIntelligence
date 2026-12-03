# `backend/app/llm/openai_compatible.py`

## Purpose
Lightweight `httpx`-based OpenAI-compatible HTTP adapter implementing `LLMProvider` for endpoints such as Google Gemini AI Studio (`https://generativelanguage.googleapis.com/v1beta/openai`), OpenRouter, or local Ollama without adding new package dependencies. Reuses retry/error-parsing helpers from `app.llm.groq_provider`.
