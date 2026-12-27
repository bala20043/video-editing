import React, { useRef, useState } from "react";
import { Film, Music, Sparkles, UploadCloud, Image as ImageIcon } from "lucide-react";
import { framelabApi } from "../services/framelabApi";
import type { MediaAsset, MediaRole } from "../types/api";

interface MediaPageProps {
  projectId: string;
  assets: MediaAsset[];
  onRefresh: () => void;
}

export const MediaPage: React.FC<MediaPageProps> = ({ projectId, assets, onRefresh }) => {
  const [role, setRole] = useState<MediaRole>("raw");
  const [uploading, setUploading] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const handleFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setError(null);
    setMessage(null);
    try {
      for (const file of Array.from(files)) {
        await framelabApi.uploadMedia(projectId, role, file);
      }
      setMessage(`Uploaded ${files.length} file(s) as '${role}'.`);
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  const runRefAnalysis = async () => {
    const refs = assets.filter((a) => a.role === "reference").map((a) => a.id).slice(0, 5);
    if (refs.length === 0) return;
    setError(null);
    try {
      const job = await framelabApi.analyseReference(projectId, refs);
      setMessage(`Queued reference analysis job (${job.id.slice(0, 8)}…).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Reference analysis failed");
    }
  };

  const runFootageAnalysis = async () => {
    const raws = assets.filter((a) => a.role === "raw").map((a) => a.id);
    if (raws.length === 0) return;
    setError(null);
    try {
      const job = await framelabApi.analyseFootage(projectId, raws);
      setMessage(`Queued raw footage analysis job (${job.id.slice(0, 8)}…).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Footage analysis failed");
    }
  };

  const iconFor = (r: MediaRole) => {
    if (r === "audio") return <Music className="h-4 w-4 text-cyans" />;
    if (r === "image") return <ImageIcon className="h-4 w-4 text-amber-400" />;
    if (r === "reference") return <Sparkles className="h-4 w-4 text-violet-300" />;
    return <Film className="h-4 w-4 text-electric" />;
  };

  return (
    <div className="flex-1 overflow-y-auto p-6">
      <div className="mx-auto max-w-5xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-bold text-white">Add Media & Reference</h2>
            <p className="text-xs text-slate-400">Import raw footage, reference videos, audio, and images safely (originals are never modified).</p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={runFootageAnalysis}
              disabled={!assets.some((a) => a.role === "raw")}
              className="rounded-lg border border-navy-600 bg-navy-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-navy-700 disabled:opacity-40"
            >
              Analyse Raw Footage
            </button>
            <button
              onClick={runRefAnalysis}
              disabled={!assets.some((a) => a.role === "reference")}
              className="rounded-lg bg-violetai px-3 py-1.5 text-xs font-semibold text-white hover:bg-violet-500 disabled:opacity-40"
            >
              Analyse Reference
            </button>
          </div>
        </div>

        {message && <div className="rounded-lg border border-emeraldok/40 bg-emeraldok/10 px-4 py-2 text-xs text-emeraldok">{message}</div>}
        {error && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-xs text-rose-300">{error}</div>}

        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            handleFiles(e.dataTransfer.files);
          }}
          className="rounded-2xl border-2 border-dashed border-navy-600 bg-navy-900 p-8 text-center transition hover:border-electric"
        >
          <UploadCloud className="mx-auto h-10 w-10 text-electric" />
          <div className="mt-3 text-sm font-semibold text-white">Drag & drop files here or click to browse</div>
          <div className="mt-3 flex flex-wrap items-center justify-center gap-2">
            {(["raw", "reference", "audio", "image"] as const).map((r) => (
              <button
                key={r}
                onClick={() => setRole(r)}
                className={`rounded-full border px-3 py-1 text-[11px] font-medium capitalize transition ${
                  role === r ? "border-electric bg-electric/20 text-white" : "border-navy-700 bg-navy-850 text-slate-400"
                }`}
              >
                {r}
              </button>
            ))}
          </div>
          <input
            ref={inputRef}
            type="file"
            multiple
            className="hidden"
            onChange={(e) => handleFiles(e.target.files)}
          />
          <button
            onClick={() => inputRef.current?.click()}
            disabled={uploading}
            className="mt-4 rounded-lg bg-electric px-5 py-2 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
          >
            {uploading ? "Uploading…" : `Select ${role} file(s)`}
          </button>
        </div>

        <div className="space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Imported Assets ({assets.length})
          </h3>
          {assets.length === 0 ? (
            <div className="rounded-xl border border-navy-700/80 bg-navy-900 p-8 text-center text-xs text-slate-500">
              No assets imported into this project yet.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {assets.map((a) => (
                <div key={a.id} className="flex items-center gap-3 rounded-xl border border-navy-700/80 bg-navy-900 p-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-navy-800">
                    {iconFor(a.role)}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-xs font-semibold text-white">{a.original_filename}</div>
                    <div className="text-[10px] text-slate-400">
                      {a.role} · {Math.round(a.file_size / 1024)} KB
                      {a.metadata.duration ? ` · ${a.metadata.duration}s` : ""}
                      {a.metadata.width && a.metadata.height ? ` · ${a.metadata.width}×${a.metadata.height}` : ""}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

