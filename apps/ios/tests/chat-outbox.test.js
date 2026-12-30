import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { GAVE_UP_MESSAGE } from "../js/api.js";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.textContent = "";
    this.hidden = false;
    this.value = "";
    this.className = "";
    this.style = { setProperty() {} };
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = []; this.append(...children); }
  remove() {}
  click() { this.listeners.click?.(); }
  querySelector() { return null; }
  querySelectorAll() { return []; }
}

const everyone = (element) => element.children.filter((child) => typeof child !== "string").flatMap((child) => [child, ...everyone(child)]);
const buttonsNamed = (view, text) => everyone(view.messageList).filter((element) => element.tag === "button" && element.children.includes(text));
const toasts = [];

function storage(initial = []) {
  const values = new Map([["arty.conversations", JSON.stringify(initial)]]);
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
}

function goOnline(online) {
  Object.defineProperty(globalThis, "navigator", { value: { onLine: online }, configurable: true, writable: true });
}

const refusal = (status, extra = {}) => Object.assign(new Error("refused"), { status, ...extra });

async function chatView({ store = storage(), startChat, waitForAnswer } = {}) {
  globalThis.Node = FakeElement;
  globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: () => ({ set textContent(value) { toasts.push(value); }, set hidden(value) {} }) };
  globalThis.requestAnimationFrame = () => {};
  const { ChatView } = await import("../js/chat.js");
  const sent = [];
  const api = {
    held: async () => [], models: async () => [],
    startChat: async (...args) => { sent.push(args); return (startChat ?? (async () => "job1"))(...args); },
    waitForAnswer: waitForAnswer ?? (async () => ({ failed: false, text: "Hello back.", toolsUsed: [] })),
  };
  const view = new ChatView({ api, storage: store, container: new FakeElement("section"), titleElement: new FakeElement("h1"), onConversationsChanged: () => {} });
  view.held = { setTurnActive() {}, refresh() {} };
  view.current = view.store.create("Arty");
  return { view, sent, store };
}

async function typeAndSend(view, text) {
  view.textInput.value = text;
  view.send();
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));
}

const lastOf = (view) => view.store.get(view.current.id).messages.at(-1);
const quiet = (view) => clearTimeout(view.outboxTimer);

afterEach(() => { goOnline(true); toasts.length = 0; });

test("a message sent with no connection waits in the chat and never hits the network", async () => {
  goOnline(false);
  const { view, sent } = await chatView();
  await typeAndSend(view, "are you there?");
  quiet(view);
  assert.equal(sent.length, 0);
  assert.equal(lastOf(view).delivery, "waiting");
  assert.equal(view.turn, null);
  assert.ok(buttonsNamed(view, "Send now").length === 1);
  assert.ok(everyone(view.messageList).some((element) => element.children.includes("Waiting to send")));
});

test("a waiting message is sent again with the same turn id once the connection is back, and then it is a normal message", async () => {
  goOnline(false);
  let attempt = 0;
  const { view, sent } = await chatView({ startChat: async () => { attempt += 1; return "job1"; } });
  await typeAndSend(view, "are you there?");
  const turnId = lastOf(view).turnId;
  goOnline(true);
  view.flushOutbox(true);
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));
  quiet(view);
  assert.equal(attempt, 1);
  assert.equal(sent[0][5], turnId);
  const messages = view.store.get(view.current.id).messages;
  assert.equal(messages.length, 2);
  assert.equal("delivery" in messages[0], false);
  assert.equal(messages[1].content, "Hello back.");
});

test("a request refused before the brain took it queues and retries on a growing wait", async () => {
  const { view } = await chatView({ startChat: async () => { throw refusal(503); } });
  await typeAndSend(view, "hello");
  const first = lastOf(view);
  assert.equal(first.delivery, "waiting");
  assert.equal(first.attempts, 1);
  assert.ok(view.outboxTimer);
  quiet(view);
  view.flushOutbox(true);
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));
  quiet(view);
  assert.equal(lastOf(view).attempts, 2);
  assert.ok(lastOf(view).retryAt > first.retryAt - 1);
});

test("a gateway refusal that may have come after the brain took it stops retrying by itself once 50 minutes are gone", async () => {
  const { view, sent } = await chatView({ startChat: async () => { throw refusal(502); } });
  await typeAndSend(view, "hello");
  quiet(view);
  assert.equal(lastOf(view).delivery, "waiting");
  assert.equal(lastOf(view).risky, true);
  const id = view.current.id;
  const old = view.store.get(id);
  view.store.save({ ...old, messages: old.messages.map((message) => ({ ...message, sent: Date.now() - 51 * 60 * 1000 })) });
  view.flushOutbox(true);
  await new Promise((resolve) => setImmediate(resolve));
  quiet(view);
  assert.equal(sent.length, 1);
  assert.equal(view.store.get(id).messages.at(-1).delivery, "unsure");
});

test("a request that timed out may not have sent, and is never sent again by itself", async () => {
  const { view, sent } = await chatView({ startChat: async () => { throw refusal(0, { timedOut: true }); } });
  await typeAndSend(view, "send the report");
  assert.equal(lastOf(view).delivery, "unsure");
  assert.equal(view.outboxTimer, null);
  view.flushOutbox(true);
  view.flushOutbox(false);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(sent.length, 1);
  assert.ok(buttonsNamed(view, "Retry").length === 1);
  assert.ok(buttonsNamed(view, "Delete").length === 1);
  assert.ok(everyone(view.messageList).some((element) => element.children.includes("May not have sent")));
});

test("Retry on a message that may not have sent sends it once more under the same turn id", async () => {
  let fail = true;
  const { view, sent } = await chatView({ startChat: async () => { if (fail) throw refusal(0, { timedOut: true }); return "job1"; } });
  await typeAndSend(view, "send the report");
  const turnId = lastOf(view).turnId;
  fail = false;
  view.retryHeld();
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(sent.length, 2);
  assert.equal(sent[1][5], turnId);
  assert.equal(view.store.get(view.current.id).messages.at(-1).content, "Hello back.");
});

test("Delete drops the held message and leaves the chat free to send", async () => {
  goOnline(false);
  const { view } = await chatView();
  await typeAndSend(view, "hello");
  quiet(view);
  view.deleteHeld();
  assert.equal(view.store.get(view.current.id).messages.length, 0);
  assert.equal(view.outboxTimer, null);
});

test("an answer that never came marks the question as maybe not sent instead of adding a failed reply", async () => {
  const { view } = await chatView({ waitForAnswer: async () => ({ failed: true, text: GAVE_UP_MESSAGE }) });
  await typeAndSend(view, "work it out");
  const messages = view.store.get(view.current.id).messages;
  assert.equal(messages.length, 1);
  assert.equal(messages[0].delivery, "unsure");
  assert.equal(view.store.get(view.current.id).pendingJobId, null);
});

test("an error the brain itself reports is still a failed reply with Retry, not an outbox case", async () => {
  const { view } = await chatView({ waitForAnswer: async () => ({ failed: true, text: "Arty hit an error: the engine is down" }) });
  await typeAndSend(view, "work it out");
  const messages = view.store.get(view.current.id).messages;
  assert.equal(messages.length, 2);
  assert.equal(messages[1].failed, true);
  assert.equal("delivery" in messages[0], false);
});

test("a refusal such as a bad key is a failed reply, not something to queue", async () => {
  const { view } = await chatView({ startChat: async () => { throw refusal(401); } });
  await typeAndSend(view, "hello");
  const messages = view.store.get(view.current.id).messages;
  assert.equal(messages.at(-1).failed, true);
  assert.equal("delivery" in messages[0], false);
});

test("while a message is held the same chat will not send another", async () => {
  goOnline(false);
  const { view, sent } = await chatView();
  await typeAndSend(view, "first");
  quiet(view);
  await typeAndSend(view, "second");
  assert.equal(view.store.get(view.current.id).messages.length, 1);
  assert.match(toasts.at(-1), /waiting to send/i);
  assert.equal(sent.length, 0);
});

test("the queue survives the app closing: a new session sends what was waiting", async () => {
  goOnline(false);
  const first = await chatView();
  await typeAndSend(first.view, "are you there?");
  quiet(first.view);
  const id = first.view.current.id;
  goOnline(true);
  const second = await chatView({ store: first.store });
  second.view.start();
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));
  quiet(second.view);
  assert.equal(second.sent.length, 1);
  assert.equal(second.view.store.get(id).messages.at(-1).content, "Hello back.");
});

test("a message caught mid-send by the app closing comes back as one that may not have sent", async () => {
  const stored = [{ id: "c1", title: "t", model: "Arty", updated: 1, messages: [{ role: "user", content: "hi", delivery: "sending", turnId: "t1", sent: 1 }] }];
  const { view, sent } = await chatView({ store: storage(stored) });
  view.start();
  await new Promise((resolve) => setImmediate(resolve));
  quiet(view);
  assert.equal(sent.length, 0);
  assert.equal(view.store.get("c1").messages[0].delivery, "unsure");
});

test("snoozing a chat is saved on the chat, shows on it, and clears when asked", async () => {
  const { view } = await chatView();
  view.current = view.store.save({ ...view.current, messages: [{ role: "user", content: "hi", sent: 1 }] });
  view.render();
  view.setSnooze("hour");
  assert.ok(view.store.get(view.current.id).snoozedUntil > Date.now());
  assert.match(everyone(view.snoozeRow).map((element) => element.textContent || element.children.filter((c) => typeof c === "string").join("")).join(" "), /Snoozed until/);
  view.setSnooze(undefined);
  assert.equal("snoozedUntil" in view.store.get(view.current.id), false);
});

test("a snooze that is over is cleared when the chat is opened, and one still running is kept", async () => {
  const stored = [
    { id: "over", title: "a", model: "Arty", updated: 1, snoozedUntil: Date.now() - 1000, messages: [{ role: "user", content: "x", sent: 1 }] },
    { id: "live", title: "b", model: "Arty", updated: 2, snoozedUntil: Date.now() + 3_600_000, messages: [{ role: "user", content: "x", sent: 1 }] },
  ];
  const { view } = await chatView({ store: storage(stored) });
  view.open("over");
  view.open("live");
  assert.equal("snoozedUntil" in view.store.get("over"), false);
  assert.ok(view.store.get("live").snoozedUntil > Date.now());
});

test("a custom snooze in the past is refused with a plain note", async () => {
  const { view } = await chatView();
  view.current = view.store.save({ ...view.current, messages: [{ role: "user", content: "hi", sent: 1 }] });
  view.setSnooze("custom", Date.now() - 5000);
  assert.match(toasts.at(-1), /future/i);
  assert.equal("snoozedUntil" in view.store.get(view.current.id), false);
});

test("a network error while online, once the request had started, may not have sent", async () => {
  const { view, sent } = await chatView({ startChat: async () => { throw refusal(0); } });
  await typeAndSend(view, "send the report");
  assert.equal(lastOf(view).delivery, "unsure");
  assert.equal(view.outboxTimer, null);
  view.flushOutbox(true);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(sent.length, 1);
});

test("retrying a failed reply asks again under a new turn id", async () => {
  const { view, sent } = await chatView({ waitForAnswer: async () => ({ failed: true, text: "Arty hit an error: the engine is down" }) });
  await typeAndSend(view, "work it out");
  const first = sent[0][5];
  view.retry();
  await new Promise((resolve) => setImmediate(resolve));
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(sent.length, 2);
  assert.notEqual(sent[1][5], first);
  assert.ok(sent[1][5]);
});

test("a waiting message saved by the earlier rules comes back as one that may not have sent", async () => {
  const stored = [{ id: "c1", title: "t", model: "Arty", updated: 1, messages: [{ role: "user", content: "hi", delivery: "waiting", attempts: 1, retryAt: 1, turnId: "t1", sent: 1 }] }];
  const { view, sent } = await chatView({ store: storage(stored) });
  view.start();
  await new Promise((resolve) => setImmediate(resolve));
  quiet(view);
  assert.equal(sent.length, 0);
  assert.equal(view.store.get("c1").messages[0].delivery, "unsure");
});

test("the status line is one steady element and the buttons are not inside a live region", async () => {
  goOnline(false);
  const { view } = await chatView();
  await typeAndSend(view, "hello");
  quiet(view);
  const status = view.deliveryStatus;
  assert.equal(status.textContent, "Waiting to send");
  view.render();
  assert.equal(view.deliveryStatus, status);
  const rows = everyone(view.messageList).filter((element) => String(element.className).startsWith("delivery "));
  assert.equal(rows.length, 1);
  assert.equal(rows[0].attributes.role, undefined);
  assert.equal(everyone(rows[0]).some((element) => element.attributes.role === "status"), false);
});

test("a message that may not have sent says a retry may be answered twice, and an old one warns on retry", async () => {
  const stored = [{ id: "c1", title: "t", model: "Arty", updated: 1, messages: [{ role: "user", content: "hi", delivery: "unsure", turnId: "t1", sent: Date.now() - 2 * 3_600_000 }] }];
  const { view } = await chatView({ store: storage(stored) });
  view.open("c1");
  assert.ok(everyone(view.messageList).some((element) => element.children.includes("If it did arrive, Arty may answer twice.")));
  view.retryHeld();
  await new Promise((resolve) => setImmediate(resolve));
  quiet(view);
  assert.match(toasts[0], /over an hour ago/);
});

test("Pick a time only shows the picker, and a separate Snooze button sets it", async () => {
  const { view } = await chatView();
  view.current = view.store.save({ ...view.current, messages: [{ role: "user", content: "hi", sent: 1 }] });
  view.snoozePanelOpen = true;
  view.render();
  const named = (text) => everyone(view.snoozeRow).find((element) => element.tag === "button" && element.children.includes(text));
  named("Pick a time").click();
  assert.equal("snoozedUntil" in view.store.get(view.current.id), false);
  assert.ok(named("Snooze"));
  view.setSnooze("hour");
  assert.ok(everyone(view.snoozeRow).some((element) => element.children.includes("Clear snooze")));
});

test("another chat's message in flight is named, not a silent block", async () => {
  const { view } = await chatView();
  view.turn = { conversationId: "elsewhere" };
  view.render();
  assert.match(view.deliveryStatus.textContent, /another chat/);
  quiet(view);
});

test("Arty on this same machine is asked even without a network", async () => {
  goOnline(false);
  for (const hostname of ["127.0.0.1", "localhost", "[::1]"]) {
    globalThis.location = { hostname };
    const { view, sent } = await chatView();
    await typeAndSend(view, "are you there?");
    quiet(view);
    assert.equal(sent.length, 1, hostname);
  }
  delete globalThis.location;
});
