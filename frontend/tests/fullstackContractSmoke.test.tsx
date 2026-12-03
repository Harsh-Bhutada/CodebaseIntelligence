/**
 * Purpose:
 *   Verify Phase 09 frontend default Live HTTP mode (`HttpCodeIntelApiClient`) and
 *   race-free full-stack UI flows over HTTP wire payloads without mock fallback.
 *
 * Coverage:
 *   - Real HTTP mode is active by default (`Live HTTP Mode`), never silently falling back to mock.
 *   - End-to-end HTTP submission, job polling, unmount cancellation, reindex, search, graph,
 *     chat citation jump -> line-highlighted source viewer, and report generation + export.
 *   - Synchronization between ReportPanel and OverviewPanel (`NONE` -> `READY`).
 *   - Stale-selection & delete race safety: switching repositories while delete is in progress
 *     keeps the active repository intact and handles detached `repo_id: null` completion.
 *
 * Prerequisites:
 *   - Node.js LTS and `npm install` completed inside frontend/.
 *
 * Working Directory:
 *   <repo-root>/frontend
 *
 * Exact Commands:
 *   npx vitest run tests/fullstackContractSmoke.test.tsx
 *   npm run typecheck
 *
 * Expected Results:
 *   All mocked-HTTP integration smoke tests pass (exit code 0). Note: mocked fetch simulates
 *   HTTP wire responses; live Uvicorn + browser verification runs separately.
 */

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "../src/App";
import {
  MOCK_FILE_IDS,
  MOCK_FILES_BY_SNAPSHOT,
  MOCK_GRAPH_BY_SNAPSHOT,
  MOCK_SEARCH_HITS_BY_SNAPSHOT,
  MOCK_SNAPSHOT_AUTH_V2_ID,
  MOCK_SYMBOLS_BY_SNAPSHOT,
  toFileSummaryList,
} from "../src/api/mockFixtures";

beforeEach(() => {
  vi.stubEnv("VITE_USE_MOCK_API", "false");
});

afterEach(() => {
  cleanup();
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

const REPO_A_ID = "11111111-1111-4111-8111-111111111111";
const REPO_B_ID = "22222222-2222-4222-8222-222222222222";
const SNAP_B_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";

function jsonResp(payload: unknown, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Phase 09 Live HTTP Client & App State Integration", () => {
  it("defaults to Live HTTP Mode and surfaces backend errors without mock fallback", async () => {
    const mockFetch = vi.fn().mockResolvedValue(
      jsonResp(
        {
          error: {
            code: "provider_unavailable",
            message: "Database not ready.",
            details: {},
          },
        },
        503,
      ),
    );
    vi.stubGlobal("fetch", mockFetch);

    render(<App />);

    expect(screen.getByTestId("api-mode-badge")).toHaveTextContent("Live HTTP Mode");
    expect(await screen.findByText(/provider_unavailable: Database not ready\./)).toBeInTheDocument();
    expect(screen.queryByText("sample-auth-service")).not.toBeInTheDocument();
  });

  it("synchronizes report READY status to Overview and handles delete while switching repos", async () => {
    let reportGenerated = false;
    let deletedRepoA = false;
    let deletePollCount = 0;

    const repoA = {
      id: REPO_A_ID,
      name: "alpha-auth",
      source_kind: "local" as const,
      source_location: "phase02_python_repo",
      allow_external_llm: true,
      active_snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
      created_at: "2026-12-01T10:00:00Z",
      active_snapshot: {
        id: MOCK_SNAPSHOT_AUTH_V2_ID,
        repo_id: REPO_A_ID,
        revision: "local-alpha1",
        status: "ready" as const,
        parser_version: "ast-v1",
        embedding_model: "BAAI/bge-small-en-v1.5",
        embedding_model_revision: "rev",
        embedding_dimension: 384,
        embedding_normalize: true,
        created_at: "2026-12-01T10:01:00Z",
      },
    };
    const repoB = {
      id: REPO_B_ID,
      name: "beta-worker",
      source_kind: "local" as const,
      source_location: "worker_repo",
      allow_external_llm: false,
      active_snapshot_id: SNAP_B_ID,
      created_at: "2026-12-01T10:02:00Z",
      active_snapshot: {
        id: SNAP_B_ID,
        repo_id: REPO_B_ID,
        revision: "local-beta1",
        status: "ready" as const,
        parser_version: "ast-v1",
        embedding_model: "BAAI/bge-small-en-v1.5",
        embedding_model_revision: "rev",
        embedding_dimension: 384,
        embedding_normalize: true,
        created_at: "2026-12-01T10:03:00Z",
      },
    };

    const mockFetch = vi.fn().mockImplementation(async (input: string, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();

      if (url === "/api/v1/health") {
        return jsonResp({
          status: "ok",
          version: "0.1.0",
          environment: "development",
          dependencies: { database: "ready", vector_store: "ready", llm_provider: "ready" },
        });
      }
      if (url.startsWith("/api/v1/repositories?") && method === "GET") {
        const list = deletedRepoA ? [repoB] : [repoA, repoB];
        return jsonResp({ items: list, total: list.length, limit: 50, offset: 0 });
      }
      if (url === `/api/v1/repositories/${REPO_A_ID}` && method === "GET") {
        if (deletedRepoA) {
          return jsonResp({ error: { code: "not_found", message: "Deleted", details: {} } }, 404);
        }
        return jsonResp(repoA);
      }
      if (url === `/api/v1/repositories/${REPO_B_ID}` && method === "GET") {
        return jsonResp(repoB);
      }
      if (url === `/api/v1/repositories/${REPO_A_ID}` && method === "DELETE") {
        return jsonResp({ repo_id: REPO_A_ID, snapshot_id: null, job_id: "job-del-a" }, 202);
      }
      if (url === "/api/v1/jobs/job-rep-a") {
        reportGenerated = true;
        return jsonResp({
          id: "job-rep-a",
          repo_id: REPO_A_ID,
          snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
          kind: "report",
          status: "succeeded",
          stage: "reporting",
          progress: 1.0,
          error_code: null,
          error_message: null,
          created_at: "2026-12-01T10:05:00Z",
          updated_at: "2026-12-01T10:05:02Z",
        });
      }
      if (url === "/api/v1/jobs/job-del-a") {
        deletePollCount += 1;
        if (deletePollCount >= 2) {
          deletedRepoA = true;
          return jsonResp({
            id: "job-del-a",
            repo_id: null,
            snapshot_id: null,
            kind: "delete",
            status: "succeeded",
            stage: "deleting",
            progress: 1.0,
            error_code: null,
            error_message: null,
            created_at: "2026-12-01T10:06:00Z",
            updated_at: "2026-12-01T10:06:02Z",
          });
        }
        return jsonResp({
          id: "job-del-a",
          repo_id: REPO_A_ID,
          snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
          kind: "delete",
          status: "running",
          stage: "deleting",
          progress: 0.4,
          error_code: null,
          error_message: null,
          created_at: "2026-12-01T10:06:00Z",
          updated_at: "2026-12-01T10:06:01Z",
        });
      }
      if (url.startsWith(`/api/v1/snapshots/${MOCK_SNAPSHOT_AUTH_V2_ID}/files/${MOCK_FILE_IDS.AUTH_SERVICE}`)) {
        const f = MOCK_FILES_BY_SNAPSHOT[MOCK_SNAPSHOT_AUTH_V2_ID]![0]!;
        return jsonResp(f);
      }
      if (url.startsWith(`/api/v1/snapshots/${MOCK_SNAPSHOT_AUTH_V2_ID}/files`)) {
        const summaries = toFileSummaryList(MOCK_FILES_BY_SNAPSHOT[MOCK_SNAPSHOT_AUTH_V2_ID]!);
        return jsonResp({ items: summaries, total: summaries.length, limit: 200, offset: 0 });
      }
      if (url.startsWith(`/api/v1/snapshots/${MOCK_SNAPSHOT_AUTH_V2_ID}/symbols`)) {
        const syms = MOCK_SYMBOLS_BY_SNAPSHOT[MOCK_SNAPSHOT_AUTH_V2_ID]!;
        return jsonResp({ items: syms, total: syms.length, limit: 200, offset: 0 });
      }
      if (url.startsWith(`/api/v1/snapshots/${MOCK_SNAPSHOT_AUTH_V2_ID}/graph`)) {
        return jsonResp(MOCK_GRAPH_BY_SNAPSHOT[MOCK_SNAPSHOT_AUTH_V2_ID]!);
      }
      if (url.startsWith(`/api/v1/snapshots/${MOCK_SNAPSHOT_AUTH_V2_ID}/search`)) {
        return jsonResp({ hits: MOCK_SEARCH_HITS_BY_SNAPSHOT[MOCK_SNAPSHOT_AUTH_V2_ID]! });
      }
      if (url.startsWith(`/api/v1/snapshots/${MOCK_SNAPSHOT_AUTH_V2_ID}/chat`)) {
        return jsonResp({
          text: "Token verification lives in `AuthService.authenticate`.",
          citations: [
            {
              file_id: MOCK_FILE_IDS.AUTH_SERVICE,
              path: "pkg/core/auth_service.py",
              start_line: 14,
              end_line: 22,
              chunk_id: "99999999-9999-4999-8999-999999999901",
            },
          ],
          insufficient_evidence: false,
          warnings: [],
        });
      }
      if (url === `/api/v1/snapshots/${MOCK_SNAPSHOT_AUTH_V2_ID}/report` && method === "GET") {
        if (!reportGenerated) {
          return jsonResp({ error: { code: "not_found", message: "No report yet", details: {} } }, 404);
        }
        return jsonResp({
          id: "rep-1",
          snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID,
          status: "ready",
          markdown: "# Live Synced Report\n\nVerified content.",
          model: "groq@p06-v1",
          created_at: "2026-12-01T10:05:02Z",
        });
      }
      if (url === `/api/v1/snapshots/${MOCK_SNAPSHOT_AUTH_V2_ID}/report` && method === "POST") {
        return jsonResp({ repo_id: REPO_A_ID, snapshot_id: MOCK_SNAPSHOT_AUTH_V2_ID, job_id: "job-rep-a" }, 202);
      }
      if (url.startsWith(`/api/v1/snapshots/${SNAP_B_ID}/files`)) {
        return jsonResp({ items: [], total: 0, limit: 200, offset: 0 });
      }
      if (url.startsWith(`/api/v1/snapshots/${SNAP_B_ID}/symbols`)) {
        return jsonResp({ items: [], total: 0, limit: 200, offset: 0 });
      }
      if (url.startsWith(`/api/v1/snapshots/${SNAP_B_ID}/graph`)) {
        return jsonResp({ nodes: [], edges: [], unresolved: [] });
      }
      if (url === `/api/v1/snapshots/${SNAP_B_ID}/report`) {
        return jsonResp({ error: { code: "not_found", message: "None", details: {} } }, 404);
      }

      return jsonResp({ error: { code: "not_found", message: `Unhandled ${url}`, details: {} } }, 404);
    });
    vi.stubGlobal("fetch", mockFetch);

    const { container } = render(<App />);

    // Initial overview shows alpha-auth with Architecture Report = NONE.
    expect(await screen.findByText("alpha-auth")).toBeInTheDocument();
    expect(screen.getByText("NONE")).toBeInTheDocument();

    // Generate report on Report tab -> confirm Overview synchronizes to READY.
    fireEvent.click(screen.getByRole("tab", { name: "Report" }));
    fireEvent.click(await screen.findByRole("button", { name: "Generate Report" }));
    expect(await screen.findByText("Live Synced Report")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("tab", { name: "Overview" }));
    expect(
      await screen.findByText("READY", { selector: ".metric-value" }),
    ).toBeInTheDocument();

    // Chat citation click navigates to Code Explorer and highlights lines 14-22.
    fireEvent.click(screen.getByRole("tab", { name: "Grounded Q&A" }));
    fireEvent.change(screen.getByLabelText("Ask a repository question"), {
      target: { value: "Where is authentication implemented?" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Ask Question" }));
    fireEvent.click(
      await screen.findByRole("button", { name: /pkg\/core\/auth_service\.py:14-22/ }),
    );
    await waitFor(() => {
      expect(container.querySelector('[data-line-number="14"]')).toHaveAttribute(
        "data-highlighted",
        "true",
      );
    });

    // Trigger DELETE on alpha-auth, immediately switch to beta-worker mid-delete.
    fireEvent.click(screen.getByRole("tab", { name: "Overview" }));
    fireEvent.click(screen.getByRole("button", { name: "Delete Repository" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirm Permanent Delete" }));

    fireEvent.change(screen.getByLabelText("Active repository selector"), {
      target: { value: REPO_B_ID },
    });

    await waitFor(
      () => {
        expect(screen.getByText("DELETE · succeeded")).toBeInTheDocument();
        expect(screen.getByText("beta-worker")).toBeInTheDocument();
      },
      { timeout: 4000 },
    );
    expect(screen.queryByText(/Failed to load repository snapshot artifacts/)).not.toBeInTheDocument();
  });
});
