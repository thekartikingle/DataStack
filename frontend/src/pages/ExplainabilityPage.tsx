import { CheckCircle2, Play } from "lucide-react";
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
import { useExplainMutation, useTransactionsQuery } from "../api/queries";
import type { ExplainResponse, TransactionRecord } from "../api/types";
import { PageHeader } from "../components/PageHeader";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  MetricCard,
  NoticeBanner,
} from "../components/StateViews";
import {
  formatAmountUnspecified,
  formatElapsedSeconds,
  formatModelFamily,
  formatNumber,
  formatScientific,
  truncateHash,
} from "../utils/format";

export function ExplainabilityPage({
  selectedTransaction,
  onSelectTransaction,
  lastExplanation,
  onExplanationResult,
}: {
  selectedTransaction: TransactionRecord | null;
  onSelectTransaction: (record: TransactionRecord) => void;
  lastExplanation: ExplainResponse | null;
  onExplanationResult: (result: ExplainResponse) => void;
}) {
  const txQuery = useTransactionsQuery(1, 50);
  const explainMutation = useExplainMutation();

  const items = txQuery.data?.items ?? [];
  const activeTx = selectedTransaction ?? items[0] ?? null;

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
  const chartData = ranked.slice(0, 12).reverse().map((item) => ({
    feature: item.feature,
    shap_value: item.shap_value,
    feature_value: item.feature_value,
  }));

  return (
    <div className="space-y-5">
      <PageHeader
        badge="MODEL INTELLIGENCE // LOCAL TREESHAP"
        title="AI Explainability"
        description="Inspect signed feature contributions and exact additivity verification for the selected transaction via POST /api/v1/explain."
      />

      <NoticeBanner label="How to Read SHAP">
        <strong>Positive contributions</strong> push the model score higher.{" "}
        <strong>Negative contributions</strong> push it lower. <code>V1–V28</code> are anonymized
        PCA components with no invented business meanings. SHAP describes model behavior, not causal
        proof of fraud.
      </NoticeBanner>

      <section className="bp-card flex flex-wrap items-end justify-between gap-4 p-5">
        <div className="min-w-0 flex-1 space-y-1.5">
          <label htmlFor="explain-tx-select" className="bp-meta-label block">
            Select Genuine Persisted Transaction
          </label>
          {txQuery.isError ? (
            <ErrorState title="Transactions unavailable" error={txQuery.error} />
          ) : (
            <select
              id="explain-tx-select"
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
          disabled={!activeTx || explainMutation.isPending}
          onClick={handleExplain}
          className="inline-flex h-9 items-center gap-2 rounded-[8px] border border-[#111827] bg-[#111827] px-4 text-[11px] font-bold uppercase tracking-wider text-white hover:bg-white hover:text-[#111827] disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Play className="h-3.5 w-3.5" aria-hidden="true" />
          {explainMutation.isPending ? "Computing..." : "Compute TreeSHAP"}
        </button>
      </section>

      {explainMutation.isPending ? (
        <LoadingState label="Computing exact TreeSHAP contributions..." />
      ) : null}

      {explainMutation.isError ? (
        <ErrorState
          title="Explanation request failed"
          error={explainMutation.error}
          onRetry={handleExplain}
        />
      ) : null}

      {lastExplanation ? (
        <div className="space-y-5">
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
              label="Additivity Check"
              value={lastExplanation.additivity_verified ? "VERIFIED" : "FAILED"}
              subtext={`Residual: ${formatScientific(lastExplanation.additivity_residual)} (tol ${formatScientific(lastExplanation.additivity_tolerance)})`}
            />
          </section>

          <section className="bp-card p-5">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
              <div>
                <p className="bp-meta-label">Top 12 Absolute Contributions (Grayscale)</p>
                <h2 className="text-[15px] font-bold text-[#111827]">
                  Local Feature Impact — {formatModelFamily(lastExplanation.serving_identity.model_family)} v
                  {lastExplanation.serving_identity.registry_version}
                </h2>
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
                <BarChart data={chartData} layout="vertical" margin={{ top: 8, right: 24, left: 16, bottom: 8 }}>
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
                      <td className="px-4 py-2 text-[#111827]">{formatNumber(item.feature_value, 4)}</td>
                      <td className="px-4 py-2 font-bold text-[#111827]">
                        {item.shap_value >= 0 ? "+" : ""}
                        {formatNumber(item.shap_value, 6)}
                      </td>
                      <td className="px-4 py-2 text-[#6B7280]">{formatNumber(item.abs_shap_value, 6)}</td>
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

          <p className="text-[11px] text-[#6B7280]">
            {lastExplanation.interpretation_note} Global SHAP summary charts are intentionally
            omitted because the current FastAPI backend exposes local per-transaction explanations
            only.
          </p>
        </div>
      ) : (
        <EmptyState
          title="No SHAP explanation computed yet"
          description="Select a genuine persisted transaction above and click Compute TreeSHAP."
        />
      )}
    </div>
  );
}
