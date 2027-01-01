import { ArrowRight, Database, PlayCircle, ShieldAlert } from "lucide-react";
import { useOperationsSummaryQuery } from "../api/queries";
import { HeroBlueprintSvg, ModuleBlueprintSvg } from "../components/BlueprintPatterns";
import { MetricCard } from "../components/StateViews";
import { formatInteger, formatModelFamily, formatNumber } from "../utils/format";
import type { RouteId } from "../utils/routes";

export function OverviewPage({ onNavigate }: { onNavigate: (route: RouteId) => void }) {
  const summaryQuery = useOperationsSummaryQuery({ refetchInterval: 5000 });
  const summary = summaryQuery.data;

  const riskDist = summary?.risk_distribution ?? { LOW: 0, MEDIUM: 0, HIGH: 0 };
  const totalRisk = riskDist.LOW + riskDist.MEDIUM + riskDist.HIGH;
  const lowPct = totalRisk > 0 ? (riskDist.LOW / totalRisk) * 100 : 0;
  const medPct = totalRisk > 0 ? (riskDist.MEDIUM / totalRisk) * 100 : 0;
  const highPct = totalRisk > 0 ? (riskDist.HIGH / totalRisk) * 100 : 0;

  const avail = summary?.service_availability;
  const replay = summary?.replay;

  const moduleCards: Array<{
    route: RouteId;
    title: string;
    description: string;
    icon: typeof PlayCircle;
    variant: "transactions" | "explainability" | "monitoring";
    cta: string;
  }> = [
    {
      route: "fraud-detection",
      title: "Fraud Detection",
      description:
        "Replay historical test transactions with Quick Replay or Full Evaluation to track risk distribution, alerts, and detection metrics.",
      icon: PlayCircle,
      variant: "transactions",
      cta: "Open Detection",
    },
    {
      route: "transactions",
      title: "Transactions",
      description:
        "Browse persisted transaction records with elapsed time, amount, anonymized features, and one-click investigation handoff.",
      icon: Database,
      variant: "monitoring",
      cta: "Browse Records",
    },
    {
      route: "investigation",
      title: "Fraud Investigation",
      description:
        "Score an individual transaction and inspect plain-English risk drivers with expandable detailed SHAP charts.",
      icon: ShieldAlert,
      variant: "explainability",
      cta: "Investigate",
    },
  ];

  return (
    <div className="space-y-6">
      {/* Clean 50/50 Hero */}
      <section className="bp-card overflow-hidden">
        <div className="grid grid-cols-1 lg:grid-cols-2">
          <div className="flex flex-col justify-center gap-4 p-6 sm:p-8">
            <h1 className="text-[24px] font-bold leading-tight tracking-tight text-[#111827]">
              Fraud Intelligence.
            </h1>
            <p className="max-w-lg text-[12px] leading-relaxed text-[#6B7280]">
              Detect suspicious patterns, explain model decisions, and investigate historical
              financial transactions. All risk scores are advisory recommendations supporting analyst
              review.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-1">
              <button
                type="button"
                onClick={() => onNavigate("fraud-detection")}
                className="inline-flex items-center gap-2 rounded-[8px] border border-[#111827] bg-[#111827] px-4 py-2 text-[11px] font-bold uppercase tracking-wider text-white transition-colors duration-150 hover:bg-white hover:text-[#111827]"
              >
                Fraud Detection
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => onNavigate("transactions")}
                className="inline-flex items-center gap-2 rounded-[8px] border border-[#E5E7EB] bg-white px-4 py-2 text-[11px] font-bold uppercase tracking-wider text-[#111827] transition-colors duration-150 hover:border-[#111827]"
              >
                Explore Transactions
              </button>
            </div>
          </div>
          <div className="min-h-[220px] border-t border-[#E5E7EB] bg-[#FAFAFA] lg:border-l lg:border-t-0">
            <HeroBlueprintSvg />
          </div>
        </div>
      </section>

      {/* Operational KPIs from Live Backend */}
      <section aria-label="Operational Statistics" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
        <MetricCard
          label="Transactions Analyzed"
          value={
            summaryQuery.isLoading
              ? "Loading..."
              : summary
                ? formatInteger(summary.transactions_analyzed)
                : "Unavailable"
          }
          subtext={
            summary?.stored_transactions !== null && summary?.stored_transactions !== undefined
              ? `${formatInteger(summary.stored_transactions)} stored in PostgreSQL`
              : "Scored during current session"
          }
        />
        <MetricCard
          label="Suspicious Flagged"
          value={
            summaryQuery.isLoading
              ? "Loading..."
              : summary
                ? formatInteger(summary.suspicious_flagged)
                : "Unavailable"
          }
          subtext="Medium review and high-risk alerts combined"
        />
        <MetricCard
          label="High-Risk Count"
          value={
            summaryQuery.isLoading
              ? "Loading..."
              : summary
                ? formatInteger(summary.high_risk_count)
                : "Unavailable"
          }
          subtext="Transactions recommended for priority escalation"
        />
        <MetricCard
          label="Replay Progress & Speed"
          value={
            summaryQuery.isLoading
              ? "Loading..."
              : replay
                ? `${formatInteger(replay.processed_count)} / ${formatInteger(replay.target_events)}`
                : "Unavailable"
          }
          subtext={
            replay
              ? `State: ${replay.state} · ${formatNumber(replay.current_rate_eps, 2)} events/sec`
              : "Historical transaction replay"
          }
        />
        <MetricCard
          label="Detection Latency"
          value={
            summaryQuery.isLoading
              ? "Loading..."
              : summary?.avg_latency_ms !== null && summary?.avg_latency_ms !== undefined
                ? `${formatNumber(summary.avg_latency_ms, 1)} ms`
                : "—"
          }
          subtext={
            summary?.latest_latency_ms !== null && summary?.latest_latency_ms !== undefined
              ? `Latest: ${formatNumber(summary.latest_latency_ms, 1)} ms`
              : "Measured once scoring begins"
          }
        />
        <MetricCard
          label="Service Availability"
          value={
            summaryQuery.isLoading
              ? "Loading..."
              : avail
                ? `${avail.services_ready} / ${avail.services_total} Ready`
                : "Unavailable"
          }
          subtext={
            summary?.investigation_activity
              ? `${formatInteger(summary.investigation_activity.predictions_run)} predictions · ${formatInteger(summary.investigation_activity.explanations_run)} explanations`
              : "API, model serving, database, and Kafka"
          }
        />
      </section>

      {/* Risk Distribution Bar */}
      <section className="bp-card space-y-3 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-[14px] font-bold text-[#111827]">Risk Distribution</h2>
            <p className="text-[11px] text-[#6B7280]">
              Breakdown of all transactions scored during the current backend session
              {summary?.active_model ? (
                <>
                  {" "}
                  using{" "}
                  <strong className="text-[#111827]">
                    {formatModelFamily(summary.active_model.model_family)} v
                    {summary.active_model.registry_version}
                  </strong>
                </>
              ) : null}
              .
            </p>
          </div>
          <p className="text-[11px] text-[#6B7280]">
            Low Risk: <strong className="text-[#111827]">{formatInteger(riskDist.LOW)}</strong> ·
            Needs Review: <strong className="text-[#111827]">{formatInteger(riskDist.MEDIUM)}</strong> ·
            High Risk: <strong className="text-[#111827]">{formatInteger(riskDist.HIGH)}</strong>
          </p>
        </div>
        <div className="flex h-4 w-full overflow-hidden rounded border border-[#111827] bg-[#F3F4F6]">
          {totalRisk > 0 ? (
            <>
              <div className="bp-pattern-low h-full" style={{ width: `${lowPct}%` }} title={`Low: ${riskDist.LOW}`} />
              <div className="bp-pattern-medium h-full border-l border-[#111827]" style={{ width: `${medPct}%` }} title={`Medium: ${riskDist.MEDIUM}`} />
              <div className="bp-pattern-high h-full border-l border-[#111827]" style={{ width: `${highPct}%` }} title={`High: ${riskDist.HIGH}`} />
            </>
          ) : null}
        </div>
      </section>

      {/* Three-column Module Cards */}
      <section aria-label="Intelligence Modules" className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {moduleCards.map((card) => {
          const Icon = card.icon;
          return (
            <button
              key={card.route}
              type="button"
              onClick={() => onNavigate(card.route)}
              className="bp-card bp-card-interactive group flex flex-col overflow-hidden text-left"
            >
              <div className="h-24 w-full border-b border-[#E5E7EB] bg-[#FAFAFA]">
                <ModuleBlueprintSvg variant={card.variant} />
              </div>
              <div className="flex flex-1 flex-col gap-2 p-5">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="text-[15px] font-bold text-[#111827]">{card.title}</h2>
                  <Icon
                    className="h-4 w-4 text-[#6B7280] transition-colors duration-150 group-hover:text-[#111827]"
                    aria-hidden="true"
                  />
                </div>
                <p className="flex-1 text-[11px] leading-relaxed text-[#6B7280]">
                  {card.description}
                </p>
                <span className="mt-2 inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[#111827]">
                  {card.cta}
                  <ArrowRight
                    className="h-3.5 w-3.5 transition-transform duration-150 group-hover:translate-x-0.5"
                    aria-hidden="true"
                  />
                </span>
              </div>
            </button>
          );
        })}
      </section>
    </div>
  );
}
