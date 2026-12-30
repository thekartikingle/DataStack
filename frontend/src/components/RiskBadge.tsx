import { AlertOctagon, CheckCircle2, Eye } from "lucide-react";
import type { RiskTier } from "../api/types";

export function RiskBadge({ tier, compact = false }: { tier: RiskTier | string; compact?: boolean }) {
  const norm = tier.toUpperCase();
  if (norm === "HIGH") {
    return (
      <span
        className={`bp-pattern-high inline-flex items-center gap-1.5 rounded border border-[#111827] font-bold uppercase tracking-wider text-white ${
          compact ? "px-2 py-0.5 text-[10px]" : "px-2.5 py-1 text-[11px]"
        }`}
      >
        <AlertOctagon className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        HIGH RISK
      </span>
    );
  }
  if (norm === "MEDIUM") {
    return (
      <span
        className={`bp-pattern-medium inline-flex items-center gap-1.5 rounded border border-[#111827] font-bold uppercase tracking-wider text-[#111827] ${
          compact ? "px-2 py-0.5 text-[10px]" : "px-2.5 py-1 text-[11px]"
        }`}
      >
        <Eye className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
        MEDIUM REVIEW
      </span>
    );
  }
  return (
    <span
      className={`bp-pattern-low inline-flex items-center gap-1.5 rounded border border-[#6B7280] font-bold uppercase tracking-wider text-[#111827] ${
        compact ? "px-2 py-0.5 text-[10px]" : "px-2.5 py-1 text-[11px]"
      }`}
    >
      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
      LOW RISK
    </span>
  );
}
