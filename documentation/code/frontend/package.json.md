# `frontend/package.json`

## Purpose & Dependencies Added in Phase 07
Preserves Phase 00 React 19, TypeScript 5.7, Vite 6.2, and Vitest 3.0 scripts/dependencies while adding three approved runtime packages:
- `@xyflow/react` (`^13.0.3`): Interactive read-only dependency and call graph canvas with zoom, pan, controls, and minimap.
- `react-markdown` (`^10.1.0`): Safe CommonMark Markdown AST-to-React renderer without `rehype-raw` (`remark-gfm` is unnecessary because Phase 06 reports emit CommonMark headings, lists, and code spans without GFM tables).
- `lucide-react` (`^1.85.0`): Crisp inline SVG UI icons.

## Scripts
- `npm run dev` — Vite dev server (`127.0.0.1:5173`, proxies `/api` to `127.0.0.1:8000`).
- `npm run typecheck` — `tsc -b --noEmit`.
- `npm run build` — `tsc -b && vite build`.
- `npm test -- --run` — Vitest + React Testing Library (`jsdom`).

## Rationale & Trade-offs
Standard CSS + `@xyflow/react` + `react-markdown` avoids Tailwind, Redux, Axios, or heavy UI component frameworks while staying maintainable under strict React 19 types.
