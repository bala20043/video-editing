/**
 * Safe backend process lifecycle manager for FrameLab Electron Desktop.
 * - Spawns FastAPI backend (bundled exe when present, else local venv/system python).
 * - Writes logs to writable userData/logs/backend.log.
 * - Polls /health before marking app ready.
 * - Terminates entire process tree cleanly on app quit.
 */
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const { spawn } = require("node:child_process");

function resolveBackendCommand({ repoRoot, resourcesPath, isPackaged }) {
  if (isPackaged) {
    const exe = path.join(resourcesPath, "backend", "FrameLabBackend.exe");
    if (fs.existsSync(exe)) {
      return { cmd: exe, args: [], cwd: path.dirname(exe) };
    }
    const entry = path.join(resourcesPath, "desktop_entry.py");
    return { cmd: "python", args: [entry], cwd: resourcesPath };
  }

  const venvPy = path.join(repoRoot, ".venv", "Scripts", "python.exe");
  const cmd = fs.existsSync(venvPy) ? venvPy : "python";
  return { cmd, args: [path.join(repoRoot, "desktop_entry.py")], cwd: repoRoot };
}

function checkHealth(url, timeoutMs = 1500) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout: timeoutMs }, (res) => {
      res.resume();
      resolve(res.statusCode === 200);
    });
    req.on("error", () => resolve(false));
    req.on("timeout", () => {
      req.destroy();
      resolve(false);
    });
  });
}

async function waitForHealth(healthUrl, maxWaitMs = 25000, intervalMs = 400) {
  const deadline = Date.now() + maxWaitMs;
  while (Date.now() < deadline) {
    if (await checkHealth(healthUrl)) return true;
    await new Promise((r) => setTimeout(r, intervalMs));
  }
  return false;
}

function startBackend({ userDataPath, repoRoot, resourcesPath, isPackaged, port = 8000 }) {
  const logsDir = path.join(userDataPath, "logs");
  const dataRoot = path.join(userDataPath, "data");
  fs.mkdirSync(logsDir, { recursive: true });
  fs.mkdirSync(dataRoot, { recursive: true });

  const logPath = path.join(logsDir, "backend.log");
  const logStream = fs.createWriteStream(logPath, { flags: "a" });
  logStream.write(`\n[${new Date().toISOString()}] Starting FrameLab backend on 127.0.0.1:${port}\n`);

  const { cmd, args, cwd } = resolveBackendCommand({ repoRoot, resourcesPath, isPackaged });
  const env = {
    ...process.env,
    FRAMELAB_HOST: "127.0.0.1",
    FRAMELAB_PORT: String(port),
    FRAMELAB_DATA_ROOT: dataRoot,
    FRAMELAB_DB_PATH: path.join(dataRoot, "editor.sqlite"),
  };

  // Optional bundled FFmpeg / FFprobe / Node inside resources/bin/
  const bundledFfmpeg = path.join(resourcesPath || "", "bin", "ffmpeg.exe");
  const bundledFfprobe = path.join(resourcesPath || "", "bin", "ffprobe.exe");
  const bundledNode = path.join(resourcesPath || "", "bin", "node.exe");
  if (fs.existsSync(bundledFfmpeg)) env.FRAMELAB_FFMPEG_PATH = bundledFfmpeg;
  if (fs.existsSync(bundledFfprobe)) env.FRAMELAB_FFPROBE_PATH = bundledFfprobe;
  if (fs.existsSync(bundledNode)) env.FRAMELAB_NODE_PATH = bundledNode;

  // Serve built React Studio UI from resources/frontend/dist when packaged
  const bundledFrontend = isPackaged
    ? path.join(resourcesPath || "", "frontend", "dist")
    : path.join(repoRoot || "", "frontend", "dist");
  if (fs.existsSync(bundledFrontend)) env.FRAMELAB_FRONTEND_DIST = bundledFrontend;

  // Point backend to packaged Remotion overlay runtime
  const bundledRemotion = isPackaged
    ? path.join(resourcesPath || "", "remotion")
    : path.join(repoRoot || "", "remotion");
  if (fs.existsSync(bundledRemotion)) env.FRAMELAB_REMOTION_DIR = bundledRemotion;

  const child = spawn(cmd, args, {
    cwd,
    env,
    windowsHide: true,
    shell: false,
    stdio: ["ignore", "pipe", "pipe"],
  });
  child.stdout.pipe(logStream);
  child.stderr.pipe(logStream);

  return { child, logPath, logStream };
}

function stopBackend(child) {
  if (!child || child.killed || child.exitCode !== null) return;
  try {
    if (process.platform === "win32" && child.pid) {
      // Gracefully terminate full process tree on Windows to prevent orphaned uvicorn/ffmpeg workers
      spawn("taskkill", ["/pid", String(child.pid), "/T", "/F"], {
        windowsHide: true,
        shell: false,
        stdio: "ignore",
      });
    } else {
      child.kill("SIGTERM");
    }
  } catch {
    // ignore shutdown race
  }
}

module.exports = {
  resolveBackendCommand,
  checkHealth,
  waitForHealth,
  startBackend,
  stopBackend,
};

