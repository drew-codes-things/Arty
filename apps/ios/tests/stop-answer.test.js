import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { afterEach, beforeEach, mock, test } from "node:test";
import { FakeElement, all, button, installPage, settle } from "./fake-page.js";
import { ArtyApi, RESTARTED_MESSAGE } from "../js/api.js";

const { container, toast } = installPage();
globalThis.requestAnimationFrame = () => {};
const { ChatView } = await import("../js/chat.js");
const { loadPreferences, savePreferences } = await import("../js/settings.js");
const { historyToSend } = await import("../js/conversations.js");
const { stopNote } = await import("../js/stopping.js");

const STOP = "Stop the answer";
const LATER = "Send after this answer";
const PAST_A_DOUBLE_TAP_MS = 1000;
const NO_STEPS = { steps: [], pending: [] };
const STOPPED = { failed: false, text: "The first half", toolsUsed: [], arty: { stopped: true } };
const opened = [];
const WHOLE = { failed: false, text: "The whole answer.", toolsUsed: [], arty: {} };

class FakeStorage {
  getItem(key) { return this[key] ?? null; }
  setItem(key, value) { this[key] = value; }
  removeItem(key) { delete this[key]; }
}

const storage = () => new FakeStorage();

function later() {
  const made = {};
  made.promise = new Promise((resolve, reject) => Object.assign(made, { resolve, reject }));
  return made;
}

async function settled() {
  for (let turn = 0; turn < 6; turn += 1) await settle();
}

function chat({ store = storage(), startChat, stopTurn = async () => ({ stopped: true }), turn = async () => NO_STEPS, native = null } = {}) {
  const asked = [];
  const stops = [];
  const waits = [];
  const api = {
    held: async () => [], models: async () => [], compareModels: async () => ({ available: false }),
    startChat: async (...args) => { asked.push(args); return startChat ? startChat(...args) : `job${asked.length}`; },
    waitForAnswer: (id, hooks) => { const wait = { ...later(), id, hooks }; waits.push(wait); return wait.promise; },
    stopTurn: async (...args) => { stops.push(args); return stopTurn(...args); },
    turn,
  };
  const view = new ChatView({ api, native, storage: store, container, titleElement: container, onConversationsChanged() {} });
  view.held = { setTurnActive() {}, refresh() {} };
  view.current = view.store.save(view.store.create("Arty"));
  opened.push(view);
  return { view, asked, stops, waits, store };
}

async function say(view, text) {
  view.textInput.value = text;
  view.textInput.listeners.input?.();
  view.send();
  await settled();
}

async function pressStop(view) {
  mock.timers.tick(PAST_A_DOUBLE_TAP_MS);
  button(view.composer, STOP).click();
  await settled();
}

const kept = (view) => view.store.get(view.current.id).messages;
const contents = (view) => kept(view).map(({ content }) => content);
const words = (element) => all(element).filter((child) => child.className.includes("notice")).map((child) => child.textContent);

beforeEach(() => {
  mock.timers.enable({ apis: ["Date"], now: 1_800_000_000_000 });
  Object.defineProperty(globalThis, "navigator", { value: { onLine: true }, configurable: true, writable: true });
  toast.textContent = "";
  document.activeElement = null;
});

afterEach(() => {
  mock.timers.reset();
  for (const view of opened.splice(0)) {
    clearInterval(view.tick);
    clearTimeout(view.outboxTimer);
    clearTimeout(view.waitTimer);
  }
});

test("Stop is told to the brain by the turn's own route, for the chat it belongs to", async () => {
  const calls = [];
  const api = new ArtyApi({ apiKey: "k" }, { fetchImpl: async (path, options) => {
    calls.push([options.method, path, options.headers["X-Arty-Chat-Id"], options.body]);
    return new Response(JSON.stringify({ stopped: true, withdrawn: 1 }));
  } });
  assert.deepEqual(await api.stopTurn("t/1", "chat1"), { stopped: true, withdrawn: 1 });
  await api.turn("t/1", "chat1");
  assert.deepEqual(calls, [["POST", "/v1/chat/turns/t%2F1/stop", "chat1", "{}"], ["GET", "/v1/chat/turns/t%2F1", "chat1", undefined]]);
});

test("while an answer is made Stop stands where Send was, and takes the focus along both ways", async () => {
  const { view, waits } = chat();
  assert.equal(button(view.composer, STOP), undefined);
  view.sendButton.focus();
  await say(view, "Tell me a story");
  assert.equal(button(view.composer, "Send"), undefined);
  const stop = button(view.composer, STOP);
  assert.equal(stop.attributes.type, "button");
  assert.equal(document.activeElement, stop);
  waits[0].resolve(WHOLE);
  await settled();
  assert.equal(button(view.composer, STOP), undefined);
  assert.equal(document.activeElement, button(view.composer, "Send"));
});

test("Stop ends the answer at the brain, keeps what was written and says it was stopped", async () => {
  const { view, stops, waits } = chat();
  await say(view, "Tell me a story");
  waits[0].hooks.onPartial("The first half");
  await pressStop(view);
  assert.deepEqual(stops, [[kept(view)[0].turnId, view.current.id]]);
  const stopping = button(view.composer, "Stopping the answer");
  assert.equal(stopping.attributes["aria-disabled"], "true");
  assert.match(view.composerNote.textContent, /^Stopping\. A step that has already begun is finished first\.$/);
  stopping.click();
  await settled();
  assert.equal(stops.length, 1);
  waits[0].resolve(STOPPED);
  await settled();
  assert.deepEqual(contents(view), ["Tell me a story", "The first half"]);
  assert.deepEqual(words(view.messageList), ["You stopped this answer."]);
  assert.equal(view.composerNote.hidden, true);
});

test("a second tap or a held key right after Send doesn't stop the answer", async () => {
  const { view, stops } = chat();
  await say(view, "Tell me a story");
  button(view.composer, STOP).click();
  await settled();
  assert.equal(stops.length, 0);
});

test("the note names what had run, what may be half done, what still goes out and what was not allowed", () => {
  const turn = {
    steps: [{ name: "workspace__gmail_send", state: "confirmed", worked: true }, { name: "workspace__gmail_send", state: "confirmed", worked: true },
      { name: "research__web_search", state: "failed" }, { name: "workspace__click", state: "started" }],
    pending: [{ kind: "held", action: "send", summary: "Email to Robin" }, { kind: "tool_call", name: "x" }],
  };
  assert.deepEqual(stopNote({ turn, withdrawn: 1 }), [
    "You stopped this answer.",
    "Done before that, and it stands: gmail send.",
    "Didn't work or wasn't run: web search.",
    "Had begun when you pressed Stop, and it isn't known how far it got: click. Check before trying again.",
    "Not stopped, it still goes ahead unless you press Undo: Email to Robin.",
    "Arty was waiting for your OK. That question is withdrawn, so nothing was allowed.",
  ]);
  assert.deepEqual(stopNote({ turn: null, problem: "No connection." }), ["You stopped this answer.",
    "Arty couldn't say which steps had already run (No connection.). Check before trying again."]);
  assert.deepEqual(stopNote({ turn: NO_STEPS }), ["You stopped this answer."]);
});

test("a step that failed or whose end isn't known is never told as done", () => {
  const steps = [{ name: "workspace__gmail_send", state: "confirmed", worked: false }, { name: "email_send", state: "confirmed", worked: null },
    { name: "calendar_add", state: "confirmed" }, { name: "lights__on", state: "odd" }, { name: "use_tools", state: "failed", worked: false }];
  assert.deepEqual(stopNote({ turn: { steps, pending: [] } }), ["You stopped this answer.", "Didn't work or wasn't run: gmail send.",
    "Ran, but it isn't known whether it worked: email send, calendar add, on. Check before trying again."]);
});

test("the steps are read once the answer has ended, and kept with the chat as text", async () => {
  let isOver = false;
  const { view, waits } = chat({
    stopTurn: async () => ({ stopped: true, withdrawn: 1 }),
    turn: async () => { assert.equal(isOver, true); return { steps: [{ name: "homelab__<b>restart", state: "started" }], pending: [] }; },
  });
  await say(view, "Restart it");
  await pressStop(view);
  isOver = true;
  waits[0].resolve({ ...STOPPED, text: "" });
  await settled();
  const [, reply] = kept(view);
  assert.equal(reply.stopNote.length, 3);
  assert.match(reply.stopNote[1], /<b>restart/);
  assert.ok(words(view.messageList).includes(reply.stopNote[1]));
  assert.equal(button(view.messageList, "Copy"), undefined);
  assert.deepEqual(historyToSend(kept(view)).map(({ role }) => role), ["user"]);
});

test("an answer that ends before the stop is confirmed still tells of the question that was withdrawn", async () => {
  const confirmed = later();
  const { view, waits } = chat({ stopTurn: () => confirmed.promise });
  await say(view, "Book it");
  await pressStop(view);
  waits[0].resolve(STOPPED);
  await settled();
  confirmed.resolve({ stopped: true, withdrawn: 1 });
  await settled();
  assert.match(kept(view)[1].stopNote.at(-1), /nothing was allowed/);
});

test("Stop pressed before the brain has the question goes there as soon as it has", async () => {
  const start = later();
  const { view, stops } = chat({ startChat: () => start.promise });
  await say(view, "Tell me a story");
  await pressStop(view);
  assert.equal(stops.length, 0);
  start.resolve("job1");
  await settled();
  assert.equal(stops.length, 1);
});

test("a question stopped before it could be sent is never sent by itself", async () => {
  const start = later();
  const { view, asked } = chat({ startChat: () => start.promise });
  await say(view, "Tell me a story");
  await pressStop(view);
  start.reject(Object.assign(new Error("offline"), { status: 0, neverSent: true }));
  await settled();
  view.flushOutbox(true);
  await settled();
  assert.equal(asked.length, 1);
  assert.deepEqual(words(view.messageList), ["You stopped this before it was sent."]);
});

test("a question that may have arrived as Stop was pressed is not tried again by itself", async () => {
  const start = later();
  const { view, asked } = chat({ startChat: () => start.promise });
  await say(view, "Tell me a story");
  await pressStop(view);
  start.reject(Object.assign(new Error("bad gateway"), { status: 502 }));
  await settled();
  assert.equal(kept(view)[0].delivery, "unsure");
  assert.equal(asked.length, 1);
});

test("Stop is still sent when the reply to the question got lost", async () => {
  for (const lost of [{ status: 0 }, { status: 502 }, { status: 524 }]) {
    const start = later();
    const { view, stops } = chat({ startChat: () => start.promise, stopTurn: async () => ({ stopped: false }) });
    await say(view, "Tell me a story");
    await pressStop(view);
    toast.textContent = "";
    start.reject(Object.assign(new Error("lost"), lost));
    await settled();
    assert.deepEqual(stops, [[kept(view)[0].turnId, view.current.id]]);
    assert.equal(kept(view)[0].delivery, "unsure");
    assert.equal(toast.textContent, "");
  }
});

test("a question that never left the phone sends no stop", async () => {
  const start = later();
  const { view, stops } = chat({ startChat: () => start.promise });
  await say(view, "Tell me a story");
  await pressStop(view);
  start.reject(Object.assign(new Error("offline"), { status: 0, neverSent: true }));
  await settled();
  assert.deepEqual(stops, []);
});

test("after Stop the bar says the waiting message stays, and that it goes when the stop was too late", async () => {
  const stopped = later();
  const { view } = chat({ stopTurn: () => stopped.promise });
  await say(view, "First");
  await say(view, "Second");
  await pressStop(view);
  assert.match(view.queuedBar.textContent, /^Stays here unsent, because you pressed StopSecond/);
  stopped.resolve({ stopped: false });
  await settled();
  assert.match(view.queuedBar.textContent, /^Goes out after this answerSecond/);
});

test("a table keeps its place and the focus while the answer grows, and only in its own chat", async () => {
  const { view, waits } = chat();
  await say(view, "First");
  let frames = [];
  const drawn = view.messageList.replaceChildren.bind(view.messageList);
  view.messageList.replaceChildren = (...items) => {
    drawn(...items);
    if (frames.includes(document.activeElement)) document.activeElement = null;
    for (const frame of frames) frame.scrollLeft = 0;
    frames = [0, 1].map(() => Object.assign(new FakeElement("div"), { scrollLeft: 0 }));
  };
  view.messageList.querySelectorAll = (selector) => (selector === ".table-frame" ? frames : []);
  view.render();
  frames[1].scrollLeft = 120;
  frames[1].focus();
  waits[0].hooks.onPartial("| a |");
  assert.deepEqual(frames.map(({ scrollLeft }) => scrollLeft), [0, 120]);
  assert.equal(document.activeElement, frames[1]);
  view.newChat();
  assert.deepEqual(frames.map(({ scrollLeft }) => scrollLeft), [0, 0]);
});

test("a Stop that comes too late says so and the whole answer stays", async () => {
  const { view, waits } = chat({ stopTurn: async () => ({ stopped: false }) });
  await say(view, "Tell me a story");
  await pressStop(view);
  assert.match(toast.textContent, /too late to stop/i);
  waits[0].resolve(WHOLE);
  await settled();
  assert.deepEqual(contents(view), ["Tell me a story", "The whole answer."]);
  assert.deepEqual(words(view.messageList), []);
});

test("a Stop that doesn't reach the brain says so and can be pressed again", async () => {
  let isAway = true;
  const { view, stops } = chat({ stopTurn: async () => { if (isAway) throw new Error("Can't reach Arty."); return { stopped: true }; } });
  await say(view, "Tell me a story");
  await pressStop(view);
  assert.match(toast.textContent, /Arty is still answering.*Can't reach Arty\./);
  isAway = false;
  await pressStop(view);
  assert.equal(stops.length, 2);
  assert.ok(button(view.composer, "Stopping the answer"));
});

test("a brain that is gone after the stop leaves what was written and says the steps aren't known", async () => {
  const { view, waits } = chat({ turn: async () => { throw new Error("no such turn"); } });
  await say(view, "Tell me a story");
  waits[0].hooks.onPartial("The first half");
  await pressStop(view);
  waits[0].resolve({ failed: true, text: RESTARTED_MESSAGE });
  await settled();
  assert.deepEqual(contents(view), ["Tell me a story", "The first half"]);
  assert.match(kept(view)[1].stopNote[1], /couldn't say which steps had already run/);
});

test("nothing is read aloud once Stop is pressed", async () => {
  const spoken = [];
  const native = { on() {}, post: async (message) => { spoken.push(message); } };
  const { view, waits, store } = chat({ native });
  savePreferences(store, { readAloud: true });
  await say(view, "Tell me a story");
  waits[0].hooks.onSpoken({ speech: "The first", partial: "The first" });
  await pressStop(view);
  waits[0].hooks.onSpoken({ speech: "The first half", partial: "The first half" });
  waits[0].resolve({ ...STOPPED, speech: "The first half" });
  await settled();
  assert.deepEqual(spoken.map(({ text }) => text), ["The first", ""]);
});

test("a message written meanwhile says what happens to it, waits and goes out once after the answer", async () => {
  const { view, asked, waits } = chat();
  await say(view, "First");
  view.textInput.value = "Second";
  view.textInput.listeners.input();
  assert.ok(button(view.composer, STOP));
  assert.ok(button(view.composer, LATER));
  assert.match(view.composerNote.textContent, /^Arty is still answering\. Send puts this in line for after the answer\.$/);
  await say(view, "Second");
  await say(view, "And third");
  assert.equal(asked.length, 1);
  assert.equal(view.textInput.value, "");
  assert.match(view.queuedBar.textContent, /Goes out after this answerSecond\nAnd third/);
  waits[0].resolve(WHOLE);
  await settled();
  assert.equal(asked.length, 2);
  assert.deepEqual(contents(view), ["First", "The whole answer.", "Second\nAnd third"]);
  assert.equal(view.queuedBar.hidden, true);
  waits[1].resolve(WHOLE);
  await settled();
  assert.equal(asked.length, 2);
  assert.equal(kept(view).length, 4);
});

test("Send now stops the answer first and then sends the waiting message", async () => {
  const { view, asked, stops, waits } = chat();
  await say(view, "First");
  await say(view, "Second");
  button(view.queuedBar, "Stop and send now").click();
  await settled();
  assert.equal(stops.length, 1);
  assert.equal(asked.length, 1);
  assert.match(view.queuedBar.textContent, /Goes out as soon as this answer has stopped/);
  waits[0].resolve(STOPPED);
  await settled();
  assert.deepEqual(contents(view), ["First", "The first half", "Second"]);
  assert.equal(asked.length, 2);
});

test("the focus goes to Stop, then to the next one, when the waiting message's own buttons go", async () => {
  const { view, waits } = chat();
  await say(view, "First");
  await say(view, "Second");
  const now = button(view.queuedBar, "Stop and send now");
  now.focus();
  now.click();
  await settled();
  assert.equal(document.activeElement, view.stopButton);
  waits[0].resolve(STOPPED);
  await settled();
  assert.equal(document.activeElement, view.stopButton);
  assert.equal(view.stopButton.hidden, false);
});

test("after Stop or a failed answer the waiting message stays, unsent, until it is sent or edited", async () => {
  for (const result of [STOPPED, { failed: true, text: "Arty hit an error: x" }, { failed: true, text: RESTARTED_MESSAGE }]) {
    const { view, asked, waits } = chat();
    await say(view, "First");
    await say(view, "Second");
    waits[0].resolve(result);
    await settled();
    assert.equal(asked.length, 1);
    assert.match(view.queuedBar.textContent, /Not sent, because the answer before it didn't finish/);
    view.textInput.value = "Newer";
    button(view.queuedBar, "Edit").click();
    assert.equal(view.textInput.value, "Second\nNewer");
    assert.equal(view.queuedBar.hidden, true);
    assert.equal(document.activeElement, view.textInput);
  }
  const { view, asked, waits } = chat();
  await say(view, "First");
  await say(view, "Second");
  waits[0].resolve(STOPPED);
  await settled();
  button(view.queuedBar, "Send now").click();
  await settled();
  assert.equal(asked.length, 2);
  assert.deepEqual(contents(view), ["First", "The first half", "Second"]);
});

test("a waiting message survives the app closing and goes out after the answer it waits for", async () => {
  const store = storage();
  const before = chat({ store });
  await say(before.view, "First");
  await say(before.view, "Second");
  savePreferences(store, { lastChat: before.view.current.id });
  before.view.leave();
  const { view, asked, stops, waits } = chat({ store });
  view.start();
  await settled();
  assert.match(view.queuedBar.textContent, /Second/);
  await pressStop(view);
  assert.equal(stops[0][0], kept(view)[0].turnId);
  waits[0].resolve(WHOLE);
  await settled();
  assert.equal(asked.length, 1);
  assert.deepEqual(contents(view), ["First", "The whole answer.", "Second"]);
});

test("a message in another chat waits for its turn there", async () => {
  const { view, asked, waits } = chat();
  await say(view, "First");
  const first = view.current.id;
  view.newChat();
  assert.equal(button(view.composer, STOP), undefined);
  view.textInput.value = "Elsewhere";
  view.textInput.listeners.input();
  assert.match(view.composerNote.textContent, /another chat.*goes out after it/);
  await say(view, "Elsewhere");
  assert.equal(asked.length, 1);
  assert.equal(kept(view)[0].delivery, "waiting");
  waits[0].resolve(WHOLE);
  await settled();
  assert.equal(asked.length, 2);
  assert.equal(asked[1][0].at(-1).content, "Elsewhere");
  assert.equal(view.store.get(first).messages.length, 2);
});

test("a message that waits for an answer is dropped with the others when Arty's address changes", async () => {
  const { view } = chat();
  await say(view, "First");
  await say(view, "Second");
  assert.equal(view.store.dropHeldMessages(), 1);
  assert.deepEqual(view.store.waitingMessages(), []);
});

test("the words stay in the box when the phone has no room to keep them", async () => {
  const store = storage();
  const { view } = chat({ store });
  await say(view, "First");
  view.textInput.value = "Second";
  store.setItem = () => { throw new Error("full"); };
  assert.throws(() => view.send(), /full/);
  assert.equal(view.textInput.value, "Second");
});

test("Edit in one chat leaves what was asked for in another alone", async () => {
  const { view, asked, waits } = chat();
  const quiet = view.store.save(view.store.create("Arty"));
  view.store.keepWaiting({ id: "quiet", tab: view.tab, chat: quiet.id, after: 1, content: "Left here", attachments: [], written: 1, seen: Date.now() });
  await say(view, "First");
  await say(view, "Second");
  button(view.queuedBar, "Stop and send now").click();
  await settled();
  view.open(quiet.id);
  button(view.queuedBar, "Edit").click();
  waits[0].resolve(STOPPED);
  await settled();
  assert.equal(asked.length, 2);
  assert.equal(asked[1][0].at(-1).content, "Second");
});

test("files wait together with the words", async () => {
  const { view, asked, waits } = chat();
  await say(view, "First");
  view.pendingFiles = [{ key: "k", name: "a.txt", uploading: false, attachment: { fileId: "f1", name: "a.txt" } }];
  await say(view, "");
  assert.match(view.queuedBar.textContent, /a\.txt/);
  assert.equal(view.pendingFiles.length, 0);
  waits[0].resolve(WHOLE);
  await settled();
  assert.deepEqual(asked[1][0].at(-1).attachments, [{ fileId: "f1", name: "a.txt" }]);
});

test("a line of the live camera never stands in the way of a message that is sent or waits", async () => {
  const start = later();
  const { view, waits, asked } = chat({ startChat: () => start.promise });
  await say(view, "First");
  view.keepLiveLine("I see a door", view.current.id);
  start.resolve("job1");
  await settled();
  waits[0].resolve(WHOLE);
  await settled();
  assert.deepEqual(contents(view), ["I see a door", "First", "The whole answer."]);
  assert.ok(kept(view).every((message) => !message.delivery));
  assert.equal(asked.length, 1);
});

const file = (name) => ({ key: name, name, uploading: false, attachment: { fileId: name, name } });
const phoneThatSpeaks = () => {
  const spoken = [];
  return { spoken, on() {}, post: async (message) => { spoken.push(message.text); } };
};

test("the files of every message that waits go out, and Edit gives them all back", async () => {
  const { view, asked, waits } = chat();
  await say(view, "First");
  view.pendingFiles = [file("a.txt")];
  await say(view, "Second");
  view.pendingFiles = [file("b.txt")];
  await say(view, "Third");
  view.pendingFiles = [file("c.txt")];
  button(view.queuedBar, "Edit").click();
  assert.deepEqual(view.pendingFiles.map(({ attachment }) => attachment.fileId), ["a.txt", "b.txt", "c.txt"]);
  assert.match(view.pendingList.textContent, /a\.txt.*b\.txt.*c\.txt/);
  await say(view, view.textInput.value);
  waits[0].resolve(WHOLE);
  await settled();
  assert.deepEqual(asked[1][0].at(-1).attachments.map(({ name }) => name), ["a.txt", "b.txt", "c.txt"]);
});

test("Edit takes back that the message goes out at once", async () => {
  const { view, asked, waits } = chat();
  await say(view, "First");
  await say(view, "Second");
  button(view.queuedBar, "Stop and send now").click();
  button(view.queuedBar, "Edit").click();
  await say(view, "Second, better");
  assert.match(view.queuedBar.textContent, /^Stays here unsent/);
  waits[0].resolve(STOPPED);
  await settled();
  assert.equal(asked.length, 1);
  assert.match(view.queuedBar.textContent, /Second, better/);
});

test("a Stop that failed takes back that the message goes out at once", async () => {
  let isAway = true;
  const { view, asked, waits } = chat({ stopTurn: async () => { if (isAway) throw new Error("Can't reach Arty."); return { stopped: true }; } });
  await say(view, "First");
  await say(view, "Second");
  button(view.queuedBar, "Stop and send now").click();
  await settled();
  assert.match(view.queuedBar.textContent, /^Goes out after this answerSecondStop and send nowEdit$/);
  isAway = false;
  await pressStop(view);
  waits[0].resolve(STOPPED);
  await settled();
  assert.equal(asked.length, 1);
  assert.match(view.queuedBar.textContent, /Second/);
});

test("nothing goes past a message whose fate isn't known", async () => {
  const { view, asked, waits } = chat();
  await say(view, "First");
  await say(view, "Second");
  waits[0].resolve({ failed: true, text: RESTARTED_MESSAGE });
  await settled();
  for (const press of [() => button(view.queuedBar, "Send now").click(), () => say(view, "Third")]) {
    toast.textContent = "";
    await press();
    await settled();
    assert.equal(toast.textContent, "A message may not have sent. Retry it or delete it first.");
  }
  assert.equal(asked.length, 1);
  assert.equal(view.textInput.value, "Third");
  assert.match(view.queuedBar.textContent, /Second/);
});

test("neither a stopped answer nor one that came too late is read aloud", async () => {
  for (const [stopped, result, hasPressed] of [[false, WHOLE, true], [true, STOPPED, true], [true, STOPPED, false]]) {
    const native = phoneThatSpeaks();
    const { view, waits, store } = chat({ native, stopTurn: async () => ({ stopped }) });
    savePreferences(store, { readAloud: true });
    await say(view, "Tell me a story");
    if (hasPressed) await pressStop(view);
    waits[0].resolve({ ...result, speech: result.text });
    await settled();
    assert.deepEqual(native.spoken.filter(Boolean), []);
  }
});

test("an answer is only told as stopped when the brain confirmed it", async () => {
  const { view, waits } = chat({ stopTurn: async () => ({ stopped: false }) });
  await say(view, "Tell me a story");
  waits[0].hooks.onPartial("The first half");
  await pressStop(view);
  waits[0].resolve({ failed: true, text: RESTARTED_MESSAGE });
  await settled();
  assert.deepEqual(contents(view), ["Tell me a story"]);
  assert.equal(kept(view)[0].delivery, "unsure");
  assert.deepEqual(words(view.messageList), []);
});

test("the voice buttons make room only while Stop and Send both stand there", async () => {
  const { view, waits } = chat({ native: phoneThatSpeaks() });
  const names = ["Talk to Arty", "Call Arty"];
  const shown = () => names.filter((name) => button(view.composer, name));
  const type = (text) => { view.textInput.value = text; view.textInput.listeners.input(); };
  type("Tell me");
  assert.deepEqual(shown(), names);
  await say(view, "Tell me a story");
  assert.deepEqual(shown(), names);
  type("And");
  assert.deepEqual(shown(), []);
  type("");
  assert.deepEqual(shown(), names);
  type("And");
  waits[0].resolve(WHOLE);
  await settled();
  assert.deepEqual(shown(), names);
});

test("open steps stay those of the answer when a waiting message goes out after it", async () => {
  const { view, waits } = chat();
  const timeline = { ms: 900, steps: [{ id: 1, kind: "search", state: "done", title: "Searched", start_ms: 0, ms: 900 }] };
  const updates = [];
  view.stepSheet = { isOpen: true, open() {}, close() { this.isOpen = false; }, update: (steps, isRunning) => updates.push(isRunning) };
  await say(view, "First");
  await say(view, "Second");
  waits[0].hooks.onSteps(timeline);
  view.showSteps("running");
  waits[0].resolve({ ...WHOLE, arty: { timeline } });
  await settled();
  assert.equal(view.openSteps, 1);
  assert.ok(kept(view)[1].timeline);
  assert.deepEqual(updates, [false]);
});

test("a first message that waits for another chat names its chat, which is the last one", async () => {
  const { view, store } = chat();
  await say(view, "First");
  view.newChat();
  await say(view, "Water the plants");
  assert.equal(view.store.get(view.current.id).title, "Water the plants");
  assert.equal(loadPreferences(store).lastChat, view.current.id);
});

test("while it stops the answer says Stopping, and a half table isn't shown", async () => {
  const { view, waits } = chat();
  const elapsed = () => all(view.messageList).find(({ className }) => className === "elapsed");
  view.messageList.querySelector = (selector) => (selector === ".thinking .elapsed" ? elapsed() : null);
  await say(view, "Tell me a story");
  assert.match(elapsed().textContent, /^Thinking\.\.\. \d+s$/);
  waits[0].hooks.onPartial("Prices:\n| Item | Pr");
  assert.equal(all(view.messageList).filter(({ className }) => className === "bubble").at(-1).innerHTML, "<p>Prices:</p>");
  await pressStop(view);
  assert.equal(elapsed().textContent, "Stopping...");
});

test("Stop is drawn as a square that a screen reader skips", () => {
  const { view } = chat();
  const [icon] = view.stopButton.children;
  assert.equal(icon.tag, "span");
  assert.equal(icon.attributes["aria-hidden"], "true");
  assert.equal(view.stopButton.className, "send stop");
  const [, width, height, background] = readFileSync(new URL("../app.css", import.meta.url), "utf8")
    .match(/^\.stop span \{ width: (\d+)px; height: (\d+)px; [^}]*background: (var\(--\w+\)); \}$/m);
  assert.ok(Number(width) > 0);
  assert.equal(width, height);
  assert.equal(background, "var(--bg)");
});
