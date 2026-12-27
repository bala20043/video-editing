const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");

const { resolveBackendCommand } = require("../backend-lifecycle.cjs");

test("resolveBackendCommand handles development repo layout with spaces", () => {
  const repoRoot = "C:\\Users\\demo\\vs coding project\\editing";
  const res = resolveBackendCommand({ repoRoot, resourcesPath: "", isPackaged: false });
  assert.equal(res.cwd, repoRoot);
  assert.ok(res.args[0].endsWith("desktop_entry.py"));
});

test("resolveBackendCommand falls back cleanly when packaged exe absent", () => {
  const res = resolveBackendCommand({
    repoRoot: "C:\\ignored",
    resourcesPath: "C:\\Program Files\\FrameLab\\resources",
    isPackaged: true,
  });
  assert.equal(res.cmd, "python");
  assert.ok(res.args[0].includes("desktop_entry.py"));
});

test("main.cjs enforces Electron security settings", () => {
  const src = fs.readFileSync(path.join(__dirname, "..", "main.cjs"), "utf8");
  assert.match(src, /contextIsolation:\s*true/);
  assert.match(src, /nodeIntegration:\s*false/);
  assert.match(src, /sandbox:\s*true/);
  assert.match(src, /requestSingleInstanceLock\(\)/);
});

test("electron-builder.yml preserves user AppData on uninstall", () => {
  const yml = fs.readFileSync(path.join(__dirname, "..", "electron-builder.yml"), "utf8");
  assert.match(yml, /deleteAppDataOnUninstall:\s*false/);
  assert.match(yml, /allowToChangeInstallationDirectory:\s*true/);
  assert.match(yml, /createDesktopShortcut:\s*true/);
  assert.match(yml, /createStartMenuShortcut:\s*true/);
});

