// A short-lived, offline MemOS retrieval worker. No MCP/chat database or chat LLM.
import fs from "node:fs";
import path from "node:path";
import {pathToFileURL} from "node:url";
import {createHash} from "node:crypto";

const home = path.resolve(process.argv[2]);
const modules = path.join(home, "node_modules");
const core = path.join(modules, "@memtensor/memos-local-plugin/dist/core");
const model = "Xenova/all-MiniLM-L6-v2";
const load = (...parts) => import(pathToFileURL(path.join(...parts)).href);
const digest = text => createHash("sha256").update(model + "\0" + text).digest("hex");
globalThis.fetch = async () => { throw new Error("offline only"); };
const {env} = await load(modules, "@huggingface/transformers/dist/transformers.node.mjs");
env.cacheDir = path.join(home, "runtime/transformers-cache");
env.allowLocalModels = true;
env.allowRemoteModels = false;
const {openDb, runMigrations, scanAndTopK, encodeVector, norm2} = await load(core, "storage/index.js");
const {LocalEmbeddingProvider} = await load(core, "embedding/providers/local.js");
const log = {info(){}, warn(){}, error(){}, debug(){}};
const {directory, items, query} = JSON.parse(fs.readFileSync(0, "utf8"));
if (!path.isAbsolute(directory) || path.basename(directory) !== ".translation-memory" ||
    !Array.isArray(items) || !items.every(r => /^[0-9a-f]{64}$/.test(r.id) && typeof r.text === "string"))
    throw new Error("invalid index");
const db = openDb({filepath:path.join(directory,"memos.db"), agent:"hanhua", wal:false});
const provider = new LocalEmbeddingProvider();
async function vector(text) {
    const [values] = await provider.embed([text], "document", {log, config: {model}});
    if (values.length !== 384 || !values.every(Number.isFinite)) throw new Error("invalid vector");
    return Float32Array.from(values);
}
try {
    runMigrations(db);
    // Keep only fingerprints and vectors. The current review file owns the text and decisions.
    db.raw.exec("CREATE TABLE IF NOT EXISTS hanhua_examples (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, vec BLOB NOT NULL, norm2 REAL NOT NULL)");
    const previous = new Map(db.raw.prepare("SELECT id, fingerprint FROM hanhua_examples").all().map(r => [r.id, r.fingerprint]));
    const active = new Set(items.map(r => r.id));
    const inserts = [];
    for (const item of items) {
        const fingerprint = digest(item.text);
        if (fingerprint === previous.get(item.id)) continue;
        const vec = await vector(item.text);
        inserts.push([item.id, fingerprint, encodeVector(vec), norm2(vec)]);
    }
    const q = items.length && query ? await vector(query) : null;
    const hits = db.raw.transaction(() => {
        const del = db.raw.prepare("DELETE FROM hanhua_examples WHERE id = ?");
        const up = db.raw.prepare("INSERT OR REPLACE INTO hanhua_examples VALUES (?,?,?,?)");
        for (const id of previous.keys()) if (!active.has(id)) del.run(id);
        for (const row of inserts) up.run(...row);
        return q ? scanAndTopK(db,"hanhua_examples",[],q,24,{
            vecColumn:"vec", norm2Column:"norm2", hardCap:items.length
        }) : [];
    })();
    console.log("LOCALAI_MEMORY " + JSON.stringify({hits, indexed:items.length, updated:inserts.length, dimension:384}));
} finally {
    await provider.close();
    db.close();
}
