import fs from "node:fs";
import path from "node:path";

import { createRequire } from "node:module";
import { allowedHistoryText } from "./chat-user-evidence.mjs";

const require = createRequire(import.meta.url);
const MAX_RESULTS = 20;

function safeDatabasePath(dbPath, rootDir) {
  try {
    if (typeof dbPath !== "string" || !dbPath || typeof rootDir !== "string" || !rootDir) return false;
    const root = path.resolve(rootDir);
    const file = path.resolve(dbPath);
    const relative = path.relative(root, file);
    if (!relative || relative === ".." || relative.startsWith(`..${path.sep}`)) return false;
    // A junction/symlink anywhere from the intended private root to the file
    // could silently redirect this read into another store.
    let entry = root;
    for (const part of relative.split(path.sep)) {
      const stat = fs.lstatSync(entry);
      if (stat.isSymbolicLink()) return false;
      entry = path.join(entry, part);
    }
    const stat = fs.lstatSync(entry);
    if (!stat.isFile() || stat.isSymbolicLink() || stat.nlink !== 1) return false;
    const realRoot = path.normalize(fs.realpathSync(root)).toLocaleLowerCase();
    const realFile = path.normalize(fs.realpathSync(file)).toLocaleLowerCase();
    return realRoot === root.toLocaleLowerCase() && realFile === file.toLocaleLowerCase();
  } catch {
    return false;
  }
}

function ftsPhrase(anchor) {
  const value = String(anchor ?? "").trim();
  if (value.length < 3 || value.length > 128 || /[\x00-\x1f]/u.test(value)) return null;
  return `user_text : "${value.replaceAll('"', '""')}"`;
}

export function searchHistoricalUserTraces({ dbPath, rootDir, anchor, ownerAgentKind, ownerProfileId, limit = 8, order = "newest", exactTitle = false }) {
  // Keep title delimiters in the FTS phrase: 《沙漏》 cannot match 《沙漏之外》.
  const match = ftsPhrase(exactTitle ? `《${String(anchor ?? "").trim()}》` : anchor);
  if (!match || !ownerAgentKind || !ownerProfileId || !safeDatabasePath(dbPath, rootDir)) return [];
  const capped = Math.max(1, Math.min(MAX_RESULTS, Number(limit) || 8));
  const direction = order === "oldest" ? "ASC" : "DESC";
  let db;
  try {
    // Use the same native binding as the existing MemOS traces repository.
    // Missing or incompatible lookup support must not block MCP startup.
    const Database = createRequire(require.resolve("@memtensor/memos-local-plugin/dist/core/storage/repos/traces.js"))("better-sqlite3");
    db = new Database(dbPath, { readonly: true, fileMustExist: true });
    db.pragma("busy_timeout = 25");
    const rows = db.prepare(`
      SELECT t.id, t.ts, t.user_text AS userText
        FROM traces_fts f
        JOIN traces t ON t.id = f.trace_id
       WHERE traces_fts MATCH @match
         AND t.owner_agent_kind = @ownerAgentKind
         AND t.owner_profile_id = @ownerProfileId
       ORDER BY t.ts ${direction}
       LIMIT @limit
    `).all({ match, ownerAgentKind, ownerProfileId, limit: capped });
    const folded = anchor.toLocaleLowerCase();
    return rows.filter(row => allowedHistoryText(row.userText) && row.userText.toLocaleLowerCase().includes(folded));
  } catch {
    return [];
  } finally {
    try { db?.close(); } catch {}
  }
}

export function mergeHistoricalTraces(recent, historical) {
  const byId = new Map();
  for (const row of [...recent, ...historical]) {
    if (row?.id && typeof row.userText === "string" && Number.isSafeInteger(row.ts)) byId.set(row.id, row);
  }
  return [...byId.values()].sort((a, b) => b.ts - a.ts);
}
