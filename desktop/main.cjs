/**
 * FrameLab Electron Main Process — Secure, single-instance Windows desktop shell.
 * Security: contextIsolation=true, nodeIntegration=false, sandbox=true.
 */
const http = require("node:http");
const path = require("node:path");
const { app, BrowserWindow, dialog, ipcMain } = require("electron");
const { checkHealth, startBackend, stopBackend, waitForHealth } = require("./backend-lifecycle.cjs");

const PORT = Number(process.env.FRAMELAB_PORT || 8000);
const BASE_URL = `http://127.0.0.1:${PORT}`;
const HEALTH_URL = `${BASE_URL}/health`;
const DEPS_URL = `${BASE_URL}/health/dependencies`;

function fetchJson(url, timeoutMs = 2500) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout: timeoutMs }, (res) => {
      let raw = "";
      res.on("data", (c) => { raw += c; });
      res.on("end", () => {
        try { resolve(JSON.parse(raw)); } catch { resolve(null); }
      });
    });
    req.on("error", () => resolve(null));
    req.on("timeout", () => { req.destroy(); resolve(null); });
  });
}

let mainWindow = null;
let backendProc = null;

// Single-instance lock
const gotLock = app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) mainWindow.restore();
      mainWindow.focus();
    }
  });
}

function createWindow() {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 700,
    backgroundColor: "#090c12",
    title: "FrameLab",
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  });

  mainWindow.on("closed", () => {
    mainWindow = null;
  });

  const devUrl = process.env.FRAMELAB_DEV_UI_URL;
  mainWindow.loadURL(devUrl || BASE_URL);
}

ipcMain.handle("framelab:get-app-info", () => ({
  name: "FrameLab",
  version: app.getVersion(),
  userDataPath: app.getPath("userData"),
  backendUrl: BASE_URL,
  platform: process.platform,
}));

app.whenReady().then(async () => {
  const alreadyHealthy = await checkHealth(HEALTH_URL);
  if (!alreadyHealthy) {
    const started = startBackend({
      userDataPath: app.getPath("userData"),
      repoRoot: path.resolve(__dirname, ".."),
      resourcesPath: process.resourcesPath,
      isPackaged: app.isPackaged,
      port: PORT,
    });
    backendProc = started.child;

    const ok = await waitForHealth(HEALTH_URL, 25000);
    if (!ok) {
      dialog.showErrorBox(
        "FrameLab Backend Error",
        `Could not start the local FrameLab backend on ${BASE_URL}.\nCheck logs at: ${started.logPath}`
      );
      stopBackend(backendProc);
      app.quit();
      return;
    }
  }

  createWindow();

  const deps = await fetchJson(DEPS_URL);
  if (deps && Array.isArray(deps.warnings) && deps.warnings.length > 0 && mainWindow) {
    dialog.showMessageBox(mainWindow, {
      type: "warning",
      title: "FrameLab Dependency Notice",
      message: "Some optional or required external tools were not found.",
      detail: deps.warnings.join("\n\n"),
    });
  }
});

app.on("before-quit", () => {
  stopBackend(backendProc);
});

app.on("window-all-closed", () => {
  stopBackend(backendProc);
  if (process.platform !== "darwin") {
    app.quit();
  }
});

