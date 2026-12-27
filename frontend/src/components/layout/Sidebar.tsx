import React from "react";
import { Film, FolderPlus, Home, Sliders, Upload } from "lucide-react";

export type ScreenKey = "home" | "media" | "editor";

interface SidebarProps {
  activeScreen: ScreenKey;
  onNavigate: (screen: ScreenKey) => void;
  onNewProject: () => void;
  backendOnline: boolean;
}

const navItems: Array<{ key: ScreenKey; label: string; icon: React.ComponentType<{ className?: string }> }> = [
  { key: "home", label: "Home", icon: Home },
  { key: "media", label: "Reference", icon: Upload },
  { key: "editor", label: "Edit", icon: Sliders },
];

export const Sidebar: React.FC<SidebarProps> = ({ activeScreen, onNavigate, onNewProject, backendOnline }) => {
  return (
    <aside className="flex w-[220px] shrink-0 flex-col border-r border-[#29303d] bg-[#0d1018]">
      <div className="px-[22px] pt-[22px] pb-4">
        <div className="flex items-center gap-2">
          <Film className="h-5 w-5 text-[#5c85fa]" />
          <div className="text-[22px] font-bold leading-tight tracking-tight text-[#edf2fa]">frameLab</div>
        </div>
        <div className="mt-1 text-[9px] font-semibold uppercase tracking-[0.14em] text-[#8c99ad]">
          AI VIDEO EDITOR
        </div>
      </div>

      <div className="mx-4 h-px bg-[#29303d]" />

      <div className="px-4 pt-4 pb-2">
        <button
          onClick={onNewProject}
          className="flex w-full items-center justify-center gap-2 rounded-[8px] bg-[#5c85fa] px-3 py-2 text-[12px] font-semibold text-[#edf2fa] transition hover:brightness-110"
        >
          <FolderPlus className="h-3.5 w-3.5" />
          New Project
        </button>
      </div>

      <div className="px-5 pt-2 pb-1 text-[10px] font-bold uppercase tracking-wider text-[#8c99ad]">
        WORKSPACE
      </div>

      <nav className="flex-1 space-y-1.5 px-4">
        {navItems.map(({ key, label, icon: Icon }) => {
          const active = activeScreen === key;
          return (
            <button
              key={key}
              onClick={() => onNavigate(key)}
              className={`flex h-[42px] w-full items-center gap-2.5 rounded-[8px] px-3.5 text-[13px] transition ${
                active
                  ? "bg-[#212e4a] font-semibold text-[#edf2fa]"
                  : "bg-[#090c12] font-medium text-[#8c99ad] hover:bg-[#171c26] hover:text-[#edf2fa]"
              }`}
            >
              <Icon className="h-4 w-4" />
              {label}
            </button>
          );
        })}
      </nav>

      <div className="mx-4 h-px bg-[#29303d]" />
      <div className="px-5 py-4">
        <div className="text-[12px] text-[#8c99ad]">Settings</div>
        <div className="mt-1.5 flex items-center gap-1.5 text-[10px] text-[#8c99ad]">
          <span className={`h-1.5 w-1.5 rounded-full ${backendOnline ? "bg-[#47c791]" : "bg-rose-500"}`} />
          <span>{backendOnline ? "Local project • Offline-ready" : "Backend offline"}</span>
        </div>
      </div>
    </aside>
  );
};

