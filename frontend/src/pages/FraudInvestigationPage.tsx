import { Brain, CheckCircle2, Play, ShieldAlert } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { mapTransactionToInferencePayload } from "../api/mappers";
import { useExplainMutation, usePredictMutation, useTransactionsQuery } from "../api/queries";
import type { ExplainResponse, PredictionResponse, TransactionRecord } from "../api/types";
import { PageHeader } from "../components/PageHeader";
import { RiskBadge } from "../components/RiskBadge";
import {
  CopyButton,
  EmptyState,
  ErrorState,
  LoadingState,
  MetricCard,
} from "../components/StateViews";
import {
  formatAmountUnspecified,
  formatElapsedSeconds,
  formatModelFamily,
  formatNumber,
  formatScientific,
  truncateHash,
} from "../utils/format";

export function FraudInvestigationPage({
  selectedTransaction,
  onSelectTransaction,
  lastPrediction,
  onPredictionResult,
  lastExplanation,
  onExplanationResult,
}: {
  selectedTransaction: TransactionRecord | null;
  onSelectTransaction: (record: TransactionRecord) => void;
  lastPrediction: PredictionResponse | null;
  onPredictionResult: (result: PredictionResponse) => void;
  lastExplanation: ExplainResponse | null;
  onExplanationResult: (result: ExplainResponse) => void;
}) {
  const txQuery = useTransactionsQuery(1, 50);
  const predictMutation = usePredictMutation();
  const explainMutation = useExplainMutation();

  const items = txQuery.data?.items ?? [];
  const activeTx = selectedTransaction ?? items[0] ?? null;
  const selectOptions =
    selectedTransaction && !items.some((r) => r.event_id === selectedTransaction.event_id)
      ? [selectedTransaction, ...items]
      : items;

  function handleRunPrediction() {
    if (!activeTx) return;
    const payload = mapTransactionToInferencePayload(activeTx);
    predictMutation.mutate(payload, {
      onSuccess: (data) => onPredictionResult(data),
    });
  }

  function handleExplain() {
    if (!activeTx) return;
    const payload = mapTransactionToInferencePayload(activeTx);
    explainMutation.mutate(payload, {
      onSuccess: (data) => onExplanationResult(data),
    });
  }

  const ranked = lastExplanation
    ? [...lastExplanation.contributions].sort((a, b) => b.abs_shap_value - a.abs_shap_value)
    : [];
  const chartData = ranked
    .slice(0, 12)
    .reverse()
    .map((item) => ({
      feature: item.feature,
      shap_value: item.shap_value,
      feature_value: item.feature_value,
    }));

  return (
    <div className="space-y-5">
      <PageHeader
        badge="Operations"
        title="Fraud Investigation"
        description="Score an individual transaction to review its advisory risk tier and inspect plain-English explanations of the main factors behind the score. No real payments are approved or blocked."
      />

      {/* Selector Card */}
      <section className="bp-card space-y-4 p-5">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="min-w-0 flex-1 space-y-1.5">
            <label htmlFor="investigation-tx-select" className="bp-meta-label block">
              Select Transaction
            </label>
            {txQuery.isLoading && !selectedTransaction ? (
              <p className="text-[11px] text-[#6B7280]">Loading transactions...</p>
            ) : txQuery.isError && !selectedTransaction ? (
              <ErrorState
                title="Cannot load transactions for selection"
                error={txQuery.error}
                onRetry={() => void txQuery.refetch()}
              />
            ) : selectOptions.length === 0 ? (
              <EmptyState
                title="No transactions available"
                description="Select a transaction from Transactions or Fraud Detection to begin an investigation."
              />
            ) : (
              <select
                id="investigation-tx-select"
                value={activeTx?.event_id ?? ""}
                onChange={(e) => {
                  const found = selectOptions.find((r) => r.event_id === e.target.value);
                  if (found) onSelectTransaction(found);
                }}
                className="h-9 w-full max-w-2xl rounded-md border border-[#E5E7EB] bg-white px-3 text-[11px] font-medium text-[#111827] hover:border-[#111827]"
              >
                {selectOptions.map((r) => (
                  <option key={r.event_id} value={r.event_id}>
                    Row #{r.source_row_id} | Time {formatElapsedSeconds(r.time_seconds)} | Amount{" "}
                    {formatAmountUnspecified(r.amount)} | {truncateHash(r.event_id, 10, 6)}
                  </option>
                ))}
              </select>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={!activeTx || predictMutation.isPending}
              onClick={handleRunPrediction}
              className="inline-flex h-9 items-center gap-2 rounded-[8px] border border-[#111827] bg-[#111827] px-4 text-[11px] font-bold uppercase tracking-wider text-white transition-colors duration-150 hover:bg-white hover:text-[#111827] disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Play className="h-3.5 w-3.5" aria-hidden="true" />
              {predictMutation.isPending ? "Scoring..." : "Run Prediction"}
            </button>
            <button
              type="button"
              disabled={!activeTx || explainMutation.isPending}
              onClick={handleExplain}
              className="inline-flex h-9 items-center gap-2 rounded-[8px] border border-[#E5E7EB] bg-white px-4 text-[11px] font-bold uppercase tracking-wider text-[#111827] transition-colors duration-150 hover:border-[#111827] disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Brain className="h-3.5 w-3.5" aria-hidden="true" />
              {explainMutation.isPending ? "Explaining..." : "Explain Score"}
            </button>
          </div>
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
              <p className="bp-meta-label">Input Features</p>
              <p className="mt-1 text-[11px] text-[#6B7280]">
                Elapsed time, amount, and 28 anonymized components (labels excluded)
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
        <LoadingState label="Scoring transaction against the active fraud detection model..." />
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
              <p className="bp-meta-label">Advisory Scoring Outcome</p>
              <div className="flex flex-wrap items-center gap-3">
                <p className="text-[28px] font-bold tracking-tight text-[#111827]">
                  {formatNumber(lastPrediction.model_score, 6)}
                </p>
                <RiskBadge tier={lastPrediction.risk_tier} />
              </div>
              <p className="text-[11px] text-[#6B7280]">
                Uncalibrated risk score (higher indicates stronger similarity to historical fraud
                patterns). Recommended action:{" "}
                <strong className="text-[#111827]">{lastPrediction.recommendation}</strong>
              </p>
            </div>

            <button
              type="button"
              disabled={!activeTx || explainMutation.isPending}
              onClick={handleExplain}
              className="inline-flex items-center gap-2 rounded-[8px] border border-[#E5E7EB] bg-white px-4 py-2 text-[11px] font-bold uppercase tracking-wider text-[#111827] hover:border-[#111827] disabled:opacity-40"
            >
              <Brain className="h-4 w-4" aria-hidden="true" />
              {explainMutation.isPending ? "Explaining..." : "Explain Score"}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFA] p-3">
              <p className="bp-meta-label">Active Model</p>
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
              <p className="bp-meta-label">Review Thresholds (L / H)</p>
              <p className="mt-1 text-[11px] font-bold text-[#111827]">
                {formatNumber(lastPrediction.lower_threshold, 6)} /{" "}
                {formatNumber(lastPrediction.upper_threshold, 6)}
              </p>
            </div>
            <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFA] p-3">
              <p className="bp-meta-label">Model Checksum</p>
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
      ) : null}

      {/* Integrated Transaction-Specific Explainability */}
      {explainMutation.isPending ? (
        <LoadingState label="Generating explanation for this transaction..." />
      ) : null}
      {explainMutation.isError ? (
        <ErrorState
          title="Explanation request failed"
          error={explainMutation.error}
          onRetry={handleExplain}
        />
      ) : null}

      {lastExplanation ? (
        <div className="space-y-4">
          <section aria-label="Transaction Explanation" className="bp-card space-y-4 p-5">
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#E5E7EB] pb-3">
              <div>
                <p className="bp-meta-label">Transaction Explanation</p>
                <h2 className="mt-1 text-[16px] font-bold text-[#111827]">
                  Main factors behind score {formatNumber(lastExplanation.model_score, 6)}
                </h2>
              </div>
              <p className="text-[11px] text-[#6B7280]">
                Baseline average:{" "}
                <strong className="text-[#111827]">
                  {formatNumber(lastExplanation.shap_base_value, 4)}
                </strong>
              </p>
            </div>

            <ul className="space-y-1.5 text-[12px] text-[#6B7280]">
              {ranked.slice(0, 5).map((item) => {
                const direction = item.shap_value >= 0 ? "higher" : "lower";
                const featureDesc =
                  item.feature === "Time"
                    ? "Elapsed time"
                    : item.feature === "Amount"
                      ? "Transaction amount"
                      : `Anonymized component ${item.feature}`;
                return (
                  <li
                    key={item.feature}
                    className="flex flex-wrap items-baseline justify-between gap-2 rounded border border-[#E5E7EB] bg-[#FAFAFA] px-3 py-2"
                  >
                    <span>
                      <strong className="text-[#111827]">{featureDesc}</strong> (value{" "}
                      {formatNumber(item.feature_value, 4)}) pushed the score{" "}
                      <strong className="text-[#111827]">{direction}</strong>
                    </span>
                    <span className="font-bold text-[#111827]">
                      {item.shap_value >= 0 ? "+" : ""}
                      {formatNumber(item.shap_value, 4)}
                    </span>
                  </li>
                );
              })}
            </ul>
            <p className="text-[11px] text-[#6B7280]">
              Components V1–V28 are anonymized numerical PCA features with no assigned financial
              meaning. These contributions explain how the model scored this transaction rather than
              proving fraud.
            </p>
          </section>

          <details className="bp-card group overflow-hidden">
            <summary className="flex cursor-pointer items-center justify-between gap-2 bg-[#FAFAFA] px-5 py-3.5 text-[12px] font-bold uppercase tracking-wider text-[#111827] hover:bg-[#F3F4F6]">
              <span>Advanced SHAP Details</span>
              <span className="text-[10px] font-medium text-[#6B7280] group-open:hidden">Expand</span>
              <span className="hidden text-[10px] font-medium text-[#6B7280] group-open:inline">Collapse</span>
            </summary>

            <div className="space-y-5 border-t border-[#E5E7EB] p-5">
              <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <MetricCard
                  label="Base Model Score"
                  value={formatNumber(lastExplanation.shap_base_value, 6)}
                  subtext={`Explained class: ${lastExplanation.explained_class}`}
                />
                <MetricCard
                  label="Sum of Contributions"
                  value={formatNumber(lastExplanation.sum_shap_contributions, 6)}
                  subtext={`Across ${lastExplanation.contributions.length} features`}
                />
                <MetricCard
                  label="Final Model Score"
                  value={formatNumber(lastExplanation.model_score, 6)}
                  subtext={`Reconstructed: ${formatNumber(lastExplanation.reconstructed_score, 6)}`}
                />
                <MetricCard
                  label="Consistency Check"
                  value={lastExplanation.additivity_verified ? "Verified" : "Failed"}
                  subtext={`Residual: ${formatScientific(lastExplanation.additivity_residual)} (tolerance ${formatScientific(lastExplanation.additivity_tolerance)})`}
                />
              </section>

              <section className="bp-card p-5">
                <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="bp-meta-label">Top 12 Feature Contributions</p>
                    <h3 className="text-[15px] font-bold text-[#111827]">
                      Local Feature Impact —{" "}
                      {formatModelFamily(lastExplanation.serving_identity.model_family)} v
                      {lastExplanation.serving_identity.registry_version}
                    </h3>
                  </div>
                  <div className="flex items-center gap-3 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
                    <span className="inline-flex items-center gap-1.5">
                      <span className="inline-block h-3 w-3 bg-[#111827]" aria-hidden="true" />
                      Positive (+Score)
                    </span>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="inline-block h-3 w-3 border border-[#111827] bg-white" aria-hidden="true" />
                      Negative (-Score)
                    </span>
                  </div>
                </div>

                <div className="h-[340px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={chartData}
                      layout="vertical"
                      margin={{ top: 8, right: 24, left: 16, bottom: 8 }}
                    >
                      <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" horizontal={false} />
                      <XAxis type="number" tick={{ fontSize: 10, fill: "#6B7280" }} stroke="#E5E7EB" />
                      <YAxis
                        type="category"
                        dataKey="feature"
                        width={56}
                        tick={{ fontSize: 11, fill: "#111827", fontWeight: 700 }}
                        stroke="#E5E7EB"
                      />
                      <ReferenceLine x={0} stroke="#111827" strokeWidth={1} />
                      <Tooltip
                        contentStyle={{
                          border: "1px solid #111827",
                          borderRadius: "6px",
                          fontSize: "11px",
                          backgroundColor: "#FFFFFF",
                        }}
                        formatter={(val: unknown) => [formatNumber(Number(val), 6), "SHAP"]}
                      />
                      <Bar dataKey="shap_value" isAnimationActive={false}>
                        {chartData.map((entry) => (
                          <Cell
                            key={entry.feature}
                            fill={entry.shap_value >= 0 ? "#111827" : "#FFFFFF"}
                            stroke="#111827"
                            strokeWidth={1}
                          />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </section>

              <section className="bp-card overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5E7EB] bg-[#FAFAFA] px-4 py-3">
                  <p className="bp-meta-label">All 30 Ranked Feature Contributions</p>
                  <span className="inline-flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-wider text-[#111827]">
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                    {lastExplanation.explanation_method} // SHAP {lastExplanation.shap_version}
                  </span>
                </div>
                <div className="bp-scroll-x">
                  <table className="w-full min-w-[600px] border-collapse text-left text-[11px]">
                    <thead>
                      <tr className="border-b border-[#E5E7EB] bg-white">
                        <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Rank</th>
                        <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Feature</th>
                        <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Input Value</th>
                        <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Signed SHAP</th>
                        <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">|SHAP|</th>
                        <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Direction</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#E5E7EB]">
                      {ranked.map((item, idx) => (
                        <tr key={item.feature} className="hover:bg-[#FAFAFA]">
                          <td className="px-4 py-2 font-bold text-[#6B7280]">#{idx + 1}</td>
                          <td className="px-4 py-2 font-bold text-[#111827]">{item.feature}</td>
                          <td className="px-4 py-2 text-[#111827]">
                            {formatNumber(item.feature_value, 4)}
                          </td>
                          <td className="px-4 py-2 font-bold text-[#111827]">
                            {item.shap_value >= 0 ? "+" : ""}
                            {formatNumber(item.shap_value, 6)}
                          </td>
                          <td className="px-4 py-2 text-[#6B7280]">
                            {formatNumber(item.abs_shap_value, 6)}
                          </td>
                          <td className="px-4 py-2">
                            <span className="rounded border border-[#E5E7EB] bg-[#FAFAFA] px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#111827]">
                              {item.direction}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </section>

              <p className="text-[11px] text-[#6B7280]">{lastExplanation.interpretation_note}</p>
            </div>
          </details>
        </div>
      ) : null}

      {!lastPrediction && !lastExplanation && !predictMutation.isPending && !explainMutation.isPending ? (
        <EmptyState
          title="No investigation run yet"
          description="Select a transaction above and click Run Prediction to score its risk tier, or click Explain Score to inspect the main factors behind the model decision."
        />
      ) : null}
    </div>
  );
}
