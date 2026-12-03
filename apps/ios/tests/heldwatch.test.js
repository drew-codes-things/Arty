import assert from "node:assert/strict";
import { test } from "node:test";
import { GRACE_MS, HOLDS_POLL_MS, HeldWatcher, TURN_POLL_MS } from "../js/heldwatch.js";

function setup(answers) {
  const clock = { at: 0 };
  const timers = [];
  const shown = [];
  let asked = 0;
  const api = { held: async () => { asked += 1; const next = answers.shift(); if (next instanceof Error) throw next; return next ?? []; } };
  const watcher = new HeldWatcher({
    api, onChange: (items) => shown.push(items.map((item) => item.id)),
    schedule: (work, delay) => { const timer = { work, delay, live: true }; timers.push(timer); return timer; },
    cancel: (timer) => { if (timer) timer.live = false; },
    now: () => clock.at,
  });
  const live = () => timers.filter((timer) => timer.live);
  return { watcher, shown, live, clock, asked: () => asked };
}

test("nothing is asked before a turn starts, and ending a turn asks once more without polling on", async () => {
  const { watcher, live, asked } = setup([[], []]);
  assert.equal(asked(), 0);
  assert.equal(live().length, 0);
  await watcher.setTurnActive(false);
  assert.equal(asked(), 1);
  assert.equal(live().length, 0);
});

test("while a turn is active the brain is asked at the slow rate", async () => {
  const { watcher, live, asked } = setup([[], []]);
  await watcher.setTurnActive(true);
  assert.equal(asked(), 1);
  assert.equal(live().length, 1);
  assert.equal(live()[0].delay, TURN_POLL_MS);
});

test("holds that can still be stopped are shown and polled quickly", async () => {
  const { watcher, live, shown } = setup([[{ id: "a", state: "counting" }, { id: "b", state: "done" }]]);
  await watcher.setTurnActive(true);
  assert.deepEqual(shown.at(-1), ["a"]);
  assert.equal(live()[0].delay, HOLDS_POLL_MS);
});

test("when the turn ends with no holds the polling stops and the bar clears", async () => {
  const { watcher, live, shown } = setup([[], []]);
  await watcher.setTurnActive(true);
  await watcher.setTurnActive(false);
  assert.equal(live().length, 0);
  assert.deepEqual(shown.at(-1), []);
});

test("holds keep being polled after the turn ends until they are gone", async () => {
  const { watcher, live, shown } = setup([[{ id: "a", state: "counting" }], [{ id: "a", state: "counting" }], []]);
  await watcher.setTurnActive(true);
  await watcher.setTurnActive(false);
  assert.equal(live().length, 1);
  await live()[0].work();
  assert.deepEqual(shown.at(-1), []);
  assert.equal(live().length, 0);
});

test("a failed check keeps the bar and retries quickly", async () => {
  const { watcher, live, shown, clock } = setup([[{ id: "a", state: "counting", seconds_left: 9 }], new Error("down"), new Error("down")]);
  await watcher.setTurnActive(true);
  await watcher.setTurnActive(false);
  assert.deepEqual(shown.at(-1), ["a"]);
  assert.equal(live().length, 1);
  assert.equal(live()[0].delay, HOLDS_POLL_MS);
  clock.at = 3000;
  await live()[0].work();
  assert.deepEqual(shown.at(-1), ["a"]);
  assert.equal(live().length, 1);
});

test("kept holds go once their time and the grace are past", async () => {
  const { watcher, live, shown, clock } = setup([[{ id: "a", state: "counting", seconds_left: 9 }], new Error("down"), new Error("down")]);
  await watcher.setTurnActive(false);
  clock.at = 9000 + GRACE_MS + 1;
  await watcher.refresh();
  assert.deepEqual(shown.at(-1), []);
  assert.equal(live().length, 0);
});

test("a failed check with no turn and nothing held shows nothing and stops", async () => {
  const { watcher, live, shown } = setup([new Error("down")]);
  await watcher.setTurnActive(false);
  assert.deepEqual(shown.at(-1), []);
  assert.equal(live().length, 0);
});

test("each hold is stamped with when the phone received it", async () => {
  const { watcher, clock } = setup([[{ id: "a", state: "counting", seconds_left: 9 }]]);
  clock.at = 1234;
  await watcher.setTurnActive(false);
  assert.equal(watcher.items[0].receivedAt, 1234);
});

test("an undo asks again at once", async () => {
  const { watcher, asked } = setup([[{ id: "a", state: "counting" }], []]);
  await watcher.setTurnActive(true);
  await watcher.refresh();
  assert.equal(asked(), 2);
});

test("a hold made as the reply ends is found when the turn ends", async () => {
  const { watcher, live, shown } = setup([[], [{ id: "a", state: "counting" }]]);
  await watcher.setTurnActive(true);
  await watcher.setTurnActive(false);
  assert.deepEqual(shown.at(-1), ["a"]);
  assert.equal(live()[0].delay, HOLDS_POLL_MS);
});

test("a long turn is polled slowly and only a hold makes it fast", () => {
  assert.ok(TURN_POLL_MS >= 5000);
  assert.ok(HOLDS_POLL_MS <= 1000);
});
