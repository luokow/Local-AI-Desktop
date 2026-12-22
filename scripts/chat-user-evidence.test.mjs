import test from "node:test";
import assert from "node:assert/strict";
import { recentUserEvidenceContext, unrelatedTimeline } from "./chat-user-evidence.mjs";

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

test("separate clauses stay with each named project, including similar names", () => {
  const both = [{ts:1,userText:"青岚项目的周报默认交 Word 文件，碧涛项目的周报默认交 PDF 文件。"}];
  const q = "青岚项目的周报默认交什么格式？只写一种。";
  assert.match(recentUserEvidenceContext(q,both),/Word/);
  assert.doesNotMatch(recentUserEvidenceContext(q,both),/PDF/);
  assert.match(recentUserEvidenceContext(q.replace("青岚","碧涛"),both),/PDF/);
  assert.equal(recentUserEvidenceContext(q.replace("青岚","新青岚"),traces),"");
});
