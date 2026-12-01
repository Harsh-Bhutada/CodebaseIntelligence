# `frontend/src/index.css`

## Purpose
Three-layer dark-slate CSS token system (`#0b1120` canvas, `#131e30` panel, `#1a2740` elevated, `#6366f1` primary indigo accent, `#22c55e`/`#f59e0b`/`#ef4444` semantic status tokens) using `Inter` and `JetBrains Mono` typography.

## Accessibility & Responsiveness
- High-contrast `:focus-visible` rings across all buttons, inputs, tabs, and scrollable regions.
- Prevents uncontrolled horizontal page overflow while preserving scrollable code (`code-scroll-container`) and React Flow (`graph-canvas-wrapper`) panels.
- Collapses multi-column explorer/filter grids cleanly at `<= 1024px` and `<= 640px`.
