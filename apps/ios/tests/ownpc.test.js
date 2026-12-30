import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { ArtyApi, ArtyError } from "../js/api.js";
import { HolderFeed, PcSession, holderLine } from "../js/ownpc.js";

const noWait = async () => {};
const answers = (body, status = 200, headers = {}) => new Response(status === 204 ? null : typeof body === "string" ? body : JSON.stringify(body), { status, headers });

function server(handle) {
  const asked = [];
  const api = new ArtyApi({ apiKey: "made-up" }, { fetchImpl: async (path, options) => {
    const call = { path, method: options.method, headers: options.headers, body: options.body ? JSON.parse(options.body) : null };
    asked.push(call);
    if (path.endsWith("/tickets")) return answers({ ticket: "t1" }, 201);
    if (path.endsWith("/sessions")) return answers({ session: "s1", width: 10, height: 10 }, 201);
    return handle(call, asked);
  } });
  return { api, asked };
}

async function opened(handle) {
  const { api, asked } = server(handle);
  const session = new PcSession(api, { sleep: noWait });
  await session.open();
  return { session, asked };
}

test("a view is opened with a one-use ticket and the session goes in a header, never in an address", async () => {
  const { session, asked } = await opened(() => answers("", 204));
  assert.deepEqual(asked.map((call) => call.path), ["/v1/own-pc/tickets", "/v1/own-pc/sessions"]);
  assert.equal(asked[1].body.ticket, "t1");
  await session.nextPicture();
  assert.equal(asked[2].headers["X-Arty-Pc-Session"], "s1");
  assert.ok(!asked[2].path.includes("s1"));
});

test("pictures are asked for one at a time, only new ones are shown, and it stops when the page is gone", async () => {
  const replies = [answers("one", 200, { "X-Arty-Pc-Picture": "m1" }), answers("", 204), answers("two", 200, { "X-Arty-Pc-Picture": "m2" })];
  const { session, asked } = await opened((call) => (call.path.endsWith("/leave") ? answers({}) : replies.shift()));
  const shown = [];
  await session.watch((picture) => { shown.push(picture); }, () => shown.length < 2);
  assert.deepEqual(await Promise.all(shown.map((picture) => picture.text())), ["one", "two"]);
  assert.deepEqual(asked.slice(2).map((call) => call.path),
    ["/v1/own-pc/frame?after=", "/v1/own-pc/frame?after=m1", "/v1/own-pc/frame?after=m1", "/v1/own-pc/leave"]);
  assert.equal(session.isOpen(), false);
});

test("an ended view stops asking and a short drop is tried again", async () => {
  let tries = 0;
  const { session } = await opened(() => {
    tries += 1;
    if (tries < 3) throw new TypeError("offline");
    return answers({ error: { message: "this view of Arty's PC has ended; open it again" } }, 410);
  });
  await assert.rejects(session.watch(() => {}), /has ended/);
  assert.equal(tries, 3);
  assert.equal(session.isOpen(), false);
});

test("taking over waits for the step Arty is on", async () => {
  const states = ["taking", "taking", "held"];
  const { session } = await opened(() => answers({ state: states.shift(), here: true }));
  const told = [];
  const view = await session.take((now) => told.push(now.state));
  assert.equal(view.state, "held");
  assert.deepEqual(told, ["taking", "taking", "held"]);
});

test("steps go in order with a rising number, one batch at a time, and moves in between are dropped", async () => {
  let open;
  const held = new Promise((resolve) => { open = resolve; });
  const { session, asked } = await opened(async () => { await held; return answers({ done: true }); });
  const first = session.add({ type: "down" });
  session.add({ type: "move", x: 0.1, y: 0.1 });
  session.add({ type: "move", x: 0.2, y: 0.2 });
  session.add({ type: "up" });
  open();
  await first;
  const batches = asked.slice(2).map((call) => call.body);
  assert.deepEqual(batches, [{ n: 1, events: [{ type: "down" }] }, { n: 2, events: [{ type: "move", x: 0.2, y: 0.2 }, { type: "up" }] }]);
});

const BACKSPACE = { type: "key", keys: ["backspace"] };

async function onASlowLink() {
  const held = [];
  const { session, asked } = await opened(() => new Promise((resolve) => { held.push(() => resolve(answers({ done: true }))); }));
  const arrive = async () => {
    held.shift()();
    await new Promise((resolve) => { setTimeout(resolve, 0); });
  };
  return { session, arrive, sent: () => asked.slice(2).flatMap((call) => call.body.events) };
}

test("a key held down on a slow link has at most a few steps waiting, and letting go drops them", async () => {
  const { session, arrive, sent } = await onASlowLink();
  session.add(BACKSPACE);
  for (let repeat = 0; repeat < 29; repeat += 1) session.add({ ...BACKSPACE }, true);
  assert.equal(session.waiting.length, 3);
  session.add({ type: "text", text: "a" });
  session.dropRepeats();
  assert.deepEqual(session.waiting, [{ type: "text", text: "a" }]);
  await arrive();
  assert.deepEqual(sent(), [BACKSPACE, { type: "text", text: "a" }]);
});

test("every tap of a key counts, however slow the link", async () => {
  const { session } = await onASlowLink();
  for (let tap = 0; tap < 10; tap += 1) session.add({ ...BACKSPACE });
  session.dropRepeats();
  assert.equal(session.waiting.length, 9);
});

test("of the mouse's moves only the newest waits, and a drag keeps its last one before the button goes up", async () => {
  const { session } = await onASlowLink();
  const move = (x) => ({ type: "move", x, y: 0 });
  session.add({ type: "down" });
  for (let step = 1; step <= 9; step += 1) {
    session.add(move(step / 10));
    session.add({ type: "text", text: String(step) });
  }
  assert.deepEqual(session.waiting.filter(({ type }) => type === "move"), [move(0.9)]);
  session.add(move(1));
  session.add({ type: "up" });
  session.add(move(0));
  assert.deepEqual(session.waiting.slice(-3), [move(1), { type: "up" }, move(0)]);
});

test("a batch lost on the way is sent once more under the same number, a refused one is not", async () => {
  let tries = 0;
  const dropped = await opened(() => {
    tries += 1;
    if (tries === 1) throw new TypeError("offline");
    return answers({ done: true });
  });
  await dropped.session.add({ type: "text", text: "a" });
  assert.deepEqual(dropped.asked.slice(2).map((call) => call.body.n), [1, 1]);
  const refused = await opened(() => answers({ error: { message: "take over first" } }, 409));
  await assert.rejects(refused.session.add({ type: "text", text: "a" }), /take over first/);
  assert.equal(refused.asked.length, 3);
});

test("leaving ends the view and drops what was still waiting", async () => {
  const { session, asked } = await opened(() => answers({}));
  session.waiting = [{ type: "up" }];
  await session.leave();
  await session.leave();
  assert.deepEqual(asked.slice(2).map((call) => call.path), ["/v1/own-pc/leave"]);
  assert.deepEqual([session.isOpen(), session.waiting], [false, []]);
});

test("every device can say who has it", () => {
  assert.match(holderLine({ state: "held", holder: "Pixel 9", here: false }), /^Pixel 9 has Arty's PC/);
  assert.match(holderLine({ state: "held", holder: "Pixel 9", here: true }), /^You have/);
  assert.match(holderLine({ state: "paused", holder: "Pixel 9" }), /waits until you hand it back/);
  assert.match(holderLine({ state: "taking", holder: "" }), /^One of your devices/);
  for (const view of [{ state: "free" }, {}, undefined]) assert.equal(holderLine(view), "");
});

test("the banner follows changes, survives an old server and ends when stopped", async () => {
  const views = [{ state: "held", seen: 4, enabled: true }, {}, new ArtyError(404, "not found"), { state: "free", seen: 5, enabled: true }];
  const paths = [];
  const told = [];
  const api = { request: async (method, path) => {
    paths.push(path);
    const view = views.shift();
    if (view instanceof Error) throw view;
    return view;
  } };
  const feed = new HolderFeed(api, (view) => {
    told.push(view.state);
    if (view.state === "free") feed.stop();
  }, { sleep: noWait });
  await feed.start();
  assert.deepEqual(told, ["held", undefined, "free"]);
  assert.match(paths[0], /seen=&wait=0/);
  assert.match(paths[1], /seen=4&wait=20/);
});

class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, children: [], listeners: {}, attributes: {}, textContent: "", hidden: false, disabled: false, isConnected: true, isInAHiddenView: false, dataset: {},
      value: "", checked: false, classList: { add() {}, remove() {} } });
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = children; }
  getBoundingClientRect() { return { left: 100, top: 50, width: 200, height: 100 }; }
  setPointerCapture() {}
  closest(selector) { return selector === "[hidden]" && this.isInAHiddenView ? this : null; }
  focus() {}
  set innerHTML(value) { throw new Error("remote text must not go through innerHTML"); }
}

async function page() {
  globalThis.Node = FakeElement;
  globalThis.document = { hidden: false, listeners: {}, createElement: (tag) => new FakeElement(tag), getElementById: () => new FakeElement("div"),
    addEventListener(type, listener) { this.listeners[type] = listener; }, removeEventListener(type) { delete this.listeners[type]; } };
  const { OwnPcPage, keyEvent, placeOn, renderOwnPc } = await import("../js/ownpcpage.js");
  const sent = [];
  const left = [];
  const session = { repeats: [], dropped: 0, isOpen: () => left.length === 0, dropRepeats() { this.dropped += 1; },
    async add(event, isRepeat) { sent.push(event); this.repeats.push(isRepeat); }, leave: async () => { left.push(true); }, letGo: async () => {} };
  const api = { request: async () => ({ state: "paused", enabled: true }) };
  const made = new OwnPcPage(new FakeElement("div"), api, { session, now: () => 1e9 });
  made.build();
  return { made, session, sent, left, keyEvent, placeOn, renderOwnPc };
}

const pointer = (more) => ({ clientX: 200, clientY: 100, button: 0, pointerId: 1, preventDefault() {}, ...more });

test("nothing is sent before the owner has it, and a press is let go with the same button", async () => {
  const { made, sent } = await page();
  made.show({ state: "free", enabled: true });
  made.screen.listeners.pointerdown(pointer());
  made.screen.listeners.keydown({ key: "a", preventDefault() {} });
  assert.deepEqual([sent, made.hands.hidden, made.backButton.hidden], [[], true, true]);
  made.show({ state: "held", here: true, enabled: true });
  assert.equal(made.hands.hidden, false);
  made.rightClick.checked = true;
  made.screen.listeners.pointerdown(pointer());
  made.rightClick.checked = false;
  made.screen.listeners.pointerup(pointer({ clientX: 400 }));
  assert.deepEqual(sent, [{ type: "down", button: "right", x: 0.5, y: 0.5 }, { type: "up", button: "right", x: 1, y: 0.5 }]);
});

test("another device's hold can't be handed back from here", async () => {
  const { made } = await page();
  made.show({ state: "held", here: false, holder: "<b>Pixel</b>", enabled: true });
  assert.equal(made.backButton.hidden, true);
  assert.match(made.status.textContent, /<b>Pixel<\/b>/);
  made.show({ state: "paused", enabled: true });
  assert.equal(made.backButton.hidden, false);
});

test("typed text leaves the box at once and goes as one step", async () => {
  const { made, sent } = await page();
  made.show({ state: "held", here: true, enabled: true });
  made.typed.value = "hunter2";
  made.typeText();
  assert.deepEqual([made.typed.value, sent], ["", [{ type: "text", text: "hunter2" }]]);
});

test("keys on a real keyboard become steps Arty's PC knows", async () => {
  const { keyEvent } = await page();
  assert.deepEqual(keyEvent({ key: "é" }), { type: "text", text: "é" });
  assert.deepEqual(keyEvent({ key: "Tab", shiftKey: true }), { type: "key", keys: ["shift", "tab"] });
  assert.deepEqual(keyEvent({ key: "S", ctrlKey: true, shiftKey: true }), { type: "key", keys: ["ctrl", "shift", "s"] });
  for (const key of ["Shift", "Dead", "F13", "Unidentified"]) assert.equal(keyEvent({ key }), null);
});

test("the page says which keys are repeats of a held one, and when it is let go", async () => {
  const { made, session } = await page();
  made.show({ state: "held", here: true, enabled: true });
  const key = (repeat) => ({ key: "Backspace", repeat, preventDefault() {} });
  made.screen.listeners.keydown(key(false));
  made.screen.listeners.keydown(key(true));
  assert.deepEqual(session.repeats, [false, true]);
  assert.equal(session.dropped, 0);
  made.screen.listeners.keyup({ key: "Backspace" });
  made.screen.listeners.blur({});
  assert.equal(session.dropped, 2);
});

test("watching stops as soon as the page is hidden", async () => {
  const { renderOwnPc } = await page();
  const asked = [];
  const api = { request: async (method, path) => { asked.push(path); return path.endsWith("/tickets") ? { ticket: "t" } : { session: "s", state: "held", here: true }; },
    exchange: async (method, path) => {
      asked.push(path);
      if (path.includes("/frame")) return new Promise(() => {});
      return answers({});
    } };
  const container = new FakeElement("div");
  await renderOwnPc(container, api);
  const watch = container.children.flatMap((child) => child.children).find((child) => child.children?.includes("Watch"));
  watch.listeners.click();
  await new Promise((resolve) => { setTimeout(resolve, 5); });
  document.hidden = true;
  document.listeners.visibilitychange();
  assert.equal(asked.filter((path) => path.endsWith("/leave")).length, 1);
});

test("the picture stops when another tab of the app is shown", async () => {
  const { renderOwnPc } = await page();
  const container = new FakeElement("div");
  const asked = [];
  const api = { request: async (method, path) => (path.endsWith("/tickets") ? { ticket: "t" } : { session: "s", state: "held", here: true }),
    exchange: async (method, path) => {
      asked.push(path.split("?")[0].split("/").at(-1));
      container.isInAHiddenView = true;
      await new Promise((resolve) => { setTimeout(resolve, 1); });
      if (asked.length > 5) return answers("over", 410).json();
      return answers("", path.includes("/frame") ? 204 : 200);
    } };
  await renderOwnPc(container, api);
  const watch = container.children.flatMap((child) => child.children).find((child) => child.children?.includes("Watch"));
  watch.listeners.click();
  await new Promise((resolve) => { setTimeout(resolve, 50); });
  assert.deepEqual(asked, ["frame", "leave"]);
});

test("the app has the page, the banner and the cached files", () => {
  const read = (name) => readFileSync(new URL(`../${name}`, import.meta.url), "utf8");
  assert.match(read("index.html"), /id="pc-holder"[^>]*hidden/);
  assert.match(read("js/app.js"), /ownpc: renderOwnPc/);
  assert.match(read("js/app.js"), /new HolderFeed\(api, showHolder\)/);
  assert.match(read("sw.js"), /"js\/ownpc\.js", "js\/ownpcpage\.js"/);
});
