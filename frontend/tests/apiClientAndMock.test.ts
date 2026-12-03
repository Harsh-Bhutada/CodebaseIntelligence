/**
 * Purpose:
 *   Verify HttpCodeIntelApiClient request construction, error envelope handling,
 *   malformed payload rejection, AbortController cancellation, explicit mock mode
 *   selection, and MockCodeIntelApiClient stateful progression.
 *
 * Coverage:
 *   - HTTP routes, methods, query strings, and request payloads against frozen DTOs.
 *   - ErrorEnvelope parsing into ApiClientError and no silent fallback to mock mode.
 *   - Stateful mock ingestion failure/success progression and detached deletion job (repo_id=null).
 *
 * Prerequisites:
 *   - Node.js LTS and `npm install` completed inside frontend/.
 *
 * Working Directory:
 *   <repo-root>/frontend
 *
 * Exact Commands:
 *   npm test -- --run tests/apiClientAndMock.test.ts
 *   npm run typecheck
 *
 * Expected Results:
 *   All unit test cases pass (exit code 0).
 */

import { afterEach, describe, expect, it, vi } from "vitest";
import {
  ApiClientError,
  DEFAULT_CHAT_TIMEOUT_MS,
  DEFAULT_REQUEST_TIMEOUT_MS,
  HttpCodeIntelApiClient,
} from "../src/api/client";
import { createApiClient, getInitialApiMode } from "../src/api";
import { MOCK_COMPLETED_DETACHED_DELETE_JOB, MOCK_SNAPSHOT_AUTH_V2_ID } from "../src/api/mockFixtures";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.restoreAllMocks();
});

describe("Typed HTTP API Client and Explicit Mock Mode", () => {
  it("defaults to real http mode unless VITE_USE_MOCK_API is 'true'", () => {
    expect(getInitialApiMode()).toBe("http");
    vi.stubEnv("VITE_USE_MOCK_API", "true");
    expect(getInitialApiMode()).toBe("mock");
    expect(createApiClient("mock").mode).toBe("mock");
    expect(createApiClient("http").mode).toBe("http");
  });

  it("constructs exact frozen routes, query parameters, and bodies", async () => {
    const mockFetch = vi.fn().mockImplementation(async (url: string) => {
      if (url.includes("/graph")) {
        return new Response(JSON.stringify({ nodes: [], edges: [], unresolved: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/search")) {
        return new Response(JSON.stringify({ hits: [] }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(
        JSON.stringify({
          repo_id: "r1",
          snapshot_id: "s1",
          job_id: "j1",
        }),
        { status: 202, headers: { "Content-Type": "application/json" } },
      );
    });

    const client = new HttpCodeIntelApiClient({
      baseUrl: "http://127.0.0.1:8000/",
      fetchFn: mockFetch as unknown as typeof fetch,
    });

    await client.getGraph("snap-1", { kind: "symbol", depth: 2, limit: 25 });
    expect(mockFetch).toHaveBeenLastCalledWith(
      "http://127.0.0.1:8000/api/v1/snapshots/snap-1/graph?depth=2&kind=symbol&limit=25",
      expect.objectContaining({ method: "GET" }),
    );

    await client.searchSnapshot("snap-1", {
      query: "verify_signature",
      limit: 5,
      filters: { language: "python", path_prefix: "pkg/" },
    });
    expect(mockFetch).toHaveBeenLastCalledWith(
      "http://127.0.0.1:8000/api/v1/snapshots/snap-1/search",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          query: "verify_signature",
          limit: 5,
          filters: { language: "python", path_prefix: "pkg/" },
        }),
      }),
    );

    await client.generateReport("snap-1");
    expect(mockFetch).toHaveBeenLastCalledWith(
      "http://127.0.0.1:8000/api/v1/snapshots/snap-1/report",
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("raises ApiClientError on ErrorEnvelope or malformed payloads without falling back to mock", async () => {
    const errorFetch = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: "snapshot_not_ready",
            message: "Snapshot is still staging.",
            details: { snapshot_id: "s1" },
          },
        }),
        { status: 409, headers: { "Content-Type": "application/json" } },
      ),
    );
    const client = new HttpCodeIntelApiClient({
      fetchFn: errorFetch as unknown as typeof fetch,
    });

    await expect(client.getReport("s1")).rejects.toMatchObject({
      name: "ApiClientError",
      status: 409,
      code: "snapshot_not_ready",
    } satisfies Partial<ApiClientError>);

    const malformedFetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ unexpected: true }), { status: 200 }),
    );
    const malformedClient = new HttpCodeIntelApiClient({
      fetchFn: malformedFetch as unknown as typeof fetch,
    });
    await expect(malformedClient.listRepositories()).rejects.toMatchObject({
      code: "invalid_response",
    });
  });

  it("supports AbortSignal cancellation and stateful mock progression including nullable repo_id", async () => {
    const mock = createApiClient("mock");

    const controller = new AbortController();
    controller.abort();
    await expect(mock.listFiles(MOCK_SNAPSHOT_AUTH_V2_ID, {}, controller.signal)).rejects.toThrow();

    // Preserves completed detached deletion job with repo_id = null.
    const detached = await mock.getJob(MOCK_COMPLETED_DETACHED_DELETE_JOB.id);
    expect(detached.kind).toBe("delete");
    expect(detached.status).toBe("succeeded");
    expect(detached.repo_id).toBeNull();

    // Simulated ingest failure when location includes "fail".
    const failedAccepted = await mock.createRepository({
      source: { kind: "local", location: "broken-fail-repo" },
      allow_external_llm: false,
    });
    const j1 = await mock.getJob(failedAccepted.job_id);
    expect(j1.status).toBe("running");
    const j2 = await mock.getJob(failedAccepted.job_id);
    expect(j2.status).toBe("failed");
    expect(j2.error_code).toBe("invalid_input");
  });

  it("allocates extended timeout for chatSnapshot while preserving short request timeouts", async () => {
    expect(DEFAULT_REQUEST_TIMEOUT_MS).toBe(30_000);
    expect(DEFAULT_CHAT_TIMEOUT_MS).toBeGreaterThanOrEqual(180_000);

    const setTimeoutSpy = vi.spyOn(globalThis, "setTimeout");
    const okFetch = vi.fn().mockImplementation(async (url: string) => {
      if (url.includes("/chat")) {
        return new Response(
          JSON.stringify({
            text: "ok",
            citations: [],
            insufficient_evidence: false,
            warnings: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({ items: [], total: 0, limit: 50, offset: 0 }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    const client = new HttpCodeIntelApiClient({
      fetchFn: okFetch as unknown as typeof fetch,
    });
    await client.listRepositories();
    expect(setTimeoutSpy).toHaveBeenLastCalledWith(expect.any(Function), DEFAULT_REQUEST_TIMEOUT_MS);

    await client.chatSnapshot("snap-1", { question: "Where is signing?", history: [] });
    expect(setTimeoutSpy).toHaveBeenLastCalledWith(expect.any(Function), DEFAULT_CHAT_TIMEOUT_MS);
  });
});
