/**
 * Purpose:
 *   Verify deterministic POSIX file tree construction, safe line-numbered source viewing,
 *   exact inclusive span highlighting, symbol-to-source jump, deterministic React Flow graph
 *   node layout, bounded graph filters, and unresolved reference navigation.
 *
 * Coverage:
 *   - buildFileTree sorting directories before files alphabetically.
 *   - CodeExplorerPanel loading source safely as inert text without script injection.
 *   - Symbol click highlighting inclusive [start_line..end_line] rows.
 *   - layoutGraphNodes deterministic distinct coordinates and GraphExplorerPanel bounded filters.
 *
 * Prerequisites:
 *   - Node.js LTS and `npm install` completed inside frontend/.
 *
 * Working Directory:
 *   c:/Users/nitin/Projects/CodebaseIntelligence/frontend
 *
 * Exact Commands:
 *   npm test -- --run tests/explorerAndGraph.test.tsx
 *   npm run typecheck
 *
 * Expected Results:
 *   All explorer and graph unit/component tests pass (exit code 0).
 */

import { useState } from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApiClient } from "../src/api";
import {
  MOCK_FILE_IDS,
  MOCK_FILES_BY_SNAPSHOT,
  MOCK_GRAPH_BY_SNAPSHOT,
  MOCK_SNAPSHOT_AUTH_V2_ID,
  MOCK_SYMBOLS_BY_SNAPSHOT,
  toFileSummaryList,
} from "../src/api/mockFixtures";
import {
  CodeExplorerPanel,
  type SourceNavigationTarget,
} from "../src/features/explorer/CodeExplorerPanel";
import {
  GraphExplorerPanel,
  layoutGraphNodes,
} from "../src/features/graph/GraphExplorerPanel";
import { buildFileTree } from "../src/utils/fileTree";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("File Tree, Code Explorer, and React Flow Graph", () => {
  it("builds a deterministically sorted directory-first tree from flat POSIX paths", () => {
    const files = toFileSummaryList(MOCK_FILES_BY_SNAPSHOT[MOCK_SNAPSHOT_AUTH_V2_ID]!);
    const tree = buildFileTree([...files].reverse());
    expect(tree[0]?.kind).toBe("directory");
    expect(tree[0]?.name).toBe("pkg");
    expect(tree[1]?.kind).toBe("file");
    expect(tree[1]?.name).toBe("README.md");
  });

  it("highlights exact symbol line span and treats source code strictly as inert text", async () => {
    const client = createApiClient("mock");
    const paddedLines = [
      "<script>window.__xss=1</script>",
      ...Array.from({ length: 12 }, (_, idx) => `# padding line ${idx + 2}`),
      "    def authenticate(self, raw_token: str) -> dict[str, str]:",
      ...Array.from({ length: 8 }, (_, idx) => `        # body line ${idx + 15}`),
    ];
    vi.spyOn(client, "getFileContent").mockResolvedValueOnce({
      id: MOCK_FILE_IDS.AUTH_SERVICE,
      snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
      path: "pkg/core/auth_service.py",
      language: "python",
      line_count: paddedLines.length,
      start_line: 1,
      end_line: paddedLines.length,
      content: paddedLines.join("\n"),
    });

    function ExplorerWrapper() {
      const [target, setTarget] = useState<SourceNavigationTarget | null>({
        snapshotId: MOCK_SNAPSHOT_AUTH_V2_ID,
        fileId: MOCK_FILE_IDS.AUTH_SERVICE,
      });
      return (
        <CodeExplorerPanel
          client={client}
          snapshotId={MOCK_SNAPSHOT_AUTH_V2_ID}
          files={toFileSummaryList(MOCK_FILES_BY_SNAPSHOT[MOCK_SNAPSHOT_AUTH_V2_ID]!)}
          symbols={MOCK_SYMBOLS_BY_SNAPSHOT[MOCK_SNAPSHOT_AUTH_V2_ID]!}
          selectedTarget={target}
          onSelectSource={setTarget}
        />
      );
    }

    const { container } = render(<ExplorerWrapper />);
    await waitFor(() => {
      expect(screen.getByText("<script>window.__xss=1</script>")).toBeInTheDocument();
    });
    expect(container.querySelector("script")).toBeNull();

    // Navigate via a symbol spanning lines 14..22 -> verify data-highlighted lines.
    fireEvent.click(screen.getByText("pkg.core.auth_service.AuthService.authenticate"));
    await waitFor(() => {
      expect(container.querySelector('[data-line-number="14"]')).toHaveAttribute(
        "data-highlighted",
        "true",
      );
    });
    const line1 = container.querySelector('[data-line-number="1"]');
    expect(line1).toHaveAttribute("data-highlighted", "false");
  });

  it("computes distinct deterministic node coordinates and renders bounded graph with unresolved refs", async () => {
    const rawGraph = MOCK_GRAPH_BY_SNAPSHOT[MOCK_SNAPSHOT_AUTH_V2_ID]!;
    const positioned = layoutGraphNodes(rawGraph.nodes);
    const coords = new Set(positioned.map((n) => `${n.position.x},${n.position.y}`));
    expect(coords.size).toBe(positioned.length);

    const client = createApiClient("mock");
    const getGraphSpy = vi.spyOn(client, "getGraph");
    const onNavigateSource = vi.fn();

    render(
      <GraphExplorerPanel
        client={client}
        snapshotId={MOCK_SNAPSHOT_AUTH_V2_ID}
        onNavigateSource={onNavigateSource}
      />,
    );

    expect(await screen.findByTestId("graph-canvas")).toBeInTheDocument();
    expect(screen.getByText("hmac.new")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Filter graph node kind"), {
      target: { value: "module" },
    });
    await waitFor(() => {
      expect(getGraphSpy).toHaveBeenLastCalledWith(
        MOCK_SNAPSHOT_AUTH_V2_ID,
        expect.objectContaining({ kind: "module", limit: 50 }),
        expect.any(AbortSignal),
      );
    });

    fireEvent.click(screen.getByRole("button", { name: "View Line 14" }));
    expect(onNavigateSource).toHaveBeenCalledWith({
      snapshotId: MOCK_SNAPSHOT_AUTH_V2_ID,
      fileId: MOCK_FILE_IDS.TOKENS,
      startLine: 14,
      endLine: 14,
    });
  });
});
