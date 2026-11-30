import type {
  ErrorEnvelopeDTO,
  HealthResponseDTO,
  HealthViewModel,
} from "../types/contracts";

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(
    status: number,
    code: string,
    message: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function mapHealthResponse(dto: HealthResponseDTO): HealthViewModel {
  return {
    status: dto.status,
    version: dto.version,
    environment: dto.environment,
    dependencies: {
      database: dto.dependencies.database,
      vectorStore: dto.dependencies.vector_store,
      llmProvider: dto.dependencies.llm_provider,
    },
  };
}

function isErrorEnvelope(payload: unknown): payload is ErrorEnvelopeDTO {
  if (typeof payload !== "object" || payload === null || !("error" in payload)) {
    return false;
  }
  const err = (payload as { error?: unknown }).error;
  return (
    typeof err === "object" &&
    err !== null &&
    "code" in err &&
    typeof (err as { code: unknown }).code === "string" &&
    "message" in err &&
    typeof (err as { message: unknown }).message === "string"
  );
}

export async function fetchHealth(
  baseUrl = "",
  fetchFn: typeof fetch = fetch,
): Promise<HealthViewModel> {
  const response = await fetchFn(`${baseUrl}/api/v1/health`, {
    method: "GET",
    headers: { Accept: "application/json" },
  });

  if (!response.ok) {
    let parsed: unknown = null;
    try {
      parsed = await response.json();
    } catch {
      parsed = null;
    }
    if (isErrorEnvelope(parsed)) {
      throw new ApiClientError(
        response.status,
        parsed.error.code,
        parsed.error.message,
        parsed.error.details ?? {},
      );
    }
    throw new ApiClientError(
      response.status,
      "http_error",
      `Request failed with status ${response.status}`,
    );
  }

  const dto = (await response.json()) as HealthResponseDTO;
  return mapHealthResponse(dto);
}
