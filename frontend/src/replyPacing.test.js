import assert from "node:assert/strict";
import test from "node:test";
import { createReplyPacer } from "./replyPacing.js";

test("buffered text reveals at most two graphemes per tick after generation ends", async ({ mock }) => {
  mock.timers.enable({ apis: ["setTimeout"] });
  const updates = [];
  const pacer = createReplyPacer(text => updates.push(text), new AbortController().signal);
  const text = "读".repeat(64);
  let settled = false;
  const finished = pacer.finish(text).then(() => { settled = true; });
  assert.deepEqual(updates, []);
  mock.timers.tick(50);
  assert.equal(updates.at(-1).length, 2);
  mock.timers.tick(50);
  assert.equal(updates.at(-1).length, 4);
  mock.timers.tick(50);
  assert.equal(updates.at(-1).length, 5);
  await Promise.resolve();
  assert.equal(settled, false);
  for (let i = 0; i < 59; i++) mock.timers.tick(50);
  await finished;
  assert.equal(updates.at(-1), text);
  pacer.dispose();
});

test("replacement frames withdraw stale text and keep joined Unicode intact", ({ mock }) => {
  mock.timers.enable({ apis: ["setTimeout"] });
  const updates = [];
  const pacer = createReplyPacer(text => updates.push(text), new AbortController().signal);
  pacer.offer("原文");
  mock.timers.tick(50);
  pacer.offer("👩‍⚕️医生");
  assert.deepEqual(updates, ["原", ""]);
  mock.timers.tick(50);
  assert.equal(updates.at(-1), "👩‍⚕️");
  pacer.dispose();
});

test("show full can release the final reply while cancelling the visible playback", async ({ mock }) => {
  mock.timers.enable({ apis: ["setTimeout"] });
  const controller = new AbortController();
  const updates = [];
  const pacer = createReplyPacer(text => updates.push(text), controller.signal);
  const finished = pacer.finish("正文还有剩余");
  mock.timers.tick(50);
  controller.abort();
  await finished;
  mock.timers.tick(500);
  assert.deepEqual(updates, ["正"]);
  pacer.dispose();
});
