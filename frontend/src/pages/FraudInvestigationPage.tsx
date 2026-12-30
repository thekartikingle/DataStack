import { Brain, Play, ShieldAlert } from "lucide-react";
import { mapTransactionToInferencePayload } from "../api/mappers";
import { usePredictMutation, useTransactionsQuery } from "../api/queries";
import type { PredictionResponse, TransactionRecord } from "../api/types";
import { PageHeader } from "../components/PageHeader";
import { RiskBadge } from "../components/RiskBadge";
import {
  CopyButton,
  EmptyState,
  ErrorState,
  LoadingState,
  NoticeBanner,
} from "../components/StateViews";
import {
  formatAmountUnspecified,
  formatElapsedSeconds,
  formatModelFamily,
  formatNumber,
  truncateHash,
} from "../utils/format";

export function FraudInvestigationPage({
  selectedTransaction,
  onSelectTransaction,
  lastPrediction,
  onPredictionResult,
  onOpenExplainability,
}: {
  selectedTransaction: TransactionRecord | null;
  onSelectTransaction: (record: TransactionRecord) => void;
  lastPrediction: PredictionResponse | null;
  onPredictionResult: (result: PredictionResponse) => void;
  onOpenExplainability: () => void;
}) {
  const txQuery = useTransactionsQuery(1, 50);
  const predictMutation = usePredictMutation();

  const items = txQuery.data?.items ?? [];
  const activeTx = selectedTransaction ?? items[0] ?? null;

  function handleRunPrediction() {
    if (!activeTx) return;
    const payload = mapTransactionToInferencePayload(activeTx);
    predictMutation.mutate(payload, {
      onSuccess: (data) => onPredictionResult(data),
    });
  }

  return (
    <div className="space-y-5">
      <PageHeader
        badge="WORKSPACE // ON-DEMAND INFERENCE"
        title="Fraud Investigation"
        description="Submit the exact 30-feature vector of a genuine persisted historical transaction to POST /api/v1/predict."
      />

      <NoticeBanner label="Advisory Only">
        Scores are <strong>uncalibrated model scores</strong>, not guaranteed fraud probabilities.
        Recommendations are advisory only and never block or approve real financial transactions.
        Predictions are computed on demand and are not stored back into PostgreSQL.
      </NoticeBanner>

      {/* Selector Card */}
      <section className="bp-card space-y-4 p-5">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="min-w-0 flex-1 space-y-1.5">
            <label htmlFor="investigation-tx-select" className="bp-meta-label block">
              Select Genuine Persisted Transaction (First 50 Rows)
            </label>
            {txQuery.isLoading ? (
              <p className="text-[11px] text-[#6B7280]">Loading persisted transactions...</p>
            ) : txQuery.isError ? (
              <ErrorState
                title="Cannot load persisted transactions for selection"
                error={txQuery.error}
                onRetry={() => void txQuery.refetch()}
              />
            ) : items.length === 0 ? (
              <EmptyState
                title="No persisted transactions available"
                description="Persist transactions in PostgreSQL before running an investigation."
              />
            ) : (
              <select
                id="investigation-tx-select"
                value={activeTx?.event_id ?? ""}
                onChange={(e) => {
                  const found = items.find((r) => r.event_id === e.target.value);
                  if (found) onSelectTransaction(found);
                }}
                className="h-9 w-full max-w-2xl rounded-md border border-[#E5E7EB] bg-white px-3 text-[11px] font-medium text-[#111827] hover:border-[#111827]"
              >
                {items.map((r) => (
                  <option key={r.event_id} value={r.event_id}>
                    Row #{r.source_row_id} | Time {formatElapsedSeconds(r.time_seconds)} | Amount{" "}
                    {formatAmountUnspecified(r.amount)} | {truncateHash(r.event_id, 10, 6)}
                  </option>
                ))}
              </select>
            )}
          </div>

          <button
            type="button"
            disabled={!activeTx || predictMutation.isPending}
            onClick={handleRunPrediction}
            className="inline-flex h-9 items-center gap-2 rounded-[8px] border border-[#111827] bg-[#111827] px-4 text-[11px] font-bold uppercase tracking-wider text-white transition-colors duration-150 hover:bg-white hover:text-[#111827] disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            {predictMutation.isPending ? "Scoring..." : "Run Prediction"}
          </button>
        </div>

        {activeTx ? (
          <div className="grid grid-cols-1 gap-3 border-t border-[#E5E7EB] pt-4 sm:grid-cols-3">
            <div>
              <p className="bp-meta-label">Selected Event</p>
              <div className="mt-1 flex items-center gap-2">
                <span className="font-bold text-[#111827]">Row #{activeTx.source_row_id}</span>
                <CopyButton value={activeTx.event_id} label="Copy ID" />
              </div>
            </div>
            <div>
              <p className="bp-meta-label">Inference Mapping Verified</p>
              <p className="mt-1 text-[11px] text-[#6B7280]">
                <code>time_seconds → Time</code>, <code>amount → Amount</code>, <code>V1–V28</code>{" "}
                (metadata &amp; <code>Class</code> excluded)
              </p>
            </div>
            <div>
              <p className="bp-meta-label">Source Values</p>
              <p className="mt-1 text-[11px] font-medium text-[#111827]">
                Time: {formatElapsedSeconds(activeTx.time_seconds)} | Amount:{" "}
                {formatAmountUnspecified(activeTx.amount)} (currency unspec.)
              </p>
            </div>
          </div>
        ) : null}
      </section>

      {predictMutation.isPending ? (
        <LoadingState label="Scoring 30-feature vector against verified champion..." />
      ) : null}

      {predictMutation.isError ? (
        <ErrorState
          title="Prediction request failed"
          error={predictMutation.error}
          onRetry={handleRunPrediction}
        />
      ) : null}

      {lastPrediction ? (
        <section aria-label="Prediction Result" className="bp-card space-y-5 p-6">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b border-[#E5E7EB] pb-4">
            <div className="space-y-2">
              <p className="bp-meta-label">On-Demand Scoring Outcome // Not Persisted</p>
              <div className="flex flex-wrap items-center gap-3">
                <p className="text-[28px] font-bold tracking-tight text-[#111827]">
                  {formatNumber(lastPrediction.model_score, 6)}
                </p>
                <RiskBadge tier={lastPrediction.risk_tier} />
              </div>
              <p className="text-[11px] text-[#6B7280]">
                Uncalibrated model score (<code>calibrated: {String(lastPrediction.calibrated)}</code>) —
                advisory recommendation:{" "}
                <strong className="text-[#111827]">{lastPrediction.recommendation}</strong>
              </p>
            </div>

            <button
              type="button"
              onClick={onOpenExplainability}
              className="inline-flex items-center gap-2 rounded-[8px] border border-[#E5E7EB] bg-white px-4 py-2 text-[11px] font-bold uppercase tracking-wider text-[#111827] hover:border-[#111827]"
            >
              <Brain className="h-4 w-4" aria-hidden="true" />
              Explain with TreeSHAP
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFA] p-3">
              <p className="bp-meta-label">Serving Champion</p>
              <p className="mt-1 font-bold text-[#111827]">
                {formatModelFamily(lastPrediction.serving_identity.model_family)} v
                {lastPrediction.serving_identity.registry_version}
              </p>
            </div>
            <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFA] p-3">
              <p className="bp-meta-label">Policy Version</p>
              <p className="mt-1 font-bold text-[#111827]">
                {lastPrediction.serving_identity.policy_version}
              </p>
            </div>
            <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFA] p-3">
              <p className="bp-meta-label">Lower / Upper Thresholds</p>
              <p className="mt-1 text-[11px] font-bold text-[#111827]">
                {formatNumber(lastPrediction.lower_threshold, 6)} /{" "}
                {formatNumber(lastPrediction.upper_threshold, 6)}
              </p>
            </div>
            <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFA] p-3">
              <p className="bp-meta-label">Model SHA-256</p>
              <p className="mt-1 text-[11px] font-medium text-[#111827]">
                {truncateHash(lastPrediction.serving_identity.model_sha256, 10, 6)}
              </p>
            </div>
          </div>

          <div className="flex items-start gap-2.5 rounded-lg border border-[#E5E7EB] bg-[#FAFAFA] p-3 text-[11px] text-[#6B7280]">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-[#111827]" aria-hidden="true" />
            <p>{lastPrediction.disclaimer}</p>
          </div>
        </section>
      ) : (
        <EmptyState
          title="No on-demand prediction computed yet"
          description="Select a genuine persisted historical transaction above and click Run Prediction to score its 30 features."
        />
      )}
    </div>
  );
}
