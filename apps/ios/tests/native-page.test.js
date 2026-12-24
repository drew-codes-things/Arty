import assert from "node:assert/strict";
import { afterEach, test } from "node:test";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.textContent = "";
    this.hidden = false;
    this.disabled = false;
    this.value = "";
    this.className = "";
    this.dataset = {};
    this.isConnected = true;
    this.style = { setProperty() {} };
    this.classList = { add() {}, remove() {} };
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = []; this.append(...children); }
  remove() {}
  click() { return this.listeners.click?.({ currentTarget: this }); }
  querySelector() { return null; }
  querySelectorAll() { return []; }
}

const everyone = (element) => element.children.filter((child) => typeof child !== "string").flatMap((child) => [child, ...everyone(child)]);
const button = (element, text) => everyone(element).find((child) => child.tag === "button" && (child.children.includes(text) || child.attributes["aria-label"] === text));
const words = (element) => element.children.map((child) => (typeof child === "string" ? child : `${child.textContent} ${words(child)}`)).join(" ");
const settle = () => new Promise((resolve) => setImmediate(resolve));
const toasts = [];

globalThis.Node = FakeElement;
globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: () => ({ set textContent(value) { toasts.push(value); }, set hidden(value) {} }) };
globalThis.requestAnimationFrame = () => {};
Object.defineProperty(globalThis, "navigator", { value: { onLine: true }, configurable: true, writable: true });

const { ArtyApi } = await import("../js/api.js");
const { ChatView } = await import("../js/chat.js");
const { CALL_INSTRUCTIONS } = await import("../js/nativecall.js");
const { NATIVE_SETTINGS, NativeApp } = await import("../js/native.js");
const { NativeInbox } = await import("../js/nativeinbox.js");
const { createConnectionNotice } = await import("../js/connection.js");
const { copyText, saveFile } = await import("../js/savefile.js");
const { nativeLectureRecorder } = await import("../js/nativelectures.js");

afterEach(() => {
  toasts.length = 0;
  delete globalThis.webkit;
  delete globalThis.location;
  delete globalThis.artyNative;
});

function storage() {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
}

function standIn(answer = () => undefined) {
  const posted = [];
  const app = new NativeApp({ postMessage: async (message) => {
    posted.push(message);
    return answer(message);
  } });
  return { app, posted, kinds: () => posted.map((message) => message.kind) };
}

function chatView(native, reply = "Hello back.") {
  const sent = [];
  const api = new ArtyApi(NATIVE_SETTINGS, { fetchImpl: async () => new Response("{}") });
  Object.assign(api, {
    held: async () => [], models: async () => [],
    startChat: async (...args) => { sent.push(args); return "job1"; },
    waitForAnswer: async () => ({ failed: false, text: reply, toolsUsed: [] }),
    upload: async (file) => ({ fileId: `id-${file.name}`, name: file.name }),
  });
  const view = new ChatView({ api, native, storage: storage(), container: new FakeElement("section"), titleElement: new FakeElement("h1"), onConversationsChanged: () => {} });
  view.held = { setTurnActive() {}, refresh() {} };
  view.current = view.store.save(view.store.create("Arty"));
  return { view, sent };
}

const layout = (view) => ({ children: [view.composer] });

test("the web page shows no microphone or call button", () => {
  const { view } = chatView(null);
  assert.equal(button(layout(view), "Talk to Arty"), undefined);
  assert.equal(button(layout(view), "Call Arty"), undefined);
});

test("what is said shows while it is heard, is sent, and its answer is read out", async () => {
  const { app, posted } = standIn();
  const { view, sent } = chatView(app);
  button(layout(view), "Talk to Arty").click();
  await settle();
  assert.deepEqual(posted, [{ kind: "listen" }]);
  app.receive({ kind: "listening", state: "partial", text: "what's the" });
  assert.equal(view.textInput.value, "what's the");
  app.receive({ kind: "listening", state: "final", text: "What's the time?" });
  await settle();
  await settle();
  assert.equal(sent[0][0].at(-1).content, "What's the time?");
  assert.deepEqual(posted.at(-1), { kind: "speak", text: "Hello back." });
});

test("a typed message is answered in silence, and a failed hearing says why", async () => {
  const { app, kinds } = standIn();
  const { view } = chatView(app);
  view.textInput.value = "Typed";
  view.send();
  await settle();
  await settle();
  assert.deepEqual(kinds(), []);
  button(layout(view), "Talk to Arty").click();
  app.receive({ kind: "listening", state: "error", text: "Arty needs the microphone. Allow it in Settings." });
  assert.deepEqual(toasts, ["Arty needs the microphone. Allow it in Settings."]);
  assert.equal(view.textInput.value, "");
});

test("tapping the microphone again stops listening", async () => {
  const { app, kinds } = standIn();
  const { view } = chatView(app);
  button(layout(view), "Talk to Arty").click();
  button(layout(view), "Talk to Arty").click();
  await settle();
  assert.deepEqual(kinds(), ["listen", "stopListening"]);
});

test("a call takes the chat along with the words for a spoken turn, and no key", async () => {
  const { app, posted } = standIn();
  const { view } = chatView(app);
  view.current = view.store.save({ ...view.current, messages: [{ role: "user", content: "Hi", sent: 5000 }, { role: "assistant", content: "Hello" }] });
  button(layout(view), "Call Arty").click();
  await settle();
  const [call] = posted;
  assert.equal(call.kind, "startCall");
  assert.equal(call.chat, view.current.id);
  assert.deepEqual(call.body.messages, [{ role: "system", content: CALL_INSTRUCTIONS }, { role: "user", content: "Hi", time: 5 }, { role: "assistant", content: "Hello" }]);
  assert.equal(call.body.arty_spoken, true);
  assert.equal(call.body.arty_thinking, false);
  assert.equal(call.body.client, "ios");
  assert.doesNotMatch(JSON.stringify(call), /apiKey|Bearer/);
});

test("no call starts while a message is being answered", async () => {
  const { app, posted } = standIn();
  const { view } = chatView(app);
  view.turn = { conversationId: view.current.id };
  view.startCall();
  await settle();
  assert.deepEqual(posted, []);
  assert.equal(toasts.length, 1);
});

function inboxWith(items) {
  let left = items;
  const { app, posted } = standIn((message) => {
    if (message.kind === "inbox") return { items: left };
    if (message.kind === "inboxDone") left = left.filter((item) => !message.ids.includes(item.id));
    return undefined;
  });
  const { view, sent } = chatView(app);
  const views = [];
  const inbox = new NativeInbox({ native: app, chat: view, showView: (name) => views.push(name), readShared: async (item) => new File(["x"], item.name, { type: item.type }) });
  return { app, posted, view, sent, views, inbox, left: () => left };
}

test("the turns of a call are kept in its chat once, with the chat named after them", async () => {
  const spoken = { id: "t1", type: "callTurn", chat: "", said: "What's on today?", answer: "Nothing at all.\n<phone-action>{\"kind\":\"camera\"}</phone-action>", time: 9000 };
  const { view, inbox, left } = inboxWith([spoken]);
  spoken.chat = view.current.id;
  await inbox.open();
  await inbox.open();
  const kept = view.store.get(view.current.id);
  assert.deepEqual(kept.messages.map(({ role, content }) => [role, content]), [["user", "What's on today?"], ["assistant", "Nothing at all."]]);
  assert.equal(kept.title, "What's on today?");
  assert.deepEqual(left(), []);
});

test("a turn of a call that failed says so and can be told apart", async () => {
  const { view, inbox } = inboxWith([]);
  view.keepCallTurn({ chat: view.current.id, said: "Hello", answer: "Can't reach Arty.", failed: true, time: 1 });
  assert.equal(view.current.messages.at(-1).failed, true);
  await inbox.open();
});

test("shared files and words land in the message box, not in a sent message", async () => {
  const { view, sent, views, inbox, left } = inboxWith([
    { id: "f1", type: "file", name: "notes.pdf" }, { id: "w1", type: "text", text: "Look at this" },
  ]);
  view.textInput.value = "Half a thought";
  await inbox.open();
  await settle();
  assert.equal(view.textInput.value, "Half a thought\nLook at this");
  assert.deepEqual(view.pendingFiles.map((file) => file.attachment?.fileId), ["id-notes.pdf"]);
  assert.deepEqual(sent, []);
  assert.deepEqual(views, ["chat", "chat"]);
  assert.deepEqual(left(), []);
});

test("a shortcut opens the call, the microphone or the updates", async () => {
  const { posted, views, inbox } = inboxWith([
    { id: "o1", type: "open", what: "updates" }, { id: "o2", type: "open", what: "talk" }, { id: "o3", type: "open", what: "call" },
  ]);
  await inbox.open();
  assert.deepEqual(views, ["updates", "chat", "chat"]);
  assert.deepEqual(posted.map((message) => message.kind).filter((kind) => !kind.startsWith("inbox")), ["listen", "startCall"]);
});

test("one item that can't be opened is told and does not hold back the rest", async () => {
  const { view, inbox, left } = inboxWith([{ id: "f1", type: "file", name: "gone.pdf" }, { id: "w1", type: "text", text: "Still here" }]);
  inbox.readShared = async () => { throw new Error("The file is gone."); };
  await inbox.open();
  assert.equal(view.textInput.value, "Still here");
  assert.deepEqual(toasts, ["The file is gone."]);
  assert.deepEqual(left(), []);
});

test("before the phone locks the page says what it was waiting for", async () => {
  const { app } = standIn();
  const { view } = chatView(app);
  assert.equal(view.waitingJob(), null);
  view.current = view.store.save({ ...view.current, title: "Dinner", messages: [{ role: "user", content: "Hi" }], pendingJobId: "job7" });
  assert.deepEqual(view.waitingJob(), { id: "job7", title: "Dinner" });
  view.current = view.store.save({ ...view.current, snoozedUntil: Date.now() + 60_000 });
  assert.equal(view.waitingJob(), null);
});

test("the notice names what is wrong, stays until Arty answers, and says so once", async () => {
  const banner = new FakeElement("div");
  const back = [];
  const { app, kinds } = standIn(() => ({ reason: "tooOld" }));
  createConnectionNotice({ native: app, banner, onBack: () => back.push(1) });
  assert.equal(banner.children.length, 0);
  app.receive({ kind: "failed", id: app.nextId(), reason: "unreachable" });
  assert.equal(banner.hidden, false);
  assert.match(words(banner), /Can't reach Arty.*saved chats/);
  await button(banner, "Try again").click();
  assert.deepEqual(kinds(), ["probe"]);
  assert.match(words(banner), /too old for this app/);
  app.receive({ kind: "head", id: app.nextId(), status: 200, headers: {} });
  assert.match(words(banner), /too old for this app/);
  app.receive({ kind: "connection", reason: "ok", probed: true });
  assert.equal(banner.hidden, true);
  assert.equal(back.length, 1);
});

test("a refused key points at the app's settings", async () => {
  const banner = new FakeElement("div");
  const { app, kinds } = standIn();
  createConnectionNotice({ native: app, banner, onBack: () => {} });
  app.receive({ kind: "head", id: app.nextId(), status: 401, headers: {} });
  await button(banner, "Settings").click();
  assert.deepEqual(kinds(), ["openSettings"]);
});

function inTheApp(answer) {
  const { app, posted } = standIn(answer);
  globalThis.location = { protocol: "arty-app:" };
  globalThis.webkit = { messageHandlers: { arty: app.handler } };
  return posted;
}

test("in the app a file goes to the share sheet and words to the clipboard through the native part", async () => {
  const posted = inTheApp();
  await saveFile(new Blob(["hi"], { type: "text/plain" }), "hi.txt");
  await copyText("copied words");
  assert.deepEqual(posted.map((message) => message.kind), ["body", "shareFile", "copy"]);
  assert.equal(posted[2].text, "copied words");
});

test("a lecture records in the app, is kept, and is sent or deleted later", async () => {
  let state = { recording: false, saved: [] };
  const { app, posted } = standIn((message) => {
    if (message.action === "start") state = { recording: true, saved: [] };
    if (message.action === "stop") state = { recording: false, saved: [{ id: "a1", title: "Networks", seconds: 125 }] };
    if (message.action === "send") state = { recording: false, saved: [] };
    return state;
  });
  const sent = [];
  const recorder = nativeLectureRecorder(app, () => "Networks", () => sent.push(1));
  await settle();
  await button(recorder, "Record").click();
  await button(recorder, "Stop").click();
  assert.match(words(recorder), /Networks.*2 min/);
  assert.ok(button(recorder, "Delete"));
  await button(recorder, "Send").click();
  assert.deepEqual(posted.map((message) => message.action), ["list", "start", "stop", "send"]);
  assert.equal(posted[1].title, "Networks");
  assert.equal(posted[3].id, "a1");
  assert.equal(sent.length, 1);
});

test("a lecture that could not be sent stays and says why", async () => {
  const state = { recording: false, saved: [{ id: "a1", title: "Networks", seconds: 60 }] };
  const { app } = standIn((message) => {
    if (message.action === "send") throw new Error("Can't reach Arty.");
    return state;
  });
  const recorder = nativeLectureRecorder(app, () => "", () => {});
  await settle();
  await button(recorder, "Send").click();
  assert.match(words(recorder), /Networks/);
  assert.deepEqual(toasts, ["Can't reach Arty."]);
});

test("messages that waited for one server never go to the next one", async () => {
  const { droppedNotice } = await import("../js/conversations.js");
  const { view } = chatView(null);
  const { store } = view;
  const asked = { role: "user", content: "Hi" };
  const waiting = store.save({ ...store.create("Arty"), messages: [asked, { role: "assistant", content: "Hello" }, { ...asked, delivery: "waiting" }] });
  const running = store.save({ ...store.create("Arty"), messages: [asked], pendingJobId: "job1" });
  assert.equal(store.dropHeldMessages(), 1);
  assert.deepEqual(store.get(waiting.id).messages.map((message) => message.content), ["Hi", "Hello"]);
  assert.equal(store.get(running.id).pendingJobId, null);
  assert.equal(store.dropHeldMessages(), 0);
  assert.equal(droppedNotice(0), "");
  assert.equal(droppedNotice(1), "Arty's address changed, so the message that was waiting to send was dropped.");
  assert.equal(droppedNotice(2), "Arty's address changed, so the messages that were waiting to send were dropped.");
});

test("a computer is approved by typing its code once in the app", async () => {
  const { renderApproveComputer } = await import("../js/approvecomputer.js");
  const page = new FakeElement("div");
  const sheet = new FakeElement("div");
  const answered = [];
  const api = { pendingDevice: async () => ({ name: "laptop" }), answerDevice: async (...given) => answered.push(given) };
  renderApproveComputer(page, api, sheet);
  const [input] = everyone(page).filter((element) => element.tag === "input");
  input.value = "nonsense!";
  await button(page, "Continue").click();
  assert.equal(sheet.children.length, 0);
  assert.equal(toasts.length, 1);
  input.value = " abcd efgh ";
  await button(page, "Continue").click();
  await settle();
  assert.equal(everyone(sheet).filter((element) => element.tag === "input").length, 0);
  await button(sheet, "Approve").click();
  assert.deepEqual(answered, [["ABCD-EFGH", true]]);
});

test("the microphone keeps a draft: words are added to it, a failure and silence bring it back", async () => {
  const { app } = standIn();
  const { view, sent } = chatView(app);
  view.textInput.value = "About Friday:";
  await view.listen();
  app.receive({ kind: "listening", state: "partial", text: "can we" });
  assert.equal(view.textInput.value, "About Friday: can we");
  app.receive({ kind: "listening", state: "error", text: "No microphone." });
  assert.equal(view.textInput.value, "About Friday:");
  await view.listen();
  app.receive({ kind: "listening", state: "final", text: "" });
  assert.equal(view.textInput.value, "About Friday:");
  assert.deepEqual(sent, []);
  await view.listen();
  app.receive({ kind: "listening", state: "final", text: "can we meet?" });
  await settle();
  assert.equal(sent[0][0].at(-1).content, "About Friday: can we meet?");
});

test("silence sends no attached file", async () => {
  const { app } = standIn();
  const { view, sent } = chatView(app);
  view.attach([new File(["x"], "notes.pdf")]);
  await settle();
  await view.listen();
  app.receive({ kind: "listening", state: "final", text: "" });
  await settle();
  assert.deepEqual(sent, []);
  assert.equal(view.pendingFiles.length, 1);
});

test("the microphone stays off while a message is being answered", async () => {
  const { app, posted } = standIn();
  const { view } = chatView(app);
  view.turn = { conversationId: view.current.id };
  await view.listen();
  assert.deepEqual(posted, []);
  assert.equal(view.listening, false);
  assert.equal(toasts.length, 1);
});

test("a refused read-aloud says why and leaves the microphone as it is", async () => {
  const { app } = standIn((message) => { if (message.kind === "speak") throw new Error("Stop the recording first."); });
  const { view } = chatView(app);
  await view.listen();
  await view.speak("Hello");
  assert.deepEqual(toasts, ["Stop the recording first."]);
  assert.equal(view.listening, true);
});

test("no call starts while a message is waiting to be sent", async () => {
  const { app, posted } = standIn();
  const { view } = chatView(app);
  view.current = view.store.save({ ...view.current, messages: [{ role: "user", content: "Hi", delivery: "waiting", risky: false, sent: Date.now() }] });
  await view.startCall();
  assert.deepEqual(posted, []);
  assert.match(toasts[0], /still waiting to send/);
});

test("a late turn of a call goes before a waiting message, which is still sent", async () => {
  const { view, sent } = chatView(standIn().app);
  const waiting = { role: "user", content: "Typed later", delivery: "waiting", risky: false, sent: Date.now(), retryAt: 0 };
  view.current = view.store.save({ ...view.current, messages: [waiting] });
  view.keepCallTurn({ chat: view.current.id, said: "Said", answer: "Answered", time: 1 });
  assert.deepEqual(view.current.messages.map((message) => message.content), ["Said", "Answered", "Typed later"]);
  view.flushOutbox(true);
  await settle();
  await settle();
  assert.equal(sent[0][0].at(-1).content, "Typed later");
  assert.deepEqual(view.current.messages.map((message) => message.content), ["Said", "Answered", "Typed later", "Hello back."]);
});

test("a late turn of a call does not come between a question and its answer", () => {
  const { view } = chatView(standIn().app);
  view.current = view.store.save({ ...view.current, messages: [{ role: "user", content: "Typed" }], pendingJobId: "job1" });
  view.keepCallTurn({ chat: view.current.id, said: "Said", answer: "Answered", time: 1 });
  assert.deepEqual(view.current.messages.map((message) => message.content), ["Said", "Answered", "Typed"]);
});

test("the reason a waiting answer can't be fetched shows under the chat and goes when Arty is back", async () => {
  const { view } = chatView(standIn().app);
  let hooks;
  let finish;
  view.api.waitForAnswer = (id, given) => { hooks = given; return new Promise((resolve) => { finish = resolve; }); };
  view.textInput.value = "Hi";
  view.send();
  await settle();
  hooks.onAway("This isn't your Arty.");
  assert.equal(view.waitNote.textContent, "This isn't your Arty.");
  assert.equal(view.waitNote.hidden, false);
  assert.equal(view.store.get(view.current.id).pendingJobId, "job1");
  hooks.onWait(null);
  assert.equal(view.waitNote.hidden, true);
  finish({ failed: false, text: "Hello.", toolsUsed: [] });
  await settle();
  hooks.onAway("Arty can't be reached.");
  assert.equal(view.waitNote.hidden, true);
});

test("a recording that stops or pauses by itself shows at once, and what was recorded can be sent", async () => {
  const { app } = standIn(() => ({ recording: true, paused: false, saved: [] }));
  const recorder = nativeLectureRecorder(app, () => "", () => {});
  await settle();
  assert.match(words(recorder), /Recording\./);
  app.receive({ kind: "lecture", recording: true, paused: true, saved: [] });
  assert.doesNotMatch(words(recorder), /Recording\./);
  assert.match(words(recorder), /Paused/);
  assert.ok(button(recorder, "Stop"));
  app.receive({ kind: "lecture", recording: false, paused: false, saved: [{ id: "a1", title: "Networks", seconds: 125 }], problem: "It stopped." });
  assert.ok(button(recorder, "Record"));
  assert.match(words(recorder), /Networks.*2 min/);
});

test("a lecture page that was left no longer listens", async () => {
  const { app } = standIn(() => ({ recording: false, saved: [] }));
  const recorder = nativeLectureRecorder(app, () => "", () => {});
  await settle();
  recorder.isConnected = false;
  app.receive({ kind: "lecture", recording: true, saved: [] });
  assert.equal(app.listeners.get("lecture").size, 0);
  assert.ok(button(recorder, "Record"));
});
