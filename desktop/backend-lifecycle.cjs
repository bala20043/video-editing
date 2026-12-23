'use strict';

const fs = require('node:fs');
const http = require('node:http');
const net = require('node:net');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawn, spawnSync } = require('node:child_process');

function isFile(candidate) {
  try {
    return fs.statSync(candidate).isFile();
  } catch {
    return false;
  }
}

function findExecutable(name, { env = process.env, platform = process.platform } = {}) {
  const fileNames = platform === 'win32' ? [`${name}.exe`, `${name}.cmd`, name] : [name];
  const pathValue = env.PATH || env.Path || '';
  for (const directory of pathValue.split(path.delimiter).filter(Boolean)) {
    for (const fileName of fileNames) {
      const candidate = path.join(directory, fileName);
      if (isFile(candidate)) return candidate;
    }
  }
  return null;
}

function verifyMediaTools({ env = process.env, platform = process.platform, run = spawnSync } = {}) {
  const resolveTool = (configured, name) => {
    const candidate = configured && isFile(configured) ? configured : findExecutable(name, { env, platform });
    if (!candidate) return { error: `${name} was not found. Install FFmpeg and make sure ${name} is on PATH.` };
    const result = run(candidate, ['-version'], { encoding: 'utf8', timeout: 8000, windowsHide: true });
    if (result.error || result.status !== 0) {
      return { error: `${name} was found at ${candidate} but could not run: ${result.error?.message || result.stderr || `exit ${result.status}`}` };
    }
    return { path: candidate, version: String(result.stdout || '').split(/\r?\n/, 1)[0] };
  };

  const ffmpeg = resolveTool(env.FRAMELAB_FFMPEG_PATH || env.FFMPEG_PATH, 'ffmpeg');
  const ffprobe = resolveTool(env.FRAMELAB_FFPROBE_PATH || env.FFPROBE_PATH, 'ffprobe');
  const errors = [ffmpeg.error, ffprobe.error].filter(Boolean);
  if (errors.length) throw new Error(errors.join('\n'));
  return { ffmpeg, ffprobe };
}

function findPython(projectRoot, { env = process.env, platform = process.platform, run = spawnSync } = {}) {
  const candidates = [
    env.FRAMELAB_PYTHON,
    path.join(projectRoot, '.venv', 'Scripts', 'python.exe'),
    path.join(projectRoot, '.venv', 'bin', 'python'),
    findExecutable(platform === 'win32' ? 'python' : 'python3', { env, platform }),
  ].filter(Boolean);
  for (const candidate of [...new Set(candidates)]) {
    if (!isFile(candidate)) continue;
    const result = run(candidate, ['-c', 'import fastapi, uvicorn'], {
      encoding: 'utf8',
      timeout: 10000,
      windowsHide: true,
      cwd: path.join(projectRoot, 'backend'),
    });
    if (!result.error && result.status === 0) return candidate;
  }
  throw new Error('FrameLab could not find a working Python environment with FastAPI and Uvicorn. Set FRAMELAB_PYTHON or install the backend requirements into .venv.');
}

async function findAvailablePort(host = '127.0.0.1') {
  const server = net.createServer();
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, host, resolve);
  });
  const port = server.address().port;
  await new Promise((resolve, reject) => server.close((error) => error ? reject(error) : resolve()));
  return port;
}

function requestHealth(url, timeoutMs = 1200) {
  return new Promise((resolve, reject) => {
    const request = http.get(url, { headers: { accept: 'application/json' } }, (response) => {
      const chunks = [];
      response.on('data', (chunk) => chunks.push(chunk));
      response.on('error', reject);
      response.on('end', () => {
        const body = Buffer.concat(chunks).toString('utf8');
        let data = null;
        try {
          data = JSON.parse(body);
        } catch {
          // Keep the response body for a useful health diagnostic below.
        }
        resolve({ statusCode: response.statusCode || 0, data, body });
      });
    });
    request.setTimeout(timeoutMs, () => {
      const error = new Error(`Health request timed out after ${timeoutMs} ms.`);
      error.code = 'ETIMEDOUT';
      request.destroy(error);
    });
    request.on('error', reject);
  });
}

async function waitForHealth(baseUrl, {
  timeoutMs = 30000,
  intervalMs = 200,
  requestHealthImpl = requestHealth,
  canContinue = () => true,
} = {}) {
  const deadline = Date.now() + timeoutMs;
  let lastError = 'Health endpoint did not respond.';
  while (Date.now() < deadline) {
    if (!canContinue()) throw new Error('The FrameLab backend process exited before becoming healthy.');
    try {
      const response = await requestHealthImpl(`${baseUrl}/health`, 1200);
      if (response.statusCode === 200 && response.data?.status === 'healthy') {
        return response.data;
      } else {
        lastError = `Backend health endpoint returned HTTP ${response.statusCode}: ${response.body || JSON.stringify(response.data)}.`;
      }
    } catch (error) {
      const code = error.code ? `${error.code}: ` : '';
      const cause = error.cause?.code ? ` (cause ${error.cause.code}: ${error.cause.message})` : '';
      lastError = `${code}${error.message}${cause}`;
    }
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
  throw new Error(`FrameLab backend did not become healthy within ${timeoutMs} ms. ${lastError}`);
}

function ensureMotionWorkspaceLinks(engineRoot, workspaceRoot, symlink = fs.symlinkSync, modulesRoot = null) {
  const engineKit = path.join(engineRoot, 'kit');
  if (!fs.existsSync(engineKit)) return false;
  fs.mkdirSync(workspaceRoot, { recursive: true });
  const links = [['kit', engineKit]];
  const engineTemplates = path.join(engineRoot, 'templates');
  if (fs.existsSync(engineTemplates)) links.push(['templates', engineTemplates]);
  const engineModules = modulesRoot || path.join(engineRoot, 'node_modules');
  if (fs.existsSync(engineModules)) links.push(['node_modules', engineModules]);
  for (const [name, source] of links) {
    const target = path.join(workspaceRoot, name);
    if (fs.existsSync(target)) {
      const actual = fs.realpathSync.native(target);
      const expected = fs.realpathSync.native(source);
      if (actual !== expected) throw new Error(`The desktop Motion Educator path already exists and does not point to the configured engine: ${target}`);
      continue;
    }
    symlink(source, target, 'junction');
  }
  return true;
}

function resolveRuntimePaths({ projectRoot, resourcesPath, packaged = false }) {
  if (packaged && !resourcesPath) throw new Error('Packaged FrameLab requires Electron resourcesPath.');
  return packaged
    ? {
        backendExecutable: path.join(resourcesPath, 'backend', 'FrameLabBackend.exe'),
        frontendDir: path.join(resourcesPath, 'frontend'),
        motionEngineDir: path.join(resourcesPath, 'motion-educator'),
        motionModulesDir: path.join(resourcesPath, 'motion-modules'),
        playwrightBrowsersDir: path.join(resourcesPath, 'playwright-browsers'),
      }
    : {
        backendExecutable: null,
        frontendDir: projectRoot,
        motionEngineDir: path.join(projectRoot, 'workspace', 'motion-educator'),
        motionModulesDir: null,
        playwrightBrowsersDir: null,
      };
}

async function startBackend({
  projectRoot,
  backendDir,
  userDataPath,
  resourcesPath = null,
  packaged = false,
  nodeExecutable = null,
  spawnImpl = spawn,
  env = process.env,
  run = spawnSync,
} = {}) {
  const mediaTools = verifyMediaTools({ env, run });
  const runtimePaths = resolveRuntimePaths({ projectRoot, resourcesPath, packaged });
  const backendExecutable = runtimePaths.backendExecutable;
  if (packaged && !isFile(backendExecutable)) {
    throw new Error(`The packaged FrameLab backend is missing: ${backendExecutable}`);
  }
  const pythonPath = packaged ? backendExecutable : findPython(projectRoot, { env, run });
  const port = await findAvailablePort();
  const baseUrl = `http://127.0.0.1:${port}`;
  const dataDir = path.join(userDataPath, 'data');
  const frontendDir = runtimePaths.frontendDir;
  const motionEngineDir = env.FRAMELAB_MOTION_ENGINE_DIR || runtimePaths.motionEngineDir;
  const motionModulesDir = env.FRAMELAB_MOTION_MODULES_DIR || runtimePaths.motionModulesDir;
  const motionWorkspaceDir = path.join(dataDir, 'motion-workspace');
  const shutdownToken = crypto.randomBytes(32).toString('hex');
  fs.mkdirSync(dataDir, { recursive: true });

  try {
    ensureMotionWorkspaceLinks(motionEngineDir, motionWorkspaceDir, fs.symlinkSync, motionModulesDir);
  } catch (error) {
    throw new Error(`Could not prepare the desktop Motion Educator workspace under user data: ${error.message}`);
  }

  const executableDirs = [
    path.dirname(mediaTools.ffmpeg.path),
    path.dirname(mediaTools.ffprobe.path),
    findExecutable('node', { env }) && path.dirname(findExecutable('node', { env })),
  ].filter(Boolean);
  const backendEnv = {
    ...env,
    PATH: [...new Set([...executableDirs, env.PATH || env.Path || ''].filter(Boolean))].join(path.delimiter),
    FRAMELAB_DATA_DIR: dataDir,
    FRAMELAB_FRONTEND_DIR: frontendDir,
    FRAMELAB_MOTION_ENGINE_DIR: motionEngineDir,
    FRAMELAB_MOTION_MODULES_DIR: motionModulesDir || '',
    FRAMELAB_MOTION_WORKSPACE_DIR: motionWorkspaceDir,
    FRAMELAB_FFMPEG_PATH: mediaTools.ffmpeg.path,
    FRAMELAB_FFPROBE_PATH: mediaTools.ffprobe.path,
    FRAMELAB_TAMIL_FONT_PATH: packaged ? path.join(resourcesPath, 'fonts', 'NotoSansTamil-Regular.ttf') : (env.FRAMELAB_TAMIL_FONT_PATH || ''),
    FRAMELAB_FONT_DIR: packaged ? path.join(resourcesPath, 'fonts') : (env.FRAMELAB_FONT_DIR || ''),
    FRAMELAB_NODE_PATH: packaged ? (nodeExecutable || '') : (findExecutable('node', { env }) || ''),
    ELECTRON_RUN_AS_NODE: packaged ? '1' : (env.ELECTRON_RUN_AS_NODE || ''),
    NODE_PATH: packaged ? motionModulesDir : (env.NODE_PATH || ''),
    PLAYWRIGHT_BROWSERS_PATH: packaged
      ? runtimePaths.playwrightBrowsersDir
      : (env.PLAYWRIGHT_BROWSERS_PATH || ''),
    PYTHONUNBUFFERED: '1',
    PYTHONUTF8: '1',
    FRAMELAB_SHUTDOWN_TOKEN: shutdownToken,
  };
  const args = packaged
    ? ['--host', '127.0.0.1', '--port', String(port)]
    : [path.join(backendDir, 'desktop_entry.py'), '--host', '127.0.0.1', '--port', String(port)];
  const child = spawnImpl(pythonPath, args, {
    cwd: packaged ? userDataPath : backendDir,
    env: backendEnv,
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let output = '';
  let startupError = null;
  const record = (chunk) => { output = `${output}${chunk}`.slice(-16000); };
  child.stdout?.on('data', (chunk) => {
    record(chunk);
    process.stdout.write(`[FrameLab backend] ${chunk}`);
  });
  child.stderr?.on('data', (chunk) => {
    record(chunk);
    process.stderr.write(`[FrameLab backend] ${chunk}`);
  });
  child.on('error', (error) => { startupError = error; });
  child.on('exit', (code, signal) => {
    if (code !== 0 && code !== null) startupError = new Error(`Uvicorn exited with code ${code}.`);
    else if (signal) startupError = new Error(`Uvicorn exited on ${signal}.`);
  });

  process.stdout.write(`[FrameLab backend] Waiting for GET ${baseUrl}/health (Python PID ${child.pid || 'pending'}).\n`);
  try {
    const health = await waitForHealth(baseUrl, {
      canContinue: () => !startupError && child.exitCode === null && child.signalCode === null,
    });
    process.stdout.write(`[FrameLab backend] Health check passed: GET ${baseUrl}/health returned HTTP 200 (${health.status}).\n`);
  } catch (error) {
    await stopBackend(child);
    const detail = startupError?.message || error.message;
    throw new Error(`${detail}${output.trim() ? `\n\nBackend output:\n${output.trim()}` : ''}`);
  }
  return { child, baseUrl, port, shutdownToken, dataDir, motionWorkspaceDir, mediaTools, pythonPath };
}

async function waitForChildExit(child, timeoutMs) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return true;
  return new Promise((resolve) => {
    let settled = false;
    const finish = (exited) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      child.removeListener?.('exit', onExit);
      resolve(exited);
    };
    const onExit = () => finish(true);
    const timer = setTimeout(() => finish(false), timeoutMs);
    child.once('exit', onExit);
    if (child.exitCode !== null || child.signalCode !== null) finish(true);
  });
}

function requestBackendShutdown(baseUrl, token, request = http.request) {
  return new Promise((resolve, reject) => {
    const target = new URL('/desktop/shutdown', baseUrl);
    const req = request(target, {
      method: 'POST',
      headers: { 'x-framelab-shutdown-token': token, connection: 'close' },
      timeout: 1500,
    }, (res) => {
      res.resume();
      res.once('end', () => (res.statusCode === 200 ? resolve(true) : reject(new Error(`HTTP ${res.statusCode}`))));
    });
    req.once('timeout', () => req.destroy(new Error('Shutdown request timed out.')));
    req.once('error', reject);
    req.end();
  });
}

async function stopBackend(backend, { platform = process.platform, run = spawnSync, shutdownRequest = requestBackendShutdown } = {}) {
  const child = backend?.child || backend;
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  if (backend?.baseUrl && backend?.shutdownToken) {
    try {
      await shutdownRequest(backend.baseUrl, backend.shutdownToken);
      if (await waitForChildExit(child, 8000)) return;
    } catch (error) {
      process.stderr.write(`[FrameLab backend] Graceful shutdown request failed: ${error.message}\n`);
    }
  }
  if (platform === 'win32' && child.pid) {
    run('taskkill.exe', ['/PID', String(child.pid), '/T', '/F'], { encoding: 'utf8', timeout: 5000, windowsHide: true });
  } else {
    child.kill('SIGKILL');
  }
  await waitForChildExit(child, 3000);
}

module.exports = {
  findExecutable,
  verifyMediaTools,
  findPython,
  findAvailablePort,
  waitForHealth,
  ensureMotionWorkspaceLinks,
  resolveRuntimePaths,
  requestHealth,
  requestBackendShutdown,
  startBackend,
  stopBackend,
};
