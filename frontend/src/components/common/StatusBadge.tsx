import React from "react";

const STYLES: Record<string, string> = {
  queued: "bg-slate-700/60 text-slate-200 border-slate-600",
  running: "bg-cyans/15 text-cyans border-cyans/40",
  completed: "bg-emeraldok/15 text-emeraldok border-emeraldok/40",
  passed: "bg-emeraldok/15 text-emeraldok border-emeraldok/40",
  passed_with_warnings: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  awaiting_approval: "bg-violetai/20 text-violet-300 border-violetai/50",
  failed: "bg-rose-500/15 text-rose-300 border-rose-500/40",
  cancelled: "bg-slate-700/50 text-slate-400 border-slate-600",
  inconclusive: "bg-slate-700/50 text-slate-300 border-slate-600",
};

export const StatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const cls = STYLES[status] || STYLES.queued;
  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${cls}`}>
      {status.replace(/_/g, " ")}
    </span>
  );
};

