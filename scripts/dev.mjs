/**
 * One-command local dev runner.
 *
 *   npm run dev
 *
 * - Ensures backend/.venv and frontend/node_modules exist (runs uv sync / npm
 *   install automatically when missing).
 * - Starts FastAPI on 127.0.0.1:8000 and Vite on 127.0.0.1:5173.
 * - Prefixes both logs and tears both process trees down on Ctrl+C or on the
 *   first unexpected child exit.
 *
 * No third-party dependency is required.
 */
import { spawn, spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const backendDir = path.join(rootDir, "backend");
const frontendDir = path.join(rootDir, "frontend");
const isWindows = process.platform === "win32";
const useColor = Boolean(process.stdout.isTTY);

const colors = {
  reset: useColor ? "\x1b[0m" : "",
  backend: useColor ? "\x1b[36m" : "",
  frontend: useColor ? "\x1b[35m" : "",
  setup: useColor ? "\x1b[33m" : "",
};

let backend = null;
let frontend = null;
let shuttingDown = false;

function log(label, message, color = "") {
  process.stdout.write(`${color}[${label}]${colors.reset} ${message}\n`);
}

function commandLine(command, args) {
  // Passing an assembled command string to a shell avoids Node's "args with
  // shell: true" deprecation and also resolves npm.cmd on Windows.
  return [command, ...args]
    .map((part) => (/[\s"]/.test(part) ? `"${part.replace(/"/g, '\\"')}"` : part))
    .join(" ");
}

function runSync(label, command, args, cwd) {
  log(label, `${command} ${args.join(" ")}`);
  const result = spawnSync(commandLine(command, args), {
    cwd,
    stdio: "inherit",
    shell: true,
  });
  if (result.status !== 0) {
    console.error(
      `${colors.setup}[${label}]${colors.reset} 执行失败（退出码 ${
        result.status ?? "unknown"
      }）。`,
    );
    process.exit(result.status ?? 1);
  }
}

function pipeWithPrefix(stream, label, color) {
  let buffer = "";
  stream.setEncoding("utf8");
  stream.on("data", (chunk) => {
    buffer += chunk;
    let newline = buffer.indexOf("\n");
    while (newline !== -1) {
      const line = buffer.slice(0, newline).replace(/\r$/, "");
      buffer = buffer.slice(newline + 1);
      log(label, line, color);
      newline = buffer.indexOf("\n");
    }
  });
  stream.on("end", () => {
    if (buffer) log(label, buffer, color);
  });
}

function stopTree(child) {
  if (!child || !child.pid) return;
  if (isWindows) {
    spawnSync(
      "taskkill",
      ["/pid", String(child.pid), "/T", "/F"],
      { stdio: "ignore" },
    );
    return;
  }
  try {
    process.kill(-child.pid, "SIGTERM");
  } catch {
    try {
      child.kill("SIGTERM");
    } catch {
      // Process already gone.
    }
  }
}

function shutdown(code = 0) {
  if (shuttingDown) return;
  shuttingDown = true;
  process.stdout.write("\n");
  log("dev", "正在停止前后端…");
  stopTree(backend);
  stopTree(frontend);
  setTimeout(() => process.exit(code), 250);
}

function startChild(label, command, args, cwd, color) {
  const child = spawn(commandLine(command, args), {
    cwd,
    shell: true,
    detached: !isWindows,
    stdio: ["ignore", "pipe", "pipe"],
    env: process.env,
  });
  pipeWithPrefix(child.stdout, label, color);
  pipeWithPrefix(child.stderr, label, color);
  child.on("error", (error) => {
    console.error(`${color}[${label}]${colors.reset} 启动失败：${error.message}`);
    shutdown(1);
  });
  child.on("exit", (code, signal) => {
    if (shuttingDown) return;
    console.error(
      `${color}[${label}]${colors.reset} 已退出（${
        code ?? signal ?? "unknown"
      }）。`,
    );
    shutdown(code ?? 1);
  });
  return child;
}

function ensureCommand(name, versionArgs) {
  const result = spawnSync(commandLine(name, versionArgs), {
    shell: true,
    encoding: "utf8",
    stdio: ["ignore", "pipe", "pipe"],
  });
  if (result.status !== 0) {
    console.error(
      `${colors.setup}[setup]${colors.reset} 未找到 ${name}，请先安装并加入 PATH。`,
    );
    process.exit(1);
  }
}

function main() {
  if (!existsSync(path.join(backendDir, "pyproject.toml"))) {
    console.error("[setup] 未找到 backend/pyproject.toml。");
    process.exit(1);
  }
  if (!existsSync(path.join(frontendDir, "package.json"))) {
    console.error("[setup] 未找到 frontend/package.json。");
    process.exit(1);
  }

  ensureCommand("uv", ["--version"]);
  ensureCommand("npm", ["--version"]);

  if (!existsSync(path.join(backendDir, ".venv"))) {
    log("setup", "首次运行：安装后端依赖…", colors.setup);
    runSync("setup", "uv", ["sync", "--dev"], backendDir);
  }
  if (!existsSync(path.join(frontendDir, "node_modules"))) {
    log("setup", "首次运行：安装前端依赖…", colors.setup);
    runSync("setup", "npm", ["install"], frontendDir);
  }

  console.log("");
  console.log("  TechAtlas 本地开发环境");
  console.log("  前端: http://127.0.0.1:5173");
  console.log("  后端: http://127.0.0.1:8000");
  console.log("  API 文档: http://127.0.0.1:8000/docs");
  console.log("  按 Ctrl+C 同时停止前后端");
  console.log("");

  backend = startChild(
    "backend",
    "uv",
    [
      "run",
      "uvicorn",
      "app.main:app",
      "--host",
      "127.0.0.1",
      "--port",
      "8000",
      "--reload",
    ],
    backendDir,
    colors.backend,
  );
  frontend = startChild(
    "frontend",
    "npm",
    ["run", "dev"],
    frontendDir,
    colors.frontend,
  );
}

process.on("SIGINT", () => shutdown(0));
process.on("SIGTERM", () => shutdown(0));
process.on("exit", () => {
  stopTree(backend);
  stopTree(frontend);
});

main();
