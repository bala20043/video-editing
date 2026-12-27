import React, { useCallback, useEffect, useState } from "react";
import { AgentPanel } from "./components/agent/AgentPanel";
import { ExportQAPanel } from "./components/export/ExportQAPanel";
import { Sidebar, type ScreenKey } from "./components/layout/Sidebar";
import { Topbar } from "./components/layout/Topbar";
import { EditorPage } from "./pages/EditorPage";
import { HomePage } from "./pages/HomePage";
import { MediaPage } from "./pages/MediaPage";
import { framelabApi } from "./services/framelabApi";
import type { MediaAsset, OverlaySpec, Project, Timeline, TimelineHistory } from "./types/api";

export const App: React.FC = () => {
  const [screen, setScreen] = useState<ScreenKey>("home");
  const [backendOnline, setBackendOnline] = useState(false);
  const [projects, setProjects] = useState<Project[]>([]);
  const [activeProject, setActiveProject] = useState<Project | null>(null);
  const [assets, setAssets] = useState<MediaAsset[]>([]);
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [overlays, setOverlays] = useState<OverlaySpec[]>([]);
  const [history, setHistory] = useState<TimelineHistory | null>(null);
  const [showExport, setShowExport] = useState(false);
  const [globalError, setGlobalError] = useState<string | null>(null);

  const loadProjects = useCallback(async () => {
    try {
      const h = await framelabApi.health();
      setBackendOnline(h.status === "healthy");
      const res = await framelabApi.listProjects();
      setProjects(res.projects);
    } catch {
      setBackendOnline(false);
    }
  }, []);

  const loadProjectWorkspace = useCallback(async (pid: string) => {
    try {
      const [mRes, tl, ovRes, hist] = await Promise.all([
        framelabApi.listMedia(pid),
        framelabApi.getTimeline(pid),
        framelabApi.listOverlays(pid),
        framelabApi.getTimelineHistory(pid),
      ]);
      setAssets(mRes.assets);
      setTimeline(tl);
      setOverlays(ovRes.overlays);
      setHistory(hist);
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : "Failed to load project");
    }
  }, []);

  useEffect(() => {
    loadProjects();
  }, [loadProjects]);

  useEffect(() => {
    if (activeProject) {
      loadProjectWorkspace(activeProject.id);
    }
  }, [activeProject, loadProjectWorkspace]);

  const handleCreateProject = async () => {
    const name = window.prompt("New FrameLab Project Name:", "Untitled Edit");
    if (!name || !name.trim()) return;
    setGlobalError(null);
    try {
      const proj = await framelabApi.createProject({ name: name.trim() });
      setProjects((prev) => [proj, ...prev]);
      setActiveProject(proj);
      setScreen("media");
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : "Failed to create project");
    }
  };

  const handleUndo = async () => {
    if (!activeProject) return;
    try {
      const tl = await framelabApi.undoTimeline(activeProject.id);
      setTimeline(tl);
      setHistory(await framelabApi.getTimelineHistory(activeProject.id));
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : "Nothing to undo");
    }
  };

  const handleRedo = async () => {
    if (!activeProject) return;
    try {
      const tl = await framelabApi.redoTimeline(activeProject.id);
      setTimeline(tl);
      setHistory(await framelabApi.getTimelineHistory(activeProject.id));
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : "Nothing to redo");
    }
  };

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-navy-950 text-slate-100">
      <Sidebar
        activeScreen={screen}
        onNavigate={setScreen}
        onNewProject={handleCreateProject}
        backendOnline={backendOnline}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar
          project={activeProject}
          canUndo={Boolean(history?.can_undo)}
          canRedo={Boolean(history?.can_redo)}
          onUndo={handleUndo}
          onRedo={handleRedo}
          onOpenExport={() => setShowExport(true)}
          stepLabel={
            screen === "home"
              ? "STEP 01  /  HOME"
              : screen === "media"
              ? "STEP 02  /  REFERENCE"
              : "STEP 03  /  EDIT"
          }
        />

        {globalError && (
          <div className="flex items-center justify-between border-b border-rose-500/40 bg-rose-500/10 px-4 py-1.5 text-xs text-rose-300">
            <span>{globalError}</span>
            <button onClick={() => setGlobalError(null)} className="text-[11px] underline">
              Dismiss
            </button>
          </div>
        )}

        <div className="flex min-h-0 flex-1 overflow-hidden">
          {screen === "home" || !activeProject ? (
            <HomePage
              projects={projects}
              selectedProjectId={activeProject?.id || null}
              onSelectProject={setActiveProject}
              onCreateProject={handleCreateProject}
              onGoToMedia={(p) => {
                setActiveProject(p);
                setScreen("media");
              }}
              onGoToEditor={(p) => {
                setActiveProject(p);
                setScreen("editor");
              }}
            />
          ) : screen === "media" ? (
            <MediaPage
              projectId={activeProject.id}
              assets={assets}
              onRefresh={() => loadProjectWorkspace(activeProject.id)}
            />
          ) : (
            <EditorPage
              projectId={activeProject.id}
              assets={assets}
              timeline={timeline}
              overlays={overlays}
              onTimelineChange={async (tl) => {
                setTimeline(tl);
                setHistory(await framelabApi.getTimelineHistory(activeProject.id));
              }}
            />
          )}

          <AgentPanel
            projectId={activeProject?.id || null}
            onTimelineMutated={() => activeProject && loadProjectWorkspace(activeProject.id)}
          />
        </div>
      </div>

      {showExport && activeProject && (
        <ExportQAPanel projectId={activeProject.id} onClose={() => setShowExport(false)} />
      )}
    </div>
  );
};

