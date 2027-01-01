import type {
  ChampionResponse,
  DriftReportResponse,
  ExplainResponse,
  HealthResponse,
  ModelMetricsResponse,
  OperationsSummaryResponse,
  PredictionResponse,
  ReadyResponse,
  ReplayStartRequest,
  ReplayStatusResponse,
  RiskPolicyResponse,
  SystemStatusResponse,
  TransactionFeaturesPayload,
  TransactionListResponse,
  TransactionRecord,
} from "./types";

export class ApiError extends Error {
  readonly status: number;
  readonly errorCode: string;

  constructor(status: number, errorCode: string, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.errorCode = errorCode;
  }
}

const DEFAULT_ERROR_MESSAGES: Record<number, string> = {
  400: "Malformed request rejected by the API or local proxy.",
  401: "Authentication failed. Check server-side DATASTACK_API_KEY configuration.",
  403: "Request blocked by local proxy allowlist or origin policy.",
  404: "Requested resource was not found.",
  405: "HTTP method is not allowed for this endpoint.",
  413: "Request payload exceeded the maximum allowed size.",
  422: "Payload failed strict schema or feature validation.",
  500: "Internal server error occurred while processing the request.",
  503: "Service or verified artifact snapshot is currently unavailable.",
  504: "Local backend request timed out.",
};

async function requestJson<T>(
  path: string,
  options: {
    method?: "GET" | "POST";
    body?: unknown;
    signal?: AbortSignal;
  } = {},
): Promise<T> {
  const { method = "GET", body, signal } = options;
  const headers: Record<string, string> = {
    Accept: "application/json",
  };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
  }

  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw err;
    }
    throw new ApiError(0, "NETWORK_ERROR", "Unable to reach the local DataStack API proxy.");
  }

  if (!response.ok) {
    let errorCode = `HTTP_${response.status}`;
    let detail = DEFAULT_ERROR_MESSAGES[response.status] ?? `Request failed (HTTP ${response.status}).`;
    try {
      const parsed = (await response.json()) as { detail?: unknown; error_code?: unknown };
      if (typeof parsed.error_code === "string" && parsed.error_code.trim()) {
        errorCode = parsed.error_code;
      }
      if (typeof parsed.detail === "string" && parsed.detail.trim()) {
        detail = parsed.detail;
      }
    } catch {
      // Keep default sanitized message when response body is not JSON.
    }
    throw new ApiError(response.status, errorCode, detail);
  }

  return (await response.json()) as T;
}

export function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/health", { signal });
}

export function fetchReady(signal?: AbortSignal): Promise<ReadyResponse> {
  return requestJson<ReadyResponse>("/ready", { signal });
}

export function fetchTransactions(
  page: number,
  pageSize: number,
  signal?: AbortSignal,
): Promise<TransactionListResponse> {
  const params = new URLSearchParams({
    page: String(page),
    page_size: String(pageSize),
  });
  return requestJson<TransactionListResponse>(`/api/v1/transactions?${params.toString()}`, { signal });
}

export function fetchTransaction(eventId: string, signal?: AbortSignal): Promise<TransactionRecord> {
  return requestJson<TransactionRecord>(`/api/v1/transactions/${encodeURIComponent(eventId)}`, { signal });
}

export function predictTransaction(
  payload: TransactionFeaturesPayload,
  signal?: AbortSignal,
): Promise<PredictionResponse> {
  return requestJson<PredictionResponse>("/api/v1/predict", {
    method: "POST",
    body: payload,
    signal,
  });
}

export function explainTransaction(
  payload: TransactionFeaturesPayload,
  signal?: AbortSignal,
): Promise<ExplainResponse> {
  return requestJson<ExplainResponse>("/api/v1/explain", {
    method: "POST",
    body: payload,
    signal,
  });
}

export function fetchChampion(signal?: AbortSignal): Promise<ChampionResponse> {
  return requestJson<ChampionResponse>("/api/v1/models/champion", { signal });
}

export function fetchModelMetrics(signal?: AbortSignal): Promise<ModelMetricsResponse> {
  return requestJson<ModelMetricsResponse>("/api/v1/models/metrics", { signal });
}

export function fetchDriftReport(signal?: AbortSignal): Promise<DriftReportResponse> {
  return requestJson<DriftReportResponse>("/api/v1/drift", { signal });
}

export function fetchRiskPolicy(signal?: AbortSignal): Promise<RiskPolicyResponse> {
  return requestJson<RiskPolicyResponse>("/api/v1/risk/policy", { signal });
}

export function fetchOperationsSummary(signal?: AbortSignal): Promise<OperationsSummaryResponse> {
  return requestJson<OperationsSummaryResponse>("/api/v1/operations/summary", { signal });
}

export function fetchSystemStatus(signal?: AbortSignal): Promise<SystemStatusResponse> {
  return requestJson<SystemStatusResponse>("/api/v1/system/status", { signal });
}

export function fetchReplayStatus(signal?: AbortSignal): Promise<ReplayStatusResponse> {
  return requestJson<ReplayStatusResponse>("/api/v1/replay/status", { signal });
}

export function startReplay(payload: ReplayStartRequest): Promise<ReplayStatusResponse> {
  return requestJson<ReplayStatusResponse>("/api/v1/replay/start", {
    method: "POST",
    body: payload,
  });
}

export function pauseReplay(): Promise<ReplayStatusResponse> {
  return requestJson<ReplayStatusResponse>("/api/v1/replay/pause", { method: "POST" });
}

export function resumeReplay(): Promise<ReplayStatusResponse> {
  return requestJson<ReplayStatusResponse>("/api/v1/replay/resume", { method: "POST" });
}

export function stopReplay(): Promise<ReplayStatusResponse> {
  return requestJson<ReplayStatusResponse>("/api/v1/replay/stop", { method: "POST" });
}
