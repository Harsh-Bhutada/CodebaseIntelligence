# `frontend/src/features/repositories/RepositoryModal.tsx`

## Purpose
Accessible modal dialog (`role="dialog"`, `aria-modal="true"`) for submitting local directories or public HTTPS GitHub repositories.

## Validation, Consent & Security
- Validates `local` vs `github` paths client-side consistently with backend rules (`..` forbidden on local paths; `https://github.com/<owner>/<repo>` with no query, fragment, or embedded credentials on GitHub URLs).
- `allow_external_llm` defaults to `false` (unchecked) for potentially private local directories and defaults to `true` (with explicit public-snippet disclosure, still user-uncheckable) when `Public GitHub URL` is selected, subject to global server `ALLOW_EXTERNAL_LLM` policy.
- Never collects Groq keys or DB credentials; disables submit while `submitting === true` to prevent duplicate requests.
