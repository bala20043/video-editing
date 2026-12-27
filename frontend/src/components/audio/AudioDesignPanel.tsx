import React, { useEffect, useState } from "react";
import { Music, Sliders, Volume2, X } from "lucide-react";
import { framelabApi } from "../../services/framelabApi";
import type { DuckingSettings, MediaAsset, WaveformResponse } from "../../types/api";

interface AudioDesignPanelProps {
  projectId: string;
  assets: MediaAsset[];
  onClose: () => void;
}

export const AudioDesignPanel: React.FC<AudioDesignPanelProps> = ({ projectId, assets, onClose }) => {
  const audioAssets = assets.filter((a) => a.role === "audio");
  const [search, setSearch] = useState("");
  const [waveforms, setWaveforms] = useState<Record<string, WaveformResponse>>({});
  const [ducking, setDucking] = useState<DuckingSettings>({
    project_id: projectId,
    enabled: false,
    duck_amount_db: -10,
    attack_ms: 150,
    release_ms: 450,
    regions: [],
  });
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    framelabApi.getDucking(projectId).then(setDucking).catch(() => {});
  }, [projectId]);

  const loadWaveform = async (assetId: string) => {
    setError(null);
    try {
      const wf = await framelabApi.getWaveform(projectId, assetId, 60);
      setWaveforms((prev) => ({ ...prev, [assetId]: wf }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load waveform");
    }
  };

  const handleSaveDucking = async () => {
    setError(null);
    setMessage(null);
    try {
      const saved = await framelabApi.saveDucking(projectId, {
        enabled: ducking.enabled,
        duck_amount_db: ducking.duck_amount_db,
        attack_ms: ducking.attack_ms,
        release_ms: ducking.release_ms,
        regions: ducking.regions,
      });
      setDucking(saved);
      setMessage("Background music ducking settings saved.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save ducking");
    }
  };

  const filtered = audioAssets.filter((a) =>
    a.original_filename.toLowerCase().includes(search.toLowerCase())
  );

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm">
      <div className="flex max-h-[85vh] w-full max-w-2xl flex-col rounded-2xl border border-[#29303d] bg-[#0d1018] shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#29303d] px-5 py-4">
          <div className="flex items-center gap-2">
            <Music className="h-4 w-4 text-[#47c791]" />
            <h2 className="text-sm font-semibold text-[#edf2fa]">Audio Library & Music Ducking</h2>
          </div>
          <button onClick={onClose} className="rounded-lg p-1 text-[#8c99ad] hover:bg-[#171c26] hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto p-5 text-xs">
          {message && <div className="rounded-lg border border-[#47c791]/40 bg-[#47c791]/10 p-2.5 text-[#47c791]">{message}</div>}
          {error && <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-rose-300">{error}</div>}

          <div className="space-y-3 rounded-xl border border-[#29303d] bg-[#11151f] p-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 font-semibold text-[#edf2fa]">
                <Sliders className="h-3.5 w-3.5 text-[#5c85fa]" />
                Background Music Ducking
              </div>
              <label className="flex items-center gap-2 text-[11px] text-[#edf2fa]">
                <input
                  type="checkbox"
                  checked={ducking.enabled}
                  onChange={(e) => setDucking({ ...ducking, enabled: e.target.checked })}
                />
                Enabled
              </label>
            </div>
            <div className="grid grid-cols-3 gap-3 text-[11px]">
              <label className="space-y-1 text-[#8c99ad]">
                <span>Duck Amount (dB)</span>
                <input
                  type="number"
                  step="1"
                  max={0}
                  min={-30}
                  value={ducking.duck_amount_db}
                  onChange={(e) => setDucking({ ...ducking, duck_amount_db: Number(e.target.value) })}
                  className="w-full rounded border border-[#29303d] bg-[#090c12] px-2 py-1 text-[#edf2fa]"
                />
              </label>
              <label className="space-y-1 text-[#8c99ad]">
                <span>Attack (ms)</span>
                <input
                  type="number"
                  value={ducking.attack_ms}
                  onChange={(e) => setDucking({ ...ducking, attack_ms: Number(e.target.value) })}
                  className="w-full rounded border border-[#29303d] bg-[#090c12] px-2 py-1 text-[#edf2fa]"
                />
              </label>
              <label className="space-y-1 text-[#8c99ad]">
                <span>Release (ms)</span>
                <input
                  type="number"
                  value={ducking.release_ms}
                  onChange={(e) => setDucking({ ...ducking, release_ms: Number(e.target.value) })}
                  className="w-full rounded border border-[#29303d] bg-[#090c12] px-2 py-1 text-[#edf2fa]"
                />
              </label>
            </div>
            <button
              onClick={handleSaveDucking}
              className="rounded-lg bg-[#5c85fa] px-3.5 py-1.5 text-[11px] font-semibold text-[#edf2fa] hover:brightness-110"
            >
              Save Ducking Settings
            </button>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-[#edf2fa]">Audio Assets ({filtered.length})</span>
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search audio…"
                className="rounded-md border border-[#29303d] bg-[#090c12] px-2.5 py-1 text-[11px] text-[#edf2fa]"
              />
            </div>

            {filtered.length === 0 ? (
              <div className="rounded-lg border border-dashed border-[#29303d] p-4 text-center text-[#8c99ad]">
                No audio files imported. Upload WAV, MP3, M4A, OGG, or FLAC in Reference.
              </div>
            ) : (
              filtered.map((a) => {
                const wf = waveforms[a.id];
                return (
                  <div key={a.id} className="space-y-2 rounded-lg border border-[#29303d] bg-[#11151f] p-3">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <Volume2 className="h-3.5 w-3.5 text-[#47c791]" />
                        <span className="font-medium text-[#edf2fa]">{a.original_filename}</span>
                        <span className="text-[10px] text-[#8c99ad]">
                          {a.metadata.duration ? `${a.metadata.duration}s` : ""} · {Math.round(a.file_size / 1024)} KB
                        </span>
                      </div>
                      <button
                        onClick={() => loadWaveform(a.id)}
                        className="rounded border border-[#29303d] bg-[#171c26] px-2 py-1 text-[10px] text-[#06b6d4] hover:bg-[#212938]"
                      >
                        {wf ? (wf.cached ? "Waveform (Cached)" : "Waveform Ready") : "Load Waveform"}
                      </button>
                    </div>
                    <audio controls src={framelabApi.mediaStreamUrl(a.stream_url)} className="h-8 w-full" />
                    {wf && (
                      <div className="flex h-8 items-end gap-[2px] rounded bg-[#090c12] px-1 py-1">
                        {wf.peaks.map((p, i) => (
                          <div
                            key={i}
                            style={{ height: `${Math.max(8, Math.round(p * 100))}%` }}
                            className="flex-1 rounded-sm bg-[#47c791]/80"
                          />
                        ))}
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>
    </div>
  );
};

