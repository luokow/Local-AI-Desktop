import fs from "node:fs";
import fsp from "node:fs/promises";
import path from "node:path";
import { randomUUID } from "node:crypto";
import { fileURLToPath } from "node:url";

import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import {
  CallToolRequestSchema,
  ListToolsRequestSchema,
} from "@modelcontextprotocol/sdk/types.js";
import { bootstrapMemoryCoreFull } from "@memtensor/memos-local-plugin/dist/core/pipeline/index.js";
import { loadConfig } from "@memtensor/memos-local-plugin/dist/core/config/index.js";
import { ensureModelService, loadModelServiceConfig, probeModelService } from "./model-service.mjs";
import { PendingChatMemory } from "./pending-chat-memory.mjs";
import { chatMemoryPacket } from "./chat-memory-context.mjs";
import { acknowledgementOnly, declinesHistoryLookup, evidenceRecords, quotedValue } from "./chat-user-evidence.mjs";
import { findChatHistoryEvidence } from "./chat-history-recall.mjs";
import { searchHistoricalUserTraces } from "./history-trace-search.mjs";

for (const key of ["OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MEMOS_API_KEY"]) {
  delete process.env[key];
}
process.env.HF_HUB_OFFLINE = "1";
process.env.TRANSFORMERS_OFFLINE = "1";

const scriptDir = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(process.env.LOCAL_AI_APPLICATION_ROOT || path.join(scriptDir, ".."));
const runtimeRoot = path.resolve(process.env.MEMOS_HOME || path.join(root, "runtime"));
const configFile = path.resolve(process.env.MEMOS_CONFIG_FILE || path.join(runtimeRoot, "config.yaml"));
const transformersCache = path.resolve(process.env.MEMOS_TRANSFORMERS_CACHE || path.join(root, "runtime", "transformers-cache"));
const codexNamespace = {
  agentKind: "codex",
  profileId: "local",
  profileLabel: "Codex Local",
  workspaceId: "d-codex",
  workspacePath: "D:\\codex",
};
const chatNamespace = {
  agentKind: "local-ai",
  profileId: "local-ai-chat",
  profileLabel: "Local AI",
  workspaceId: "local-ai",
  workspacePath: root,
};

let namespace;
let opening;
let core = null;
let chatOwnedLlama = null;
let runtimeConfig = null;
let activeMemoryDbPath = null;
let activeMemoryRoot = null;
let shuttingDown = false;
const knownSessions = new Map();
const pendingChatMemory = new PendingChatMemory();
const defaultSessionKey = `codex-${randomUUID()}`;

function textResult(value, isError = false) {
  return {
    isError,
    content: [{ type: "text", text: typeof value === "string" ? value : JSON.stringify(value, null, 2) }],
  };
}

async function pathExists(target) {
  try {
    await fsp.access(target, fs.constants.R_OK);
    return true;
  } catch {
    return false;
  }
}

function applyModelEndpoint(config) {
  const host = config.bind_host === "::1" ? "[::1]" : config.bind_host;
  runtimeConfig.llm.endpoint = `http://${host}:${config.port}/v1/chat/completions`;
  runtimeConfig.llm.model = config.model_alias;
  runtimeConfig.llm.fallbackToHost = false;
}

async function ensureChatModel(reason) {
  const result = await ensureModelService({ root, reason, ownerClient: "qwen-local" });
  applyModelEndpoint(result.config);
  if (result.child) chatOwnedLlama = result.child;
}

async function localModelHealth() {
  try {
    const loaded = await loadModelServiceConfig({ root });
    const state = await probeModelService(loaded.config, root);
    const host = loaded.config.bind_host === "::1" ? "[::1]" : loaded.config.bind_host;
    return {
      healthy: state.healthy,
      identity: state.identity,
      endpoint: `http://${host}:${loaded.config.port}`,
      config_ok: true,
      config_sha256: loaded.configSha256,
    };
  } catch (error) {
    return { healthy: false, identity: "unavailable", config_ok: false, error_code: error?.code ?? "config_invalid", message: error instanceof Error ? error.message : String(error) };
  }
}

async function configureOfflineEmbedding() {
  if (!(await pathExists(transformersCache))) {
    throw new Error(`Embedding cache is missing; run scripts/prefetch-embedding.mjs first: ${transformersCache}`);
  }
  const transformers = await import("@huggingface/transformers");
  transformers.env.cacheDir = transformersCache;
  transformers.env.allowLocalModels = true;
  transformers.env.allowRemoteModels = false;
}

async function getSession(requested) {
  const key = requested?.trim() || defaultSessionKey;
  const cached = knownSessions.get(key);
  if (cached) return cached;
  const opened = await core.openSession({
    agent: namespace.agentKind,
    sessionId: key,
    namespace,
    meta: { source: namespace === chatNamespace ? "local-ai-chat" : "codex-mcp", workspace: namespace.workspacePath },
  });
  knownSessions.set(key, opened);
  return opened;
}

async function remember(args) {
  const userMessage = String(args?.user_message ?? "").trim();
  const assistantResponse = String(args?.assistant_response ?? "").trim();
  if (!userMessage || !assistantResponse) throw new Error("user_message and assistant_response are required");
  if (userMessage.length > 12_000 || assistantResponse.length > 24_000) {
    throw new Error("memory payload exceeds the local safety limit");
  }
  // Register synchronously, before model startup or onTurnStart can yield.
  const release = namespace === chatNamespace ? pendingChatMemory.begin() : null;
  if (namespace === chatNamespace) {
    return storeMemory(args, userMessage, assistantResponse, release);
  }
  const { acquireCodexModel } = await import("./codex-model-owner.mjs");
  const lease = await acquireCodexModel(root);
  try {
    applyModelEndpoint(lease.config);
    return await storeMemory(args, userMessage, assistantResponse);
  } finally {
    lease.release();
  }
}

async function storeMemory(args, userMessage, assistantResponse, release) {
  let started, episodeId, stored;
  try {
    if (namespace === chatNamespace) await ensureChatModel("foreground_remember");
    const sessionId = await getSession(args?.session_id);
    started = await core.onTurnStart({
      agent: namespace.agentKind,
      namespace,
      sessionId,
      turnKey: randomUUID(),
      userText: userMessage,
      // MemOS 2.0.12 normally re-ranks on turn start. This call records a
      // completed answer, so its retrieved prompt is never sent to the model.
      contextHints: namespace === chatNamespace
        ? { source: "local-ai-chat", __memosDeferLlmFilterToCaller: true }
        : { source: "codex-mcp" },
      ts: Date.now(),
    });
    episodeId = started.query.episodeId;
    if (!episodeId) throw new Error("MemOS did not return an episode id");
    stored = await core.onTurnEnd({
      agent: namespace.agentKind,
      namespace,
      sessionId: started.query.sessionId ?? sessionId,
      episodeId,
      agentText: assistantResponse,
      toolCalls: [],
      contextHints: { source: namespace === chatNamespace ? "local-ai-chat" : "codex-mcp" },
      ts: Date.now(),
    });
    if (release && !stored.traceId) throw new Error("Local AI memory capture did not produce a trace");
  } finally {
    // onTurnEnd publishes the trace. Don't hold readers for episode enrichment.
    release?.();
  }
  if (namespace === chatNamespace) pendingChatMemory.enrich(() => core.closeEpisode(episodeId));
  else await core.closeEpisode(episodeId);
  return {
    stored: true,
    trace_id: stored.traceId,
    episode_id: stored.episodeId,
    recalled_before_store: started.hits.length,
    evolution_flushed: namespace !== chatNamespace,
  };
}

async function recall(args) {
  const query = String(args?.query ?? "").trim();
  if (!query) throw new Error("query is required");
  if (query.length > 4_000) throw new Error("query exceeds 4000 characters");
  if (namespace === chatNamespace && acknowledgementOnly(query)) {
    return { query, hit_count: 0, context: "", hits: [] };
  }
  // Data from other clients, health checks and recent-list requests never wait.
  if (namespace === chatNamespace && !await pendingChatMemory.beforeSearch(runtimeConfig.llm.timeoutMs)) {
    throw new Error("Local AI memory capture is still pending after the configured model timeout");
  }
  const top = Math.max(1, Math.min(10, Number(args?.top_k ?? 5)));
  // A reopened chat can be the model's owner, even when the timeline alone
  // supplies all the relevant evidence. Keep the foreground service contract.
  if (namespace === chatNamespace) await ensureChatModel("foreground_recall");
  if (namespace === chatNamespace && declinesHistoryLookup(query)) {
    return { query, hit_count: 0, context: "", hits: [] };
  }
  if (namespace === chatNamespace && (/项目|读书会|工作室|小队|小组|《|周报|月报|日报|季报|年报|格式|文件|文档|汇报|最初|原先|原来|以前|最早|旧(?:的|版|命令|记录)|平时|默认|固定|改口|这周|本周|脚本/u.test(query)
      || /\b[a-z][a-z0-9_.-]*[._-][a-z0-9_.-]*\b/iu.test(query))) {
    try {
      const recent = await core.listTraces({
        limit: 50, ownerAgentKind: namespace.agentKind, ownerProfileId: namespace.profileId,
      });
      const selected = await findChatHistoryEvidence(query, recent, {
        top,
        findHistorical: (anchor, limit, options) => searchHistoricalUserTraces({
          dbPath: activeMemoryDbPath,
          rootDir: activeMemoryRoot,
          anchor,
          ownerAgentKind: namespace.agentKind,
          ownerProfileId: namespace.profileId,
          limit,
          ...options,
        }),
      });
      if (selected.noSubjectEvidence)
        return { query, hit_count: 0, context: "", hits: [], no_subject_evidence: true };
      if (selected.evidence) {
        const hits = selected.evidence.rows.map(({id, text}) => ({
          refId: id, refKind: "trace", tier: 2, score: 1, snippet: text,
          ownerAgentKind: namespace.agentKind, ownerProfileId: namespace.profileId,
        }));
        const literal = quotedValue(query, selected.evidence, selected.traces);
        const evidence = evidenceRecords(query, selected.evidence);
        return {
          query, hit_count: hits.length, context: selected.evidence.context, hits,
          ...(literal ? { literal } : {}),
          ...(evidence.length ? { evidence } : {}),
          ...(selected.evidence.clarification ? { clarification: selected.evidence.clarification } : {}),
          ...(selected.evidence.filtered ? { filtered: true } : {}),
        };
      }
    } catch {
      console.error("Local AI: recent user evidence unavailable, using ranked results");
    }
  }
  const result = await core.searchMemory({
    agent: namespace.agentKind,
    namespace,
    query,
    topK: { tier1: top, tier2: top, tier3: top },
  });
  const ranked = namespace === chatNamespace
    ? await chatMemoryPacket(result, id => core.getTrace(id, namespace))
    : { context: result.injectedContext, evidence: [] };
  return {
    query,
    hit_count: result.hits.length,
    context: ranked.context,
    hits: result.hits,
    ...(ranked.evidence.length ? { evidence: ranked.evidence } : {}),
  };
}

const tools = [
  {
    name: "memos_recall",
    description: "Search the fully local MemOS store before answering when prior preferences, decisions, failures, or reusable skills may matter. Data never leaves localhost.",
    inputSchema: {
      type: "object",
      properties: {
        query: { type: "string", minLength: 1, maxLength: 4000 },
        top_k: { type: "integer", minimum: 1, maximum: 10, default: 5 },
      },
      required: ["query"],
      additionalProperties: false,
    },
  },
  {
    name: "memos_remember",
    description: "Store a completed user/assistant exchange in fully local MemOS, close its episode, and run any eligible full-memory evolution stages. Higher tiers are created only when their criteria are met. Use only for durable decisions, preferences, outcomes, or reusable procedures.",
    inputSchema: {
      type: "object",
      properties: {
        user_message: { type: "string", minLength: 1, maxLength: 12000 },
        assistant_response: { type: "string", minLength: 1, maxLength: 24000 },
        session_id: { type: "string", minLength: 1, maxLength: 200 },
      },
      required: ["user_message", "assistant_response"],
      additionalProperties: false,
    },
  },
  {
    name: "memos_health",
    annotations: { readOnlyHint: true },
    description: "Report local MemOS, embedding, model, and D-drive data paths without making a cloud request.",
    inputSchema: { type: "object", properties: {}, additionalProperties: false },
  },
  {
    name: "memos_list_recent",
    description: "List recent local memory traces for inspection. This is read-only.",
    inputSchema: {
      type: "object",
      properties: { limit: { type: "integer", minimum: 1, maximum: 50, default: 10 } },
      additionalProperties: false,
    },
  },
];

async function shutdown() {
  if (shuttingDown) return;
  shuttingDown = true;
  if (!await pendingChatMemory.drain()) console.error("Local AI: shutdown before episode enrichment finished");
  try { await core?.shutdown(); } catch {}
  if (chatOwnedLlama && chatOwnedLlama.exitCode === null) {
    try { chatOwnedLlama.kill(); } catch {}
  }
}

// One stdio connection per process. Select storage after the MCP handshake,
// before opening any database, even for health and list_recent.
async function openMemory(clientName) {
  if (!clientName) throw new Error("MemOS client identity missing");
  namespace = clientName === "qwen-local-chat" ? chatNamespace : codexNamespace;
  const folder = namespace === chatNamespace ? path.join(runtimeRoot, "local-ai-memory") : runtimeRoot;
  const home = {
    root: folder,
    configFile,
    dataDir: path.join(folder, "data"),
    dbFile: path.join(folder, "data", "memos.db"),
    skillsDir: path.join(folder, "skills"),
    logsDir: path.join(folder, "logs"),
    daemonDir: path.join(folder, "daemon"),
  };
  if (namespace === chatNamespace) {
    // Do not follow a redirected chat directory or a linked database into the old store.
    for (const entry of [folder, home.dataDir, home.dbFile, home.logsDir, home.skillsDir, home.daemonDir]) {
      const stat = await fsp.lstat(entry).catch(error => {
        if (error.code !== "ENOENT") throw error;
      });
      if (stat?.isSymbolicLink() || (stat?.isFile() && stat.nlink > 1)) {
        throw new Error("Local AI memory path is linked. Cannot open a private store.");
      }
    }
    await fsp.mkdir(home.dataDir, { recursive: true });
  }
  await fsp.access(configFile, fs.constants.R_OK);
  const bootModel = await loadModelServiceConfig({ root, checkFiles: namespace === chatNamespace });
  const loadedRuntime = await loadConfig(home);
  runtimeConfig = structuredClone(loadedRuntime.config);
  // Codex ranks the locally retrieved snippets itself. Even with many candidates,
  // a search must not send them to (or wake up) the shared generation model.
  if (namespace === codexNamespace) runtimeConfig.algorithm.retrieval.llmFilterEnabled = false;
  applyModelEndpoint(bootModel.config);
  await configureOfflineEmbedding();
  ({ core } = await bootstrapMemoryCoreFull({
    agent: namespace.agentKind,
    namespace,
    home,
    config: runtimeConfig,
    autoRecovery: false,
    pkgVersion: "2.0.12-codex-local",
    hostLlmBridge: null,
    telemetry: null,
    initLogging: true,
  }));
  await core.init();
  activeMemoryDbPath = home.dbFile;
  activeMemoryRoot = folder;
}

const server = new Server(
  { name: "memos-local-codex", version: "0.1.0" },
  { capabilities: { tools: {} } },
);
server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools }));
server.setRequestHandler(CallToolRequestSchema, async (request) => {
  try {
    const { name, arguments: args = {} } = request.params;
    opening ??= openMemory(server.getClientVersion()?.name);
    await opening;
    if (name === "memos_recall") return textResult(await recall(args));
    if (name === "memos_remember") return textResult(await remember(args));
    if (name === "memos_health") {
      return textResult({ ...(await core.health()), local_llm: await localModelHealth() });
    }
    if (name === "memos_list_recent") {
      const limit = Math.max(1, Math.min(50, Number(args?.limit ?? 10)));
      return textResult({
        traces: await core.listTraces({
          limit,
          ownerAgentKind: namespace.agentKind,
          ownerProfileId: namespace.profileId,
        }),
      });
    }
    return textResult({ error: `Unknown tool: ${name}` }, true);
  } catch (error) {
    return textResult({ error_code: error?.code ?? "tool_failed", error: error instanceof Error ? error.message : String(error) }, true);
  }
});

process.once("SIGINT", () => void shutdown().finally(() => process.exit(0)));
process.once("SIGTERM", () => void shutdown().finally(() => process.exit(0)));
process.once("exit", () => { if (chatOwnedLlama && chatOwnedLlama.exitCode === null) try { chatOwnedLlama.kill(); } catch {} });
process.stdin.once("end", () => void shutdown().finally(() => process.exit(0)));

await server.connect(new StdioServerTransport());
