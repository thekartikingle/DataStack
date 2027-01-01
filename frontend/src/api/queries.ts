import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ApiError,
  explainTransaction,
  fetchChampion,
  fetchDriftReport,
  fetchHealth,
  fetchModelMetrics,
  fetchOperationsSummary,
  fetchReady,
  fetchReplayStatus,
  fetchRiskPolicy,
  fetchSystemStatus,
  fetchTransaction,
  fetchTransactions,
  pauseReplay,
  predictTransaction,
  resumeReplay,
  startReplay,
  stopReplay,
} from "./client";
import type { ReplayStartRequest, TransactionFeaturesPayload } from "./types";

function shouldRetrySafeRead(failureCount: number, error: unknown): boolean {
  if (failureCount >= 2) return false;
  if (error instanceof ApiError) {
    // Do not retry client/auth/allowlist/config errors.
    if (error.status >= 400 && error.status < 500) return false;
    if (error.status === 503 && error.errorCode === "PROXY_AUTH_UNCONFIGURED") return false;
  }
  return true;
}

export function useHealthQuery(options?: { refetchInterval?: number | false; enabled?: boolean }) {
  return useQuery({
    queryKey: ["health"],
    queryFn: ({ signal }) => fetchHealth(signal),
    retry: shouldRetrySafeRead,
    refetchInterval: options?.refetchInterval ?? false,
    enabled: options?.enabled ?? true,
    refetchIntervalInBackground: false,
  });
}

export function useReadyQuery(options?: { refetchInterval?: number | false; enabled?: boolean }) {
  return useQuery({
    queryKey: ["ready"],
    queryFn: ({ signal }) => fetchReady(signal),
    retry: shouldRetrySafeRead,
    refetchInterval: options?.refetchInterval ?? false,
    enabled: options?.enabled ?? true,
    refetchIntervalInBackground: false,
  });
}

export function useTransactionsQuery(page: number, pageSize: number) {
  return useQuery({
    queryKey: ["transactions", page, pageSize],
    queryFn: ({ signal }) => fetchTransactions(page, pageSize, signal),
    retry: shouldRetrySafeRead,
    placeholderData: (prev) => prev,
  });
}

export function useTransactionQuery(eventId: string | null) {
  return useQuery({
    queryKey: ["transaction", eventId],
    queryFn: ({ signal }) => fetchTransaction(eventId!, signal),
    enabled: Boolean(eventId),
    retry: shouldRetrySafeRead,
  });
}

export function useChampionQuery() {
  return useQuery({
    queryKey: ["champion"],
    queryFn: ({ signal }) => fetchChampion(signal),
    retry: shouldRetrySafeRead,
  });
}

export function useModelMetricsQuery() {
  return useQuery({
    queryKey: ["modelMetrics"],
    queryFn: ({ signal }) => fetchModelMetrics(signal),
    retry: shouldRetrySafeRead,
    staleTime: 5 * 60_000,
  });
}

export function useDriftQuery() {
  return useQuery({
    queryKey: ["drift"],
    queryFn: ({ signal }) => fetchDriftReport(signal),
    retry: shouldRetrySafeRead,
    staleTime: 5 * 60_000,
  });
}

export function useRiskPolicyQuery() {
  return useQuery({
    queryKey: ["riskPolicy"],
    queryFn: ({ signal }) => fetchRiskPolicy(signal),
    retry: shouldRetrySafeRead,
  });
}

export function usePredictMutation() {
  return useMutation({
    mutationFn: (payload: TransactionFeaturesPayload) => predictTransaction(payload),
    retry: false,
  });
}

export function useExplainMutation() {
  return useMutation({
    mutationFn: (payload: TransactionFeaturesPayload) => explainTransaction(payload),
    retry: false,
  });
}

export function useOperationsSummaryQuery(options?: { refetchInterval?: number | false }) {
  return useQuery({
    queryKey: ["operationsSummary"],
    queryFn: ({ signal }) => fetchOperationsSummary(signal),
    retry: shouldRetrySafeRead,
    refetchInterval: options?.refetchInterval ?? 5000,
    refetchIntervalInBackground: false,
  });
}

export function useSystemStatusQuery(options?: { refetchInterval?: number | false }) {
  return useQuery({
    queryKey: ["systemStatus"],
    queryFn: ({ signal }) => fetchSystemStatus(signal),
    retry: shouldRetrySafeRead,
    refetchInterval: options?.refetchInterval ?? 15_000,
    refetchIntervalInBackground: false,
  });
}

export function useReplayStatusQuery() {
  return useQuery({
    queryKey: ["replayStatus"],
    queryFn: ({ signal }) => fetchReplayStatus(signal),
    retry: shouldRetrySafeRead,
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      return state === "starting" || state === "running" || state === "stopping" ? 1000 : false;
    },
    refetchIntervalInBackground: false,
  });
}

export function useReplayControls() {
  const qc = useQueryClient();
  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ["operationsSummary"] });
    void qc.invalidateQueries({ queryKey: ["transactions"] });
  };
  return {
    start: useMutation({
      mutationFn: (payload: ReplayStartRequest) => startReplay(payload),
      onSuccess: (data) => {
        qc.setQueryData(["replayStatus"], data);
        invalidate();
      },
      retry: false,
    }),
    pause: useMutation({
      mutationFn: () => pauseReplay(),
      onSuccess: (data) => {
        qc.setQueryData(["replayStatus"], data);
        invalidate();
      },
      retry: false,
    }),
    resume: useMutation({
      mutationFn: () => resumeReplay(),
      onSuccess: (data) => {
        qc.setQueryData(["replayStatus"], data);
        invalidate();
      },
      retry: false,
    }),
    stop: useMutation({
      mutationFn: () => stopReplay(),
      onSuccess: (data) => {
        qc.setQueryData(["replayStatus"], data);
        invalidate();
      },
      retry: false,
    }),
  };
}
