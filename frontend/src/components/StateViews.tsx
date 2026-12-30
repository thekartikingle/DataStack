import { useState, type ReactNode } from "react";
import { AlertCircle, Check, Copy, Info, Inbox, RefreshCw } from "lucide-react";
import { ApiError } from "../api/client";

export function LoadingState({ label = "Loading verified data..." }: { label?: string }) {
  return (
    <div role="status" aria-live="polite" className="bp-card p-6">
      <p className="bp-meta-label mb-3">{label}</p>
      <div className="space-y-2.5">
        <div className="h-3 w-2/5 animate-pulse rounded bg-[#E5E7EB]" />
        <div className="h-3 w-full animate-pulse rounded bg-[#F3F4F6]" />
        <div className="h-3 w-4/5 animate-pulse rounded bg-[#F3F4F6]" />
      </div>
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="bp-card flex flex-col items-center justify-center gap-2 p-8 text-center">
      <Inbox className="h-6 w-6 text-[#6B7280]" aria-hidden="true" />
      <p className="text-[13px] font-bold text-[#111827]">{title}</p>
      <p className="max-w-md text-[12px] text-[#6B7280]">{description}</p>
      {action ? <div className="mt-2">{action}</div> : null}
    </div>
  );
}

export function ErrorState({
  title = "Unable to load data",
  error,
  onRetry,
}: {
  title?: string;
  error: unknown;
  onRetry?: () => void;
}) {
  const status = error instanceof ApiError ? error.status : null;
  const code = error instanceof ApiError ? error.errorCode : "REQUEST_ERROR";
  const detail =
    error instanceof Error ? error.message : "An unexpected error occurred while contacting the local API proxy.";

  return (
    <div role="alert" className="bp-card border-[#111827] p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-3">
          <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-[#111827]" aria-hidden="true" />
          <div className="space-y-1">
            <p className="bp-meta-label">
              {status ? `HTTP ${status} // ${code}` : code}
            </p>
            <h3 className="text-[13px] font-bold text-[#111827]">{title}</h3>
            <p className="text-[12px] text-[#6B7280]">{detail}</p>
          </div>
        </div>
        {onRetry ? (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-1.5 rounded-md border border-[#E5E7EB] bg-white px-3 py-1.5 text-[11px] font-bold uppercase tracking-wider text-[#111827] transition-colors duration-150 hover:border-[#111827]"
          >
            <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
            Retry
          </button>
        ) : null}
      </div>
    </div>
  );
}

export function NoticeBanner({
  label,
  children,
}: {
  label: string;
  children: ReactNode;
}) {
  return (
    <div className="flex items-start gap-2.5 rounded-lg border border-[#E5E7EB] bg-[#FAFAFA] px-4 py-3 text-[11px] text-[#111827]">
      <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#6B7280]" aria-hidden="true" />
      <div>
        <span className="mr-2 text-[10px] font-bold uppercase tracking-widest text-[#6B7280]">{label}:</span>
        <span>{children}</span>
      </div>
    </div>
  );
}

export function MetricCard({
  label,
  value,
  subtext,
  provenance,
}: {
  label: string;
  value: string;
  subtext?: string;
  provenance?: string;
}) {
  return (
    <div className="bp-card bp-card-interactive p-4">
      <p className="bp-meta-label">{label}</p>
      <p className="mt-2 break-words text-[20px] font-bold tracking-tight text-[#111827]">{value}</p>
      {subtext ? <p className="mt-1 text-[11px] text-[#6B7280]">{subtext}</p> : null}
      {provenance ? (
        <p className="mt-2 border-t border-[#E5E7EB] pt-2 text-[10px] uppercase tracking-wider text-[#6B7280]">
          {provenance}
        </p>
      ) : null}
    </div>
  );
}

export function CopyButton({ value, label = "Copy" }: { value: string; label?: string }) {
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard API may be blocked in restricted contexts; keep UI quiet and safe.
    }
  }

  return (
    <button
      type="button"
      onClick={() => void handleCopy()}
      aria-label={`${label} ${value}`}
      className="inline-flex items-center gap-1 rounded border border-[#E5E7EB] bg-white px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-[#111827] transition-colors duration-150 hover:border-[#111827]"
    >
      {copied ? (
        <>
          <Check className="h-3 w-3" aria-hidden="true" />
          Copied
        </>
      ) : (
        <>
          <Copy className="h-3 w-3" aria-hidden="true" />
          {label}
        </>
      )}
    </button>
  );
}
