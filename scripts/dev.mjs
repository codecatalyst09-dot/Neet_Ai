// Starts the API and the web app together: node scripts/dev.mjs
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const api = join(root, "apps/api"), web = join(root, "apps/web");
const python = [join(api, ".venv/Scripts/python.exe"), join(api, ".venv/bin/python")].find(existsSync);
if (!python || !existsSync(join(web, "node_modules"))) {
  console.error("Install first:\n  cd apps/api && uv sync && uv run python -m app.cli seed\n  cd apps/web && npm ci");
  process.exit(1);
}
const env = { ...process.env, PYTHONUTF8: "1", HF_HUB_DISABLE_SYMLINKS_WARNING: "1" };
const run = (cmd, args, cwd) => spawn(cmd, args, { cwd, env, stdio: "inherit" });
const kids = [
  run(python, ["-m", "uvicorn", "app.main:app", "--port", "8000"], api),
  run(process.execPath, [join(web, "node_modules/next/dist/bin/next"), "dev", "--hostname", "localhost", "--port", process.env.PORT ?? "3000"], web),
];
let stopping = false;
const stop = (code) => { if (stopping) return; stopping = true; kids.forEach((k) => k.kill()); process.exitCode = code ?? 0; };
kids.forEach((k) => k.on("exit", (code) => stop(code ?? 1)));
process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));
