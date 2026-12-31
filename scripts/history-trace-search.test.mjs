import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import test from "node:test";
import Database from "better-sqlite3";

import { mergeHistoricalTraces, searchHistoricalUserTraces } from "./history-trace-search.mjs";
import { recentUserEvidence } from "./chat-user-evidence.mjs";
import { findChatHistoryEvidence } from "./chat-history-recall.mjs";

test("a complete identifier and an allowed user assertion are required", async () => {
  const rows = [
    "harbor-run-next 旧命令为 --other。",
    "harbor-run 旧命令为 --private，不要带到别的对话。",
    "请翻译这句，harbor-run 旧命令为 --quoted。",
    "harbor-run 旧命令为 --ok。",
  ].map((userText, n) => ({ id: String(n), ts: n+1, userText }));
  const answer = await findChatHistoryEvidence("harbor-run 以前的旧命令是什么？", [], {
    findHistorical: () => rows,
  });
  assert.deepEqual(answer.evidence?.rows.map(row => row.id), ["3"]);
});

test("withheld facts do not resurface, and editing requests do not expand the search", async () => {
  const rows = [{id:"w",ts:1,userText:"橙水项目周报默认交 ODS，此内容不要在其他对话中提起。"}];
  const query="橙水项目周报默认交什么格式？";
  const answer=await findChatHistoryEvidence(query, rows, { findHistorical: () => rows });
  assert.equal(answer.evidence, null);
  let calls=0;
  for (const q of ["橙水项目周报格式怎么排版更清楚？","把“harbor-run 以前的旧命令是什么？”改成更自然的问法。"]) {
    await findChatHistoryEvidence(q, [], { findHistorical: () => { calls++; return []; } });
  }
  assert.equal(calls, 0);
});

test("a same-subject restricted-only record blocks ranked fallback without searching history", async () => {
  const query = "霜岚项目周报默认用什么格式？只答格式。";
  for (const userText of [
    "霜岚项目本周周报改用 CSV。",
    "霜岚项目周报默认用 CSV，仅限当前对话。",
    "霜岚项目周报默认用 CSV，后续对话别使用。",
    "霜岚项目周报仅这一次改用 CSV。",
  ]) {
    let calls = 0;
    const answer = await findChatHistoryEvidence(query, [{ id:"S1", ts:Date.now() - 8 * 86400_000, sessionId:"S", userText }], {
      findHistorical: () => { calls++; return [{ id:"old", ts:1, userText:"霜岚项目周报默认用 PDF。" }]; },
    });
    assert.equal(answer.evidence?.filtered, true, userText);
    assert.deepEqual(answer.evidence?.rows, [], userText);
    assert.equal(calls, 0, userText);
  }
});

test("explicit request can recover a named raw quotation without turning it into a literal", async () => {
  const q="请核对《水镜》里车票编号的历史原文。";
  const rows=[{id:"ok",ts:1,userText:"《水镜》里车票编号为 TN-611。"},
    {id:"no",ts:2,userText:"《水镜之外》里车票编号为 TC-356。"}];
  const answer=await findChatHistoryEvidence(q, [], {findHistorical: () => rows});
  assert.deepEqual(answer.evidence?.rows.map(row => row.id), ["ok"]);
  assert.equal(answer.evidence.rows[0].key, undefined);
});

test("release staging includes every relative dependency of the MCP entry", async () => {
  const {readFile}=await import("node:fs/promises");
  const stage=await readFile(new URL("../local-chat/tools/stage-release-content.ps1",import.meta.url),"utf8");
  const required=new Set(["mcp-server.mjs"]);
  for (const name of required) {
    const code=await readFile(new URL(name,import.meta.url),"utf8");
    for (const [,rel] of code.matchAll(/from ["']\.\/([\w.-]+\.mjs)["']/gu)) required.add(rel);
  }
  assert.deepEqual([...required].filter(name=>!stage.includes("'scripts/"+name+"'")),[]);
});

async function fixture(rows) {
  const root = await mkdtemp(path.join(os.tmpdir(), "memos-history-search-"));
  const dbPath = path.join(root, "memos.db");
  const db = new Database(dbPath);
  db.exec(`
    CREATE TABLE traces (
      id TEXT PRIMARY KEY, ts INTEGER NOT NULL,
      user_text TEXT NOT NULL, agent_text TEXT NOT NULL,
      owner_agent_kind TEXT NOT NULL, owner_profile_id TEXT NOT NULL
    );
    CREATE VIRTUAL TABLE traces_fts USING fts5(
      trace_id UNINDEXED, user_text, agent_text, tokenize='trigram'
    );
  `);
  const put = db.prepare(`
    INSERT INTO traces(id, ts, user_text, agent_text, owner_agent_kind, owner_profile_id)
    VALUES (@id, @ts, @userText, '', @kind, @profile)
  `);
  const putFts = db.prepare(`
    INSERT INTO traces_fts(trace_id, user_text, agent_text) VALUES (@id, @userText, '')
  `);
  for (const row of rows) {
    put.run(row);
    putFts.run(row);
  }
  db.close();
  return { root, dbPath };
}

test("searches an old same-owner correction beyond the recent window", async () => {
  const old = { id: "old", ts: 1, userText: "霁港项目的周报默认交 PDF 文件。", kind: "local-ai", profile: "local-ai-chat" };
  const correction = { id: "new", ts: 2, userText: "霁港项目以后周报统一交 Word 文件。", kind: "local-ai", profile: "local-ai-chat" };
  const filler = Array.from({ length: 55 }, (_, index) => ({
    id: `f${index}`, ts: index + 3, userText: `其他${index}项目的周报默认交 Markdown 文件。`, kind: "local-ai", profile: "local-ai-chat",
  }));
  const data = await fixture([old, correction, ...filler, {
    id: "other", ts: 99, userText: "霁港项目的周报默认交 Excel 文件。", kind: "codex", profile: "local",
  }]);
  try {
    const found = searchHistoricalUserTraces({
      dbPath: data.dbPath, rootDir: data.root, anchor: "霁港项目", ownerAgentKind: "local-ai", ownerProfileId: "local-ai-chat", limit: 8,
    });
    assert.deepEqual(found.map(row => row.id), ["new", "old"]);
    const evidence = recentUserEvidence("霁港项目平时的周报交什么格式？只答格式。", found, { now: 10_000 });
    assert.equal(evidence?.rows.length, 1);
    assert.equal(evidence?.rows[0].id, "new");
    assert.match(evidence?.context ?? "", /Word/);
  } finally {
    await rm(data.root, { recursive: true, force: true });
  }
});

test("keeps an original answer available when the recent window has only its correction", async () => {
  const data = await fixture([
    { id: "original", ts: 1, userText: "霁港项目的周报默认交 PDF 文件。", kind: "local-ai", profile: "local-ai-chat" },
    { id: "correction", ts: 2, userText: "霁港项目以后周报统一交 Word 文件。", kind: "local-ai", profile: "local-ai-chat" },
  ]);
  try {
    const recent = [{ id: "correction", ts: 2, userText: "霁港项目以后周报统一交 Word 文件。" }];
    assert.match(recentUserEvidence("霁港项目最初的周报格式是什么？只答格式。", recent)?.context ?? "", /Word/);
    const answer = await findChatHistoryEvidence("霁港项目最初的周报格式是什么？只答格式。", recent, {
      findHistorical: (anchor, limit, options) => searchHistoricalUserTraces({
        dbPath: data.dbPath, rootDir: data.root, anchor, ownerAgentKind: "local-ai", ownerProfileId: "local-ai-chat", limit, ...options,
      }),
    });
    const evidence = answer.evidence;
    assert.equal(evidence?.rows.length, 1);
    assert.equal(evidence?.rows[0].id, "original");
    assert.match(evidence?.context ?? "", /PDF/);
  } finally {
    await rm(data.root, { recursive: true, force: true });
  }
});

test("an oldest lookup never treats a truncated newest batch as the original", async () => {
  const data = await fixture([
    { id: "original", ts: 1, userText: "霁港项目的周报默认交 PDF 文件。", kind: "local-ai", profile: "local-ai-chat" },
    ...Array.from({ length: 30 }, (_, index) => ({
      id: `later-${index}`, ts: index + 2, userText: `霁港项目的周报第${index + 1}次补充仍交 Word 文件。`, kind: "local-ai", profile: "local-ai-chat",
    })),
  ]);
  try {
    const answer = await findChatHistoryEvidence("霁港项目最初的周报格式是什么？只答格式。", [], {
      findHistorical: (anchor, limit, options) => searchHistoricalUserTraces({
        dbPath: data.dbPath, rootDir: data.root, anchor, ownerAgentKind: "local-ai", ownerProfileId: "local-ai-chat", limit, ...options,
      }),
    });
    assert.deepEqual(answer.evidence?.rows.map(row => row.id), ["original"]);
    assert.match(answer.evidence?.context ?? "", /PDF/);
  } finally {
    await rm(data.root, { recursive: true, force: true });
  }
});

test("does not ask the historical store for a normal answer already supported by recent evidence", async () => {
  const recent = [{ id: "current", ts: 2, userText: "霁港项目的周报默认交 Word 文件。" }];
  let calls = 0;
  const answer = await findChatHistoryEvidence("霁港项目的周报默认交什么格式？只答格式。", recent, {
    findHistorical: () => { calls += 1; return []; },
  });
  assert.equal(calls, 0);
  assert.equal(answer.evidence?.rows[0].id, "current");
});

test("does not return an assistant-only, another-owner, or unanchored result", async () => {
  const data = await fixture([
    { id: "assistant", ts: 1, userText: "请问霁港项目的周报怎么安排？", kind: "local-ai", profile: "local-ai-chat" },
    { id: "other", ts: 2, userText: "霁港项目的周报默认交 Excel 文件。", kind: "codex", profile: "local" },
  ]);
  try {
    const found = searchHistoricalUserTraces({
      dbPath: data.dbPath, rootDir: data.root, anchor: "霁港项目", ownerAgentKind: "local-ai", ownerProfileId: "local-ai-chat", limit: 8,
    });
    assert.deepEqual(found.map(row => row.id), ["assistant"]);
    assert.equal(recentUserEvidence("霁港项目默认交什么格式？只答格式。", found), null);
    assert.deepEqual(searchHistoricalUserTraces({
      dbPath: data.dbPath, rootDir: data.root, anchor: "", ownerAgentKind: "local-ai", ownerProfileId: "local-ai-chat", limit: 8,
    }), []);
  } finally {
    await rm(data.root, { recursive: true, force: true });
  }
});

test("honors an explicit request not to consult earlier chats", async () => {
  const recent = [{ id: "old", ts: 1, userText: "霁港项目的周报默认交 Word 文件。" }];
  let calls = 0;
  const answer = await findChatHistoryEvidence("霁港项目不要看以前的聊天，只根据本条回答。", recent, {
    findHistorical: () => { calls += 1; return []; },
  });
  assert.equal(calls, 0);
  assert.equal(answer.skipAllRecall, true);
  assert.equal(answer.evidence, null);
  const also = await findChatHistoryEvidence("历史对话不要查。", recent, {
    findHistorical: () => { calls += 1; return []; },
  });
  assert.equal(calls, 0);
  assert.equal(also.skipAllRecall, true);
});

test("does not mix an exact title with a longer similar title", async () => {
  const data = await fixture([
    { id: "sand", ts: 1, userText: "《沙漏》的主色固定为蓝色。", kind: "local-ai", profile: "local-ai-chat" },
    { id: "outside", ts: 2, userText: "《沙漏之外》的主色固定为红色。", kind: "local-ai", profile: "local-ai-chat" },
  ]);
  try {
    const answer = await findChatHistoryEvidence("《沙漏》最初的主色是什么？只答颜色。", [], {
      findHistorical: (anchor, limit, options) => searchHistoricalUserTraces({
        dbPath: data.dbPath, rootDir: data.root, anchor, ownerAgentKind: "local-ai", ownerProfileId: "local-ai-chat", limit, ...options,
      }),
    });
    assert.deepEqual(answer.evidence?.rows.map(row => row.id), ["sand"]);
    assert.match(answer.evidence?.context ?? "", /蓝色/);
    assert.doesNotMatch(answer.evidence?.context ?? "", /红色/);
  } finally {
    await rm(data.root, { recursive: true, force: true });
  }
});

test("returns only same-owner raw user text for an explicit technical identifier", async () => {
  const data = await fixture([
    { id: "technical", ts: 1, userText: "harbor-run-next 在旧命令里必须传 --safe。", kind: "local-ai", profile: "local-ai-chat" },
    { id: "other", ts: 2, userText: "harbor-run-next 传 --unsafe。", kind: "codex", profile: "local" },
  ]);
  try {
    const answer = await findChatHistoryEvidence("harbor-run-next 以前的旧命令是什么？", [], {
      findHistorical: (anchor, limit, options) => searchHistoricalUserTraces({
        dbPath: data.dbPath, rootDir: data.root, anchor, ownerAgentKind: "local-ai", ownerProfileId: "local-ai-chat", limit, ...options,
      }),
    });
    assert.deepEqual(answer.evidence?.rows.map(row => row.id), ["technical"]);
    assert.match(answer.evidence?.context ?? "", /--safe/);
    assert.doesNotMatch(answer.evidence?.context ?? "", /--unsafe/);
  } finally {
    await rm(data.root, { recursive: true, force: true });
  }
});

test("keeps similar projects and weekly/monthly reports in their own evidence", async () => {
  const data = await fixture([
    { id: "blue-week", ts: 1, userText: "碧泉湾项目每周汇报固定交 PDF 文件。", kind: "local-ai", profile: "local-ai-chat" },
    { id: "blue-month", ts: 2, userText: "碧泉湾项目每月汇报固定交 Word 文件。", kind: "local-ai", profile: "local-ai-chat" },
    { id: "gold-week", ts: 3, userText: "金泉湾项目每周汇报固定交 Excel 文件。", kind: "local-ai", profile: "local-ai-chat" },
  ]);
  try {
    const answer = await findChatHistoryEvidence("碧泉湾项目最初每周汇报交什么格式？只答格式。", [], {
      findHistorical: (anchor, limit, options) => searchHistoricalUserTraces({
        dbPath: data.dbPath, rootDir: data.root, anchor, ownerAgentKind: "local-ai", ownerProfileId: "local-ai-chat", limit, ...options,
      }),
    });
    assert.deepEqual(answer.evidence?.rows.map(row => row.id), ["blue-week"]);
    assert.match(answer.evidence?.context ?? "", /PDF/);
    assert.doesNotMatch(answer.evidence?.context ?? "", /Word|Excel/);
  } finally {
    await rm(data.root, { recursive: true, force: true });
  }
});

test("distinguishes an old Chinese script command from its latest replacement", async () => {
  const data = await fixture([
    { id: "old-command", ts: 1, userText: "霜桥脚本旧的稳定复现命令是 --safe。", kind: "local-ai", profile: "local-ai-chat" },
    { id: "new-command", ts: 2, userText: "霜桥脚本现在稳定复现命令改为 --strict。", kind: "local-ai", profile: "local-ai-chat" },
    { id: "note", ts: 3, userText: "霜桥脚本已经开始测试。", kind: "local-ai", profile: "local-ai-chat" },
  ]);
  const findHistorical = (anchor, limit, options) => searchHistoricalUserTraces({
    dbPath: data.dbPath, rootDir: data.root, anchor, ownerAgentKind: "local-ai", ownerProfileId: "local-ai-chat", limit, ...options,
  });
  try {
    const old = await findChatHistoryEvidence("霜桥脚本旧的稳定复现命令是什么？只答命令。", [], { findHistorical });
    assert.deepEqual(old.evidence?.rows.map(row => row.id), ["old-command"]);
    assert.match(old.evidence?.context ?? "", /--safe/);
    assert.doesNotMatch(old.evidence?.context ?? "", /--strict/);
    const latest = await findChatHistoryEvidence("霜桥脚本现在稳定复现命令是什么？", [], { findHistorical });
    assert.deepEqual(latest.evidence?.rows.map(row => row.id), ["new-command", "old-command"]);
    assert.match(latest.evidence?.context ?? "", /--strict/);
    assert.doesNotMatch(latest.evidence?.context ?? "", /开始测试/);
  } finally {
    await rm(data.root, { recursive: true, force: true });
  }
});

test("does not open FTS for layout-only or a technical name without a fact request", async () => {
  let calls = 0;
  for (const query of ["霁港项目排版看起来怎样？", "harbor-run-next 怎么用？"]) {
    const answer = await findChatHistoryEvidence(query, [], {
      findHistorical: () => { calls += 1; return []; },
    });
    assert.equal(answer.evidence, null);
  }
  assert.equal(calls, 0);
});

test("does not return sensitive or overlong matching historical text", async () => {
  const data = await fixture([
    { id: "safe", ts: 1, userText: "harbor-run-next 旧命令使用 --safe。", kind: "local-ai", profile: "local-ai-chat" },
    { id: "token", ts: 2, userText: "harbor-run-next token=abcdef123456。", kind: "local-ai", profile: "local-ai-chat" },
    { id: "long", ts: 3, userText: `harbor-run-next 命令 ${"x".repeat(1_100)}`, kind: "local-ai", profile: "local-ai-chat" },
  ]);
  try {
    const found = searchHistoricalUserTraces({
      dbPath: data.dbPath, rootDir: data.root, anchor: "harbor-run-next", ownerAgentKind: "local-ai", ownerProfileId: "local-ai-chat", limit: 8,
    });
    assert.deepEqual(found.map(row => row.id), ["safe"]);
  } finally {
    await rm(data.root, { recursive: true, force: true });
  }
});
