# `frontend/tests/setup.ts`

## Purpose
Configures `@testing-library/jest-dom/vitest` matchers and provides minimal `ResizeObserver`, `URL.createObjectURL`, and `URL.revokeObjectURL` stubs in jsdom so `@xyflow/react` and Markdown export tests run cleanly in Vitest.
