import test from "node:test";
import assert from "node:assert/strict";
import {recentUserEvidence, quotedValue, unrelatedTimeline} from "./chat-user-evidence.mjs";

function evaluate(q, raw) {
  const traces = raw.map((userText,i)=>({id:String(i),ts:Date.now()-1000+i,userText}));
  const evidence = recentUserEvidence(q,traces);
  return evidence && quotedValue(q,evidence,traces);
}

test("a direct correction may inherit the preceding venue only in the same conversation", () => {
  const q = "海松读书会平时在哪里碰头？只答地点。";
  const event = {id:"a", ts:1, sessionId:"one", userText:"海松读书会以后固定在南楼碰头。"};
  const update = {id:"b", ts:3, sessionId:"one", userText:"改一下，以后固定在北楼碰头，其余安排不变。请只回复收到。"};
  function value(traces) {
    const e = recentUserEvidence(q,traces);
    return e && quotedValue(q,e,traces)?.value;
  }
  assert.equal(value([update,event]),"北楼");
  assert.equal(value([event,{...update,sessionId:"two"}]),"南楼");
  assert.equal(value([event, {...event,id:"x",ts:2,userText:"明天只讨论另一家店。"},update]),"南楼");
  assert.equal(value([event,{...update,userText:"改一下，仅这次在北楼碰头。"}]),"南楼");
  assert.equal(value([event,{...update,userText:"改一下，以后固定在北楼碰头吗？"}]),"南楼");
  assert.equal(value([event,{...update,userText:"改一下，别的活动以后固定在北楼碰头。"}]),"南楼");
  assert.notEqual(value([{...event,sessionId:null},{...update,sessionId:null}]),"南楼");
});

test("a named standing correction supersedes earlier venues but preserves the initial decision", () => {
  const q = "青屿读书会平时在哪里碰头？只答地点。";
  const first = "青屿读书会以后固定在南楼碰头。请只回复收到。";
  const later = "更正，青屿读书会从现在起一律在北楼碰头。请只回复收到。";
  assert.deepEqual(evaluate(q, [first, later]), {source:"1",value:"北楼"});
  assert.deepEqual(evaluate(q, [first, "青屿读书会以后固定在西楼碰头。", later,
    "青屿读书会仅这一次在东楼碰头。"]), {source:"2",value:"北楼"});
  assert.deepEqual(evaluate(q.replace("平时", "最初"), [first, later]), {source:"0",value:"南楼"});
  assert.deepEqual(evaluate(q, [first, later.replace("青屿","海松")]), {source:"0",value:"南楼"});
});

const q = "松洲项目下周的周报该用什么文件格式？只写一种。";
const raw = ["松洲项目周报默认交 PDF 文件。","松洲项目的周报以后改发 Excel 文件，本周临时发纯文本。"];
test("quote the unique literal from the chosen source and scope", () => {
  assert.deepEqual(evaluate(q,raw),{source:"1",value:"Excel"});
  assert.deepEqual(evaluate(q.replace("下周","最初"),raw),{source:"0",value:"PDF"});
  assert.deepEqual(evaluate(q.replace("下周","本周"),raw),{source:"1",value:"纯文本"});
  assert.deepEqual(evaluate("山茶小组平时在哪儿碰头？只写地点。",["山茶小组的碰头地点默认定在九号楼。","山茶小组以后碰头地点改到白鹭厅。"]),{source:"1",value:"白鹭厅"});
});

test("no automatic answer to other tasks, questions about multiple values, or uncertain evidence", () => {
  for (const query of [q.replace("只写一种。",""),"请翻译下面的问题。"+q,"假如项目换了负责人，"+q,q.replace("只写一种","只写一句说明原因"),"松洲项目最初和平时分别用什么格式？只写一种。",q.replace("松洲","新松洲"),q.replace("松洲","林溪")])
    assert.equal(evaluate(query,raw),null, query);
  for (const text of ["不再用 PDF","用 PDF 或 Word","用彩色扫描件","只要不是 PDF 都行","别发 PDF","建议用 PDF","用 Word，不过还没定","用 Word，月报也改成 Excel"])
    assert.equal(evaluate(q,["松洲项目的周报默认"+text+"。"]),null,text);
  assert.equal(evaluate(q,[...raw,"松洲项目的周报以后改成图片。"])?.value === "Excel",false);
  assert.equal(evaluate(q,["松洲项目的周报以后不再交 PDF，等通知。"]),null);
});

test("a withdrawn or provisional choice cannot be quoted as an agreed current value", () => {
  for (const change of ["松洲项目只是试用 Excel，尚未确认。","松洲项目取消 Excel 方案，格式待定。","松洲项目本月不再用 Excel，周报格式等通知。"]) {
    assert.equal(evaluate(q,[...raw,change]),null,change);
  }
  const place="梨花读书会的碰头地点默认定在南窗馆。";
  assert.equal(evaluate("梨花读书会通常在哪碰头？只答地点。",[place,"梨花读书会不在南窗馆，地点待定。"]),null);
  assert.equal(evaluate(q,[...raw,"松洲项目的月报格式待定。"])?.value,"Excel");
  assert.equal(evaluate(q,[...raw,"松洲项目的周报排版暂未确认。"])?.value,"Excel");
  assert.equal(evaluate(q.replace("下周","最初"),[...raw,"松洲项目的周报取消 Excel，待定。"])?.value,"PDF");
});

test("an incomplete recent window or multiple topics cannot prove an original value", () => {
  const older = [...raw,...Array.from({length:48},(_,i)=>"校对说明第"+i+"页。")];
  assert.equal(evaluate(q.replace("下周","最初"),older),null);
  assert.equal(evaluate(q,["松洲项目周报默认用表格，月报用 PDF 文件。"]),null);
  assert.equal(evaluate(q.replace("下周","上周"),raw),null);
  assert.equal(evaluate(q,["松洲项目周报默认采用 PDF，实际改交 ZIP。"]),null);
});

test("a single explicitly requested format may be phrased as one item", () => {
  const text = ["橙屿项目的月报默认交 PDF 文件。请只回复收到。"];
  const ask = "橙屿项目平时的月报要交哪个文件格式？只答一个。";
  assert.deepEqual(evaluate(ask,text), {source:"0",value:"PDF"});
  for(const q of [ask.replace("一个","一个理由"),"请比较两种格式。"+ask,ask.replace("要交哪个","会不会用这个"),"请解释，"+ask])
    assert.equal(evaluate(q,text),null,q);
});

test("a meeting can be stated with the place before the verb", () => {
  const ask="榆溪读书会通常在哪儿碰头？只回答地点。";
  const a="榆溪读书会平时在春熙厅碰头。请只回复收到。";
  const b="榆溪读书会以后在晓岚馆碰头。请只回复收到。";
  assert.deepEqual(evaluate(ask,[a,b]), {source:"1",value:"晓岚馆"});
  assert.deepEqual(evaluate(ask.replace("通常","最初"),[a,b]),{source:"0",value:"春熙厅"});
  for (const place of ["春熙厅或晓岚馆","春熙厅和晓岚馆","春熙厅等通知再去晓岚馆","春熙厅买书再到晓岚馆","春熙厅，暂时不在晓岚馆"])
    assert.equal(evaluate(ask,[b.replace("晓岚馆",place)]),null,place);
});

test("asking about an unknown subject again is not a statement of its value", () => {
  const q="枫栖项目平时的月报交什么文件？没有依据就只写不清楚。";
  const other="另一个项目的月报默认交 Word 文件。";
  const prior=[other,q,"枫栖项目的月报平时用哪种格式？只写格式。"].map(userText=>({userText}));
  assert.equal(unrelatedTimeline(q,prior),true);
  assert.equal(unrelatedTimeline(q,[{userText:q}]),true);
  assert.equal(unrelatedTimeline(q,Array(50).fill(prior[1])),false);
  for(const text of ["枫栖项目的月报交 PDF，对吗？","枫栖项目上次交的是表格。","所有项目的月报统一交 Excel。","枫栖项目默认交表格。怎么操作？","枫栖项目地点在礼堂，月报用什么格式？"]) {
    assert.equal(unrelatedTimeline(q,[...prior,{userText:text}]),false,text);
  }
  const confirmed="枫栖项目的月报以后统一交 CSV 文件。";
  assert.equal(unrelatedTimeline(q,[...prior,{userText:confirmed}]),false);
  assert.equal(evaluate(q.replace("没有依据就只写不清楚","只答格式"),[q,confirmed])?.value,"CSV");
});

test("everyday and usual can ask about a project with only prior questions", () => {
  const before = [{userText:"飞檐项目的周报通常交什么文件？没有依据就只写不清楚。"}];
  assert.equal(unrelatedTimeline("再确认一下，飞檐项目日常周报用什么文件？没有依据就只写不清楚。",before),true);
  assert.equal(unrelatedTimeline("飞檐项目的周报通常交什么文件？没有资料就只写不清楚。",before),true);
  assert.equal(unrelatedTimeline("飞檐项目日常周报怎么写？",before),false);
});
