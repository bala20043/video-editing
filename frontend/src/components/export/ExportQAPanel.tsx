import React, { useEffect, useState } from "react";
import { CheckCircle, RefreshCw, ShieldCheck, X } from "lucide-react";
import { framelabApi } from "../../services/framelabApi";
import type { QAReport, RenderOutput } from "../../types/api";
import { StatusBadge } from "../common/StatusBadge";

interface ExportQAPanelProps {
  projectId: string;
  onClose: () => void;
}

export const ExportQAPanel: React.FC<ExportQAPanelProps> = ({ projectId, onClose }) => {
  const [preset, setPreset] = useState<"preview" | "standard" | "high_quality">("standard");
  const [renders, setRenders] = useState<RenderOutput[]>([]);
  const [reports, setReports] = useState<QAReport[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const refresh = async () => {
    try {
      const [rRes, qRes] = await Promise.all([
        framelabApi.listRenderJobs(projectId),
        framelabApi.listQAReports(projectId),
      ]);
      setRenders(rRes.renders);
      setReports(qRes.reports);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load render/QA data");
    }
  };

  useEffect(() => {
    refresh();
    const id = window.setInterval(refresh, 3000);
    return () => window.clearInterval(id);
  }, [projectId]);

  const startRender = async () => {
    setBusy(true);
    setError(null);
    try {
      if (preset === "preview") {
        await framelabApi.startPreviewRender(projectId);
      } else {
        await framelabApi.startExportRender(projectId, preset);
      }
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start render");
    } finally {
      setBusy(false);
    }
  };

  const runQA = async (exportId: string) => {
    setError(null);
    try {
      await framelabApi.startQA(projectId, exportId);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start QA");
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="flex max-h-[85vh] w-full max-w-2xl flex-col rounded-2xl border border-navy-700 bg-navy-900 shadow-2xl">
        <div className="flex items-center justify-between border-b border-navy-700 px-5 py-4">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-emeraldok" />
            <h2 className="text-sm font-semibold text-white">Export & Quality Assurance</h2>
          </div>
          <button onClick={onClose} className="rounded-lg p-1 text-slate-400 hover:bg-navy-800 hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-5 text-xs">
          {error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-3 text-rose-300">{error}</div>
          )}

          <div className="rounded-xl border border-navy-700 bg-navy-850 p-4">
            <div className="mb-3 font-semibold text-slate-200">Start New Export (CPU FFmpeg, Concurrency = 1)</div>
            <div className="flex flex-wrap items-center gap-2">
              {(["preview", "standard", "high_quality"] as const).map((p) => (
                <button
                  key={p}
                  onClick={() => setPreset(p)}
                  className={`rounded-lg border px-3 py-1.5 text-[11px] font-medium transition ${
                    preset === p
                      ? "border-electric bg-electric/20 text-white"
                      : "border-navy-700 bg-navy-900 text-slate-400 hover:text-white"
                  }`}
                >
                  {p === "preview" ? "Preview (640×360)" : p === "standard" ? "Standard (720p)" : "High Quality (1080p)"}
                </button>
              ))}
              <button
                onClick={startRender}
                disabled={busy}
                className="ml-auto rounded-lg bg-electric px-4 py-1.5 text-[11px] font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
              >
                {busy ? "Queueing…" : "Start Render"}
              </button>
            </div>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-slate-200">Render Jobs ({renders.length})</span>
              <button onClick={refresh} className="flex items-center gap-1 text-[11px] text-cyans hover:underline">
                <RefreshCw className="h-3 w-3" /> Refresh
              </button>
            </div>
            {renders.length === 0 ? (
              <div className="rounded-lg border border-dashed border-navy-700 p-4 text-center text-slate-500">
                No exports rendered yet.
              </div>
            ) : (
              renders.map((r) => (
                <div key={r.id} className="flex items-center justify-between rounded-lg border border-navy-700 bg-navy-850 p-3">
                  <div>
                    <div className="font-medium text-white">{r.output_filename || `Render (${r.profile_name})`}</div>
                    <div className="text-[10px] text-slate-400">
                      v{r.timeline_version} · {r.file_size > 0 ? `${Math.round(r.file_size / 1024)} KB` : "—"} · {r.duration_ms} ms
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={r.status} />
                    {r.status === "completed" && (
                      <button
                        onClick={() => runQA(r.id)}
                        className="rounded-md bg-emeraldok/20 px-2.5 py-1 text-[10px] font-semibold text-emeraldok ring-1 ring-emeraldok/40 hover:bg-emeraldok/30"
                      >
                        Run QA
                      </button>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>

          <div className="space-y-2">
            <span className="font-semibold text-slate-200">QA Reports ({reports.length})</span>
            {reports.length === 0 ? (
              <div className="rounded-lg border border-dashed border-navy-700 p-4 text-center text-slate-500">
                No QA reports yet.
              </div>
            ) : (
              reports.map((rep) => (
                <div key={rep.report_id} className="space-y-2 rounded-lg border border-navy-700 bg-navy-850 p-3">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <CheckCircle className="h-3.5 w-3.5 text-emeraldok" />
                      <span className="font-semibold text-white">
                        Score: {rep.overall_score !== null ? `${rep.overall_score}/100` : "n/a"}
                      </span>
                    </div>
                    <StatusBadge status={rep.overall_status} />
                  </div>
                  <p className="whitespace-pre-wrap text-[11px] text-slate-300">{rep.summary}</p>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

