import { useMutation, useQuery } from "@tanstack/react-query";
import {
  ApiError,
  explainTransaction,
  fetchChampion,
  fetchDriftReport,
  fetchHealth,
  fetchModelMetrics,
  fetchReady,
  fetchRiskPolicy,
  fetchTransaction,
  fetchTransactions,
  predictTransaction,
} from "./client";
import type { TransactionFeaturesPayload } from "./types";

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
