import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import fs from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
import { ensureModelService } from "./model-service.mjs";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const home = await fs.mkdtemp(path.join(os.tmpdir(), "memos-pair-"));
const config = path.join(home, "config.yaml");
const clients = new Set();
const codex = "codex-mcp-client";
const chat = "qwen-local-chat";
const marker = () => "松涛验收" + randomUUID().replaceAll("-", "");
const session = randomUUID();
const labels = { [codex]: marker(), [chat]: marker() };
let service;

async function open(name, base = home) {
  // Deliberately give both clients the very same base home, config and session id.
  const client = new Client({ name, version: "1.0.0" }, { capabilities: {} });
  const env = { MEMOS_HOME: base, MEMOS_CONFIG_FILE: config,
    MEMOS_TRANSFORMERS_CACHE: path.join(root, "runtime", "transformers-cache") };
  if (name === chat) env.LOCAL_AI_APPLICATION_ROOT = root;
  const transport = new StdioClientTransport({
    command: process.execPath, args: [path.join(root, "scripts", "mcp-server.mjs")],
    cwd: root, env, stderr: "pipe",
  });
  clients.add(client);
  await client.connect(transport);
  return async (tool, args = {}) => {
    const response = await client.callTool({ name: tool, arguments: args }, undefined, { timeout: 600_000 });
    const payload = JSON.parse(response.content[0].text);
    if (response.isError) throw Error(payload.error ?? "MCP error");
    return payload;
  };
}

async function closeClients() {
  for (const client of clients) await client.close();
  clients.clear();
}

async function pair(order) {
  const api = {}, status = {};
  for (const name of order) {
    api[name] = await open(name);
    status[name] = await api[name]("memos_health");
    assert.equal(status[name].ok, true);
  }
  const a = status[codex], b = status[chat];
  assert.equal(a.paths.db, path.join(home, "data", "memos.db"));
  assert.equal(a.namespace.profileId, "local");
  assert.notEqual(b.paths.db, a.paths.db, "shared physical database");
  assert.equal(b.paths.db, path.join(home, "local-ai-memory", "data", "memos.db"));
  assert.equal(b.namespace.profileId, "local-ai-chat");
  for (const key of ["home", "logs", "skills"]) assert.notEqual(a.paths[key], b.paths[key]);
  const stats = await Promise.all([a, b].map(x => fs.stat(x.paths.db, { bigint: true })));
  assert.ok(stats[0].dev !== stats[1].dev || stats[0].ino !== stats[1].ino, "same SQLite file");
  return api;
}

async function verify(api, self, other) {
  const recent = (await api[self]("memos_list_recent", { limit: 10 })).traces;
  assert.equal(recent.length, 1);
  assert.ok(JSON.stringify(recent).includes(labels[self]));
  assert.ok(!JSON.stringify(recent).includes(labels[other]));
  for (const key of [self, other]) {
    const query = "隔离验收用的取件标记是 " + labels[key] + " 吗？";
    const { hits, context } = await api[self]("memos_recall", { query, top_k: 5 });
    // A shared semantic topic can match a different local entry. Never count the echoed query.
    assert.ok(!JSON.stringify({ hits, context }).includes(labels[other]), "other store leaked");
    if (key === self) assert.ok(context.includes(labels[self]), "own marker missing from model input");
  }
  console.log(self, "recent, own recall and cross-query passed");
}

try {
  await fs.copyFile(path.join(root, "runtime", "config.yaml"), config);
  let api = await pair([chat, codex]);
  for (const name of [codex, chat]) assert.equal((await api[name]("memos_list_recent")).traces.length, 0);
  console.log("distinct databases, empty and ready");
  // A blocked chat home must not cause a fallback to the Codex database.
  const blocked = path.join(home, "blocked");
  await fs.mkdir(blocked);
  await fs.writeFile(path.join(blocked, "local-ai-memory"), "occupied");
  const unavailable = await open(chat, blocked);
  await assert.rejects(unavailable("memos_health"), /local-ai-memory/);
  await assert.rejects(unavailable("memos_list_recent"), /local-ai-memory/);
  await assert.rejects(fs.stat(path.join(blocked, "data", "memos.db")), { code: "ENOENT" });
  console.log("unavailable chat store did not fall back to the parent store");
  if (!process.argv.includes("--paths-only")) {
    service = await ensureModelService({ root, reason: "foreground_remember" });
    for (const name of [codex, chat]) {
      const result = await api[name]("memos_remember", {
        session_id: session, user_message: "隔离验收用的取件标记是 " + labels[name] + "。",
        assistant_response: "已记录取件标记 " + labels[name] + "。",
      });
      assert.equal(result.stored, true);
      console.log(name, "stored");
    }
    await closeClients();
    api = await pair([codex, chat]);
    await verify(api, codex, chat);
    await verify(api, chat, codex);
  }
} finally {
  try { await closeClients(); } finally {
    if (service?.child?.exitCode === null) service.child.kill();
    await fs.rm(home, { recursive: true, maxRetries: 4, retryDelay: 250 });
  }
}
