# FrameLab — Phase 9: React Studio UI Documentation

## 1. Architecture & Stack

Located in `frontend/`, built with:
- **React** `18.3.1` + **TypeScript** `5.7.2`
- **Vite** `5.4.11` (production build outputs to `frontend/dist/`, served same-origin by FastAPI when present)
- **Tailwind CSS** `3.4.15` + **PostCSS** `8.4.49` + **Autoprefixer** `10.4.20`
- **Icons:** `lucide-react` `0.460.0`

### Source Structure (`frontend/src/`)
- **Entry & Shell:** `main.tsx`, `App.tsx`, `vite-env.d.ts`, `styles/index.css`
- **Layout:** `components/layout/Sidebar.tsx`, `components/layout/Topbar.tsx`
- **Pages (3 core screens):**
  - `pages/HomePage.tsx` (`STEP 01 / HOME`)
  - `pages/MediaPage.tsx` (`STEP 02 / REFERENCE`)
  - `pages/EditorPage.tsx` (`STEP 03 / EDIT`)
- **Feature Panels:**
  - `components/agent/AgentPanel.tsx` (right-hand persistent **FrameLab Agent** panel)
  - `components/audio/AudioDesignPanel.tsx` (Audio Library & Background Music Ducking modal)
  - `components/export/ExportQAPanel.tsx` (Export & Quality Assurance modal)
  - `components/common/StatusBadge.tsx`
- **API & Helpers:** `services/apiClient.ts`, `services/framelabApi.ts`, `types/api.ts`, `utils/timelineMath.ts`
- **Unit Tests:** `frontend/tests/timelineMath.test.mjs`

---

## 2. Approved Figma Design & Visual Tokens

Visual source of truth: Figma file `KfiQCCqdxLy8QIi4SpvIyf`.
- **Canvas background:** `#090c12`
- **Primary foreground:** `#edf2fa`
- **Typography:** `"Inter", "Segoe UI", "Nirmala UI", system-ui, sans-serif` (includes Windows Tamil font fallback)
- **Topbar (`Topbar.tsx`):** project title & format summary, step indicator (`STEP 01 / HOME`, `STEP 02 / REFERENCE`, `STEP 03 / EDIT`), Undo/Redo buttons, and `Export` button.
- **Left Sidebar (`Sidebar.tsx`):** `frameLab` branding, `New Project` action, navigation (`Home`, `Reference`, `Edit`), `Settings`, and `Local project • Offline-ready` status indicator.
- **Scrollbars:** Dark custom styling (`#0b1120` track, `#1e293b` thumb, `#334155` hover).

---

## 3. Core Screens & Panels

### Home Screen (`HomePage.tsx`)
- Welcome banner with **Create Project** button.
- Grid of persisted project cards showing format metadata (`aspect_ratio · resolution · fps`), last updated timestamp, **Media** button (opens Reference screen), and **Open →** button (opens Editing Workspace).

### Reference & Media Screen (`MediaPage.tsx`)
- Drag-and-drop upload zone with role tabs: `Raw`, `Reference`, `Audio`, `Image`.
- Triggers for **Analyse Raw Footage** and **Analyse Reference** background jobs.
- Displays imported assets with role, file size, duration, and resolution.

### Editing Workspace (`EditorPage.tsx`)
- **Video Preview Monitor:** Synchronized HTML5 `<video>` playback with live Phase 7 Remotion overlay preview rendered directly on top using `getActiveOverlaysAtMs` (`utils/timelineMath.ts`).
- **Multitrack Timeline:** Video (`Main Video`, `Overlay / B-Roll`) and audio (`Dialogue / Speech`, `Music`) tracks with integer-millisecond precision.
- **Interactions:**
  - Drag-to-move clips (`computeMovedStartMs`, clamped at `>= 0`).
  - Left/right edge drag-to-trim (`computeTrimmedRangeMs`, preserving minimum duration).
  - Quick add clip, **Split**, **Delete**, and toolbar Undo/Redo (backed by persistent Phase 5 history APIs).
  - Opens **Audio Library & Music Ducking** (`AudioDesignPanel.tsx`) and **Export & Quality Assurance** (`ExportQAPanel.tsx`).

### FrameLab Agent Panel (`AgentPanel.tsx`)
- Persistent right sidebar across all three screens.
- Shows online/ready status indicator, **Chat** tab, and **Activity (N)** tab displaying execution steps and approval controls.
- Prompt input connects to `/api/v1/agent/chat` (disabled until a project is selected on Home).

### Audio Design Panel (`AudioDesignPanel.tsx`)
- Background music ducking controls (`Enabled`, `Duck Amount (dB)`, `Attack (ms)`, `Release (ms)`, `Save Ducking Settings`).
- Audio asset list with search input and empty-state guidance.

### Export & Quality Assurance Panel (`ExportQAPanel.tsx`)
- Render presets: `Preview (640×360)`, `Standard (720p)`, `High Quality (1080p)` (`CPU FFmpeg, Concurrency = 1`).
- Render job history with live status badges (`COMPLETED`, etc.) and **Run QA** trigger.
- Displays QA reports and findings returned by `/api/v1/qa/{project_id}`.

---

## 4. Backend API Integration

Implemented in `frontend/src/services/apiClient.ts` and `framelabApi.ts`, consuming:
- Projects & media: `/api/v1/projects`, `/api/v1/projects/{id}/media`
- Reference & footage analysis: `/api/v1/reference/*`, `/api/v1/footage/*`, `/api/v1/editing/*`
- Agent: `/api/v1/agent/chat`, `/api/v1/agent/runs/*`
- Timeline & Undo/Redo: `/api/v1/timeline/{project_id}/*`
- Overlays: `/api/v1/overlays/{project_id}`
- Audio & ducking: `/api/v1/audio/{project_id}/*`
- Render & QA: `/api/v1/render/{project_id}/*`, `/api/v1/qa/{project_id}/*`

---

## 5. Verification & Build Results

- **TypeScript check (`npm run typecheck`):** `PASS` (`0` errors).
- **Unit tests (`node --test frontend/tests/timelineMath.test.mjs`):** `3/3 PASS` (`computeMovedStartMs`, `computeTrimmedRangeMs`, `getActiveOverlaysAtMs`).
- **Production build (`npm run build`):** Outputs `frontend/dist/`.
- **Native Electron visual verification (Phase 11.3):** Captured and verified screenshots of Home, Reference, Editing Workspace (with live `"FrameLab Packaged"` overlay preview), Export & QA modal, and Audio Library & Ducking modal with **`0` console errors, `0` warnings, `0` page errors, and `0` failed requests**.

---

## 6. Known Limitations
- Selecting `Reference` or `Edit` from the sidebar before opening a project keeps the Home screen visible until a project is chosen.
- Full drag-and-drop asset-to-track insertion from an external OS file explorer directly onto timeline tracks is not implemented; files are imported on the Reference screen first.
- Overlay preview in the Editing Workspace is a lightweight HTML/CSS timing preview synchronized to video playback; final pixel-accurate Tamil/English kinetic rendering occurs via Remotion during preview/export renders.

