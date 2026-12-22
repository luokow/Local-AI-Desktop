import assert from "node:assert/strict";
import test from "node:test";
import { slotsIdle, usageSince } from "./codex-model-owner.mjs";

test("idle requires a known idle state from every configured slot", () => {
  assert.equal(slotsIdle([{ is_processing: false, id_task: 42 }], 1), true);
  assert.equal(slotsIdle({ slots: [{ processing: false }] }, 1), true);
  for (const payload of [[], null, {}, [{ id_task: 1 }], [{ processing: true }],
    [{ processing: true, is_processing: false }], [{ is_processing: "false" }]]) {
    assert.equal(slotsIdle(payload, 1), false);
  }
  assert.equal(slotsIdle([{ is_processing: false }], 2), false);
  assert.equal(slotsIdle([{ is_processing: false }, { is_processing: true }], 2), false);
});

const service = { launchedAt: 1000, pid: 72, config: { port: 18137 } };
const event = (ms, action, extra = {}) => ({
  timestamp: new Date(ms).toISOString(), client: "memos-codex", port: 18137,
  pid: 72, client_pid: 40, action, result: "success", ...extra,
});
const started = event(1500, "start");

test("a desktop handoff survives closing the client and is limited to this listener's lifetime", () => {
  const winui = { client: "qwen-local", pid: null };
  assert.equal(usageSince([started, event(2200, "reuse", winui)], service, 2000), "handoff");
  assert.equal(usageSince([event(1200, "reuse", winui), started], service, 2000), "handoff");
  assert.equal(usageSince([event(500, "reuse", winui), started,
    event(2100, "reuse", { ...winui, port: 18136 }),
    event(2300, "reuse", { ...winui, result: "failed" })], service, 2000), 2000);
  assert.equal(usageSince([event(1500, "start", { pid: 73 })], service, 2000), "wait");
});

test("a second Codex writer holds the model through episode close and resets the idle deadline", () => {
  const activity = [started, event(2500, "reuse"), event(2700, "reuse", { client_pid: 41 })];
  assert.equal(usageSince(activity, service, 2000), "wait");
  activity.push(event(3500, "release"));
  assert.equal(usageSince(activity, service, 2000), "wait");
  activity.push(event(5000, "release", { client_pid: 41 }));
  assert.equal(usageSince(activity, service, 2000), 5000);
  assert.equal(usageSince(activity, service, 6000), 6000);
});
