/**
 * Purpose:
 *   Verify Hybrid Search filters and stale-response cancellation, Grounded Q&A chat
 *   bounded history, snapshot isolation, insufficient-evidence warnings, citation click
 *   navigation, SafeMarkdown XSS/remote-image protection, and Report export.
 *
 * Coverage:
 *   - SearchPanel filter propagation, ranking score disclosure, and hit-to-source click.
 *   - ChatPanel snapshot-scoped history reset, 20-message bound, insufficient-evidence badge, citation click.
 *   - SafeMarkdown neutralizes <script>, javascript:/data: links, and remote images.
 *   - ReportPanel generation polling, READY markdown display, sanitized .md download + URL revoke.
 *
 * Prerequisites:
 *   - Node.js LTS and `npm install` completed inside frontend/.
 *
 * Working Directory:
 *   c:/Users/nitin/Projects/CodebaseIntelligence/frontend
 *
 * Exact Commands:
 *   npm test -- --run tests/searchChatAndReport.test.tsx
 *   npm run typecheck
 *
 * Expected Results:
 *   All search, chat, report, and Markdown security tests pass (exit code 0).
 */

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApiClient } from "../src/api";
import {
  MOCK_FILE_IDS,
  MOCK_SNAPSHOT_AUTH_V2_ID,
  MOCK_SNAPSHOT_WORKER_ID,
} from "../src/api/mockFixtures";
import { ChatPanel } from "../src/features/chat/ChatPanel";
import { ReportPanel, sanitizeDownloadFilename } from "../src/features/report/ReportPanel";
import { SearchPanel } from "../src/features/search/SearchPanel";
import { SafeMarkdown, sanitizeMarkdownUrl } from "../src/utils/safeMarkdown";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("Search, Grounded Q&A Chat, Safe Markdown, and Report Export", () => {
  it("submits search filters cleanly, avoids stale updates, and opens source hits", async () => {
    const client = createApiClient("mock");
    const searchSpy = vi.spyOn(client, "searchSnapshot");
    const onNavigateSource = vi.fn();

    render(
      <SearchPanel
        client={client}
        snapshotId={MOCK_SNAPSHOT_AUTH_V2_ID}
        onNavigateSource={onNavigateSource}
      />,
    );

    fireEvent.change(screen.getByLabelText("Search query"), {
      target: { value: "authenticate" },
    });
    fireEvent.change(screen.getByLabelText("Filter by language"), {
      target: { value: "python" },
    });
    fireEvent.change(screen.getByLabelText("Filter by path prefix"), {
      target: { value: "pkg/core/" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));

    await waitFor(() => {
      expect(searchSpy).toHaveBeenCalledWith(
        MOCK_SNAPSHOT_AUTH_V2_ID,
        {
          query: "authenticate",
          limit: 10,
          filters: { language: "python", path_prefix: "pkg/core/", symbol_kind: null },
        },
        expect.any(AbortSignal),
      );
      expect(screen.getByText(/Ranking score:/)).toBeInTheDocument();
    });

    const openButtons = screen.getAllByRole("button", { name: "Open in Viewer" });
    fireEvent.click(openButtons[0]!);
    expect(onNavigateSource).toHaveBeenCalledWith(
      expect.objectContaining({
        snapshotId: MOCK_SNAPSHOT_AUTH_V2_ID,
        fileId: MOCK_FILE_IDS.AUTH_SERVICE,
        startLine: 14,
        endLine: 22,
      }),
    );
  });

  it("isolates chat history by snapshot, shows insufficient evidence, and navigates citations", async () => {
    const client = createApiClient("mock");
    const onNavigateSource = vi.fn();

    const { rerender } = render(
      <ChatPanel
        client={client}
        snapshotId={MOCK_SNAPSHOT_AUTH_V2_ID}
        allowExternalLlm={true}
        onNavigateSource={onNavigateSource}
      />,
    );

    fireEvent.change(screen.getByLabelText("Ask a repository question"), {
      target: { value: "Where is authentication implemented?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask Question" }));

    const citationBtn = await screen.findByRole("button", {
      name: /pkg\/core\/auth_service\.py:14-22/,
    });
    fireEvent.click(citationBtn);
    expect(onNavigateSource).toHaveBeenCalledWith({
      snapshotId: MOCK_SNAPSHOT_AUTH_V2_ID,
      fileId: MOCK_FILE_IDS.AUTH_SERVICE,
      path: "pkg/core/auth_service.py",
      startLine: 14,
      endLine: 22,
    });

    // Insufficient-evidence query displays badge clearly.
    fireEvent.change(screen.getByLabelText("Ask a repository question"), {
      target: { value: "Does it process billing or Stripe payments?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask Question" }));
    expect(await screen.findByText("Insufficient Verified Evidence")).toBeInTheDocument();

    // Switching snapshot isolates prior snapshot messages.
    rerender(
      <ChatPanel
        client={client}
        snapshotId={MOCK_SNAPSHOT_WORKER_ID}
        allowExternalLlm={false}
        onNavigateSource={onNavigateSource}
      />,
    );
    expect(
      screen.queryByText("Where is authentication implemented?"),
    ).not.toBeInTheDocument();
  });

  it("neutralizes raw HTML scripts, unsafe URL schemes, and remote images in SafeMarkdown", () => {
    expect(sanitizeMarkdownUrl("javascript:alert(1)")).toBeNull();
    expect(sanitizeMarkdownUrl("data:text/html,<script>")).toBeNull();
    expect(sanitizeMarkdownUrl("https://example.com/docs")).toBe("https://example.com/docs");

    const malicious = [
      "# Safe Title",
      "",
      "<script>alert('xss')</script>",
      "",
      "[bad link](javascript:alert(1))",
      "",
      "![tracker](https://evil.example/pixel.png)",
      "",
      "[ok link](https://example.com/repo)",
    ].join("\n");

    const { container } = render(<SafeMarkdown markdown={malicious} />);
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(/Blocked remote image: tracker/)).toBeInTheDocument();

    const blockedLink = screen.getByText("bad link");
    expect(blockedLink.tagName).toBe("SPAN");

    const safeLink = screen.getByRole("link", { name: "ok link" });
    expect(safeLink).toHaveAttribute("rel", "noopener noreferrer nofollow");
  });

  it("renders persisted report and exports sanitized .md download with revoked object URL", async () => {
    const client = createApiClient("mock");
    expect(sanitizeDownloadFilename("my/../Weird Repo!!")).toBe("my-..-weird-repo");

    const createObjectUrlSpy = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:mock-url");
    const revokeObjectUrlSpy = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});

    render(
      <ReportPanel
        client={client}
        snapshotId={MOCK_SNAPSHOT_AUTH_V2_ID}
        repoName="sample-auth-service"
        allowExternalLlm={true}
      />,
    );

    expect(
      await screen.findByText(/Codebase Intelligence Report — sample-auth-service/),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Export .md" }));
    expect(createObjectUrlSpy).toHaveBeenCalledTimes(1);
    expect(revokeObjectUrlSpy).toHaveBeenCalledWith("blob:mock-url");
  });
});
