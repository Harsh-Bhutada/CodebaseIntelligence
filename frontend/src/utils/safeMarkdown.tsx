import ReactMarkdown, { type Components } from "react-markdown";

const SAFE_EXTERNAL_PROTOCOLS = new Set(["http:", "https:"]);

/**
 * Validate hyperlink URLs rendered inside untrusted Markdown.
 * Allows relative fragment anchors (`#...`) and explicit `http:` / `https:` URLs only.
 * Rejects `javascript:`, `data:`, `vbscript:`, and malformed schemes.
 */
export function sanitizeMarkdownUrl(rawUrl: string | undefined | null): string | null {
  if (!rawUrl) {
    return null;
  }
  const trimmed = rawUrl.trim();
  if (!trimmed) {
    return null;
  }
  if (trimmed.startsWith("#")) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed);
    if (SAFE_EXTERNAL_PROTOCOLS.has(parsed.protocol)) {
      return parsed.toString();
    }
    return null;
  } catch {
    return null;
  }
}

const SAFE_MARKDOWN_COMPONENTS: Components = {
  a: ({ href, children }) => {
    const safeHref = sanitizeMarkdownUrl(href);
    if (!safeHref) {
      return (
        <span className="md-blocked-link" title="Unsafe URL scheme blocked">
          {children}
        </span>
      );
    }
    const isExternal = safeHref.startsWith("http://") || safeHref.startsWith("https://");
    return (
      <a
        href={safeHref}
        className="md-link"
        target={isExternal ? "_blank" : undefined}
        rel={isExternal ? "noopener noreferrer nofollow" : undefined}
      >
        {children}
      </a>
    );
  },
  img: ({ alt, src }) => (
    <span
      className="md-blocked-image"
      data-blocked-src={src ?? ""}
      role="note"
      aria-label={`External image blocked: ${alt || "image"}`}
    >
      [Blocked remote image{alt ? `: ${alt}` : ""}]
    </span>
  ),
  pre: ({ children }) => <pre className="md-pre">{children}</pre>,
  code: ({ className, children }) => {
    const isBlock = Boolean(className);
    return (
      <code className={isBlock ? `md-code-block ${className}` : "md-inline-code"}>
        {children}
      </code>
    );
  },
};

export interface SafeMarkdownProps {
  markdown: string;
  className?: string;
}

/**
 * Render repository or LLM-generated Markdown safely as React elements.
 * - Raw HTML parsing (`rehype-raw`) is intentionally absent.
 * - `javascript:` / `data:` links are neutralized.
 * - Remote images are blocked so Markdown cannot trigger silent outbound requests.
 */
export function SafeMarkdown({ markdown, className }: SafeMarkdownProps) {
  return (
    <div className={className ? `safe-markdown ${className}` : "safe-markdown"}>
      <ReactMarkdown
        skipHtml
        disallowedElements={["script", "style", "iframe", "object", "embed", "form"]}
        urlTransform={(url) => sanitizeMarkdownUrl(url) ?? ""}
        components={SAFE_MARKDOWN_COMPONENTS}
      >
        {markdown}
      </ReactMarkdown>
    </div>
  );
}
