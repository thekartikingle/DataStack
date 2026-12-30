import type { ReactNode } from "react";

export function PageHeader({
  badge,
  title,
  description,
  actions,
}: {
  badge: string;
  title: string;
  description: string;
  actions?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-4 border-b border-[#E5E7EB] pb-4">
      <div className="space-y-1">
        <p className="bp-meta-label">{badge}</p>
        <h1 className="text-[20px] font-bold tracking-tight text-[#111827]">{title}</h1>
        <p className="max-w-3xl text-[12px] text-[#6B7280]">{description}</p>
      </div>
      {actions ? <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}
