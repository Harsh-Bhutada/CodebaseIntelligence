# `frontend/src/utils/safeMarkdown.tsx`

## Purpose
Hardened `ReactMarkdown` wrapper (`SafeMarkdown`) and URL validator (`sanitizeMarkdownUrl`) for untrusted Phase 06 architecture reports and LLM answers.

## Security Guarantees
- **No Raw HTML:** `skipHtml` enabled, `rehype-raw` omitted, and dangerous elements (`script`, `style`, `iframe`, `object`, `embed`, `form`) explicitly disallowed.
- **URL Validation:** `sanitizeMarkdownUrl` permits only `#` anchors and `http:` / `https:` URLs, blocking `javascript:`, `data:`, and `vbscript:`. External links add `target="_blank" rel="noopener noreferrer nofollow"`.
- **Zero Remote Image Requests:** Custom `img` renderer replaces external image tags with inert placeholder spans (`[Blocked remote image: ...]`) so repository-crafted Markdown cannot trigger silent network requests or IP leaks.
