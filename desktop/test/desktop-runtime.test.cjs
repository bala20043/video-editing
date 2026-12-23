'use strict';

const assert = require('node:assert/strict');
const { EventEmitter } = require('node:events');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const test = require('node:test');

const {
  findAvailablePort,
  waitForHealth,
  ensureMotionWorkspaceLinks,
  verifyMediaTools,
  stopBackend,
} = require('../backend-lifecycle.cjs');
const { browserWindowOptions, isTrustedNavigation, CONTENT_SECURITY_POLICY } = require('../security.cjs');

test('Electron BrowserWindow uses isolated, sandboxed renderer settings', () => {
  const options = browserWindowOptions('C:/FrameLab/preload.cjs');
  assert.equal(options.webPreferences.nodeIntegration, false);
  assert.equal(options.webPreferences.contextIsolation, true);
  assert.equal(options.webPreferences.sandbox, true);
  assert.equal(options.webPreferences.webSecurity, true);
  assert.match(CONTENT_SECURITY_POLICY, /script-src 'self'/);
});

test('navigation is limited to the backend origin', () => {
  assert.equal(isTrustedNavigation('http://127.0.0.1:45123/projects', 'http://127.0.0.1:45123'), true);
  assert.equal(isTrustedNavigation('https://example.com/', 'http://127.0.0.1:45123'), false);
  assert.equal(isTrustedNavigation('file:///C:/temp/page.html', 'http://127.0.0.1:45123'), false);
  assert.equal(isTrustedNavigation('javascript:alert(1)', 'http://127.0.0.1:45123'), false);
});

test('an available loopback port can be allocated and rebound', async () => {
  const port = await findAvailablePort();
  const server = http.createServer();
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(port, '127.0.0.1', resolve);
  });
  await new Promise((resolve) => server.close(resolve));
});

test('health polling accepts a healthy backend response', async (t) => {
  const server = http.createServer((_request, response) => {
    response.writeHead(200, { 'content-type': 'application/json' });
    response.end(JSON.stringify({ status: 'healthy', service: 'AI Video Editor API' }));
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const address = server.address();
  const status = await waitForHealth(`http://127.0.0.1:${address.port}`, { timeoutMs: 1000, intervalMs: 10 });
  assert.equal(status.status, 'healthy');
});

test('health polling fails promptly when the backend process exits', async () => {
  await assert.rejects(
    waitForHealth('http://127.0.0.1:1', { timeoutMs: 1000, canContinue: () => false }),
    /process exited/,
  );
});

test('health polling reports loopback socket errors instead of a generic fetch failure', async () => {
  await assert.rejects(
    waitForHealth('http://127.0.0.1:1', { timeoutMs: 25, intervalMs: 5 }),
    /ECONNREFUSED/,
  );
});

test('health polling reports an unhealthy HTTP response body', async (t) => {
  const server = http.createServer((_request, response) => {
    response.writeHead(503, { 'content-type': 'application/json' });
    response.end(JSON.stringify({ detail: 'starting' }));
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const address = server.address();
  await assert.rejects(
    waitForHealth(`http://127.0.0.1:${address.port}`, { timeoutMs: 25, intervalMs: 5 }),
    /HTTP 503.*starting/,
  );
});

test('FFmpeg and FFprobe are both checked before desktop startup', (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'framelab-media-tools-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  fs.writeFileSync(path.join(root, 'ffmpeg.exe'), 'test');
  fs.writeFileSync(path.join(root, 'ffprobe.exe'), 'test');
  const tools = verifyMediaTools({
    env: { PATH: root },
    platform: 'win32',
    run: (_file, args) => ({ status: args[0] === '-version' ? 0 : 1, stdout: 'ffmpeg version test\n' }),
  });
  assert.equal(path.basename(tools.ffmpeg.path), 'ffmpeg.exe');
  assert.equal(path.basename(tools.ffprobe.path), 'ffprobe.exe');
  assert.throws(() => verifyMediaTools({ env: { PATH: '' }, platform: 'win32', run: () => ({ status: 0 }) }), /ffmpeg was not found/);
});

test('Motion Educator workspace junctions point to the existing kit and dependency tree', (t) => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'framelab-motion-link-'));
  t.after(() => fs.rmSync(root, { recursive: true, force: true }));
  const engine = path.join(root, 'engine');
  const dataWorkspace = path.join(root, 'user-data', 'motion-workspace');
  fs.mkdirSync(path.join(engine, 'kit'), { recursive: true });
  fs.mkdirSync(path.join(engine, 'node_modules', 'gsap'), { recursive: true });
  fs.writeFileSync(path.join(engine, 'kit', 'engine.js'), '');
  assert.equal(ensureMotionWorkspaceLinks(engine, dataWorkspace), true);
  assert.equal(fs.realpathSync.native(path.join(dataWorkspace, 'kit')), fs.realpathSync.native(path.join(engine, 'kit')));
  assert.equal(fs.realpathSync.native(path.join(dataWorkspace, 'node_modules')), fs.realpathSync.native(path.join(engine, 'node_modules')));
  assert.equal(ensureMotionWorkspaceLinks(engine, dataWorkspace), true, 'existing correct junctions should be reusable');
});

test('backend shutdown requests process termination', async () => {
  const child = new EventEmitter();
  child.exitCode = null;
  child.signalCode = null;
  child.kill = (signal) => {
    child.signalCode = signal;
    child.emit('close', null, signal);
    return true;
  };
  await stopBackend(child);
  assert.equal(child.signalCode, 'SIGTERM');
});
