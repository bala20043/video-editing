/**
 * Controlled Remotion CLI render entry point for FrameLab Phase 7.
 * Outputs alpha-preserving WebM (VP8/VP9 yuva420p) or QuickTime ProRes 4444 (yuva444p10le).
 * Invoked exclusively by Python `app/engines/overlays/remotion_runner.py`.
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { spawn } from "node:child_process";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const remotionRoot = path.resolve(__dirname, "..", "..");

const args = process.argv.slice(2);
const configIdx = args.indexOf("--config");
const outIdx = args.indexOf("--output");
const codecIdx = args.indexOf("--codec");

if (configIdx === -1 || outIdx === -1 || !args[configIdx + 1] || !args[outIdx + 1]) {
  console.error("Usage: node render_cli.mjs --config <props.json> --output <out.webm|mov> [--codec vp8|vp9|prores]");
  process.exit(2);
}

const configPath = path.resolve(args[configIdx + 1]);
const outputPath = path.resolve(args[outIdx + 1]);
const codec = (codecIdx !== -1 && args[codecIdx + 1]) ? args[codecIdx + 1] : "vp8";

if (!fs.existsSync(configPath)) {
  console.error(`Config JSON not found: ${configPath}`);
  process.exit(2);
}

fs.mkdirSync(path.dirname(outputPath), { recursive: true });

const remotionCliJs = path.join(remotionRoot, "node_modules", "@remotion", "cli", "remotion-cli.js");
const entryFile = path.join(remotionRoot, "src", "index.ts");
const remotionArgs = [
  remotionCliJs,
  "render",
  entryFile,
  "OverlayComposition",
  outputPath,
  `--props=${configPath}`,
  `--codec=${codec}`,
  "--pixel-format=yuva420p",
  "--image-format=png",
  "--concurrency=1",
  "--log=error",
];

const child = spawn(process.execPath, remotionArgs, {
  cwd: remotionRoot,
  stdio: "inherit",
  shell: false,
});

child.on("exit", (code) => {
  process.exit(code ?? 1);
});

process.on("SIGTERM", () => {
  child.kill("SIGTERM");
});
