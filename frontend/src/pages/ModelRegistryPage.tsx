import { Lock } from "lucide-react";
import { useChampionQuery } from "../api/queries";
import { PageHeader } from "../components/PageHeader";
import {
  CopyButton,
  ErrorState,
  LoadingState,
  MetricCard,
  NoticeBanner,
} from "../components/StateViews";
import { formatModelFamily, formatUtcTimestamp } from "../utils/format";

export function ModelRegistryPage() {
  const query = useChampionQuery();

  if (query.isLoading) {
    return <LoadingState label="Loading verified champion serving snapshot..." />;
  }
  if (query.isError) {
    return (
      <ErrorState
        title="Champion serving snapshot unavailable"
        error={query.error}
        onRetry={() => void query.refetch()}
      />
    );
  }
  if (!query.data) {
    return null;
  }

  const ident = query.data.serving_identity;

  return (
    <div className="space-y-5">
      <PageHeader
        badge="MODEL INTELLIGENCE // READ-ONLY SNAPSHOT"
        title="Champion Registry Overview"
        description="Displays the single verified MLflow champion loaded at API startup. Full multi-version registry management and promotion remain CLI-only."
        actions={
          <span className="inline-flex items-center gap-1.5 rounded-md border border-[#111827] bg-white px-3 py-1.5 text-[10px] font-bold uppercase tracking-wider text-[#111827]">
            <Lock className="h-3.5 w-3.5" aria-hidden="true" />
            Read-Only // No Promotion Controls
          </span>
        }
      />

      <NoticeBanner label="Snapshot Semantics">
        The serving snapshot is immutable for the lifetime of the FastAPI worker process (
        <code>{ident.snapshot_semantics}</code>). Adopting a newly promoted champion requires a
        controlled backend restart.
      </NoticeBanner>

      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label="Champion Model Family"
          value={formatModelFamily(ident.model_family)}
          subtext={ident.registered_model}
        />
        <MetricCard
          label="Registry Version"
          value={`v${ident.registry_version}`}
          subtext={`Alias: ${ident.alias}`}
        />
        <MetricCard
          label="Policy Version"
          value={ident.policy_version}
          subtext="Verified M8 compatibility"
        />
        <MetricCard
          label="Input Feature Contract"
          value={`${query.data.feature_count} Features`}
          subtext="Class & metadata excluded"
        />
      </section>

      <section className="bp-card divide-y divide-[#E5E7EB]">
        {[
          { label: "Model Artifact SHA-256", value: ident.model_sha256, copyable: true },
          { label: "Dataset Reference SHA-256", value: ident.dataset_sha256, copyable: true },
          { label: "Risk Policy SHA-256", value: ident.policy_sha256, copyable: true },
          { label: "Score Semantics", value: ident.score_semantics, copyable: false },
          { label: "Loaded At (UTC)", value: formatUtcTimestamp(ident.loaded_at_utc), copyable: false },
          {
            label: "Restart Required for Updates",
            value: query.data.restart_required_for_updates ? "Yes (controlled restart)" : "No",
            copyable: false,
          },
        ].map((row) => (
          <div key={row.label} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5">
            <span className="bp-meta-label">{row.label}</span>
            <div className="flex min-w-0 items-center gap-2">
              <code className="break-all text-[11px] font-medium text-[#111827]">{row.value}</code>
              {row.copyable ? <CopyButton value={row.value} /> : null}
            </div>
          </div>
        ))}
      </section>

      <section className="bp-card p-5">
        <p className="bp-meta-label mb-3">Ordered Inference Feature Contract</p>
        <div className="flex flex-wrap gap-1.5">
          {query.data.feature_columns.map((col, idx) => (
            <span
              key={col}
              className="rounded border border-[#E5E7EB] bg-[#FAFAFA] px-2 py-1 text-[10px] font-medium text-[#111827]"
            >
              {idx + 1}. {col}
            </span>
          ))}
        </div>
      </section>
    </div>
  );
}
