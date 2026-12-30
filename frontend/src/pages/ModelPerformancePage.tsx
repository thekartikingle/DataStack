import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useModelMetricsQuery } from "../api/queries";
import { PageHeader } from "../components/PageHeader";
import { ErrorState, LoadingState, NoticeBanner } from "../components/StateViews";
import {
  formatInteger,
  formatModelFamily,
  formatNumber,
  formatPercent,
  truncateHash,
} from "../utils/format";

const MODEL_ORDER = [
  "logistic_regression",
  "random_forest",
  "xgboost",
  "isolation_forest",
] as const;

export function ModelPerformancePage() {
  const query = useModelMetricsQuery();
  const [thresholdView, setThresholdView] = useState<"selected" | "reference">("selected");

  if (query.isLoading) {
    return <LoadingState label="Loading verified historical model metrics..." />;
  }
  if (query.isError) {
    return (
      <ErrorState
        title="Unable to load historical model metrics"
        error={query.error}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (!query.data) {
    return null;
  }

  const data = query.data;
  const families = [
    ...MODEL_ORDER.filter((f) => f in data.models),
    ...Object.keys(data.models).filter((f) => !(MODEL_ORDER as readonly string[]).includes(f)),
  ];

  const apChartData = families.map((fam) => {
    const entry = data.models[fam]!;
    const valMetrics =
      thresholdView === "selected"
        ? entry.validation_threshold_selection.validation_metrics_selected
        : entry.validation_threshold_selection.validation_metrics_reference;
    const testMetrics =
      thresholdView === "selected" ? entry.test_metrics_selected : entry.test_metrics_reference;
    return {
      model: formatModelFamily(fam),
      validation_ap: valMetrics.average_precision,
      test_ap: testMetrics.average_precision,
    };
  });

  return (
    <div className="space-y-5">
      <PageHeader
        badge="MODEL INTELLIGENCE // HISTORICAL OFFLINE EVALUATION"
        title="Model Performance"
        description="Verified M6/M7 chronological 70/15/15 evaluation across four model families (not live production accuracy)."
        actions={
          <div role="group" aria-label="Threshold view" className="inline-flex overflow-hidden rounded-[8px] border border-[#E5E7EB] bg-white">
            <button
              type="button"
              aria-pressed={thresholdView === "selected"}
              onClick={() => setThresholdView("selected")}
              className={`px-3 py-1.5 text-[10px] font-bold uppercase tracking-wider transition-colors duration-150 ${
                thresholdView === "selected"
                  ? "bg-[#111827] text-white"
                  : "text-[#6B7280] hover:text-[#111827]"
              }`}
            >
              Validation-Selected
            </button>
            <button
              type="button"
              aria-pressed={thresholdView === "reference"}
              onClick={() => setThresholdView("reference")}
              className={`border-l border-[#E5E7EB] px-3 py-1.5 text-[10px] font-bold uppercase tracking-wider transition-colors duration-150 ${
                thresholdView === "reference"
                  ? "bg-[#111827] text-white"
                  : "text-[#6B7280] hover:text-[#111827]"
              }`}
            >
              Reference Threshold
            </button>
          </div>
        }
      />

      <NoticeBanner label="Evaluation Boundaries">
        Recommended model:{" "}
        <strong>{formatModelFamily(data.recommended_model_family)}</strong> (basis:{" "}
        <code>{data.recommended_model_basis ?? "validation_average_precision"}</code>). Isolation
        Forest produces <strong>unsupervised anomaly scores</strong>, not supervised fraud
        probabilities. ROC and precision-recall curve plots are omitted because the FastAPI summary
        endpoint does not expose raw curve coordinate arrays.
      </NoticeBanner>

      {/* Grayscale Validation vs Test Average Precision Chart */}
      <section className="bp-card p-5">
        <div className="mb-3">
          <p className="bp-meta-label">Validation vs Held-Out Test // Grayscale Comparison</p>
          <h2 className="text-[15px] font-bold text-[#111827]">Average Precision (AP) by Model Family</h2>
        </div>
        <div className="h-[280px] w-full">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={apChartData} margin={{ top: 8, right: 16, left: 0, bottom: 8 }}>
              <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="model" tick={{ fontSize: 10, fill: "#111827" }} stroke="#E5E7EB" />
              <YAxis domain={[0, 1]} tick={{ fontSize: 10, fill: "#6B7280" }} stroke="#E5E7EB" />
              <Tooltip
                contentStyle={{
                  border: "1px solid #111827",
                  borderRadius: "6px",
                  fontSize: "11px",
                  backgroundColor: "#FFFFFF",
                }}
                formatter={(val: unknown) => formatNumber(Number(val), 4)}
              />
              <Legend
                wrapperStyle={{ fontSize: "11px", textTransform: "uppercase", color: "#111827", paddingTop: "8px" }}
                formatter={(value: string) => (
                  <span style={{ color: "#111827", fontWeight: 700 }}>{value}</span>
                )}
              />
              <Bar dataKey="validation_ap" name="Validation AP" fill="#111827" isAnimationActive={false} />
              <Bar
                dataKey="test_ap"
                name="Held-Out Test AP"
                fill="#D1D5DB"
                stroke="#111827"
                strokeWidth={1}
                isAnimationActive={false}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      {/* Held-Out Test Comparison Table */}
      <section className="bp-card overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5E7EB] bg-[#FAFAFA] px-4 py-3">
          <p className="bp-meta-label">
            Held-Out Test Metrics ({thresholdView === "selected" ? "Validation-Selected Threshold" : "Reference Threshold"})
          </p>
          <span className="text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
            Dataset SHA: {truncateHash(data.dataset_sha256, 8, 6)}
          </span>
        </div>
        <div className="bp-scroll-x">
          <table className="w-full min-w-[920px] border-collapse text-left text-[11px]">
            <thead>
              <tr className="border-b border-[#E5E7EB] bg-white">
                <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Model Family</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Score Type</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Threshold</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Val AP</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Test AP</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">ROC-AUC</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Precision</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Recall</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">F1</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Train Time</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E5E7EB]">
              {families.map((fam) => {
                const entry = data.models[fam]!;
                const valM =
                  thresholdView === "selected"
                    ? entry.validation_threshold_selection.validation_metrics_selected
                    : entry.validation_threshold_selection.validation_metrics_reference;
                const testM =
                  thresholdView === "selected"
                    ? entry.test_metrics_selected
                    : entry.test_metrics_reference;
                const isRec = fam === data.recommended_model_family;
                return (
                  <tr key={fam} className={isRec ? "bg-[#FAFAFA]" : "bg-white"}>
                    <td className="px-4 py-2.5 font-bold text-[#111827]">
                      {formatModelFamily(fam)}
                      {isRec ? (
                        <span className="ml-2 rounded border border-[#111827] bg-[#111827] px-1.5 py-0.5 text-[9px] uppercase text-white">
                          Selected
                        </span>
                      ) : null}
                    </td>
                    <td className="px-3 py-2.5 text-[10px] uppercase text-[#6B7280]">
                      {fam === "isolation_forest" ? "Anomaly Score" : "Uncal. Supervised"}
                    </td>
                    <td className="px-3 py-2.5 text-[#111827]">{formatNumber(testM.threshold, 4)}</td>
                    <td className="px-3 py-2.5 font-medium text-[#111827]">
                      {formatNumber(valM.average_precision, 4)}
                    </td>
                    <td className="px-3 py-2.5 font-bold text-[#111827]">
                      {formatNumber(testM.average_precision, 4)}
                    </td>
                    <td className="px-3 py-2.5 text-[#111827]">{formatNumber(testM.roc_auc, 4)}</td>
                    <td className="px-3 py-2.5 text-[#111827]">{formatPercent(testM.precision, 2)}</td>
                    <td className="px-3 py-2.5 text-[#111827]">{formatPercent(testM.recall, 2)}</td>
                    <td className="px-3 py-2.5 font-bold text-[#111827]">{formatNumber(testM.f1, 4)}</td>
                    <td className="px-3 py-2.5 text-[#6B7280]">
                      {typeof entry.train_duration_seconds === "number"
                        ? `${entry.train_duration_seconds.toFixed(2)}s`
                        : "Reused (M6)"}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Confusion Matrices Grid */}
      <section aria-label="Confusion Matrices" className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {families.map((fam) => {
          const entry = data.models[fam]!;
          const cm =
            thresholdView === "selected"
              ? entry.test_metrics_selected.confusion_matrix
              : entry.test_metrics_reference.confusion_matrix;
          return (
            <div key={fam} className="bp-card p-4">
              <div className="mb-3 flex items-center justify-between gap-2">
                <h3 className="text-[13px] font-bold text-[#111827]">{formatModelFamily(fam)}</h3>
                <span className="bp-meta-label">
                  {entry.selected_config_id ?? "M6 Baseline"}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2 text-center text-[11px]">
                <div className="rounded border border-[#E5E7EB] bg-[#FAFAFA] p-2.5">
                  <p className="text-[9px] font-bold uppercase tracking-wider text-[#6B7280]">TN</p>
                  <p className="mt-1 text-[15px] font-bold text-[#111827]">{formatInteger(cm.tn)}</p>
                </div>
                <div className="rounded border border-[#E5E7EB] bg-white p-2.5">
                  <p className="text-[9px] font-bold uppercase tracking-wider text-[#6B7280]">FP</p>
                  <p className="mt-1 text-[15px] font-bold text-[#111827]">{formatInteger(cm.fp)}</p>
                </div>
                <div className="rounded border border-[#E5E7EB] bg-white p-2.5">
                  <p className="text-[9px] font-bold uppercase tracking-wider text-[#6B7280]">FN</p>
                  <p className="mt-1 text-[15px] font-bold text-[#111827]">{formatInteger(cm.fn)}</p>
                </div>
                <div className="rounded border border-[#111827] bg-[#111827] p-2.5 text-white">
                  <p className="text-[9px] font-bold uppercase tracking-wider text-[#D1D5DB]">TP</p>
                  <p className="mt-1 text-[15px] font-bold">{formatInteger(cm.tp)}</p>
                </div>
              </div>
            </div>
          );
        })}
      </section>

      {data.test_majority_baseline_all_zero ? (
        <div className="bp-card bg-[#FAFAFA] p-4 text-[11px] text-[#6B7280]">
          <strong className="text-[#111827]">All-Zero Majority Baseline (Test Split):</strong>{" "}
          Accuracy {formatPercent(data.test_majority_baseline_all_zero.accuracy, 2)} | Average
          Precision {formatNumber(data.test_majority_baseline_all_zero.average_precision, 6)} |
          Recall {formatPercent(data.test_majority_baseline_all_zero.recall, 2)} (illustrates why
          accuracy is misleading on rare-event fraud data).
        </div>
      ) : null}
    </div>
  );
}
