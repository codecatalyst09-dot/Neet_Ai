// Starts the API and the web app together: node scripts/dev.mjs
import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { parseEnv } from "node:util";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const api = join(root, "apps/api"), web = join(root, "apps/web");
const python = [join(api, ".venv/Scripts/python.exe"), join(api, ".venv/bin/python")].find(existsSync);
if (!python || !existsSync(join(web, "node_modules"))) {
  console.error("Install first:\n  cd apps/api && uv sync && uv run python -m app.cli seed\n  cd apps/web && npm ci");
  process.exit(1);
}
const env = { ...process.env, PYTHONUTF8: "1", HF_HUB_DISABLE_SYMLINKS_WARNING: "1" };
// Of the settings file, the website gets only what signing in needs. The API reads the file itself.
const file = existsSync(join(root, ".env")) ? parseEnv(readFileSync(join(root, ".env"), "utf8")) : {};
const forWeb = { NEON_AUTH_BASE_URL: env.NEON_AUTH_BASE_URL ?? file.NEON_AUTH_BASE_URL ?? "", JWT_SECRET: env.JWT_SECRET || file.JWT_SECRET || randomBytes(32).toString("hex") };
const run = (cmd, args, cwd, more = {}) => spawn(cmd, args, { cwd, env: { ...env, ...more }, stdio: "inherit" });
// The database first gets any change the new code needs. Without one this only takes a moment.
const upgrade = spawnSync(python, ["-m", "app.cli", "migrate"], { cwd: api, env, stdio: "inherit" });
if (upgrade.status !== 0) process.exit(upgrade.status ?? 1);
const kids = [
  run(python, ["-m", "uvicorn", "app.main:app", "--port", "8000"], api),
  run(process.execPath, [join(web, "node_modules/next/dist/bin/next"), "dev", "--hostname", "localhost", "--port", process.env.PORT ?? "3000"], web, forWeb),
];
let stopping = false;
const stop = (code) => { if (stopping) return; stopping = true; kids.forEach((k) => k.kill()); process.exitCode = code ?? 0; };
kids.forEach((k) => k.on("exit", (code) => stop(code ?? 1)));
process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));
