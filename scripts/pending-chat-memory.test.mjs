import test from "node:test";
import assert from "node:assert/strict";
import { PendingChatMemory } from "./pending-chat-memory.mjs";

test("two consecutive captures are searchable while the first episode is still being enriched", async () => {
  const chat = new PendingChatMemory();
  const slow = Promise.withResolvers();
  const finished = [];
  for (const n of [1, 2]) {
    const publish = chat.begin();
    publish();
    chat.enrich(async () => {
      if (n === 1) await slow.promise;
      finished.push(n);
    });
  }
  assert.equal(await chat.beforeSearch(30), true);
  assert.deepEqual(finished, []);
  slow.resolve();
  await chat.drain();
  assert.deepEqual(finished, [1, 2]);
});

test("a new query sees the preceding turn as soon as capture is readable, before episode close", async () => {
  const chat = new PendingChatMemory();
  const release = chat.begin();
  const traces = [];
  let seen;
  const query = chat.beforeSearch().then(() => { seen = [...traces]; });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(seen, undefined, "an early search missed the in-flight turn");
  traces.push("ordinary untitled subject");
  release();
  await query;
  assert.deepEqual(seen, ["ordinary untitled subject"]);
});

test("a capture taking 22s remains inside the configured model timeout", async t => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const chat = new PendingChatMemory();
  const release = chat.begin();
  const reading = chat.beforeSearch();
  t.mock.timers.tick(22_000);
  release();
  assert.equal(await reading, true, "read was released before capture");
});

test("later turns and other connections cannot delay an earlier read", async () => {
  const chat = new PendingChatMemory();
  const release = chat.begin();
  const first = chat.beforeSearch();
  const other = new PendingChatMemory();
  const later = chat.begin();
  assert.equal(await other.beforeSearch(), true);
  release();
  assert.equal(await first, true);
  later();
  assert.equal(await chat.beforeSearch(), true);
});

test("a stalled episode does not block the client's exit indefinitely", async () => {
  const chat = new PendingChatMemory();
  const slow = Promise.withResolvers();
  chat.enrich(() => slow.promise);
  try {
    const result = await Promise.race([chat.drain(20),new Promise(resolve => setTimeout(() => resolve("stuck"),120))]);
    assert.equal(result, false);
  } finally {
    slow.resolve();
  }
  assert.equal(await chat.drain(100), true);
});

test("a stalled writer has a bounded wait and failure releases pending reads", async () => {
  const chat = new PendingChatMemory();
  const release = chat.begin();
  assert.equal(await chat.beforeSearch(20), false);
  const next = chat.beforeSearch();
  release();
  release();
  assert.equal(await next, true);
  assert.equal(await chat.beforeSearch(), true);
});
