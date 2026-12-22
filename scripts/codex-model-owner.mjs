import { execFile, fork } from "node:child_process";
import { once } from "node:events";
import fs from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { setTimeout as delay } from "node:timers/promises";
import { appendLifecycleEvent, ensureModelService, spawnModelProcess } from "./model-service.mjs";

const exec = promisify(execFile);
const script = fileURLToPath(import.meta.url);
const idleMs = 5 * 60 * 1000;

// A write owns one IPC connection until closeEpisode finishes. If its MCP client
// disappears first, the independent owner still has the original OS process handle.
export function acquireCodexModel(root) {
  return new Promise((resolve, reject) => {
    const owner = fork(script, [root], {
      detached: true, windowsHide: true, stdio: ["ignore", "ignore", "ignore", "ipc"],
    });
    owner.once("error", reject);
    owner.once("exit", () => reject(new Error("MemOS model owner exited before startup")));
    owner.once("message", ({ config, error, code }) => {
      if (error) return reject(Object.assign(new Error(error), { code }));
      owner.unref();
      resolve({ config, release: () => { if (owner.connected) owner.disconnect(); } });
    });
  });
}

export function slotsIdle(payload, count) {
  const slots = Array.isArray(payload) ? payload : payload?.slots;
  return Array.isArray(slots) && slots.length === count && slots.every(slot =>
    (slot?.is_processing === false || slot?.processing === false)
    && slot.is_processing !== true && slot.processing !== true);
}

// WinUI can log reuse with a null PID. Once it adopts this listener, its own
// stop/keep choice applies even after the user closes the window.
export function usageSince(events, service, since) {
  const writers = new Set();
  let started = false, lastUsed = since;
  for (const e of events) {
    const time = Date.parse(e.timestamp);
    if (time < service.launchedAt || e.port !== service.config.port || e.result === "failed") continue;
    if (e.client === "qwen-local" && ["start", "reuse"].includes(e.action)) return "handoff";
    if (e.pid !== service.pid) continue;
    if (e.action === "start") started = true;
    if (e.action === "reuse") writers.add(e.client_pid);
    if (e.action === "release") {
      writers.delete(e.client_pid);
      lastUsed = Math.max(lastUsed, time);
    }
  }
  if (!started || writers.size) return "wait";
  return lastUsed;
}

async function inspect(root, service, since) {
  const { pid, config } = service;
  const address = [config.bind_host === "::1" ? "[::1]" : config.bind_host, config.port].join(":");
  const get = async route => {
    const response = await fetch("http://" + address + route, {
      headers: { Connection: "close" }, redirect: "error", signal: AbortSignal.timeout(1500),
    });
    if (!response.ok) throw new Error("status unavailable");
    return response.json();
  };
  const [models, slots] = await Promise.all([get("/v1/models"), get("/slots")]);
  if (!models.data?.some(m => m.id === config.model_alias)
      || !slotsIdle(slots, config.parallel_slots)) return "wait";

  const opts = { windowsHide: true, timeout: 4000 };
  const { stdout } = await exec("netstat.exe", ["-ano", "-p", "tcp"], opts);
  const sockets = stdout.split(/\r?\n/).map(line => line.trim().split(/\s+/))
    .filter(parts => parts[1] === address && Number(parts.at(-1)) === pid);
  if (sockets.length !== 1 || sockets[0][3] !== "LISTENING") return "wait";

  const log = await fs.readFile(path.join(root, "runtime", "logs", "model-service-lifecycle.jsonl"), "utf8");
  const status = usageSince(log.trim().split(/\r?\n/).map(JSON.parse), service, since);
  if (status === "handoff") return status;
  // Cover the gap between a new desktop request's health check and its reuse log.
  // Private model profiles on another port do not share the desktop listener.
  const shared = await fs.readFile(path.join(root, "runtime", "model-service.json"), "utf8")
    .then(JSON.parse, err => { if (err.code !== "ENOENT") throw err; });
  if (shared?.port === config.port) {
    const apps = await exec("tasklist.exe", ["/FI", "IMAGENAME eq QwenLocalChat*", "/FO", "CSV", "/NH"], opts);
    if (/QwenLocalChat[^"]*\.exe/i.test(apps.stdout)) return "wait";
  }
  return status;
}

async function run(root) {
  const released = once(process, "disconnect");
  let child;
  let service;
  try {
    service = await ensureModelService({
      root, reason: "foreground_remember",
      dependencies: { spawnModel: async config => child = await spawnModelProcess(config, root, { detached: true }) },
    });
  } catch (error) {
    if (child?.exitCode === null) child.kill();
    if (process.connected) process.send({ error: error.message, code: error.code }, () => process.disconnect());
    return;
  }
  if (process.connected) process.send({ config: service.config }, () => {});
  await released;
  const log = (action, reason, result = "success") =>
    appendLifecycleEvent({ root, ...service, action, reason, result }).catch(() => {});
  if (service.reused) return log("release", "foreground_remember");

  const signal = new AbortController();
  child.once("exit", () => signal.abort());
  let since = Date.now(), wait = idleMs;
  while (child.exitCode === null && !child.signalCode) {
    await delay(wait, undefined, { signal: signal.signal }).catch(() => {});
    if (signal.signal.aborted) return;
    const state = await inspect(root, service, since).catch(() => "wait");
    if (child.exitCode !== null || child.signalCode) return;
    if (state === "handoff") {
      child.unref();
      return log("handoff", "local_ai_reuse");
    }
    if (state === "wait") {
      since = Date.now();
      wait = idleMs;
    } else if (state > since) {
      since = state;
      wait = Math.max(1, since + idleMs - Date.now());
    } else if (child.kill()) {
      await once(child, "exit");
      return log("stop", "idle_timeout");
    } else {
      await log("stop", "idle_timeout", "failed");
      wait = idleMs;
    }
  }
}

if (process.send && process.argv[1] === script) await run(process.argv[2]);
