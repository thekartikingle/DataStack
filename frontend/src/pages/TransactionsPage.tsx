import { useState } from "react";
import { ArrowRight, ChevronLeft, ChevronRight, X } from "lucide-react";
import { useTransactionQuery, useTransactionsQuery } from "../api/queries";
import { V_FEATURE_COLUMNS, type TransactionRecord } from "../api/types";
import { PageHeader } from "../components/PageHeader";
import {
  CopyButton,
  EmptyState,
  ErrorState,
  LoadingState,
  NoticeBanner,
} from "../components/StateViews";
import {
  formatAmountUnspecified,
  formatElapsedSeconds,
  formatInteger,
  formatNumber,
  formatUtcTimestamp,
  truncateHash,
} from "../utils/format";

const PAGE_SIZE_OPTIONS = [10, 25, 50, 100] as const;

export function TransactionsPage({
  selectedEventId,
  onSelectTransaction,
  onInvestigate,
}: {
  selectedEventId: string | null;
  onSelectTransaction: (record: TransactionRecord) => void;
  onInvestigate: (record: TransactionRecord) => void;
}) {
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState<number>(25);
  const [detailEventId, setDetailEventId] = useState<string | null>(selectedEventId);

  const listQuery = useTransactionsQuery(page, pageSize);
  const detailQuery = useTransactionQuery(detailEventId);

  const totalCount = listQuery.data?.total_count ?? 0;
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));

  return (
    <div className="space-y-5">
      <PageHeader
        badge="WORKSPACE // POSTGRESQL LINEAGE"
        title="Transaction Explorer"
        description="Browse genuine persisted historical records with deterministic server-side pagination and copyable event identities."
        actions={
          <div className="flex items-center gap-2">
            <label htmlFor="page-size-select" className="bp-meta-label">
              Page Size
            </label>
            <select
              id="page-size-select"
              value={pageSize}
              onChange={(e) => {
                setPageSize(Number(e.target.value));
                setPage(1);
              }}
              className="h-8 rounded-md border border-[#E5E7EB] bg-white px-2 text-[11px] font-bold text-[#111827] hover:border-[#111827]"
            >
              {PAGE_SIZE_OPTIONS.map((size) => (
                <option key={size} value={size}>
                  {size}
                </option>
              ))}
            </select>
          </div>
        }
      />

      <NoticeBanner label="Dataset Semantics">
        <code>Time</code> is elapsed source seconds (not a calendar date). <code>Amount</code>{" "}
        currency is unspecified. <code>V1–V28</code> are anonymized PCA-derived features. Ground-truth{" "}
        <code>Class</code> labels are never exposed in this view. Persisted predictions:{" "}
        <strong>{listQuery.data?.persisted_predictions_available ? "Available" : "Not stored (compute on demand)"}</strong>.
      </NoticeBanner>

      {listQuery.isLoading ? (
        <LoadingState label="Loading persisted transactions..." />
      ) : listQuery.isError ? (
        <ErrorState
          title="Failed to load persisted transactions"
          error={listQuery.error}
          onRetry={() => void listQuery.refetch()}
        />
      ) : !listQuery.data || listQuery.data.items.length === 0 ? (
        <EmptyState
          title="No persisted transactions found"
          description="The PostgreSQL read repository returned zero rows for this page."
        />
      ) : (
        <>
          <div className="bp-card overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5E7EB] bg-[#FAFAFA] px-4 py-2.5 text-[11px] text-[#6B7280]">
              <span>
                Showing{" "}
                <strong className="text-[#111827]">{listQuery.data.items.length}</strong> of{" "}
                <strong className="text-[#111827]">{formatInteger(totalCount)}</strong> persisted
                historical transactions
              </span>
              <span className="bp-meta-label">
                Page {page} / {totalPages}
              </span>
            </div>

            <div className="bp-scroll-x">
              <table className="w-full min-w-[720px] border-collapse text-left text-[11px]">
                <thead>
                  <tr className="border-b border-[#E5E7EB] bg-white">
                    <th className="px-4 py-3 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
                      Source Row
                    </th>
                    <th className="px-4 py-3 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
                      Event ID (SHA-256)
                    </th>
                    <th className="px-4 py-3 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
                      Elapsed Time (s)
                    </th>
                    <th className="px-4 py-3 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
                      Amount (Unspec.)
                    </th>
                    <th className="px-4 py-3 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
                      V14
                    </th>
                    <th className="px-4 py-3 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
                      V17
                    </th>
                    <th className="px-4 py-3 text-right text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E5E7EB]">
                  {listQuery.data.items.map((row) => {
                    const isSelected = row.event_id === detailEventId;
                    return (
                      <tr
                        key={row.event_id}
                        className={`transition-colors duration-150 hover:bg-[#FAFAFA] ${
                          isSelected ? "bg-[#F3F4F6]" : "bg-white"
                        }`}
                      >
                        <td className="whitespace-nowrap px-4 py-2.5 font-bold text-[#111827]">
                          #{row.source_row_id}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5">
                          <div className="flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() => {
                                setDetailEventId(row.event_id);
                                onSelectTransaction(row);
                              }}
                              className="underline decoration-[#E5E7EB] underline-offset-2 hover:decoration-[#111827]"
                            >
                              {truncateHash(row.event_id, 12, 8)}
                            </button>
                            <CopyButton value={row.event_id} label="Copy" />
                          </div>
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 text-[#111827]">
                          {formatElapsedSeconds(row.time_seconds)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 font-medium text-[#111827]">
                          {formatAmountUnspecified(row.amount)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 text-[#6B7280]">
                          {formatNumber(row.V14, 4)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 text-[#6B7280]">
                          {formatNumber(row.V17, 4)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-2.5 text-right">
                          <div className="inline-flex items-center gap-2">
                            <button
                              type="button"
                              onClick={() => {
                                setDetailEventId(row.event_id);
                                onSelectTransaction(row);
                              }}
                              className="rounded border border-[#E5E7EB] bg-white px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-[#111827] hover:border-[#111827]"
                            >
                              Details
                            </button>
                            <button
                              type="button"
                              onClick={() => onInvestigate(row)}
                              className="inline-flex items-center gap-1 rounded border border-[#111827] bg-[#111827] px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-white hover:bg-white hover:text-[#111827]"
                            >
                              Investigate
                              <ArrowRight className="h-3 w-3" aria-hidden="true" />
                            </button>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E5E7EB] bg-[#FAFAFA] px-4 py-3">
              <p className="text-[11px] text-[#6B7280]">
                Ordered deterministically by dataset SHA-256, source row ID, and event ID.
              </p>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={page <= 1 || listQuery.isFetching}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="inline-flex items-center gap-1 rounded border border-[#E5E7EB] bg-white px-3 py-1.5 text-[11px] font-bold text-[#111827] hover:border-[#111827] disabled:cursor-not-allowed disabled:opacity-40"
                >
                  <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
                  Prev
                </button>
                <button
                  type="button"
                  disabled={!listQuery.data.has_more || listQuery.isFetching}
                  onClick={() => setPage((p) => p + 1)}
                  className="inline-flex items-center gap-1 rounded border border-[#E5E7EB] bg-white px-3 py-1.5 text-[11px] font-bold text-[#111827] hover:border-[#111827] disabled:cursor-not-allowed disabled:opacity-40"
                >
                  Next
                  <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            </div>
          </div>

          {/* Transaction Detail Panel */}
          {detailEventId ? (
            <section aria-label="Transaction Details" className="bp-card p-5">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-[#E5E7EB] pb-3">
                <div className="space-y-1">
                  <p className="bp-meta-label">Transaction Detail // Verified Lookup</p>
                  <h2 className="text-[15px] font-bold text-[#111827]">
                    {detailQuery.data ? `Source Row #${detailQuery.data.source_row_id}` : "Loading..."}
                  </h2>
                </div>
                <div className="flex items-center gap-2">
                  {detailQuery.data ? (
                    <button
                      type="button"
                      onClick={() => onInvestigate(detailQuery.data)}
                      className="inline-flex items-center gap-1.5 rounded border border-[#111827] bg-[#111827] px-3 py-1.5 text-[11px] font-bold uppercase tracking-wider text-white hover:bg-white hover:text-[#111827]"
                    >
                      Investigate Transaction
                      <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  ) : null}
                  <button
                    type="button"
                    aria-label="Close transaction details"
                    onClick={() => setDetailEventId(null)}
                    className="rounded border border-[#E5E7EB] bg-white p-1.5 text-[#111827] hover:border-[#111827]"
                  >
                    <X className="h-4 w-4" aria-hidden="true" />
                  </button>
                </div>
              </div>

              {detailQuery.isLoading ? (
                <div className="pt-4">
                  <LoadingState label="Fetching transaction record..." />
                </div>
              ) : detailQuery.isError ? (
                <div className="pt-4">
                  <ErrorState
                    title="Unable to fetch transaction details"
                    error={detailQuery.error}
                    onRetry={() => void detailQuery.refetch()}
                  />
                </div>
              ) : detailQuery.data ? (
                <div className="mt-4 space-y-4">
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFA] p-3">
                      <p className="bp-meta-label">Event ID</p>
                      <div className="mt-1 flex flex-wrap items-center gap-2">
                        <code className="break-all text-[11px] text-[#111827]">
                          {detailQuery.data.event_id}
                        </code>
                        <CopyButton value={detailQuery.data.event_id} />
                      </div>
                    </div>
                    <div className="rounded-lg border border-[#E5E7EB] bg-[#FAFAFA] p-3">
                      <p className="bp-meta-label">Dataset SHA-256</p>
                      <div className="mt-1 flex flex-wrap items-center gap-2">
                        <code className="break-all text-[11px] text-[#111827]">
                          {detailQuery.data.dataset_sha256}
                        </code>
                        <CopyButton value={detailQuery.data.dataset_sha256} />
                      </div>
                    </div>
                  </div>

                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-lg border border-[#E5E7EB] p-3">
                      <p className="bp-meta-label">Source Elapsed Time</p>
                      <p className="mt-1 text-[13px] font-bold">
                        {formatElapsedSeconds(detailQuery.data.time_seconds)}
                      </p>
                    </div>
                    <div className="rounded-lg border border-[#E5E7EB] p-3">
                      <p className="bp-meta-label">Amount (Unspec.)</p>
                      <p className="mt-1 text-[13px] font-bold">
                        {formatAmountUnspecified(detailQuery.data.amount)}
                      </p>
                    </div>
                    <div className="rounded-lg border border-[#E5E7EB] p-3">
                      <p className="bp-meta-label">Schema Version</p>
                      <p className="mt-1 text-[13px] font-bold">
                        {detailQuery.data.schema_version}
                      </p>
                    </div>
                    <div className="rounded-lg border border-[#E5E7EB] p-3">
                      <p className="bp-meta-label">First Seen (UTC)</p>
                      <p className="mt-1 text-[11px] font-medium">
                        {formatUtcTimestamp(detailQuery.data.first_seen_at_utc)}
                      </p>
                    </div>
                  </div>

                  <div>
                    <p className="bp-meta-label mb-2">
                      Anonymized PCA-Derived Features (V1–V28)
                    </p>
                    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 md:grid-cols-7">
                      {V_FEATURE_COLUMNS.map((col) => (
                        <div
                          key={col}
                          className="rounded border border-[#E5E7EB] bg-[#FAFAFA] px-2.5 py-1.5"
                        >
                          <p className="text-[9px] font-bold uppercase tracking-wider text-[#6B7280]">
                            {col}
                          </p>
                          <p className="text-[11px] font-medium text-[#111827]">
                            {formatNumber(detailQuery.data![col], 4)}
                          </p>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              ) : null}
            </section>
          ) : null}
        </>
      )}
    </div>
  );
}
