import { Lock } from "lucide-react";
import { useRiskPolicyQuery } from "../api/queries";
import { PageHeader } from "../components/PageHeader";
import { RiskBadge } from "../components/RiskBadge";
import {
  CopyButton,
  ErrorState,
  LoadingState,
  MetricCard,
} from "../components/StateViews";
import { formatInteger, formatNumber, formatPercent } from "../utils/format";

export function RiskPolicyPage({ embedded = false }: { embedded?: boolean } = {}) {
  const query = useRiskPolicyQuery();

  if (query.isLoading) {
    return <LoadingState label="Loading verified serving risk policy..." />;
  }
  if (query.isError) {
    return (
      <ErrorState
        title="Risk policy snapshot unavailable"
        error={query.error}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (!query.data) {
    return null;
  }

  const p = query.data;
  const vm = p.validation_metrics;
  const loPct = Math.max(0, Math.min(100, p.lower_threshold * 100));
  const hiPct = Math.max(loPct, Math.min(100, p.upper_threshold * 100));
  const rawMedPct = hiPct - loPct;
  const isSchematic = loPct < 14 || rawMedPct < 20 || 100 - hiPct < 20;
  const lowBandPct = isSchematic ? Math.min(30, Math.max(loPct, 18)) : loPct;
  const medBandPct = isSchematic
    ? Math.min(34, Math.max(rawMedPct, 24))
    : rawMedPct;
  const upperBoundaryPct = Math.min(82, lowBandPct + medBandPct);
  const actualMedBandPct = upperBoundaryPct - lowBandPct;

  return (
    <div className="space-y-5">
      {embedded ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="max-w-2xl text-[12px] text-[#6B7280]">
            Read-only three-tier decision thresholds balancing precision against analyst review volume.
          </p>
          <span className="inline-flex items-center gap-1.5 rounded-md border border-[#111827] bg-white px-3 py-1.5 text-[10px] font-bold uppercase tracking-wider text-[#111827]">
            <Lock className="h-3.5 w-3.5" aria-hidden="true" />
            Read-Only Thresholds
          </span>
        </div>
      ) : (
        <PageHeader
          badge="Intelligence"
          title="Risk Policy"
          description="Read-only decision thresholds that route each transaction score into Low, Medium Review, or High Risk while balancing precision against analyst alert volume."
          actions={
            <span className="inline-flex items-center gap-1.5 rounded-md border border-[#111827] bg-white px-3 py-1.5 text-[10px] font-bold uppercase tracking-wider text-[#111827]">
              <Lock className="h-3.5 w-3.5" aria-hidden="true" />
              Read-Only Thresholds
            </span>
          }
        />
      )}

      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label="Policy Version"
          value={p.policy_version}
          subtext={`Schema v${p.policy_schema_version}`}
        />
        <MetricCard
          label="Lower Threshold (L)"
          value={formatNumber(p.lower_threshold, 6)}
          subtext="LOW → MEDIUM boundary"
        />
        <MetricCard
          label="Upper Threshold (H)"
          value={formatNumber(p.upper_threshold, 6)}
          subtext="MEDIUM → HIGH boundary"
        />
        <MetricCard
          label="Constraints Satisfied"
          value={p.constraint_status?.constraints_satisfied ? "Met" : "Check"}
          subtext="Validated against review targets"
        />
      </section>

      {/* Horizontal Threshold Diagram */}
      <section className="bp-card space-y-4 p-5">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <p className="bp-meta-label">
              {isSchematic
                ? "Schematic Diagram — Not Proportional (Score Scale 0.000 to 1.000)"
                : "Horizontal Score Scale (0.000 to 1.000)"}
            </p>
            <h2 className="text-[15px] font-bold text-[#111827]">Three-Tier Risk Classification Bands</h2>
          </div>
          {isSchematic ? (
            <span className="rounded border border-[#6B7280] bg-[#FAFAFA] px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#111827]">
              Schematic // Not to Scale
            </span>
          ) : null}
        </div>

        <div className="space-y-1.5">
          <div
            className="flex h-12 w-full overflow-hidden rounded-[8px] border border-[#111827]"
            role="img"
            aria-label={`LOW below ${p.lower_threshold.toFixed(6)}, MEDIUM from ${p.lower_threshold.toFixed(6)} to ${p.upper_threshold.toFixed(6)}, HIGH at or above ${p.upper_threshold.toFixed(6)}${isSchematic ? " (schematic, not proportional)" : ""}`}
          >
            <div
              className="bp-pattern-low flex items-center justify-center border-r border-[#111827] text-[10px] font-bold text-[#111827]"
              style={{ width: `${lowBandPct}%` }}
            >
              LOW
            </div>
            <div
              className="bp-pattern-medium flex items-center justify-center border-r border-[#111827] text-[10px] font-bold text-[#111827]"
              style={{ width: `${actualMedBandPct}%` }}
            >
              MED
            </div>
            <div className="bp-pattern-high flex flex-1 items-center justify-center text-[10px] font-bold text-white">
              HIGH (PRIORITY ESCALATION)
            </div>
          </div>

          {/* Boundary-aligned tick marks and threshold labels */}
          <div className="relative h-9 w-full text-[10px] font-bold uppercase tracking-wider text-[#111827]">
            <div className="absolute left-0 top-0 flex flex-col items-start">
              <span className="h-2 w-px bg-[#6B7280]" aria-hidden="true" />
              <span className="mt-0.5 text-[#6B7280]">0.000</span>
            </div>
            <div
              className="absolute top-0 flex -translate-x-1/2 flex-col items-center whitespace-nowrap"
              style={{ left: `${lowBandPct}%` }}
            >
              <span className="h-2 w-px bg-[#111827]" aria-hidden="true" />
              <span className="mt-0.5">L = {formatNumber(p.lower_threshold, 6)}</span>
            </div>
            <div
              className="absolute top-0 flex -translate-x-1/2 flex-col items-center whitespace-nowrap"
              style={{ left: `${upperBoundaryPct}%` }}
            >
              <span className="h-2 w-px bg-[#111827]" aria-hidden="true" />
              <span className="mt-0.5">H = {formatNumber(p.upper_threshold, 6)}</span>
            </div>
            <div className="absolute right-0 top-0 flex flex-col items-end">
              <span className="h-2 w-px bg-[#6B7280]" aria-hidden="true" />
              <span className="mt-0.5 text-[#6B7280]">1.000</span>
            </div>
          </div>
          {isSchematic ? (
            <p className="text-[10px] text-[#6B7280]">
              Band widths are expanded for legibility; actual decision boundaries remain exact
              unscaled values (<code>L = {p.lower_threshold}</code>,{" "}
              <code>H = {p.upper_threshold}</code>).
            </p>
          ) : null}
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {(["LOW", "MEDIUM", "HIGH"] as const).map((tier) => (
            <div key={tier} className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFA] p-3.5">
              <div className="flex items-center justify-between gap-2">
                <RiskBadge tier={tier} compact />
                {vm ? (
                  <span className="text-[11px] font-bold text-[#111827]">
                    {formatInteger(vm.tiers[tier].transaction_count)} rows
                  </span>
                ) : null}
              </div>
              <p className="mt-2 text-[11px] font-bold text-[#111827]">
                {p.risk_tiers?.[tier] ?? tier}
              </p>
              <p className="mt-1 text-[10px] text-[#6B7280]">
                <code>{p.boundary_operators?.[tier] ?? ""}</code>
              </p>
              {vm ? (
                <p className="mt-1.5 text-[10px] text-[#6B7280]">
                  Fraud: {vm.tiers[tier].fraud_count} | Legit:{" "}
                  {formatInteger(vm.tiers[tier].legitimate_count)}
                </p>
              ) : null}
            </div>
          ))}
        </div>
      </section>

      {/* Targets vs Actual Validation Outcomes */}
      {vm && p.operational_targets ? (
        <section className="bp-card overflow-hidden">
          <div className="border-b border-[#E5E7EB] bg-[#FAFAFA] px-4 py-3">
            <p className="bp-meta-label">Validation Operational Targets vs Actual Outcomes</p>
          </div>
          <div className="bp-scroll-x">
            <table className="w-full min-w-[600px] border-collapse text-left text-[11px]">
              <thead>
                <tr className="border-b border-[#E5E7EB] bg-white">
                  <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Metric</th>
                  <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Target</th>
                  <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Actual (Validation)</th>
                  <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5E7EB]">
                <tr>
                  <td className="px-4 py-2.5 font-bold text-[#111827]">HIGH-Tier Precision</td>
                  <td className="px-4 py-2.5 text-[#6B7280]">≥ {formatPercent(p.operational_targets.min_high_precision, 2)}</td>
                  <td className="px-4 py-2.5 font-bold text-[#111827]">{formatPercent(vm.high_precision, 2)}</td>
                  <td className="px-4 py-2.5 font-bold text-[#111827]">
                    {vm.high_precision_target_met ? "MET" : "NOT MET"}
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-2.5 font-bold text-[#111827]">Combined Alert Rate (MED+HIGH)</td>
                  <td className="px-4 py-2.5 text-[#6B7280]">
                    ≤ {formatPercent(p.operational_targets.max_combined_alert_rate, 2)} ({p.operational_targets.max_combined_alerts_allowed} rows)
                  </td>
                  <td className="px-4 py-2.5 font-bold text-[#111827]">
                    {formatPercent(vm.combined_alert_rate, 2)} ({vm.combined_alert_count} rows,{" "}
                    {formatNumber(vm.combined_alerts_per_1000, 2)}/1k)
                  </td>
                  <td className="px-4 py-2.5 font-bold text-[#111827]">
                    {vm.alert_rate_target_met ? "MET" : "NOT MET"}
                  </td>
                </tr>
                <tr>
                  <td className="px-4 py-2.5 font-bold text-[#111827]">Combined Fraud Recall</td>
                  <td className="px-4 py-2.5 text-[#6B7280]">Maximize</td>
                  <td className="px-4 py-2.5 font-bold text-[#111827]">
                    {formatPercent(vm.combined_recall, 2)} (missed in LOW: {vm.missed_fraud_in_low})
                  </td>
                  <td className="px-4 py-2.5 text-[#6B7280]">REPORTED</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      <section className="bp-card divide-y divide-[#E5E7EB]">
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3">
          <span className="bp-meta-label">Policy SHA-256</span>
          <div className="flex items-center gap-2">
            <code className="break-all text-[11px]">{p.policy_sha256}</code>
            <CopyButton value={p.policy_sha256} />
          </div>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3">
          <span className="bp-meta-label">Bound Model SHA-256</span>
          <div className="flex items-center gap-2">
            <code className="break-all text-[11px]">{p.serving_identity.model_sha256}</code>
            <CopyButton value={p.serving_identity.model_sha256} />
          </div>
        </div>
      </section>
    </div>
  );
}
