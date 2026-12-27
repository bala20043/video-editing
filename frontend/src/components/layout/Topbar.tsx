import React from "react";
import { Download, Redo2, Undo2 } from "lucide-react";
import type { Project } from "../../types/api";

interface TopbarProps {
  project: Project | null;
  canUndo: boolean;
  canRedo: boolean;
  onUndo: () => void;
  onRedo: () => void;
  onOpenExport: () => void;
  stepLabel?: string;
}

export const Topbar: React.FC<TopbarProps> = ({
  project,
  canUndo,
  canRedo,
  onUndo,
  onRedo,
  onOpenExport,
  stepLabel,
}) => {
  return (
    <header className="flex h-[64px] shrink-0 items-center justify-between border-b border-[#29303d] bg-[#11151f] px-6">
      <div className="flex items-center gap-3 min-w-0">
        <h1 className="truncate text-[16px] font-semibold text-[#edf2fa]">
          {project ? project.name : "Home"}
        </h1>
        {project && (
          <span className="rounded-md border border-[#29303d] bg-[#171c26] px-2 py-0.5 text-[10px] font-medium text-[#8c99ad]">
            {project.aspect_ratio} · {project.resolution} · {project.fps}fps
          </span>
        )}
      </div>

      <div className="flex items-center gap-3">
        {stepLabel && (
          <span className="hidden text-[12px] font-medium tracking-wide text-[#8c99ad] md:inline-block">
            {stepLabel}
          </span>
        )}
        <button
          onClick={onUndo}
          disabled={!canUndo || !project}
          title="Undo"
          className="rounded-[8px] border border-[#29303d] bg-[#171c26] p-2 text-[#8c99ad] transition hover:text-[#edf2fa] disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Undo2 className="h-3.5 w-3.5" />
        </button>
        <button
          onClick={onRedo}
          disabled={!canRedo || !project}
          title="Redo"
          className="rounded-[8px] border border-[#29303d] bg-[#171c26] p-2 text-[#8c99ad] transition hover:text-[#edf2fa] disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Redo2 className="h-3.5 w-3.5" />
        </button>
        <button
          onClick={onOpenExport}
          disabled={!project}
          className="flex h-[42px] items-center gap-1.5 rounded-[8px] bg-[#5c85fa] px-4 text-[13px] font-semibold text-[#edf2fa] transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Download className="h-3.5 w-3.5" />
          Export
        </button>
      </div>
    </header>
  );
};

