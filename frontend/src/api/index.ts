/// <reference types="vite/client" />

import { HttpCodeIntelApiClient, type CodeIntelApiClient } from "./client";
import { MockCodeIntelApiClient } from "./mockClient";

export type ApiMode = "http" | "mock";

/**
 * Determine the initial API mode from explicit `VITE_USE_MOCK_API` configuration.
 * Real HTTP mode is always the default unless `VITE_USE_MOCK_API === "true"`.
 */
export function getInitialApiMode(): ApiMode {
  return import.meta.env.VITE_USE_MOCK_API === "true" ? "mock" : "http";
}

export function getApiBaseUrl(): string {
  const raw = import.meta.env.VITE_API_BASE_URL;
  return typeof raw === "string" ? raw : "";
}

/** Explicit factory returning either `HttpCodeIntelApiClient` or `MockCodeIntelApiClient`. */
export function createApiClient(mode: ApiMode): CodeIntelApiClient {
  if (mode === "mock") {
    return new MockCodeIntelApiClient();
  }
  return new HttpCodeIntelApiClient({ baseUrl: getApiBaseUrl() });
}
