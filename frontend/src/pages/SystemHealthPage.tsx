import { RefreshCw } from "lucide-react";
import { useHealthQuery, useReadyQuery } from "../api/queries";
import { PageHeader } from "../components/PageHeader";
import { MetricCard, NoticeBanner } from "../components/StateViews";
import { formatUtcTimestamp } from "../utils/format";

export function SystemHealthPage() {
  const healthQuery = useHealthQuery({ refetchInterval: 15_000 });
  const readyQuery = useReadyQuery({ refetchInterval: 15_000 });

  const lastCheckedMs = Math.max(healthQuery.dataUpdatedAt || 0, readyQuery.dataUpdatedAt || 0);
  const lastCheckedIso = lastCheckedMs > 0 ? new Date(lastCheckedMs).toISOString() : null;

  const apiStatus = healthQuery.isLoading
    ? "CHECKING..."
    : healthQuery.isError
      ? "UNAVAILABLE"
      : healthQuery.data?.status.toUpperCase() ?? "UNKNOWN";

  const servingStatus = readyQuery.isLoading
    ? "CHECKING..."
    : readyQuery.isError
      ? "UNAVAILABLE"
      : readyQuery.data?.serving_ready
        ? "READY"
        : "NOT READY";

  const dbStatus = readyQuery.isLoading
    ? "CHECKING..."
    : readyQuery.isError
      ? "UNAVAILABLE"
      : readyQuery.data?.database_ready
        ? "READY"
        : "UNAVAILABLE";

  return (
    <div className="space-y-5">
      <PageHeader
        badge="MONITORING & GOVERNANCE // LIVENESS & READINESS"
        title="System Health"
        description="Live status from GET /health and GET /ready. Polling runs every 15s only while this page is active and visible."
        actions={
          <button
            type="button"
            onClick={() => {
              void healthQuery.refetch();
              void readyQuery.refetch();
            }}
            className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#E5E7EB] bg-white px-3 py-1.5 text-[11px] font-bold uppercase tracking-wider text-[#111827] hover:border-[#111827]"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Check Now
          </button>
        }
      />

      <NoticeBanner label="Scope Honesty">
        <code>/ready</code> checks only the FastAPI serving snapshot and PostgreSQL connection
        pool. It does <strong>not</strong> probe Apache Kafka, uptime percentage, CPU, memory,
        latency, throughput, or SLAs. Deeper observability belongs to Milestone 12.
      </NoticeBanner>

      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <MetricCard
          label="API Liveness (/health)"
          value={apiStatus}
          subtext={healthQuery.isError ? "Cannot reach FastAPI backend" : "Independent liveness check"}
        />
        <MetricCard
          label="Serving Snapshot (/ready)"
          value={servingStatus}
          subtext="Champion model + TreeSHAP + M8 policy"
        />
        <MetricCard
          label="PostgreSQL Pool (/ready)"
          value={dbStatus}
          subtext="Read-only psycopg_pool connection check"
        />
        <MetricCard
          label="Last Successful Check"
          value={lastCheckedIso ? formatUtcTimestamp(lastCheckedIso) : "Never"}
          subtext="Local browser clock (polling stops when inactive)"
        />
      </section>

      <section className="bp-card divide-y divide-[#E5E7EB]">
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5">
          <span className="bp-meta-label">Apache Kafka Broker</span>
          <span className="rounded border border-[#E5E7EB] bg-[#FAFAFA] px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
            NOT CHECKED BY /READY
          </span>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 px-5 py-3.5">
          <span className="bp-meta-label">Host CPU / RAM / SLA Metrics</span>
          <span className="rounded border border-[#E5E7EB] bg-[#FAFAFA] px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
            DEFERRED TO M12
          </span>
        </div>
      </section>
    </div>
  );
}
