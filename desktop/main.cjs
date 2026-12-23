'use strict';

const path = require('node:path');
const { app, BrowserWindow, session } = require('electron');
const { browserWindowOptions, isTrustedNavigation, CONTENT_SECURITY_POLICY } = require('./security.cjs');
const { startBackend, stopBackend } = require('./backend-lifecycle.cjs');

app.setName('FrameLab');
app.setAppUserModelId('com.framelab.videoeditor');
if (process.env.FRAMELAB_USER_DATA_DIR) {
  app.setPath('userData', path.resolve(process.env.FRAMELAB_USER_DATA_DIR));
}

const projectRoot = path.resolve(__dirname, '..');
const backendDir = path.join(projectRoot, 'backend');
const resourcesPath = process.resourcesPath;
const packaged = app.isPackaged;
let backend = null;
let mainWindow = null;
let shutdownStarted = false;

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
}

function statusPage(title, message, isError = false) {
  const safeTitle = escapeHtml(title);
  const safeMessage = escapeHtml(message);
  return `<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${safeTitle}</title><style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#111412;color:#e9eee7;font:16px/1.6 "Segoe UI",sans-serif}.card{width:min(620px,calc(100vw - 44px));padding:28px;border:1px solid #343a35;border-radius:12px;background:#191d1a;box-shadow:0 24px 80px #0008}h1{font-size:24px;margin:0 0 10px;color:${isError ? '#f2a291' : '#b8dc8b'}}p{margin:0;color:#b6beb5;white-space:pre-wrap;overflow-wrap:anywhere}.brand{margin-top:24px;color:#879087;font-size:12px;letter-spacing:.14em}</style></head><body><main class="card"><h1>${safeTitle}</h1><p>${safeMessage}</p><div class="brand">FRAME LAB · LOCAL DESKTOP</div></main></body></html>`;
}

function applyContentSecurityPolicy() {
  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    callback({ responseHeaders: { ...details.responseHeaders, 'Content-Security-Policy': [CONTENT_SECURITY_POLICY] } });
  });
}

function createWindow(baseUrl = null) {
  const options = browserWindowOptions(path.join(__dirname, 'preload.cjs'));
  options.title = `FrameLab ${app.getVersion()}`;
  if (packaged) options.icon = path.join(resourcesPath, 'FrameLab.ico');
  if (baseUrl) {
    options.webPreferences.additionalArguments = [`--framelab-api-base=${baseUrl}`];
  } else {
    delete options.webPreferences.preload;
  }
  const window = new BrowserWindow(options);
  window.setTitle(`FrameLab ${app.getVersion()}`);
  window.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  if (baseUrl) {
    const trustedOrigin = new URL(baseUrl).origin;
    window.webContents.on('will-navigate', (event, destination) => {
      if (!isTrustedNavigation(destination, trustedOrigin)) event.preventDefault();
    });
    window.webContents.on('will-redirect', (event, destination) => {
      if (!isTrustedNavigation(destination, trustedOrigin)) event.preventDefault();
    });
  }
  window.on('closed', () => {
    if (mainWindow === window) mainWindow = null;
  });
  mainWindow = window;
  return window;
}

async function showFailure(message) {
  const window = mainWindow && !mainWindow.isDestroyed() ? mainWindow : createWindow();
  try {
    await window.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(statusPage('FrameLab could not start', message, true))}`);
  } catch (error) {
    console.error('Could not display the FrameLab startup error screen:', error);
  }
}

async function openEditor() {
  try {
    backend = await startBackend({
      projectRoot,
      backendDir,
      userDataPath: app.getPath('userData'),
      resourcesPath,
      packaged,
      nodeExecutable: packaged ? process.execPath : null,
    });
    backend.child.once('exit', (code, signal) => {
      if (shutdownStarted) return;
      const reason = signal ? `signal ${signal}` : `exit code ${code}`;
      const message = `The local FrameLab backend stopped unexpectedly (${reason}). Restart FrameLab to continue editing.`;
      console.error(message);
      if (mainWindow && !mainWindow.isDestroyed()) showFailure(message);
    });
    const window = createWindow(backend.baseUrl);
    await window.loadURL(`${backend.baseUrl}/`);
  } catch (error) {
    console.error(error);
    await showFailure(error.message || String(error));
  }
}

app.whenReady().then(() => {
  applyContentSecurityPolicy();
  return openEditor();
}).catch((error) => showFailure(error.message || String(error)));

app.on('activate', () => {
  if (mainWindow || !backend) return;
  const window = createWindow(backend.baseUrl);
  window.loadURL(`${backend.baseUrl}/`).catch((error) => showFailure(error.message || String(error)));
});

app.on('window-all-closed', () => app.quit());

app.on('before-quit', (event) => {
  if (shutdownStarted || !backend?.child) return;
  event.preventDefault();
  shutdownStarted = true;
  stopBackend(backend.child).catch((error) => console.error('Could not stop FrameLab backend cleanly:', error)).finally(() => {
    backend = null;
    app.quit();
  });
});

process.on('uncaughtException', (error) => {
  console.error(error);
  if (mainWindow && !mainWindow.isDestroyed()) showFailure(error.message || String(error));
});
