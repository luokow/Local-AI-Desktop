import test from "node:test";

test("titled story retains the original facts and the immediately linked correction", () => {
  const a = {id:"opening",sessionId:"a",ts:1,userText:"《潮线以下》定稿设定：守闸人的本名叶迢，左耳失聪。她只用一枚白瓷纽扣开闸。"};
  const b = {id:"change",sessionId:"a",ts:2,userText:"改一下，守闸人现在用青铜顶针开闸，白瓷纽扣这个方案废弃。其他设定全部保留。"};
  const q = "《潮线以下》的守闸人现在用什么开闸？";
  const context = recentUserEvidenceContext(q,[b,a]);
  assert.ok(context.includes(a.userText) && context.includes(b.userText) && context.indexOf(a.userText)<context.indexOf(b.userText),context);
  assert.ok(!recentUserEvidenceContext(q,[{...b,sessionId:"elsewhere"},a]).includes("青铜顶针"));
  assert.ok(!recentUserEvidenceContext(q,[{...b,userText:"改一下，街角的灯罩现在用青铜顶针固定。其他设定保留。"},a]).includes("青铜顶针"));
});
import assert from "node:assert/strict";
import { evidenceRecords, historicalRawEvidence, historySearchAnchors, recentUserEvidence, recentUserEvidenceContext, quotedValue, unrelatedTimeline } from "./chat-user-evidence.mjs";

const traces = [
  { id: "a", ts: 1, userText: "青岚项目的周报默认发 PDF 文件。", agentText: "PDF。" },
  { id: "noise", ts: 2, userText: "青岚项目的排版说明默认发 PDF 文件。", agentText: "排版 PDF。" },
  { id: "b", ts: 3, userText: "青岚项目的周报以后改发 Word 文件，本周临时发纯文本。", agentText: "以后 Word。" },
  { id: "other", ts: 4, userText: "星洲项目的周报默认发 Markdown 文件。", agentText: "星洲 Markdown。" },
].map(row => ({ ...row, ts: Date.now() - 1000 + row.ts }));

test("more than topK same-subject details do not displace a format correction, or promote reported speech", () => {
  const stream = [
    "云岸项目的周报默认交 PDF。",
    "更新云岸项目的约定。以后例行周报统一交 Word，本周是临时例外，改为纯文本。请只回复收到。",
    ...Array.from({length: 9}, (_, n) => "云岸项目的周报默认用第" + n + "号字号。"),
    "云岸项目的周报改成 Excel 吗？", "小张建议云岸项目的周报改为图片，我没同意。",
    "白湾项目的周报默认用 PPT。", "云岸项目的月报默认用表格。",
  ].map((userText, i) => ({ id: String(i), userText, ts: Date.now()-1000+i, agentText: "建议改成截图。" }));
  const context = recentUserEvidenceContext("下周起云岸的每周汇报要交什么格式？",stream,{limit:2});
  assert.match(context, /统一交 Word/);
  assert.match(context, /默认交 PDF/);
  assert.doesNotMatch(context, /截图|字号|Excel|图片|白湾|月报|只回复/);
  assert.equal(recentUserEvidenceContext("陌生项目的周报用什么格式？",stream), "");
});

test("a week exception expires without taking the durable correction with it", () => {
  const context = recentUserEvidenceContext("青岚项目这周的周报用什么格式？",traces,{now: Date.now()+8*86400000});
  assert.match(context, /改发 Word/);
  assert.doesNotMatch(context, /纯文本/);
});

test("a same-project synonym question gets the original correction before topK can bury it", () => {
  const context = recentUserEvidenceContext("青岚周报日常交哪种文档？", traces);
  assert.match(context, /青岚项目的周报默认发 PDF 文件。/);
  assert.match(context, /青岚项目的周报以后改发 Word 文件，本周临时发纯文本。/);
  assert.doesNotMatch(context, /排版说明|星洲/);
  assert.ok(context.indexOf("PDF 文件") < context.indexOf("Word 文件"));
});

test("a temporary-exception question retains the combined user statement intact", () => {
  const context = recentUserEvidenceContext("青岚项目本周周报交什么？", traces);
  assert.match(context, /以后改发 Word 文件，本周临时发纯文本。/);
  assert.doesNotMatch(context, /星洲/);
});

test("a different project cannot receive another project's evidence", () => {
  const context = recentUserEvidenceContext("星洲周报默认交什么文档？", traces);
  assert.match(context, /星洲项目的周报默认发 Markdown 文件。/);
  assert.doesNotMatch(context, /青岚/);
});

test("an unknown project with only other named projects must not fall through to their summaries", () => {
  const unknown = "溪岸项目平时的周报按什么文件交？没有依据就只写不清楚。";
  assert.equal(unrelatedTimeline(unknown, traces),true);
  assert.equal(unrelatedTimeline(unknown, [...traces,{userText:"溪岸项目上次交的是表格。"}]),false);
  assert.equal(unrelatedTimeline(unknown, Array(50).fill(traces[0])),false);
  assert.equal(unrelatedTimeline("平时的周报按什么文件交？", traces),false);
  assert.equal(unrelatedTimeline("给溪岸项目推荐合适的项目工具。", traces),false);
  assert.equal(unrelatedTimeline(unknown, [...traces,{userText:"所有项目的周报默认采用 Excel。"}]),false);
});

test("the supplement exposes only user text and ignores assistant-only claims", () => {
  const context = recentUserEvidenceContext("青岚项目周报默认用什么？", [
    { id: "claim", ts: 1, userText: "青岚项目的周报怎么安排？", agentText: "以后默认用 Word。" },
    { id: "fact", ts: 2, userText: "青岚项目的周报默认用 PDF。", agentText: "好的。" },
  ]);
  assert.match(context, /青岚项目的周报默认用 PDF。/);
  assert.doesNotMatch(context, /以后默认用 Word。/);
});

test("a statement with an explicit acknowledgement request needs no old decision", () => {
  const update = "更新青岚项目的约定。以后周报统一交 Word 文件，本周临时发文本。请只回复知道了。";
  assert.equal(recentUserEvidenceContext(update,traces), "");
});

test("the original and latest evidence survive two subjects and a one-off override", () => {
  const raw = ["请记住项目甲的默认导出格式是 PDF。","请记住项目乙的默认导出格式是 PDF。",
    "更正长期约定，项目甲的默认导出格式改为 Word。","仅这一次，项目甲请导出纯文本。"];
  const context = recentUserEvidenceContext("项目甲和项目乙下一次各按什么默认格式导出？",raw.map((userText,ts) => ({userText,ts})));
  for (const source of raw) assert.ok(context.includes(source), source);
});

test("a one-value answer sees only the original, current or this week's requested value", () => {
  for (const [when, wanted, wrong] of [
    ["最初", /PDF/, /Word|纯文本/], ["下周", /Word/, /PDF|纯文本/],
    ["本周", /纯文本/, /PDF|Word/],
  ]) {
    const context = recentUserEvidenceContext("青岚项目" + when + "的周报交什么格式？只写一种。", traces);
    assert.match(context, wanted);
    assert.doesNotMatch(context, wrong);
  }
});

test("avoid a project substring collision and do not discard a joint assignment", () => {
  const shared = [{ id:"ab", ts: 1, userText:"甲项目和乙项目的周报默认用 PDF。" }];
  assert.match(recentUserEvidenceContext("乙项目的周报用什么格式？", shared), /PDF/);
  const named = [{ id:"x", ts: 1, userText:"新青岚项目的周报默认用 PDF。" }];
  assert.equal(recentUserEvidenceContext("青岚项目的周报用什么格式？", named), "");
});

test("a week start date persists but a one-off never becomes the default", () => {
  const q = "青岚项目的周报以后交什么文件格式？只写一种。";
  const lasting = {ts:1,userText:"从本周起，青岚项目的周报默认交 Excel 文件。"};
  const once = {ts:2,userText:"仅这一次，青岚项目的周报改交 PDF 文件。"};
  assert.match(recentUserEvidenceContext(q,[lasting,once]),/Excel/);
  assert.equal(recentUserEvidenceContext(q,[once]),"");
  assert.equal(recentUserEvidenceContext(q,[{...once,ts:Date.now(),userText:"青岚项目本周的周报临时交 PDF 文件。"}]),"");
});

test("an unscoped temporary format blocks a stale direct answer but a named report can answer", () => {
  const now = Date.parse("2026-12-24T12:00:00+08:00");
  const rows = [
    { id: "pdf", sessionId: "old", ts: now - 2_000, userText: "苔原项目的周报默认交 PDF。" },
    { id: "word", sessionId: "old", ts: now - 1_999, userText: "苔原项目的月报默认交 Word。" },
    { id: "temporary", sessionId: "later", ts: now - 1_000, userText: "苔原项目本周临时交纯文本。" },
  ];
  const weekly = "苔原项目本周的周报临时交什么格式？只答一个格式。";
  const blocked = recentUserEvidence(weekly, rows, { now });
  assert.deepEqual(blocked?.rows.map(row => row.id), ["temporary"]);
  assert.match(blocked?.context ?? "", /确认适用范围/);
  assert.equal(blocked?.filtered, true);
  assert.equal(quotedValue(weekly, blocked, rows), null);
  const named = { ...rows[2], id: "named", userText: "苔原项目的周报本周临时交纯文本。" };
  const answer = recentUserEvidence(weekly, [...rows.slice(0, 2), named], { now });
  assert.equal(quotedValue(weekly, answer, [...rows.slice(0, 2), named])?.value, "纯文本");
});

test("a project-only temporary update can answer when exactly one report object exists", () => {
  const now = Date.parse("2026-12-24T12:00:00+08:00");
  const q = "苔原项目本周的周报临时交什么格式？只答一个格式。";
  const rows = [
    { id: "default", ts: now - 1, userText: "苔原项目的周报默认交 PDF。" },
    { id: "temporary", ts: now, userText: "苔原项目本周临时交纯文本。" },
  ];
  const evidence = recentUserEvidence(q, rows, { now });
  assert.equal(evidence?.filtered, undefined);
  assert.equal(evidence?.clarification, undefined);
  assert.deepEqual(evidence?.rows.map(row => row.id), ["temporary"]);
  assert.equal(quotedValue(q, evidence, rows, { now })?.value, "纯文本");
});

test("a future weekly change cannot answer early, but becomes current in its own week", () => {
  const monday = Date.parse("2026-12-28T00:00:00+08:00");
  const rows = [
    { id: "old", ts: monday - 2 * 86400_000, userText: "澄川项目的周报默认交 PDF。" },
    { id: "future", ts: monday - 86400_000, userText: "澄川项目下周起周报改交 XLSX。" },
  ];
  const q = "澄川项目本周的周报交什么格式？只答一个格式。";
  const early = recentUserEvidence(q, rows, { now: monday - 1 });
  assert.equal(quotedValue(q, early, rows, { now: monday - 1 })?.value, "PDF");
  const current = recentUserEvidence(q, rows, { now: monday });
  assert.equal(quotedValue(q, current, rows, { now: monday })?.value, "XLSX");
});

test("filtered is returned only when every explicit candidate is excluded", () => {
  const now = Date.parse("2026-12-24T12:00:00+08:00");
  const q = "孤帆项目本周的周报交什么格式？只答一个格式。";
  const futureOnly = [{ id: "future", ts: now, userText: "孤帆项目从下周起周报改交 XLSX。" }];
  assert.deepEqual(recentUserEvidence(q, futureOnly, { now }), { rows: [], context: "", filtered: true });
  const withCurrent = [{ id: "current", ts: now - 1, userText: "孤帆项目的周报默认交 PDF。" }, ...futureOnly];
  assert.equal(recentUserEvidence(q, withCurrent, { now })?.filtered, undefined);
});

test("a withdrawal keeps the original available only for an explicitly historical question", () => {
  const rows = [
    { id: "original", ts: 1, userText: "松涛项目的周报默认交 PDF。" },
    { id: "withdraw", ts: 2, userText: "松涛项目撤回周报交 PDF 的约定，格式待定。" },
  ];
  const current = "松涛项目周报交什么格式？只答一个格式。";
  const pending = recentUserEvidence(current, rows);
  assert.equal(quotedValue(current, pending, rows), null);
  assert.match(pending?.clarification ?? "", /撤回|待定/);
  const original = "松涛项目最初的周报格式是什么？只答一个格式。";
  assert.equal(quotedValue(original, recentUserEvidence(original, rows), rows)?.value, "PDF");
});

test("an immediate same-session cancellation restores the prior decision, but lookalikes do not", () => {
  const q = "栖桥项目周报现在交什么格式？只答一个格式。";
  const original = { id: "original", sessionId: "one", ts: 1, userText: "栖桥项目的周报默认交 PDF。" };
  const correction = { id: "correction", sessionId: "one", ts: 2, userText: "更正一下，栖桥项目的周报改交 Word。" };
  const cancelled = { id: "cancel", sessionId: "one", ts: 3, userText: "撤销刚才的更正。" };
  const evidence = recentUserEvidence(q, [original, correction, cancelled], { now: 4 });
  assert.equal(quotedValue(q, evidence, [original, correction, cancelled], { now: 4 })?.value, "PDF");
  for (const invalid of [
    { ...cancelled, sessionId: "two" },
    { ...cancelled, userText: "他说撤销刚才的更正。" },
    { ...cancelled, userText: "撤销刚才的更正吗？" },
    { ...cancelled, userText: "不要撤销刚才的更正。" },
  ]) {
    const rows = [original, correction, invalid];
    assert.equal(quotedValue(q, recentUserEvidence(q, rows, { now: 4 }), rows, { now: 4 })?.value, "Word");
  }
  const historical = "栖桥项目最初的周报格式是什么？只答一个格式。";
  assert.equal(quotedValue(historical, recentUserEvidence(historical, [original, correction, cancelled], { now: 4 }), [original, correction, cancelled], { now: 4 })?.value, "PDF");
});

test("a new assigned value is not made uncertain by revoking the old value", () => {
  const q = "澄川项目下周起的周报导出什么格式？只答一个格式。";
  const rows = [
    { id: "old", ts: 1, userText: "澄川项目的周报默认导出为 PDF。" },
    { id: "new", ts: 2, userText: "澄川项目从下周起周报统一改为 DOCX，PDF 的旧约定作废。" },
  ];
  const evidence = recentUserEvidence(q, rows, { now: 3 });
  assert.equal(evidence?.clarification, undefined);
  assert.equal(quotedValue(q, evidence, rows, { now: 3 })?.value, "DOCX");
});

test("a later confirmed decision clears an older unresolved withdrawal", () => {
  const q = "松涛项目周报交什么格式？只答一个格式。";
  const rows = [
    { id: "old", ts: 1, userText: "松涛项目的周报默认交 PDF。" },
    { id: "withdraw", ts: 2, userText: "松涛项目撤回周报交 PDF 的约定，格式待定。" },
    { id: "new", ts: 3, userText: "松涛项目的周报现正式定为 Word。" },
  ];
  const evidence = recentUserEvidence(q, rows, { now: 4 });
  assert.equal(evidence?.clarification, undefined);
  assert.equal(quotedValue(q, evidence, rows, { now: 4 })?.value, "Word");
});

test("a same-session title venue correction accepts bare and field-specific forms without binding lookalikes", () => {
  const q = "《青陶》碰头地点在哪？只答地点。";
  const original = { id:"C1", sessionId:"C", ts:1, userText:"《青陶》碰头地点固定在花房。" };
  for (const text of ["更正，改在水亭。", "更正，碰头地点改在水亭。", "更正，改在水亭碰头。", "更正，《青陶》碰头地点改在水亭。"]) {
    const update = { id:"C3", sessionId:"C", ts:3, userText:text };
    const rows = [original, update];
    assert.equal(quotedValue(q, recentUserEvidence(q, rows, {now:4}), rows, {now:4})?.value, "水亭", text);
  }
  for (const update of [
    { id:"C3", sessionId:"D", ts:3, userText:"更正，改在水亭。" },
    { id:"C3", sessionId:"C", ts:3, userText:"更正，改在水亭吗？" },
    { id:"C3", sessionId:"C", ts:3, userText:"他说更正，改在水亭。" },
    { id:"C3", sessionId:"C", ts:3, userText:"建议改在水亭。" },
  ]) {
    const rows = [original, update];
    assert.equal(quotedValue(q, recentUserEvidence(q, rows, {now:4}), rows, {now:4})?.value, "花房", update.userText);
  }
});

test("a same-session studio venue correction inherits a bare place change, unless actually cancelled", () => {
  const q = "雨门工作室碰头地点在哪？只答地点。";
  const original = { id:"old", sessionId:"K", ts:1, userText:"雨门工作室碰头地点固定在城楼。" };
  const update = { id:"new", sessionId:"K", ts:2, userText:"更正，改到栗园。" };
  const current = recentUserEvidence(q, [original, update], {now:3});
  assert.equal(quotedValue(q, current, [original, update], {now:3})?.value, "栗园");
  const cancelled = { id:"undo", sessionId:"K", ts:3, userText:"撤销刚才的更正。" };
  assert.equal(quotedValue(q, recentUserEvidence(q, [original, update, cancelled], {now:4}), [original, update, cancelled], {now:4})?.value, "城楼");
  const otherSession = { ...cancelled, sessionId:"Z" };
  assert.equal(quotedValue(q, recentUserEvidence(q, [original, update, otherSession], {now:4}), [original, update, otherSession], {now:4})?.value, "栗园");
});

test("an inherited venue correction cannot answer a different report-format question", () => {
  const formatQuery = "雨门工作室周报默认用什么格式？只答格式。";
  const venueQuery = "雨门工作室碰头地点在哪？只答地点。";
  const rows = [
    { id:"report", sessionId:"K", ts:1, userText:"雨门工作室周报默认用 XLSX。" },
    { id:"venue", sessionId:"K", ts:2, userText:"雨门工作室碰头地点固定在城楼。" },
    { id:"update", sessionId:"K", ts:3, userText:"更正，改到栗园。" },
  ];
  assert.equal(quotedValue(formatQuery, recentUserEvidence(formatQuery, rows, {now:4}), rows, {now:4})?.value, "XLSX");
  assert.equal(quotedValue(venueQuery, recentUserEvidence(venueQuery, rows, {now:4}), rows, {now:4})?.value, "栗园");
});

test("a future replacement does not clear a current withdrawal before its effective week", () => {
  const q = "雾棠项目周报默认用什么格式？只答格式。";
  const rows = [
    { id:"old", ts:1, userText:"雾棠项目周报默认用 Markdown。" },
    { id:"withdraw", ts:2, userText:"雾棠项目周报格式作废。" },
    { id:"future", ts:3, userText:"雾棠项目周报下周起改用 TXT。" },
  ];
  const evidence = recentUserEvidence(q, rows, {now:4});
  assert.equal(evidence?.rows[0]?.id, "withdraw");
  assert.match(evidence?.clarification ?? "", /撤回|待定/);
  assert.equal(quotedValue(q, evidence, rows, {now:4}), null);
});

test("a withdrawn old format is history once its later replacement is effective", () => {
  const friday = Date.parse("2026-12-25T12:00:00+08:00");
  const monday = Date.parse("2026-12-28T00:00:00+08:00");
  const ordinary = "雾棠项目周报默认用什么格式？";
  const short = ordinary + "只答格式。";
  const rows = [
    { id:"old", ts:friday - 2, userText:"雾棠项目周报默认用 Markdown。" },
    { id:"withdraw", ts:friday - 1, userText:"雾棠项目周报格式作废。" },
    { id:"future", ts:friday, userText:"雾棠项目周报下周起改用 TXT。" },
  ];
  const active = recentUserEvidence(ordinary, rows, {now:monday});
  assert.deepEqual(evidenceRecords(ordinary, active).map(({id,reason}) => ({id,reason})), [
    {id:"old",reason:"history"}, {id:"future",reason:"current"},
  ]);
  assert.equal(quotedValue(short, recentUserEvidence(short, rows, {now:monday}), rows, {now:monday})?.value, "TXT");
  assert.equal(recentUserEvidence(ordinary, rows, {now:friday})?.rows[0]?.id, "withdraw");
  assert.equal(quotedValue(ordinary.replace("默认", "最初") + "只答格式。", recentUserEvidence(ordinary.replace("默认", "最初") + "只答格式。", rows, {now:monday}), rows, {now:monday})?.value, "Markdown");
});

test("a short format correction and its same-session cancellation stay scoped to the prior report", () => {
  const q = "栖霞项目周报默认用什么格式？只答格式。";
  const original = { id:"a", sessionId:"s", ts:1, userText:"栖霞项目周报默认用 PDF。" };
  const update = { id:"b", sessionId:"s", ts:2, userText:"更正，改交 Word。" };
  const cancelled = { id:"c", sessionId:"s", ts:3, userText:"撤销刚才的更正。" };
  assert.equal(quotedValue(q, recentUserEvidence(q,[original,update],{now:4}), [original,update], {now:4})?.value, "Word");
  assert.equal(quotedValue(q, recentUserEvidence(q,[original,update,cancelled],{now:4}), [original,update,cancelled], {now:4})?.value, "PDF");
});

test("an unresolved named withdrawal blocks ranked fallback while historical questions retain the original", () => {
  const q = "栖霞项目周报默认用什么格式？只答格式。";
  const original = { id:"A1", sessionId:"A", ts:1, userText:"栖霞项目周报默认用 PDF。" };
  for (const withdrawal of [
    { id:"A3", sessionId:"A", ts:2, userText:"撤回栖霞项目周报原来的格式约定。" },
    { id:"A3", sessionId:"A", ts:2, userText:"栖霞项目周报格式取消，待定。" },
  ]) {
    const rows = [original, withdrawal];
    const evidence = recentUserEvidence(q, rows, {now:3});
    assert.equal(evidence?.rows[0]?.id, "A3");
    assert.match(evidence?.clarification ?? "", /撤回|待定/);
    assert.equal(quotedValue(q,evidence,rows,{now:3}),null);
    const historical = q.replace("默认", "最初");
    assert.equal(quotedValue(historical,recentUserEvidence(historical,rows,{now:3}),rows,{now:3})?.value,"PDF");
  }
});

test("a negated, quoted, or questioned withdrawal preserves the current format", () => {
  const q = "栖霞项目周报默认用什么格式？只答格式。";
  const original = { id:"A1", sessionId:"A", ts:1, userText:"栖霞项目周报默认用 PDF。" };
  for (const text of [
    "不要取消栖霞项目周报的格式约定。",
    "请翻译：撤回栖霞项目周报原来的格式约定。",
    "要取消栖霞项目周报的格式约定吗？",
  ]) {
    const rows = [original, { id:"A3", sessionId:"A", ts:2, userText:text }];
    const evidence = recentUserEvidence(q, rows, {now:3});
    assert.equal(quotedValue(q, evidence, rows, {now:3})?.value, "PDF", text);
  }
});

test("evidence records name only the user literal selected for this context", () => {
  const temporary = { id: "t", ts: 1700000000000, userText: "苔原项目本周临时交纯文本。" };
  const q = "苔原项目本周的周报交什么格式？";
  const evidence = recentUserEvidence(q, [
    { id: "p", ts: temporary.ts - 1, userText: "苔原项目的周报默认交 PDF。" }, temporary,
  ], { now: temporary.ts });
  assert.deepEqual(evidenceRecords(q, evidence), [{
    id: "t", text: temporary.userText, ts: temporary.ts, reason: "temporary",
  }]);
});

test("separate clauses stay with each named project, including similar names", () => {
  const both = [{ts:1,userText:"青岚项目的周报默认交 Word 文件，碧涛项目的周报默认交 PDF 文件。"}];
  const q = "青岚项目的周报默认交什么格式？只写一种。";
  assert.match(recentUserEvidenceContext(q,both),/Word/);
  assert.doesNotMatch(recentUserEvidenceContext(q,both),/PDF/);
  assert.match(recentUserEvidenceContext(q.replace("青岚","碧涛"),both),/PDF/);
  assert.equal(recentUserEvidenceContext(q.replace("青岚","新青岚"),traces),"");
});

test("historical lookup uses only explicit, stable subject anchors", () => {
  assert.deepEqual(
    historySearchAnchors("霁港项目最早的周报文件约定是什么？只回答格式。"),
    ["霁港项目"],
  );
  assert.deepEqual(
    historySearchAnchors("《雾廊来客》里地图最后放在哪里？只答地点。"),
    ["雾廊来客"],
  );
  assert.deepEqual(
    historySearchAnchors("旧的 stale-index 复现命令是什么？只答命令。"),
    ["stale-index"],
  );
  assert.deepEqual(historySearchAnchors("上周的工作安排怎么排版更清楚？"), []);
  assert.deepEqual(historySearchAnchors("青岚项目和碧涛项目的周报各用什么格式？"), []);
});

test("an explicit technical identifier can return only matching historical user text", () => {
  const query = "旧的 stale-index 复现命令是什么？只答命令。";
  const evidence = historicalRawEvidence(query, [
    { id: "command", ts: 1, userText: "排查桥接错误时，稳定复现命令是 python tools/check_bridge.py --case stale-index。" },
    { id: "question", ts: 2, userText: "stale-index 修好了吗？" },
    { id: "other", ts: 3, userText: "另一套 stale-index 的命令是 rm -rf scratch。" },
  ]);
  assert.deepEqual(evidence?.rows.map(row => row.id), ["command"]);
  assert.match(evidence?.context ?? "", /check_bridge\.py/);
  assert.doesNotMatch(evidence?.context ?? "", /修好了吗/);
  assert.equal(historicalRawEvidence("旧命令是什么？", evidence?.rows ?? []), null);
});
