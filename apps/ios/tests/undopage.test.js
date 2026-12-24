import assert from "node:assert/strict";
import { test } from "node:test";
import { all, button, installPage } from "./fake-page.js";
import { renderUndo } from "../js/undopage.js";
import { ArtyApi } from "../js/api.js";

const CARD = { id: "cards-4", kind: "cards", what: "3 cards on Rivers", state: "Added", can_undo: true, created: 1000, seconds_left: null };
const HELD = { id: "held-ab", kind: "send", what: "Email to Robin", state: "Waiting", can_undo: true, created: 1000, seconds_left: 7.2 };
const GONE = { ...CARD, id: "cards-1", what: "Old card", state: "Taken back", can_undo: false };

function timers() {
  const pending = [];
  return { pending, options: { schedule: (work) => pending.push(work), cancel: () => {}, isShowing: () => true } };
}

test("each thing that can be undone has one named button, and one tap takes it back and says so", async () => {
  const { container } = installPage();
  const undone = [];
  let items = [CARD, GONE];
  const api = { undoList: async () => ({ items }), undo: async (id) => { undone.push(id); items = [GONE]; return { undone: true, message: "Took back 3 cards on Rivers." }; } };
  await renderUndo(container, api, timers().options);
  assert.equal(button(container, "Undo: Old card"), undefined);
  await button(container, "Undo: 3 cards on Rivers").click();
  assert.deepEqual(undone, ["cards-4"]);
  const status = all(container).find((child) => child.attributes.role === "status");
  assert.equal(status.textContent, "Took back 3 cards on Rivers.");
  assert.equal(document.activeElement, status);
  assert.equal(button(container, "Undo: 3 cards on Rivers"), undefined);
});

test("a refused undo shows the reason and loads the list again", async () => {
  const { container } = installPage();
  let loads = 0;
  const api = { undoList: async () => { loads += 1; return { items: [CARD] }; }, undo: async () => { throw new Error("Too late for that one."); } };
  await renderUndo(container, api, timers().options);
  await button(container, "Undo: 3 cards on Rivers").click();
  assert.match(container.textContent, /Too late for that one\./);
  assert.equal(loads, 2);
});

test("a held send counts down, keeps the focus on its button, and stops once nothing counts", async () => {
  const { container } = installPage();
  const { pending, options } = timers();
  let items = [HELD];
  await renderUndo(container, { undoList: async () => ({ items }) }, options);
  assert.match(container.textContent, /Waiting, goes ahead in 8 seconds/);
  button(container, "Undo: Email to Robin").focus();
  items = [{ ...HELD, seconds_left: 1 }];
  await pending.shift()();
  assert.match(container.textContent, /goes ahead in 1 second(?!s)/);
  assert.equal(document.activeElement, button(container, "Undo: Email to Robin"));
  items = [];
  await pending.shift()();
  assert.equal(pending.length, 0);
  assert.match(container.textContent, /Nothing to undo/);
});

test("an older list that arrives late never replaces a newer one", async () => {
  const { container } = installPage();
  const answers = [];
  const api = { undoList: () => new Promise((resolve) => { answers.push(resolve); }) };
  const opened = renderUndo(container, api, timers().options);
  const refreshed = button(container, "Refresh").click();
  answers[1]({ items: [GONE] });
  await refreshed;
  answers[0]({ items: [CARD] });
  await opened;
  assert.match(container.textContent, /Old card/);
  assert.equal(button(container, "Undo: 3 cards on Rivers"), undefined);
});

test("the button can't be tapped twice while the undo is on its way", async () => {
  const { container } = installPage();
  let finish;
  const api = { undoList: async () => ({ items: [CARD] }), undo: () => new Promise((resolve) => { finish = resolve; }) };
  await renderUndo(container, api, timers().options);
  const undo = button(container, "Undo: 3 cards on Rivers");
  const tapped = undo.click();
  assert.equal(undo.disabled, true);
  finish({ message: "Undone." });
  await tapped;
});

test("a countdown asks only while the page is there and in sight, and ends when the page is gone", async () => {
  const { container } = installPage();
  const { pending } = timers();
  let loads = 0;
  const api = { undoList: async () => { loads += 1; return { items: [HELD] }; } };
  await renderUndo(container, api, { schedule: (work) => pending.push(work), cancel: () => {} });
  document.visibilityState = "hidden";
  await pending.shift()();
  assert.deepEqual([loads, pending.length], [1, 1]);
  document.visibilityState = "visible";
  container.closest = () => container;
  await pending.shift()();
  assert.deepEqual([loads, pending.length], [1, 1]);
  container.closest = () => null;
  await pending.shift()();
  assert.deepEqual([loads, pending.length], [2, 1]);
  container.isConnected = false;
  await pending.shift()();
  assert.deepEqual([loads, pending.length], [2, 0]);
});

test("offline says why, and an older server is named as the reason", async () => {
  const { container } = installPage();
  await renderUndo(container, { undoList: async () => { throw new Error("Arty's server isn't answering."); } }, timers().options);
  assert.match(container.textContent, /isn't answering/);
  assert.ok(button(container, "Refresh"));
  await renderUndo(container, { undoList: async () => { throw Object.assign(new Error("not found"), { status: 404 }); } }, timers().options);
  assert.match(container.textContent, /Update Arty's server first/);
});

test("the page asks for the list and undoes one by its id", async () => {
  const calls = [];
  const api = new ArtyApi({ apiKey: "k", accessId: "", accessSecret: "" }, { fetchImpl: async (url, options) => {
    calls.push(`${options.method} ${url}`);
    return new Response(JSON.stringify({ items: [] }), { status: 200 });
  }, baseUrl: "https://arty.example" });
  await api.undoList();
  await api.undo("held-a/b");
  await api.answerNext(3);
  assert.deepEqual(calls.map((call) => call.replace(/https?:\/\/[^/]*/, "")), ["GET /v1/undo", "POST /v1/undo/held-a%2Fb", "POST /v1/later/3/front"]);
});
