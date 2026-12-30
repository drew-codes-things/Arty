import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { beforeEach, test } from "node:test";
import { all, button, installPage, settle } from "./fake-page.js";

const { container, toast } = installPage();
globalThis.requestAnimationFrame = () => {};
const { ArtyApi, ArtyError } = await import("../js/api.js");
const { ChatView } = await import("../js/chat.js");
const { historyToSend } = await import("../js/conversations.js");
const { chatIdFor } = await import("../js/live.js");
const { NativeInbox } = await import("../js/nativeinbox.js");
const { NativeApp, NATIVE_SETTINGS } = await import("../js/native.js");
const { UpdatesFeed } = await import("../js/updates.js");
const { renderCheckIns } = await import("../js/checkins.js").catch(() => ({}));

const DUE = 1766600000;
const STARTED = { id: 3, chat_id: "check-in-3-0011223344556677", opening: "How was your day?" };
const WAITS = { id: 3, title: "Your check-in is ready", due: DUE, phase: "ready", way: "message", until: DUE + 1800, asks_to_go_on: false };
const EVENING = { id: 3, about: "how my day was", own: [], way: "message", wait_minutes: 30, when: "every day at 20:00", paused: false,
  once_a_week_for_now: false, next: DUE + 86400, waiting: WAITS };
const KNEE = { ...EVENING, id: 4, about: "my knee exercises", when: "every Sunday at 18:00", paused: true, next: null, waiting: null };
const ANNOUNCED = { id: 9, kind: "check_in", category: "arty", title: "Your check-in is ready", message: "Open it to talk.", task_id: null, actions: ["start", "skip"], check_in: 3, created: DUE };

let asked;
let answers;
let refusal;

beforeEach(() => {
  asked = [];
  answers = { check_ins: [EVENING, KNEE], most: 8 };
  refusal = null;
  toast.textContent = "";
});

const listed = (body) => ({ "/v1/check-ins": answers, "/v1/check-ins/waiting": { waiting: answers.check_ins.map((one) => one.waiting).filter(Boolean) } })[body] ?? {};

function server(settings = { apiKey: "k" }) {
  return new ArtyApi(settings, { fetchImpl: async (path, { method, body }) => {
    if (method !== "GET") asked.push([method, path, ...(body ? [JSON.parse(body)] : [])]);
    if (method !== "GET" && refusal) return new Response(JSON.stringify({ error: { message: refusal.message } }), { status: refusal.status });
    return new Response(JSON.stringify(path.endsWith("/start") ? STARTED : listed(path)));
  } });
}

function storage() {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
}

async function page(settings) {
  const started = [];
  await renderCheckIns(container, server(settings), (one) => started.push(one));
  return started;
}

const cards = () => all(container).filter((element) => element.className === "card");

test("each check-in shows what it asks, when and what is next, the waiting one first", async () => {
  answers.check_ins = [KNEE, EVENING];
  await page();
  const [first, second] = cards();
  assert.match(first.textContent, /how my day was.*every day at 20:00.*Your check-in is ready/);
  assert.match(second.textContent, /my knee exercises.*every Sunday at 18:00.*Off/);
});

test("one tap starts the waiting one and one tap skips it, for that time only", async () => {
  const started = await page();
  await button(container, "Start").click();
  assert.deepEqual(asked, [["POST", "/v1/check-ins/3/start", { by: "chat", due: DUE }]]);
  assert.deepEqual(started, [STARTED]);
  await page();
  asked = [];
  await button(container, "Skip").click();
  assert.deepEqual(asked, [["POST", "/v1/check-ins/3/skip", { due: DUE }]]);
});

test("a check-in is switched off and on, and deleted after a second tap", async () => {
  await page();
  const [first, second] = all(container).filter((element) => element.attributes.type === "checkbox");
  await first.listeners.change({ currentTarget: first });
  await second.listeners.change({ currentTarget: second });
  await button(cards()[0], "Delete").click();
  await button(cards()[0], "Tap again to delete").click();
  assert.deepEqual(asked, [["POST", "/v1/check-ins/3/pause", {}], ["POST", "/v1/check-ins/4/resume", {}], ["DELETE", "/v1/check-ins/3"]]);
});

test("after three missed ones it asks whether to go on", async () => {
  answers.check_ins = [{ ...EVENING, once_a_week_for_now: true, waiting: { ...WAITS, phase: "past_due", title: "Shall I go on checking in?", until: null, asks_to_go_on: true } }];
  await page();
  assert.match(container.textContent, /Shall I go on checking in\?/);
  assert.match(container.textContent, /[Oo]nce a week for now/);
  await button(container, "Go on").click();
  assert.deepEqual(asked, [["POST", "/v1/check-ins/3/go-on", {}]]);
});

test("one that was answered elsewhere says so and shows what is there now", async () => {
  const started = await page();
  refusal = { status: 409, message: "that check-in was already started, skipped or replaced by a newer one" };
  answers.check_ins = [{ ...EVENING, waiting: null }];
  await button(container, "Start").click();
  assert.match(toast.textContent, /already started/);
  assert.deepEqual(started, []);
  assert.equal(button(container, "Skip"), undefined);
});

test("the page says how to make one and that it never rings", async () => {
  answers.check_ins = [];
  await page();
  assert.match(container.textContent, /check in with me every evening at 8/);
  assert.match(container.textContent, /while this page is open/);
  await page(NATIVE_SETTINGS);
  assert.match(container.textContent, /as a notification.*never rings/);
});

function chat() {
  const view = new ChatView({ api: new ArtyApi(NATIVE_SETTINGS, { fetchImpl: async () => new Response("{}") }), storage: storage(), container, titleElement: container, onConversationsChanged() {} });
  view.held = { setTurnActive() {}, refresh() {} };
  view.current = view.store.create("Arty");
  return view;
}

test("a started check-in is a new chat under its own number, and its question goes along with the answer", () => {
  const view = chat();
  view.openStarted(STARTED);
  assert.equal(chatIdFor(view.current.id), STARTED.chat_id);
  assert.equal(view.store.get(STARTED.chat_id).messages[0].content, STARTED.opening);
  const sent = historyToSend([...view.current.messages, { role: "user", content: "Fine." }]);
  assert.deepEqual(sent.map(({ role, content }) => [role, content]), [["assistant", "How was your day?"], ["user", "Fine."]]);
});

function feed(items) {
  const started = [];
  const opened = [];
  const made = new UpdatesFeed({ api: server(), storage: storage(), container, badge: document.createElement("span"), isShowing: () => false,
    checkIns: { open: (one) => started.push(one), show: () => opened.push(1) } });
  made.items = items;
  return { made, started, opened };
}

test("a check-in in Updates has start and skip while it waits, on its newest card only", async () => {
  const { made, started } = feed([ANNOUNCED, { ...ANNOUNCED, id: 7 }]);
  await made.refreshCheckIns();
  made.render();
  assert.equal(all(container).filter((element) => element.textContent === "Start" && element.tag === "button").length, 1);
  await button(container, "Start").click();
  assert.deepEqual(asked, [["POST", "/v1/check-ins/3/start", { by: "chat", due: DUE }]]);
  assert.deepEqual(started, [STARTED]);
  answers.check_ins = [];
  await made.refreshCheckIns();
  made.render();
  assert.equal(button(container, "Start"), undefined);
  assert.match(container.textContent, /Nothing is waiting/);
});

test("several past-due ones at once open the page", async () => {
  const { made, opened } = feed([{ ...ANNOUNCED, title: "2 check-ins are past due", check_in: null, actions: ["open"] }]);
  await made.refreshCheckIns();
  made.render();
  await button(container, "Open").click();
  assert.deepEqual(opened, [1]);
});

test("the app's notification starts the check-in in the page, or opens the list", async () => {
  const left = [{ id: "a", type: "open", what: "checkIn", checkIn: 3, due: DUE }, { id: "b", type: "open", what: "checkIns" }];
  const native = new NativeApp({ postMessage: async ({ kind }) => (kind === "inbox" ? { items: left } : undefined) });
  const calls = [];
  const inbox = new NativeInbox({ native, chat: {}, showView() {}, checkIns: { start: async (...given) => calls.push(given), show: () => calls.push("list") } });
  await inbox.open();
  assert.deepEqual(calls, [[{ id: 3, due: DUE }], "list"]);
});

test("the notification's fields are the ones the page reads", () => {
  const swift = (name) => readFileSync(new URL(`../../ios-native/Arty/${name}`, import.meta.url), "utf8");
  assert.match(swift("Inbox.swift"), /var checkIn: Int\?\n\s*var due: Double\?/);
  assert.match(swift("Notifier.swift"), /startCheckIn = "checkIn"/);
  assert.match(swift("Notifier.swift"), /checkInList = "checkIns"/);
  assert.match(swift("Logic/CallLogic.swift"), /"calls": false/);
});

test("a check-in the server no longer knows is told in words", async () => {
  await page();
  refusal = new ArtyError(404, "There is no check-in #3.");
  await button(container, "Skip").click();
  await settle();
  assert.equal(toast.textContent, "There is no check-in #3.");
});
