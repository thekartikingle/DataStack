import { RefreshCw } from "lucide-react";
import { useSystemStatusQuery } from "../api/queries";
import { PageHeader } from "../components/PageHeader";
import { ErrorState, MetricCard } from "../components/StateViews";
import { formatInteger, formatModelFamily, formatUtcTimestamp } from "../utils/format";

export function SystemHealthPage() {
  const statusQuery = useSystemStatusQuery({ refetchInterval: 15_000 });
  const data = statusQuery.data;

  const statusLabel = (ok: boolean | undefined) => {
    if (statusQuery.isLoading) return "Checking";
    if (statusQuery.isError || ok === undefined) return "Unavailable";
    return ok ? "Available" : "Unavailable";
  };

  return (
    <div className="space-y-5">
      <PageHeader
        badge="Platform"
        title="System Health"
        description="Operational availability of core DataStack services checked automatically while this page is active."
        actions={
          <button
            type="button"
            onClick={() => void statusQuery.refetch()}
            className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#E5E7EB] bg-white px-3 py-1.5 text-[11px] font-bold uppercase tracking-wider text-[#111827] hover:border-[#111827]"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Refresh
          </button>
        }
      />

      {statusQuery.isError ? (
        <ErrorState
          title="Unable to reach service status endpoint"
          error={statusQuery.error}
          onRetry={() => void statusQuery.refetch()}
        />
      ) : null}

      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label="API Service"
          value={statusLabel(data?.api_ready)}
          subtext="Request routing and authentication"
        />
        <MetricCard
          label="Model Serving"
          value={statusLabel(data?.serving_ready)}
          subtext={
            data?.active_model
              ? `${formatModelFamily(data.active_model.model_family)} v${data.active_model.registry_version}`
              : "Active fraud detection model"
          }
        />
        <MetricCard
          label="PostgreSQL Database"
          value={statusLabel(data?.database_ready)}
          subtext={
            data?.transactions_stored !== null && data?.transactions_stored !== undefined
              ? `${formatInteger(data.transactions_stored)} transactions stored`
              : "Transaction and lineage storage"
          }
        />
        <MetricCard
          label="Apache Kafka"
          value={statusLabel(data?.kafka_ready)}
          subtext="Event streaming broker and topic"
        />
      </section>

      <section className="bp-card divide-y divide-[#E5E7EB]">
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5">
          <span className="bp-meta-label">Overall Availability</span>
          <span className="text-[12px] font-bold text-[#111827]">
            {data ? `${data.services_ready} of ${data.services_total} services available` : "Unavailable"}
          </span>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5">
          <span className="bp-meta-label">Active Risk Policy</span>
          <span className="text-[12px] font-medium text-[#111827]">
            {data?.active_model?.policy_version ?? "Unavailable"}
          </span>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5">
          <span className="bp-meta-label">Replay Engine State</span>
          <span className="text-[12px] font-medium capitalize text-[#111827]">
            {data?.replay_state ?? "Unavailable"}
          </span>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5">
          <span className="bp-meta-label">Last Checked (UTC)</span>
          <span className="text-[11px] font-medium text-[#6B7280]">
            {data?.checked_at_utc ? formatUtcTimestamp(data.checked_at_utc) : "—"}
          </span>
        </div>
      </section>
    </div>
  );
}
