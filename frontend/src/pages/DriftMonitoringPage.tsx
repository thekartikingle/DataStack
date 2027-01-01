import { useState } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { useDriftQuery } from "../api/queries";
import { PageHeader } from "../components/PageHeader";
import {
  CopyButton,
  ErrorState,
  LoadingState,
  MetricCard,
} from "../components/StateViews";
import {
  formatElapsedSeconds,
  formatInteger,
  formatNumber,
  formatScientific,
  truncateHash,
} from "../utils/format";

export function DriftMonitoringPage({ embedded = false }: { embedded?: boolean } = {}) {
  const query = useDriftQuery();
  const [selectedWindowId, setSelectedWindowId] = useState<string | null>(null);

  if (query.isLoading) {
    return <LoadingState label="Loading verified historical drift snapshot..." />;
  }
  if (query.isError) {
    return (
      <ErrorState
        title="Historical drift report unavailable"
        error={query.error}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (!query.data) {
    return null;
  }

  const data = query.data;
  const activeWindow =
    data.windows.find((w) => w.window_id === selectedWindowId) ?? data.windows[0] ?? null;

  const chartData = data.windows.map((w) => ({
    window_id: w.window_id,
    score_psi: w.score_drift.psi.psi,
    alerts_per_1000: w.risk_tier_distribution.combined_alerts_per_1000,
    significant_features: w.summary_counts.psi_significant_features,
  }));

  const featureEntries = activeWindow
    ? Object.entries(activeWindow.features).sort((a, b) => b[1].psi.psi - a[1].psi.psi)
    : [];

  return (
    <div className="space-y-5">
      {embedded ? (
        <p className="text-[12px] leading-relaxed text-[#6B7280]">
          Historical validation-window diagnostics comparing earlier validation data against the
          training baseline using Population Stability Index (PSI), Kolmogorov–Smirnov (KS) tests,
          and Benjamini–Hochberg FDR adjustments. These are <strong className="text-[#111827]">historical diagnostics</strong>,
          not current operational monitoring.
        </p>
      ) : (
        <PageHeader
          badge="Intelligence"
          title="Drift Monitoring"
          description="Chronological score and feature distribution shifts measured against the training baseline using Population Stability Index (PSI) and Kolmogorov–Smirnov (KS) tests. Distribution shift signals changing inputs rather than proven fraud-rate decline."
        />
      )}

      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label="Report Schema"
          value={`v${data.schema_version}`}
          subtext="Validation window analysis"
        />
        <MetricCard
          label="Monitoring Windows"
          value={formatInteger(data.windows.length)}
          subtext={`Window size: ${formatInteger(data.drift_configuration?.window_size ?? null)}`}
        />
        <MetricCard
          label="Policy Version"
          value={data.policy_version}
          subtext={`Model SHA: ${truncateHash(data.model_sha256, 8, 4)}`}
        />
        <MetricCard
          label="Report SHA-256"
          value={truncateHash(data.report_sha256, 8, 6)}
          subtext="Verified at backend startup"
        />
      </section>

      {data.report_sha256 ? (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#E5E7EB] bg-white px-4 py-2.5 text-[11px]">
          <span className="text-[#6B7280]">
            Verified report checksum: <code className="text-[#111827]">{data.report_sha256}</code>
          </span>
          <CopyButton value={data.report_sha256} />
        </div>
      ) : null}

      {/* Score PSI & Alert Rate Charts */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="bp-card p-5">
          <p className="bp-meta-label">Prediction Score Drift</p>
          <h2 className="mb-3 text-[14px] font-bold text-[#111827]">Score PSI Across Windows</h2>
          <div className="h-[240px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 8, right: 16, left: 0, bottom: 8 }}>
                <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                <XAxis dataKey="window_id" tick={{ fontSize: 10, fill: "#111827" }} stroke="#E5E7EB" />
                <YAxis tick={{ fontSize: 10, fill: "#6B7280" }} stroke="#E5E7EB" />
                <ReferenceLine
                  y={data.drift_configuration?.psi_warning_threshold ?? 0.1}
                  stroke="#6B7280"
                  strokeDasharray="4 4"
                  label={{ value: "Warn 0.10", position: "insideTopRight", fontSize: 9, fill: "#6B7280" }}
                />
                <Tooltip
                  contentStyle={{ border: "1px solid #111827", borderRadius: "6px", fontSize: "11px" }}
                  formatter={(val: unknown) => [formatNumber(Number(val), 4), "Score PSI"]}
                />
                <Line
                  type="monotone"
                  dataKey="score_psi"
                  stroke="#111827"
                  strokeWidth={2}
                  dot={{ r: 4, fill: "#111827" }}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bp-card p-5">
          <p className="bp-meta-label">Advisory Risk Alerts</p>
          <h2 className="mb-3 text-[14px] font-bold text-[#111827]">Combined Alerts per 1,000 Rows</h2>
          <div className="h-[240px] w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 8, right: 16, left: 0, bottom: 8 }}>
                <CartesianGrid stroke="#E5E7EB" strokeDasharray="3 3" />
                <XAxis dataKey="window_id" tick={{ fontSize: 10, fill: "#111827" }} stroke="#E5E7EB" />
                <YAxis tick={{ fontSize: 10, fill: "#6B7280" }} stroke="#E5E7EB" />
                <Tooltip
                  contentStyle={{ border: "1px solid #111827", borderRadius: "6px", fontSize: "11px" }}
                  formatter={(val: unknown) => [formatNumber(Number(val), 2), "Alerts / 1,000"]}
                />
                <Line
                  type="monotone"
                  dataKey="alerts_per_1000"
                  stroke="#111827"
                  strokeWidth={2}
                  strokeDasharray="5 3"
                  dot={{ r: 4, fill: "#FFFFFF", stroke: "#111827", strokeWidth: 1.5 }}
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </section>

      {/* Windows Summary Table */}
      <section className="bp-card overflow-hidden">
        <div className="border-b border-[#E5E7EB] bg-[#FAFAFA] px-4 py-3">
          <p className="bp-meta-label">Validation Windows (Select Row to Inspect Feature Shifts)</p>
        </div>
        <div className="bp-scroll-x">
          <table className="w-full min-w-[820px] border-collapse text-left text-[11px]">
            <thead>
              <tr className="border-b border-[#E5E7EB] bg-white">
                <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Window</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Source Rows</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Elapsed Time Range</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Rows</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">PSI Stable / Warn / Sig</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Score PSI</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Score KS</th>
                <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Alerts</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E5E7EB]">
              {data.windows.map((w) => {
                const isSelected = activeWindow?.window_id === w.window_id;
                return (
                  <tr
                    key={w.window_id}
                    onClick={() => setSelectedWindowId(w.window_id)}
                    className={`cursor-pointer transition-colors duration-150 hover:bg-[#FAFAFA] ${
                      isSelected ? "bg-[#F3F4F6] font-bold" : "bg-white"
                    }`}
                  >
                    <td className="px-4 py-2.5 text-[#111827]">{w.window_id}</td>
                    <td className="px-3 py-2.5 text-[#6B7280]">
                      {w.source_row_start}–{w.source_row_end}
                    </td>
                    <td className="px-3 py-2.5 text-[#6B7280]">
                      {formatElapsedSeconds(w.time_start)} – {formatElapsedSeconds(w.time_end)}
                    </td>
                    <td className="px-3 py-2.5 text-[#111827]">{formatInteger(w.sample_count)}</td>
                    <td className="px-3 py-2.5 text-[#111827]">
                      {w.summary_counts.psi_stable_features} / {w.summary_counts.psi_warning_features} /{" "}
                      {w.summary_counts.psi_significant_features}
                    </td>
                    <td className="px-3 py-2.5 text-[#111827]">{formatNumber(w.score_drift.psi.psi, 4)}</td>
                    <td className="px-3 py-2.5 text-[#6B7280]">
                      {formatNumber(w.score_drift.ks.ks_statistic, 4)}
                    </td>
                    <td className="px-3 py-2.5 text-[#111827]">
                      {w.risk_tier_distribution.combined_alert_count} (
                      {formatNumber(w.risk_tier_distribution.combined_alerts_per_1000, 2)}/1k)
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </section>

      {/* Feature Drift Breakdown for Selected Window */}
      {activeWindow ? (
        <section className="bp-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5E7EB] bg-[#FAFAFA] px-4 py-3">
            <p className="bp-meta-label">
              Feature PSI &amp; KS Diagnostics — {activeWindow.window_id} (Rows{" "}
              {activeWindow.source_row_start}–{activeWindow.source_row_end})
            </p>
            <span className="text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
              LOW: {activeWindow.risk_tier_distribution.LOW_count} | MED:{" "}
              {activeWindow.risk_tier_distribution.MEDIUM_count} | HIGH:{" "}
              {activeWindow.risk_tier_distribution.HIGH_count}
            </span>
          </div>
          <div className="bp-scroll-x">
            <table className="w-full min-w-[700px] border-collapse text-left text-[11px]">
              <thead>
                <tr className="border-b border-[#E5E7EB] bg-white">
                  <th className="px-4 py-2 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Feature</th>
                  <th className="px-3 py-2 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">PSI</th>
                  <th className="px-3 py-2 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Status</th>
                  <th className="px-3 py-2 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">KS Stat</th>
                  <th className="px-3 py-2 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">BH-FDR q</th>
                  <th className="px-3 py-2 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Out of Range</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5E7EB]">
                {featureEntries.map(([name, info]) => (
                  <tr key={name} className={name === "Time" ? "bg-[#FAFAFA]" : "bg-white"}>
                    <td className="px-4 py-2 font-bold text-[#111827]">
                      {name}
                      {name === "Time" ? (
                        <span className="ml-2 text-[9px] uppercase text-[#6B7280]">(Chronology)</span>
                      ) : null}
                    </td>
                    <td className="px-3 py-2 font-medium text-[#111827]">{formatNumber(info.psi.psi, 4)}</td>
                    <td className="px-3 py-2">
                      <span className="rounded border border-[#E5E7EB] bg-[#FAFAFA] px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#111827]">
                        {info.psi.status.replaceAll("_", " ")}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-[#6B7280]">{formatNumber(info.ks.ks_statistic, 4)}</td>
                    <td className="px-3 py-2 text-[#6B7280]">
                      {formatScientific(info.ks.bh_fdr_q_value)}
                    </td>
                    <td className="px-3 py-2 text-[#6B7280]">
                      {formatInteger(info.psi.out_of_range_count)} (
                      {formatNumber(info.psi.out_of_range_fraction * 100, 1)}%)
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </div>
  );
}
