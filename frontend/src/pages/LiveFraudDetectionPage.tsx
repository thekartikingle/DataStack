import { useState } from "react";
import { ArrowRight, Brain, Pause, Play, Square } from "lucide-react";
import { useReplayControls, useReplayStatusQuery } from "../api/queries";
import type { EvaluationOutcome, ReplayMode, ReplayState, TransactionRecord } from "../api/types";
import { PageHeader } from "../components/PageHeader";
import { RiskBadge } from "../components/RiskBadge";
import { EmptyState, ErrorState, MetricCard } from "../components/StateViews";
import {
  formatAmountUnspecified,
  formatElapsedSeconds,
  formatInteger,
  formatModelFamily,
  formatNumber,
  formatPercent,
  truncateHash,
} from "../utils/format";

const STATE_LABELS: Record<ReplayState, string> = {
  idle: "Idle",
  starting: "Starting",
  running: "Running",
  paused: "Paused",
  stopping: "Stopping",
  completed: "Completed",
  stopped: "Stopped",
  error: "Error",
};

const OUTCOME_LABELS: Record<EvaluationOutcome, string> = {
  TP: "Detected Fraud",
  FN: "Missed Fraud",
  FP: "False Alarm",
  TN: "Legitimate",
};

const WINDOW_OPTIONS = [500, 1000, 2000, 5000] as const;

export function LiveFraudDetectionPage({
  onInvestigate,
  onExplain,
}: {
  onInvestigate: (record: TransactionRecord) => void;
  onExplain: (record: TransactionRecord) => void;
}) {
  const [mode, setMode] = useState<ReplayMode>("quick");
  const [windowSize, setWindowSize] = useState<number>(2000);
  const [tableFilter, setTableFilter] = useState<"notable" | "recent">("notable");

  const statusQuery = useReplayStatusQuery();
  const controls = useReplayControls();

  const status = statusQuery.data;
  const state: ReplayState = status?.state ?? "idle";
  const isActive = state === "starting" || state === "running" || state === "stopping";
  const isRunning = state === "running";
  const isPaused = state === "paused";
  const canStart = !isActive && !isPaused;
  const progressPct = Math.max(0, Math.min(100, (status?.progress_ratio ?? 0) * 100));

  const cm = status?.confusion_matrix ?? { tp: 0, fp: 0, fn: 0, tn: 0 };
  const em = status?.evaluation_metrics ?? { accuracy: null, recall: null, precision: null, f1: null };
  const riskCounts = status?.risk_counts ?? { LOW: 0, MEDIUM: 0, HIGH: 0 };
  const totalRisk = riskCounts.LOW + riskCounts.MEDIUM + riskCounts.HIGH;
  const lowPct = totalRisk > 0 ? (riskCounts.LOW / totalRisk) * 100 : 0;
  const medPct = totalRisk > 0 ? (riskCounts.MEDIUM / totalRisk) * 100 : 0;
  const highPct = totalRisk > 0 ? (riskCounts.HIGH / totalRisk) * 100 : 0;

  const displayedEvents = status
    ? tableFilter === "notable"
      ? status.notable_events.length > 0
        ? status.notable_events
        : status.recent_events
      : status.recent_events
    : [];

  const actionError =
    controls.start.error ?? controls.pause.error ?? controls.resume.error ?? controls.stop.error;

  function handleStart() {
    controls.start.mutate({
      mode,
      window_size: mode === "quick" ? windowSize : undefined,
      pace_ms: mode === "quick" ? 120 : 0,
    });
  }

  return (
    <div className="space-y-5">
      <PageHeader
        badge="Operations"
        title="Fraud Detection"
        description="Replay historical transactions from the held-out test split through the active Random Forest model. Ground-truth labels are excluded from model inputs and used only afterward to evaluate predictions."
      />

      {/* Mode & Controls */}
      <section className="bp-card space-y-4 p-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-3">
            <div
              role="group"
              aria-label="Replay mode"
              className="inline-flex overflow-hidden rounded-[8px] border border-[#E5E7EB] bg-white"
            >
              <button
                type="button"
                disabled={!canStart}
                aria-pressed={mode === "quick"}
                onClick={() => setMode("quick")}
                className={`px-3.5 py-2 text-[11px] font-bold uppercase tracking-wider transition-colors duration-150 ${
                  mode === "quick"
                    ? "bg-[#111827] text-white"
                    : "text-[#6B7280] hover:text-[#111827]"
                } disabled:opacity-60`}
              >
                Quick Replay
              </button>
              <button
                type="button"
                disabled={!canStart}
                aria-pressed={mode === "full"}
                onClick={() => setMode("full")}
                className={`border-l border-[#E5E7EB] px-3.5 py-2 text-[11px] font-bold uppercase tracking-wider transition-colors duration-150 ${
                  mode === "full"
                    ? "bg-[#111827] text-white"
                    : "text-[#6B7280] hover:text-[#111827]"
                } disabled:opacity-60`}
              >
                Full Evaluation
              </button>
            </div>

            {mode === "quick" ? (
              <div className="flex items-center gap-2">
                <label htmlFor="quick-window-size" className="bp-meta-label">
                  Window
                </label>
                <select
                  id="quick-window-size"
                  disabled={!canStart}
                  value={windowSize}
                  onChange={(e) => setWindowSize(Number(e.target.value))}
                  className="h-9 rounded-[8px] border border-[#E5E7EB] bg-white px-2.5 text-[11px] font-bold text-[#111827] hover:border-[#111827] disabled:bg-[#FAFAFA] disabled:text-[#6B7280]"
                >
                  {WINDOW_OPTIONS.map((opt) => (
                    <option key={opt} value={opt}>
                      {formatInteger(opt)} rows
                    </option>
                  ))}
                </select>
              </div>
            ) : (
              <span className="text-[11px] text-[#6B7280]">
                All 42,721 held-out test rows in chronological order
              </span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {canStart ? (
              <button
                type="button"
                disabled={controls.start.isPending}
                onClick={handleStart}
                className="inline-flex h-9 items-center gap-1.5 rounded-[8px] border border-[#111827] bg-[#111827] px-4 text-[11px] font-bold uppercase tracking-wider text-white transition-colors duration-150 hover:bg-white hover:text-[#111827] disabled:opacity-40"
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                {controls.start.isPending ? "Starting..." : "Start"}
              </button>
            ) : null}
            {isRunning ? (
              <button
                type="button"
                disabled={controls.pause.isPending}
                onClick={() => controls.pause.mutate()}
                className="inline-flex h-9 items-center gap-1.5 rounded-[8px] border border-[#111827] bg-white px-4 text-[11px] font-bold uppercase tracking-wider text-[#111827] hover:bg-[#FAFAFA] disabled:opacity-40"
              >
                <Pause className="h-3.5 w-3.5" aria-hidden="true" />
                Pause
              </button>
            ) : null}
            {isPaused ? (
              <button
                type="button"
                disabled={controls.resume.isPending}
                onClick={() => controls.resume.mutate()}
                className="inline-flex h-9 items-center gap-1.5 rounded-[8px] border border-[#111827] bg-[#111827] px-4 text-[11px] font-bold uppercase tracking-wider text-white hover:bg-white hover:text-[#111827] disabled:opacity-40"
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                Resume
              </button>
            ) : null}
            {isActive || isPaused ? (
              <button
                type="button"
                disabled={controls.stop.isPending}
                onClick={() => controls.stop.mutate()}
                className="inline-flex h-9 items-center gap-1.5 rounded-[8px] border border-[#E5E7EB] bg-white px-4 text-[11px] font-bold uppercase tracking-wider text-[#111827] hover:border-[#111827] disabled:opacity-40"
              >
                <Square className="h-3.5 w-3.5" aria-hidden="true" />
                Stop
              </button>
            ) : null}
          </div>
        </div>

        {/* Progress */}
        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#6B7280]">
            <span>
              State: <strong className="text-[#111827]">{STATE_LABELS[state]}</strong>
              {" · "}
              Progress:{" "}
              <strong className="text-[#111827]">
                {formatInteger(status?.processed_count ?? 0)} /{" "}
                {formatInteger(status?.target_events ?? 0)}
              </strong>
              {" · "}
              Speed:{" "}
              <strong className="text-[#111827]">
                {formatNumber(status?.current_rate_eps ?? 0, 1)} tx/s
              </strong>
              {" · "}
              Latency:{" "}
              <strong className="text-[#111827]">
                {status?.avg_latency_ms !== null && status?.avg_latency_ms !== undefined
                  ? `${formatNumber(status.avg_latency_ms, 2)} ms/tx`
                  : "—"}
              </strong>
            </span>
            <span className="font-bold text-[#111827]">{progressPct.toFixed(0)}%</span>
          </div>
          <div
            role="progressbar"
            aria-valuenow={Math.round(progressPct)}
            aria-valuemin={0}
            aria-valuemax={100}
            className="h-2 w-full overflow-hidden rounded-full border border-[#E5E7EB] bg-[#F3F4F6]"
          >
            <div
              className="h-full bg-[#111827] transition-all duration-200"
              style={{ width: `${progressPct}%` }}
            />
          </div>
          {status?.replay_run_id ? (
            <p className="text-[10px] text-[#6B7280]">
              Range: #{formatInteger(status.window_start_row)}–#{formatInteger(status.window_end_row)}
              {status.seed !== null ? ` · Seed: ${status.seed}` : ""}
              {status.binary_threshold !== null
                ? ` · Classification threshold: ${formatNumber(status.binary_threshold, 6)}`
                : ""}
              {status.active_model
                ? ` · Model: ${formatModelFamily(status.active_model.model_family)} v${status.active_model.registry_version} (${status.active_model.policy_version})`
                : ""}
              {status.processed_count > 0
                ? ` · Reconciled: ${status.reconciled ? "Yes" : "Mismatch"}`
                : ""}
            </p>
          ) : (
            <p className="text-[10px] text-[#6B7280]">
              Quick Replay picks a new chronological window each run without inspecting fraud labels.
              Full Evaluation replays all 42,721 held-out test rows exactly once.
            </p>
          )}
        </div>
      </section>

      {actionError ? <ErrorState title="Replay action failed" error={actionError} /> : null}
      {statusQuery.isError ? (
        <ErrorState
          title="Unable to fetch replay status"
          error={statusQuery.error}
          onRetry={() => void statusQuery.refetch()}
        />
      ) : null}
      {status?.error_message ? (
        <div role="alert" className="bp-card border-[#111827] px-4 py-3 text-[12px] text-[#111827]">
          {status.error_message}
        </div>
      ) : null}

      {/* Transaction Statistics */}
      <section aria-label="Transaction Statistics" className="space-y-2.5">
        <h2 className="bp-meta-label">Transaction Statistics</h2>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6">
          <MetricCard
            label="Transactions Analyzed"
            value={formatInteger(status?.processed_count ?? 0)}
          />
          <MetricCard
            label="Actual Fraudulent"
            value={formatInteger(status?.actual_fraud_count ?? 0)}
          />
          <MetricCard
            label="Correctly Detected"
            value={formatInteger(cm.tp)}
            subtext="True positives"
          />
          <MetricCard
            label="Missed Fraud"
            value={formatInteger(cm.fn)}
            subtext="False negatives"
          />
          <MetricCard
            label="False Alarms"
            value={formatInteger(cm.fp)}
            subtext="False positives"
          />
          <MetricCard
            label="Correct Legitimate"
            value={formatInteger(cm.tn)}
            subtext="True negatives"
          />
        </div>
      </section>

      {/* Risk Distribution (separate from binary evaluation) */}
      <section aria-label="Risk Distribution" className="bp-card space-y-3 p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-[14px] font-bold text-[#111827]">Risk Distribution</h2>
            <p className="text-[11px] text-[#6B7280]">
              Three-tier advisory review queue (separate from the fixed binary evaluation threshold).
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-4 text-[11px]">
            <span>
              Low Risk: <strong className="text-[#111827]">{formatInteger(riskCounts.LOW)}</strong>
            </span>
            <span>
              Needs Review: <strong className="text-[#111827]">{formatInteger(riskCounts.MEDIUM)}</strong>
            </span>
            <span>
              High Risk: <strong className="text-[#111827]">{formatInteger(riskCounts.HIGH)}</strong>
            </span>
          </div>
        </div>
        <div className="flex h-4 w-full overflow-hidden rounded border border-[#111827] bg-[#F3F4F6]">
          {totalRisk > 0 ? (
            <>
              <div className="bp-pattern-low h-full" style={{ width: `${lowPct}%` }} title={`Low Risk: ${riskCounts.LOW}`} />
              <div className="bp-pattern-medium h-full border-l border-[#111827]" style={{ width: `${medPct}%` }} title={`Needs Review: ${riskCounts.MEDIUM}`} />
              <div className="bp-pattern-high h-full border-l border-[#111827]" style={{ width: `${highPct}%` }} title={`High Risk: ${riskCounts.HIGH}`} />
            </>
          ) : null}
        </div>
        <div className="grid grid-cols-1 gap-2.5 pt-1 text-[11px] text-[#6B7280] md:grid-cols-3">
          <div className="rounded border border-[#E5E7EB] bg-[#FAFAFA] px-3 py-2">
            <strong className="text-[#111827]">Low Risk</strong> — Little similarity to historical
            fraud patterns; routine handling without manual escalation.
          </div>
          <div className="rounded border border-[#E5E7EB] bg-[#FAFAFA] px-3 py-2">
            <strong className="text-[#111827]">Needs Review</strong> — Borderline signals that
            warrant secondary analyst review when queue capacity allows.
          </div>
          <div className="rounded border border-[#E5E7EB] bg-[#FAFAFA] px-3 py-2">
            <strong className="text-[#111827]">High Risk</strong> — Strongest fraud similarity;
            prioritize for immediate manual investigation.
          </div>
        </div>
      </section>

      {/* Model Evaluation */}
      <section aria-label="Model Evaluation" className="space-y-2.5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="bp-meta-label">Model Evaluation</h2>
          <p className="text-[11px] text-[#6B7280]">
            High accuracy alone does not establish effective fraud detection because legitimate
            transactions make up over 99.8% of the dataset.
          </p>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <MetricCard
            label="Accuracy"
            value={em.accuracy !== null ? formatPercent(em.accuracy, 2) : "—"}
            subtext={em.accuracy === null ? "Insufficient data" : "Overall correct predictions"}
          />
          <MetricCard
            label="Fraud Detection Rate (Recall)"
            value={em.recall !== null ? formatPercent(em.recall, 2) : "—"}
            subtext={em.recall === null ? "No actual fraud in window" : "Share of real fraud caught"}
          />
          <MetricCard
            label="Precision"
            value={em.precision !== null ? formatPercent(em.precision, 2) : "—"}
            subtext={em.precision === null ? "No fraud alerts raised yet" : "Share of alerts that are real fraud"}
          />
          <MetricCard
            label="F1 Score"
            value={em.f1 !== null ? formatNumber(em.f1, 4) : "—"}
            subtext={em.f1 === null ? "Insufficient data" : "Balance of precision and recall"}
          />
        </div>
      </section>

      {/* Evaluated Transactions Table */}
      {status && status.processed_count > 0 ? (
        <section className="bp-card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E5E7EB] bg-[#FAFAFA] px-4 py-3">
            <h2 className="text-[12px] font-bold uppercase tracking-wider text-[#111827]">
              Evaluated Transactions
            </h2>
            <div className="inline-flex overflow-hidden rounded border border-[#E5E7EB] bg-white">
              <button
                type="button"
                aria-pressed={tableFilter === "notable"}
                onClick={() => setTableFilter("notable")}
                className={`px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider ${
                  tableFilter === "notable" ? "bg-[#111827] text-white" : "text-[#6B7280] hover:text-[#111827]"
                }`}
              >
                Flagged &amp; Fraud ({status.notable_events.length})
              </button>
              <button
                type="button"
                aria-pressed={tableFilter === "recent"}
                onClick={() => setTableFilter("recent")}
                className={`border-l border-[#E5E7EB] px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider ${
                  tableFilter === "recent" ? "bg-[#111827] text-white" : "text-[#6B7280] hover:text-[#111827]"
                }`}
              >
                Recent ({status.recent_events.length})
              </button>
            </div>
          </div>

          <div className="bp-scroll-x">
            <table className="w-full min-w-[900px] border-collapse text-left text-[11px]">
              <thead>
                <tr className="border-b border-[#E5E7EB] bg-white">
                  <th className="px-4 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Row</th>
                  <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Event ID</th>
                  <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Time (s)</th>
                  <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Amount</th>
                  <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Score</th>
                  <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Risk Tier</th>
                  <th className="px-3 py-2.5 text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Outcome</th>
                  <th className="px-4 py-2.5 text-right text-[10px] font-bold uppercase tracking-wider text-[#6B7280]">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E5E7EB]">
                {displayedEvents.map((ev) => (
                  <tr key={ev.event_id} className="bg-white hover:bg-[#FAFAFA]">
                    <td className="whitespace-nowrap px-4 py-2.5 font-bold text-[#111827]">
                      #{ev.source_row_id}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-[#6B7280]">
                      {truncateHash(ev.event_id, 10, 6)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-[#111827]">
                      {formatElapsedSeconds(ev.time_seconds)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 font-medium text-[#111827]">
                      {formatAmountUnspecified(ev.amount)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 font-bold text-[#111827]">
                      {formatNumber(ev.model_score, 5)}
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5">
                      <RiskBadge tier={ev.risk_tier} compact />
                    </td>
                    <td className="whitespace-nowrap px-3 py-2.5 font-medium text-[#111827]">
                      {OUTCOME_LABELS[ev.outcome]}
                    </td>
                    <td className="whitespace-nowrap px-4 py-2.5 text-right">
                      <div className="inline-flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => onExplain(ev)}
                          className="inline-flex items-center gap-1 rounded border border-[#E5E7EB] bg-white px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-[#111827] hover:border-[#111827]"
                        >
                          <Brain className="h-3 w-3" aria-hidden="true" />
                          Explain
                        </button>
                        <button
                          type="button"
                          onClick={() => onInvestigate(ev)}
                          className="inline-flex items-center gap-1 rounded border border-[#111827] bg-[#111827] px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-white hover:bg-white hover:text-[#111827]"
                        >
                          Investigate
                          <ArrowRight className="h-3 w-3" aria-hidden="true" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : (
        <EmptyState
          title="No replay session started"
          description="Select Quick Replay for a bounded chronological test window or Full Evaluation to replay all 42,721 held-out test transactions, then click Start."
        />
      )}
    </div>
  );
}
