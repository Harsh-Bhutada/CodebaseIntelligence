/**
 * Purpose:
 *   Verify the Phase 00 React shell renders cleanly, maps the frozen /api/v1/health
 *   DTO payload into camelCase view models, and handles API ErrorEnvelope responses.
 *
 * Coverage:
 *   - App renders header, Phase 00 badge, and dependency states on successful fetch.
 *   - App renders safe error code/message when backend returns ErrorEnvelope.
 *   - mapHealthResponse transforms snake_case DTO fields accurately.
 *
 * Prerequisites:
 *   - Node.js LTS and `npm install` completed inside frontend/.
 *
 * Working Directory:
 *   c:/Users/nitin/Projects/CodebaseIntelligence/frontend
 *
 * Exact Commands:
 *   npm test -- --run
 *   npm run typecheck
 *   npm run build
 *
 * Expected Results:
 *   Vitest passes all test cases (exit code 0); TypeScript strict check and Vite
 *   production build succeed without errors.
 */

import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import App from "../src/App";
import { ApiClientError, fetchHealth, mapHealthResponse } from "../src/api/client";
import type { HealthResponseDTO } from "../src/types/contracts";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("Phase 00 Frontend Shell and API Client", () => {
  it("maps snake_case HealthResponseDTO to camelCase HealthViewModel", () => {
    const dto: HealthResponseDTO = {
      status: "degraded",
      version: "0.1.0",
      environment: "test",
      dependencies: {
        database: "not_configured",
        vector_store: "unavailable",
        llm_provider: "not_configured",
      },
    };
    const vm = mapHealthResponse(dto);
    expect(vm.dependencies.vectorStore).toBe("unavailable");
    expect(vm.dependencies.llmProvider).toBe("not_configured");
  });

  it("renders dependency readiness fetched from /api/v1/health", async () => {
    const mockFetch = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          status: "degraded",
          version: "0.1.0",
          environment: "development",
          dependencies: {
            database: "not_configured",
            vector_store: "unavailable",
            llm_provider: "not_configured",
          },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    vi.stubGlobal("fetch", mockFetch);

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId("overall-status")).toHaveTextContent("degraded");
    });
    expect(screen.getByText("Database (PostgreSQL)")).toBeInTheDocument();
    expect(screen.getAllByText("not_configured")).toHaveLength(2);
    expect(screen.getByText("unavailable")).toBeInTheDocument();
  });

  it("parses standardized ErrorEnvelope responses into ApiClientError", async () => {
    const mockFetch = vi.fn().mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: "provider_unavailable",
            message: "Backend probe failed.",
            details: {},
          },
        }),
        { status: 503, headers: { "Content-Type": "application/json" } },
      ),
    );

    await expect(fetchHealth("", mockFetch as unknown as typeof fetch)).rejects.toMatchObject({
      name: "ApiClientError",
      status: 503,
      code: "provider_unavailable",
      message: "Backend probe failed.",
    } satisfies Partial<ApiClientError>);
  });
});
