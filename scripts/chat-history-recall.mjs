import {
  historicalQuestion,
  historicalLookupIntent,
  historicalRawEvidence,
  historySearchAnchors,
  declinesHistoryLookup,
  recentUserEvidence,
  unrelatedTimeline,
} from "./chat-user-evidence.mjs";
import { mergeHistoricalTraces } from "./history-trace-search.mjs";

// The caller supplies only same-owner user traces. This keeps policy and
// database access separate, while preserving the existing evidence rules.
export async function findChatHistoryEvidence(query, recent, { top = 5, findHistorical } = {}) {
  if (declinesHistoryLookup(query)) return { evidence: null, traces: [], noSubjectEvidence: false, skipAllRecall: true };
  const evidence = recentUserEvidence(query, recent, { limit: top });
  if (unrelatedTimeline(query, recent)) return { evidence: null, traces: recent, noSubjectEvidence: true };
  const [anchor] = historySearchAnchors(query);
  if (!anchor || !historicalLookupIntent(query, anchor) || (!historicalQuestion(query) && !/原文|原话/u.test(query) && evidence)) {
    return { evidence, traces: recent, noSubjectEvidence: false, skipRankedRecall: evidence?.filtered === true };
  }
  let historical = [];
  try {
    const title = /《([^《》]{2,48})》/u.exec(query)?.[1];
    historical = await findHistorical?.(anchor, Math.max(8, top), {
      order: historicalQuestion(query) ? "oldest" : "newest",
      exactTitle: title === anchor,
    });
  } catch {}
  if (!Array.isArray(historical) || !historical.length) return { evidence, traces: recent, noSubjectEvidence: false };
  const traces = mergeHistoricalTraces(recent, historical);
  const expanded = recentUserEvidence(query, traces, { limit: top });
  return {
    evidence: expanded ?? historicalRawEvidence(query, historical, { limit: top }) ?? evidence,
    traces,
    noSubjectEvidence: false,
  };
}
