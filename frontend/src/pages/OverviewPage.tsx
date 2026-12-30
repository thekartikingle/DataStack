import { Activity, ArrowRight, Brain, Database } from "lucide-react";
import {
  useChampionQuery,
  useModelMetricsQuery,
  useRiskPolicyQuery,
  useTransactionsQuery,
} from "../api/queries";
import { HeroBlueprintSvg, ModuleBlueprintSvg } from "../components/BlueprintPatterns";
import { MetricCard, NoticeBanner } from "../components/StateViews";
import {
  formatInteger,
  formatModelFamily,
  formatNumber,
  formatPercent,
  truncateHash,
} from "../utils/format";
import type { RouteId } from "../utils/routes";

export function OverviewPage({ onNavigate }: { onNavigate: (route: RouteId) => void }) {
  const txQuery = useTransactionsQuery(1, 10);
  const champQuery = useChampionQuery();
  const metricsQuery = useModelMetricsQuery();
  const policyQuery = useRiskPolicyQuery();

  const splits = metricsQuery.data?.splits;
  const fullDatasetRows =
    splits?.train && splits?.validation && splits?.test
      ? splits.train.row_count + splits.validation.row_count + splits.test.row_count
      : null;
  const fullDatasetFraud =
    splits?.train && splits?.validation && splits?.test
      ? splits.train.fraud_count + splits.validation.fraud_count + splits.test.fraud_count
      : null;

  const recommendedFamily = metricsQuery.data?.recommended_model_family;
  const recTestSelected = recommendedFamily
    ? metricsQuery.data?.models[recommendedFamily]?.test_metrics_selected
    : undefined;

  const valPolicy = policyQuery.data?.validation_metrics;
  const champIdent = champQuery.data?.serving_identity;

  const moduleCards: Array<{
    route: RouteId;
    badge: string;
    title: string;
    description: string;
    icon: typeof Database;
    variant: "transactions" | "explainability" | "monitoring";
    cta: string;
  }> = [
    {
      route: "transactions",
      badge: "WORKSPACE // 01",
      title: "Transaction Explorer",
      description:
        "Inspect persisted PostgreSQL historical records with server-side pagination, exact source row identity, and 30 anonymized features.",
      icon: Database,
      variant: "transactions",
      cta: "Open Explorer",
    },
    {
      route: "explainability",
      badge: "INTELLIGENCE // 02",
      title: "AI Explainability",
      description:
        "Compute on-demand local TreeSHAP contributions for any persisted transaction and verify exact additivity against the champion score.",
      icon: Brain,
      variant: "explainability",
      cta: "Inspect SHAP",
    },
    {
      route: "drift",
      badge: "GOVERNANCE // 03",
      title: "Drift Monitoring",
      description:
        "Review chronological validation-window PSI and KS distribution shifts alongside read-only risk-policy alert rates.",
      icon: Activity,
      variant: "monitoring",
      cta: "View Drift",
    },
  ];

  return (
    <div className="space-y-6">
      {/* 50/50 Blueprint Hero */}
      <section className="bp-card overflow-hidden">
        <div className="grid grid-cols-1 lg:grid-cols-2">
          <div className="flex flex-col justify-center gap-4 p-6 sm:p-8">
            <span className="inline-flex w-fit items-center rounded border border-[#E5E7EB] bg-[#FAFAFA] px-2.5 py-1 text-[10px] font-bold uppercase tracking-[0.14em] text-[#6B7280]">
              DATASTACK // M11 BLUEPRINT CONSOLE
            </span>
            <h1 className="text-[24px] font-bold leading-tight tracking-tight text-[#111827]">
              Fraud Intelligence.
            </h1>
            <p className="max-w-lg text-[12px] leading-relaxed text-[#6B7280]">
              Detect suspicious patterns, explain model decisions and investigate historical
              financial transactions.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-1">
              <button
                type="button"
                onClick={() => onNavigate("transactions")}
                className="inline-flex items-center gap-2 rounded-[8px] border border-[#111827] bg-[#111827] px-4 py-2 text-[11px] font-bold uppercase tracking-wider text-white transition-colors duration-150 hover:bg-white hover:text-[#111827]"
              >
                Explore Transactions
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={() => onNavigate("investigation")}
                className="inline-flex items-center gap-2 rounded-[8px] border border-[#E5E7EB] bg-white px-4 py-2 text-[11px] font-bold uppercase tracking-wider text-[#111827] transition-colors duration-150 hover:border-[#111827]"
              >
                Fraud Investigation
              </button>
            </div>
          </div>
          <div className="min-h-[220px] border-t border-[#E5E7EB] bg-[#FAFAFA] lg:border-l lg:border-t-0">
            <HeroBlueprintSvg />
          </div>
        </div>
      </section>

      <NoticeBanner label="Provenance">
        Historical metrics reflect the full chronological ULB/Worldline offline evaluation
        (separate from the smaller persisted PostgreSQL transaction subset). All risk outputs are
        advisory only and execute no financial actions.
      </NoticeBanner>

      {/* Verified Metrics Grid */}
      <section aria-label="Verified Platform Metrics" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
        <MetricCard
          label="Full Historical Dataset Rows"
          value={
            metricsQuery.isLoading
              ? "Loading..."
              : fullDatasetRows !== null
                ? formatInteger(fullDatasetRows)
                : "Unavailable"
          }
          subtext={
            splits
              ? `SHA-256: ${truncateHash(metricsQuery.data?.dataset_sha256)}`
              : "From verified M7 offline split metadata"
          }
          provenance="OFFLINE EVALUATION DATASET"
        />
        <MetricCard
          label="Confirmed Historical Fraud"
          value={
            metricsQuery.isLoading
              ? "Loading..."
              : fullDatasetFraud !== null
                ? formatInteger(fullDatasetFraud)
                : "Unavailable"
          }
          subtext={
            fullDatasetRows && fullDatasetFraud !== null
              ? `Prevalence: ${formatPercent(fullDatasetFraud / fullDatasetRows, 4)} (all splits)`
              : "From verified M7 offline split metadata"
          }
          provenance="FULL DATASET GROUND TRUTH"
        />
        <MetricCard
          label="Persisted PostgreSQL Subset"
          value={
            txQuery.isLoading
              ? "Loading..."
              : txQuery.data
                ? formatInteger(txQuery.data.total_count)
                : "Unavailable"
          }
          subtext="Available for on-demand scoring & SHAP lookup (not full 284k CSV)"
          provenance="LIVE POSTGRESQL // M5 LINEAGE"
        />
        <MetricCard
          label="Current Champion Snapshot"
          value={
            champQuery.isLoading
              ? "Loading..."
              : champIdent
                ? `${formatModelFamily(champIdent.model_family)} v${champIdent.registry_version}`
                : "Unavailable"
          }
          subtext={
            champIdent
              ? `Policy ${champIdent.policy_version} // SHA ${truncateHash(champIdent.model_sha256, 8, 4)}`
              : "Startup immutable serving snapshot"
          }
          provenance="MLFLOW ALIAS // CHAMPION"
        />
        <MetricCard
          label="Champion Test AP (Historical)"
          value={
            metricsQuery.isLoading
              ? "Loading..."
              : recTestSelected
                ? formatNumber(recTestSelected.average_precision, 4)
                : "Unavailable"
          }
          subtext={
            recTestSelected
              ? `Held-out F1: ${formatNumber(recTestSelected.f1, 4)} // ROC-AUC: ${formatNumber(recTestSelected.roc_auc, 4)}`
              : "Not live production accuracy"
          }
          provenance="HELD-OUT TEST SPLIT (OFFLINE)"
        />
        <MetricCard
          label="Validation Policy Alert Rate"
          value={
            policyQuery.isLoading
              ? "Loading..."
              : valPolicy
                ? `${formatNumber(valPolicy.combined_alerts_per_1000, 2)} / 1,000`
                : "Unavailable"
          }
          subtext={
            valPolicy
              ? `${formatInteger(valPolicy.combined_alert_count)} alerts / ${formatInteger(valPolicy.validation_count)} val rows // HIGH P: ${formatPercent(valPolicy.high_precision)}`
              : "Validation-derived read-only policy"
          }
          provenance="M8 VALIDATION POLICY OUTCOME"
        />
      </section>

      {/* Three-column Geometric Module Cards */}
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
                  <span className="bp-meta-label">{card.badge}</span>
                  <Icon className="h-4 w-4 text-[#6B7280] transition-colors duration-150 group-hover:text-[#111827]" aria-hidden="true" />
                </div>
                <h2 className="text-[15px] font-bold text-[#111827]">{card.title}</h2>
                <p className="flex-1 text-[11px] leading-relaxed text-[#6B7280]">
                  {card.description}
                </p>
                <span className="mt-2 inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-[#111827]">
                  {card.cta}
                  <ArrowRight className="h-3.5 w-3.5 transition-transform duration-150 group-hover:translate-x-0.5" aria-hidden="true" />
                </span>
              </div>
            </button>
          );
        })}
      </section>
    </div>
  );
}
