import React from "react";
import { ArrowRight, Clock, Film, FolderOpen, Plus, Upload } from "lucide-react";
import type { Project } from "../types/api";

interface HomePageProps {
  projects: Project[];
  selectedProjectId: string | null;
  onSelectProject: (p: Project) => void;
  onCreateProject: () => void;
  onGoToMedia: (p: Project) => void;
  onGoToEditor: (p: Project) => void;
}

export const HomePage: React.FC<HomePageProps> = ({
  projects,
  selectedProjectId,
  onSelectProject,
  onCreateProject,
  onGoToMedia,
  onGoToEditor,
}) => {
  return (
    <div className="flex-1 overflow-y-auto p-6">
      <div className="mx-auto max-w-5xl space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-navy-700/80 bg-gradient-to-r from-navy-900 via-navy-850 to-navy-900 p-6">
          <div>
            <h2 className="text-xl font-bold text-white">Welcome to FrameLab Studio</h2>
            <p className="mt-1 text-xs text-slate-400">
              AI-assisted reference analysis, footage intelligence, multitrack timeline editing, Remotion overlays, and QA.
            </p>
          </div>
          <button
            onClick={onCreateProject}
            className="flex items-center gap-2 rounded-xl bg-electric px-4 py-2.5 text-xs font-semibold text-white shadow-lg shadow-electric/20 transition hover:bg-blue-500"
          >
            <Plus className="h-4 w-4" /> Create Project
          </button>
        </div>

        <div>
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-400">
              Projects ({projects.length})
            </h3>
          </div>

          {projects.length === 0 ? (
            <div className="rounded-2xl border border-dashed border-navy-700 bg-navy-900/60 p-12 text-center">
              <FolderOpen className="mx-auto h-10 w-10 text-slate-600" />
              <div className="mt-3 text-sm font-semibold text-slate-200">No projects yet</div>
              <p className="mt-1 text-xs text-slate-500">Create your first FrameLab project to import footage and start editing.</p>
              <button
                onClick={onCreateProject}
                className="mt-4 inline-flex items-center gap-2 rounded-lg bg-electric px-4 py-2 text-xs font-semibold text-white hover:bg-blue-500"
              >
                <Plus className="h-3.5 w-3.5" /> New Project
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {projects.map((p) => {
                const selected = p.id === selectedProjectId;
                return (
                  <div
                    key={p.id}
                    onClick={() => onSelectProject(p)}
                    className={`cursor-pointer rounded-xl border bg-navy-900 p-4 transition ${
                      selected
                        ? "border-electric ring-1 ring-electric/40"
                        : "border-navy-700/80 hover:border-navy-600"
                    }`}
                  >
                    <div className="mb-3 flex h-24 items-center justify-center rounded-lg bg-navy-950">
                      <Film className="h-8 w-8 text-navy-600" />
                    </div>
                    <div className="truncate text-sm font-semibold text-white">{p.name}</div>
                    <div className="mt-1 flex items-center gap-2 text-[11px] text-slate-400">
                      <span>{p.aspect_ratio}</span>
                      <span>·</span>
                      <span>{p.resolution}</span>
                      <span>·</span>
                      <span>{p.fps}fps</span>
                    </div>
                    <div className="mt-1 flex items-center gap-1 text-[10px] text-slate-500">
                      <Clock className="h-3 w-3" />
                      {new Date(p.updated_at).toLocaleString()}
                    </div>
                    <div className="mt-4 flex gap-2">
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          onGoToMedia(p);
                        }}
                        className="flex flex-1 items-center justify-center gap-1 rounded-lg border border-navy-700 bg-navy-800 py-1.5 text-[11px] font-medium text-slate-200 hover:bg-navy-700"
                      >
                        <Upload className="h-3 w-3" /> Media
                      </button>
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          onGoToEditor(p);
                        }}
                        className="flex flex-1 items-center justify-center gap-1 rounded-lg bg-electric/90 py-1.5 text-[11px] font-semibold text-white hover:bg-electric"
                      >
                        Open <ArrowRight className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

