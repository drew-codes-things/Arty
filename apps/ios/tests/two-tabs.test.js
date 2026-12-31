import assert from "node:assert/strict";
import { afterEach, beforeEach, mock, test } from "node:test";
import { FakeElement, all, button, installPage, settle } from "./fake-page.js";

const { toast } = installPage();
globalThis.requestAnimationFrame = () => {};
globalThis.window = {};
const { RESTARTED_MESSAGE } = await import("../js/api.js");
const { ChatView } = await import("../js/chat.js");
const { forgetEverything, savePreferences } = await import("../js/settings.js");

const START = 1_800_000_000_000;
const SECOND_MS = 1000;
const LONG_GONE_MS = 10 * 60 * SECOND_MS;
const WHOLE = "The whole answer.";
let tabs = [];

class SharedStorage {
  getItem(key) { return this[key] ?? null; }
  setItem(key, value) { this[key] = String(value); }
  removeItem(key) { delete this[key]; }
}

class Brain {
  constructor() {
    Object.assign(this, { turns: new Map(), asked: [], hooks: [] });
  }

  startChat(messages, _model, chat, _thinks, _confidence, turnId) {
    this.asked.push({ words: messages.at(-1).content, turnId, history: messages.map(({ content }) => content) });
    if (!this.turns.has(turnId)) this.turns.set(turnId, { id: `job-${turnId}`, chat, waits: [] });
    return this.turns.get(turnId).id;
  }

  waitForAnswer(id, hooks) {
    this.hooks.push(hooks);
    const turn = [...this.turns.values()].find((known) => known.id === id);
    return new Promise((resolve) => { turn.waits.push(resolve); });
  }

  answer(result = {}) {
    const turn = [...this.turns.values()].at(-1);
    for (const resolve of turn.waits.splice(0)) resolve({ failed: false, text: WHOLE, toolsUsed: [], arty: {}, ...result });
  }
}

function tab(store, brain, { native = null } = {}) {
  const container = new FakeElement("div");
  const api = { held: async () => [], models: async () => [], compareModels: async () => ({ available: false }), turn: async () => ({ steps: [], pending: [] }),
    startChat: async (...args) => brain.startChat(...args), waitForAnswer: (id, hooks) => brain.waitForAnswer(id, hooks), stopTurn: async () => ({ stopped: true }) };
  const view = new ChatView({ api, native, storage: store, container, titleElement: new FakeElement("h1"), onConversationsChanged() {} });
  view.held = { setTurnActive() {}, refresh() {} };
  tabs.push(view);
  return view;
}

async function settled() {
  for (let turn = 0; turn < 8; turn += 1) await settle();
}

async function twoTabs(options) {
  const store = new SharedStorage();
  const brain = new Brain();
  const first = tab(store, brain, options);
  first.start();
  const second = tab(store, brain, options);
  second.start();
  await settled();
  return { store, brain, first, second };
}

async function tell(...views) {
  for (const view of views) view.hearOtherTab({ key: "arty.conversations" });
  await settled();
}

async function say(view, text) {
  mock.timers.tick(SECOND_MS);
  view.textInput.value = text;
  view.send();
  await settled();
}

const contents = (view, id) => view.store.get(id).messages.map(({ content }) => content);
const once = (words, text) => words.filter((word) => word === text).length === 1;

beforeEach(() => {
  mock.timers.enable({ apis: ["Date"], now: START });
  Object.defineProperty(globalThis, "navigator", { value: { onLine: true }, configurable: true, writable: true });
  toast.textContent = "";
});

afterEach(() => {
  mock.timers.reset();
  for (const view of tabs) {
    clearInterval(view.tick);
    clearTimeout(view.outboxTimer);
    clearTimeout(view.waitTimer);
  }
  tabs = [];
});

test("a second tab shows the waiting message as waiting elsewhere and has no button to send it", async () => {
  const { first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  second.open(first.current.id);
  await settled();
  assert.match(second.queuedBar.textContent, /Waiting in another windowSecond/);
  assert.deepEqual(all(second.queuedBar).filter(({ tag }) => tag === "button"), []);
  assert.ok(button(second.composer, "Stop the answer"));
  assert.match(first.queuedBar.textContent, /Goes out after this answerSecond/);
});

test("with two tabs on one chat the answer and the waiting message are there once", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  const chat = first.current.id;
  second.open(chat);
  await settled();
  brain.answer();
  await settled();
  await tell(first, second);
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second"]);
  assert.deepEqual(brain.asked.map(({ words }) => words), ["First", "Second"]);
  brain.answer();
  await settled();
  await tell(first, second);
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second", WHOLE]);
  assert.deepEqual(second.current.messages, first.current.messages);
});

test("what both tabs wrote waits, and each goes out once, the oldest first", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  const chat = first.current.id;
  second.open(chat);
  await settled();
  await say(second, "From the second");
  await say(first, "From the first");
  assert.match(first.queuedBar.textContent, /From the second.*From the first/);
  for (let round = 0; round < 3; round += 1) {
    brain.answer();
    await settled();
    await tell(first, second);
  }
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "From the second", WHOLE, "From the first", WHOLE]);
  assert.deepEqual(brain.asked.map(({ words }) => words), ["First", "From the second", "From the first"]);
});

test("a tab that didn't hear of the answer neither erases it nor sends twice", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  const chat = first.current.id;
  second.current = second.store.get(chat);
  await say(first, "Second");
  brain.answer();
  await settled();
  brain.answer();
  await settled();
  await say(second, "Third");
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second", WHOLE, "Third"]);
  assert.deepEqual(brain.asked.at(-1).history, ["First", WHOLE, "Second", WHOLE, "Third"]);
  assert.ok(once(brain.asked.map(({ words }) => words), "Second"));
});

test("a message written on an old view goes after what the other tab added", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  brain.answer();
  await settled();
  const chat = first.current.id;
  second.current = second.store.get(chat);
  await say(first, "Second");
  brain.answer();
  await settled();
  await say(second, "Third");
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second", WHOLE, "Third"]);
});

test("an old view of a chat never writes over the newer one, whatever is pressed", async () => {
  const presses = {
    model: (view) => view.chooseModel("other"), snooze: (view) => view.setSnooze("hour"), live: (view) => { view.live.ask = async () => {}; return view.startLive(); },
    retryHeld: (view) => view.retryHeld(), deleteHeld: (view) => view.deleteHeld(),
  };
  for (const [name, press] of Object.entries(presses)) {
    const { brain, first, second } = await twoTabs();
    await say(first, "First");
    const chat = first.current.id;
    second.current = second.store.get(chat);
    brain.answer();
    await settled();
    await press(second);
    await settled();
    assert.deepEqual(contents(first, chat), ["First", WHOLE], name);
    assert.equal(brain.asked.length, 1, name);
  }
});

test("a message has the id it was written with as its turn, so the brain takes it once", async () => {
  const { brain, first } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  const [{ id }] = first.store.waitingMessages();
  brain.answer();
  await settled();
  assert.equal(brain.asked[1].turnId, id);
  assert.equal(first.store.get(first.current.id).messages[2].turnId, id);
});

test("a message that is already in the chat is not put there again", async () => {
  const { brain, first } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  const [waiting] = first.store.waitingMessages();
  brain.answer();
  await settled();
  brain.answer();
  await settled();
  first.store.keepWaiting({ ...waiting, seen: Date.now() });
  first.catchUp();
  first.sendQueuedNow(waiting.id);
  await settled();
  assert.equal(brain.asked.length, 2);
  assert.deepEqual(first.store.waitingMessages(), []);
});

test("the words of a tab that was closed go out from the one that is left", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  const chat = first.current.id;
  second.open(chat);
  await settled();
  first.leave();
  await tell(second);
  assert.match(second.queuedBar.textContent, /Goes out after this answerSecond/);
  brain.answer();
  await settled();
  assert.ok(once(brain.asked.map(({ words }) => words), "Second"));
  assert.ok(once(contents(second, chat), "Second"));
});

test("a tab that stood still for long doesn't send what another took over", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  second.open(first.current.id);
  await settled();
  mock.timers.tick(LONG_GONE_MS);
  second.tendWaiting();
  assert.equal(second.store.waitingMessages()[0].tab, second.tab);
  first.editQueued(second.store.waitingMessages()[0].id);
  assert.equal(first.textInput.value, "");
  brain.answer();
  await settled();
  assert.ok(once(brain.asked.map(({ words }) => words), "Second"));
});

test("a tab that is alive keeps its message, and doesn't write again each time it hears of the other", async () => {
  const { store, first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  let writes = 0;
  for (let minute = 0; minute < 10; minute += 1) {
    mock.timers.tick(60 * SECOND_MS);
    first.tendWaiting();
    second.tendWaiting();
  }
  assert.equal(first.store.waitingMessages()[0].tab, first.tab);
  store.constructor.prototype.setItem = function counted(key, value) { writes += 1; this[key] = String(value); };
  await tell(first, second, first, second);
  assert.equal(writes, 0);
});

test("the native app is alone, so it goes on with its own message at once", async () => {
  const native = { on() {}, post: async () => {} };
  const store = new SharedStorage();
  const brain = new Brain();
  const before = tab(store, brain, { native });
  before.start();
  await say(before, "First");
  await say(before, "Second");
  const view = tab(store, brain, { native });
  view.start();
  await settled();
  view.open(before.current.id);
  assert.match(view.queuedBar.textContent, /Goes out after this answerSecond/);
});

test("a stop in one tab keeps what waits in the other unsent", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  second.open(first.current.id);
  await settled();
  brain.answer({ text: "Half", arty: { stopped: true } });
  await settled();
  await tell(first, second);
  assert.equal(brain.asked.length, 1);
  assert.match(first.queuedBar.textContent, /Not sent, because the answer before it didn't finish/);
  assert.equal(contents(first, first.current.id).length, 2);
});

test("a newer question that is answered doesn't send what was left after a stop", async () => {
  const { brain, first } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  brain.answer({ text: "Half", arty: { stopped: true } });
  await settled();
  await say(first, "Third");
  assert.match(first.queuedBar.textContent, /Not sent, because the answer before it didn't finish/);
  brain.answer();
  await settled();
  assert.deepEqual(brain.asked.map(({ words }) => words), ["First", "Third"]);
});

test("a retry that is answered lets the waiting message go", async () => {
  const { brain, first } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  brain.answer({ failed: true, text: "Arty hit an error: x" });
  await settled();
  mock.timers.tick(SECOND_MS);
  first.retry();
  await settled();
  brain.answer();
  await settled();
  assert.deepEqual(brain.asked.map(({ words }) => words), ["First", "First", "Second"]);
});

test("a lost reply in one tab never undoes the answer the other got", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  const chat = first.current.id;
  second.open(chat);
  await settled();
  const [mine, others] = brain.turns.values().next().value.waits.splice(0);
  mine({ failed: false, text: WHOLE, toolsUsed: [], arty: {} });
  await settled();
  others({ failed: true, text: "Arty hit an error: x" });
  await settled();
  assert.deepEqual(contents(first, chat), ["First", WHOLE]);
});

test("a tab that lost sight of the brain leaves the answer the other got as it is", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  second.open(first.current.id);
  await settled();
  const [mine, others] = brain.turns.values().next().value.waits.splice(0);
  mine({ failed: false, text: WHOLE, toolsUsed: [], arty: {} });
  await settled();
  others({ failed: true, text: RESTARTED_MESSAGE });
  await settled();
  assert.ok(first.store.get(first.current.id).messages.every(({ delivery }) => !delivery));
  assert.equal(second.turn, null);
});

test("Send now on an old view doesn't send what another tab took over", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  brain.answer({ text: "Half", arty: { stopped: true } });
  await settled();
  mock.timers.tick(LONG_GONE_MS);
  second.tendWaiting();
  button(first.queuedBar, "Send now").click();
  await settled();
  assert.equal(brain.asked.length, 1);
  assert.match(first.queuedBar.textContent, /Waiting in another window/);
});

test("what an old view offers for a chat that is being answered elsewhere does nothing", async () => {
  const presses = { retry: (view) => view.retry(), branch: (view) => view.switchBranch(view.current.branches[0].id), fix: (view) => view.fixTurn(0, "Better"), call: (view) => view.startCall() };
  for (const [name, press] of Object.entries(presses)) {
    const { brain, first, second } = await twoTabs();
    await say(first, "First");
    const chat = first.current.id;
    brain.answer();
    await settled();
    first.fixTurn(0, "Second");
    await settled();
    brain.answer();
    await settled();
    await say(first, "Third");
    brain.answer({ failed: true, text: "Arty hit an error: x" });
    await settled();
    second.current = second.store.get(chat);
    first.retry();
    await settled();
    const before = JSON.stringify(first.store.get(chat));
    const told = [];
    second.tellNative = async (message) => { told.push(message); };
    await press(second);
    await settled();
    assert.equal(JSON.stringify(first.store.get(chat)), before, name);
    assert.equal(brain.asked.length, 4, name);
    assert.deepEqual(told, [], name);
  }
});

test("only the tab that asked reads the answer aloud", async () => {
  const { store, brain, first, second } = await twoTabs();
  savePreferences(store, { readAloud: true });
  const spoken = [];
  for (const view of [first, second]) view.speak = (words) => { spoken.push(view === first ? "first" : "second"); };
  await say(first, "First");
  second.open(first.current.id);
  await settled();
  for (const { onSpoken } of brain.hooks) onSpoken({ speech: "The whole", partial: "The whole" });
  brain.answer({ speech: "The whole answer." });
  await settled();
  assert.ok(spoken.length > 0);
  assert.ok(!spoken.includes("second"));
});

test("a chat deleted in one tab isn't brought back by the other, and the words in the box stay", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  const chat = first.current.id;
  brain.answer();
  await settled();
  second.open(chat);
  second.textInput.value = "Half written";
  first.remove(chat);
  await tell(second);
  assert.equal(second.store.get(chat), null);
  assert.equal(second.textInput.value, "Half written");
  second.send();
  await settled();
  assert.equal(second.store.get(chat), null);
  assert.equal(brain.asked.at(-1).words, "Half written");
});

test("words in the box and in a message being fixed stay when another tab writes", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  brain.answer();
  await settled();
  second.open(first.current.id);
  second.startFix(0);
  const typed = all(second.messageList).find(({ className }) => className === "fix-text");
  await say(first, "Second");
  await tell(second);
  assert.ok(all(second.messageList).includes(typed));
});

test("signing out and deleting a chat take the waiting words along", async () => {
  const { store, brain, first } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  first.store.remove(first.current.id);
  assert.deepEqual(first.store.waitingMessages(), []);
  brain.answer();
  await settled();
  await say(first, "Again");
  await say(first, "Waits");
  assert.equal(first.store.waitingMessages().length, 1);
  forgetEverything(store);
  assert.deepEqual(Object.keys(store), []);
});

test("a waiting message finds room by dropping old steps, never words", async () => {
  const { store, first } = await twoTabs();
  await say(first, "First");
  const chat = first.store.get(first.current.id);
  first.store.save({ ...chat, messages: [{ role: "assistant", content: "Old", timeline: { steps: ["x".repeat(5000)], ms: 1 } }, ...chat.messages] });
  const used = () => Object.values(store).join("").length;
  const room = used() + 100;
  store.setItem = function limited(key, value) {
    if (used() - (this[key]?.length ?? 0) + value.length > room) throw new Error("full");
    this[key] = value;
  };
  Object.defineProperty(store, "setItem", { enumerable: false });
  await say(first, "Second");
  assert.equal(first.store.waitingMessages()[0].content, "Second");
  assert.deepEqual(contents(first, chat.id), ["Old", "First"]);
});

test("a tab isn't drawn again when only the other one's sign of life or another chat changed", async () => {
  const { first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  second.render();
  const [drawn] = second.messageList.children;
  second.hearOtherTab({ key: `arty.waiting.${first.store.waitingMessages()[0].id}` });
  await tell(second);
  assert.equal(second.messageList.children[0], drawn);
});

test("a message that is due doesn't go out over one that is being fixed", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  const chat = first.current.id;
  brain.answer({ failed: true, text: "Arty hit an error: x" });
  await settled();
  first.startFix(0);
  const typed = all(first.messageList).find(({ className }) => className === "fix-text");
  second.open(chat);
  second.retry();
  await settled();
  brain.answer();
  await settled();
  first.tendWaiting();
  await tell(first);
  assert.ok(all(first.messageList).includes(typed));
  first.cancelFix();
  await settled();
  assert.ok(once(contents(first, chat), "Second"));
});

test("an answer that is being made is picked up before anything that waits goes out", async () => {
  const store = new SharedStorage();
  const brain = new Brain();
  const before = tab(store, brain);
  before.start();
  const idle = before.store.save({ ...before.store.create("Arty"), messages: [{ role: "user", content: "Old", sent: 1 }, { role: "assistant", content: "Done", sent: 2 }] });
  before.store.keepWaiting({ id: "left", tab: "gone", chat: idle.id, after: 1, content: "Left", attachments: [], written: 3, seen: 0 });
  await say(before, "First");
  const busy = before.current.id;
  before.leave();
  const view = tab(store, brain);
  view.start();
  await settled();
  assert.equal(view.turn.conversationId, busy);
  assert.equal(brain.asked.length, 1);
  brain.answer();
  await settled();
  assert.equal(brain.asked.at(-1).words, "Left");
});

function hearAsAnOldPage(store, chat, reply) {
  const chats = JSON.parse(store.getItem("arty.conversations"));
  const stored = chats.find(({ id }) => id === chat);
  const asked = stored.messages.map((message, index) => {
    if (index !== stored.messages.length - 1 || message.delivery !== "sending") return message;
    const { delivery, ...sent } = message;
    return sent;
  });
  const heard = { role: "assistant", failed: false, tools: [], phone: null, arty: {}, sent: Date.now(), ...reply };
  const written = { ...stored, messages: [...asked, heard], pendingJobId: null, pendingThinking: null };
  store.setItem("arty.conversations", JSON.stringify([written, ...chats.filter(({ id }) => id !== chat)]));
}

async function secondIsAsked({ words = WHOLE } = {}) {
  const { store, brain, first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  brain.answer({ text: words });
  await settled();
  return { store, brain, first, second, chat: first.current.id };
}

test("an old page that hears of the answer second puts it under the waiting message, and the real answer still arrives", async () => {
  for (const isTold of [false, true]) {
    const { store, brain, first, chat } = await secondIsAsked();
    hearAsAnOldPage(store, chat, { content: WHOLE });
    if (isTold) {
      await tell(first);
      assert.deepEqual(first.current.messages.map(({ content }) => content), ["First", WHOLE, "Second"]);
    }
    brain.answer({ text: "The second answer." });
    await settled();
    assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second", "The second answer."]);
    assert.equal(first.store.get(chat).pendingJobId, null);
    assert.deepEqual(brain.asked.map(({ words }) => words), ["First", "Second"]);
  }
});

test("an answer an old page wrote in other words gives way to the one of the job", async () => {
  const { store, brain, first, chat } = await secondIsAsked();
  hearAsAnOldPage(store, chat, { content: "Cut sh" });
  brain.answer({ text: "The second answer." });
  await settled();
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second", "The second answer."]);
});

test("the right answer an old page wrote first is kept once, also when this page then loses sight of it", async () => {
  for (const [result, last] of [[{ text: WHOLE }, WHOLE], [{ failed: true, text: RESTARTED_MESSAGE }, "From the old page"], [{ failed: true, text: "Arty hit an error: x" }, "From the old page"]]) {
    const { store, brain, first } = await twoTabs();
    await say(first, "First");
    hearAsAnOldPage(store, first.current.id, { content: "From the old page" });
    brain.answer(result);
    await settled();
    assert.deepEqual(contents(first, first.current.id), ["First", last]);
    assert.equal(first.store.get(first.current.id).messages[0].delivery, undefined);
  }
});

test("a page that is loaded again takes back what the old page wrote and asks for the real answer", async () => {
  const { store, brain, first, chat } = await secondIsAsked();
  hearAsAnOldPage(store, chat, { content: WHOLE });
  const again = tab(store, brain);
  again.start();
  await settled();
  assert.equal(again.turn.jobId, first.turn.jobId);
  brain.answer({ text: "The second answer." });
  await settled();
  assert.deepEqual(contents(again, chat), ["First", WHOLE, "Second", "The second answer."]);
});

test("an old page that lost sight of the first answer doesn't hold back the second", async () => {
  const { store, brain, first, chat } = await secondIsAsked();
  const chats = JSON.parse(store.getItem("arty.conversations"));
  Object.assign(chats[0], { pendingJobId: null });
  Object.assign(chats[0].messages.at(-1), { delivery: "unsure", retryAt: null });
  store.setItem("arty.conversations", JSON.stringify(chats));
  await tell(first);
  assert.equal(first.current.pendingJobId, first.turn.jobId);
  assert.equal(first.current.messages.at(-1).delivery, undefined);
  brain.answer({ text: "The second answer." });
  await settled();
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second", "The second answer."]);
});

test("what the old page wrote before the brain took the waiting message is taken back too", async () => {
  const { store, brain, first } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  const chat = first.current.id;
  let take;
  const taken = new Promise((resolve) => { take = resolve; });
  first.api.startChat = async (...args) => { await taken; return brain.startChat(...args); };
  brain.answer();
  await settled();
  hearAsAnOldPage(store, chat, { content: WHOLE });
  assert.equal(first.store.get(chat).messages.at(-1).delivery, "sending");
  take();
  await settled();
  brain.answer({ text: "The second answer." });
  await settled();
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second", "The second answer."]);
});

test("an old page that hears of the first answer after the second adds nothing", async () => {
  const { store, brain, first, chat } = await secondIsAsked();
  brain.answer({ text: "The second answer." });
  await settled();
  hearAsAnOldPage(store, chat, { content: WHOLE });
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second", "The second answer."]);
  assert.equal(first.store.get(chat).pendingJobId, null);
});

test("an answer goes under its own question when an old page has already asked the next one", async () => {
  const { store, brain, first, chat } = await secondIsAsked();
  hearAsAnOldPage(store, chat, { content: WHOLE });
  const [stored] = JSON.parse(store.getItem("arty.conversations"));
  store.setItem("arty.conversations", JSON.stringify([{ ...stored, pendingJobId: "job-old", messages: [...stored.messages, { role: "user", content: "Third", sent: Date.now() + 1, turnId: "old" }] }]));
  const [answerSecond] = [...brain.turns.values()].at(-1).waits.splice(0);
  brain.turns.set("old", { id: "job-old", chat, waits: [] });
  answerSecond({ failed: false, text: "The second answer.", toolsUsed: [], arty: {} });
  await settled();
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second", "The second answer.", "Third"]);
  assert.equal(first.store.get(chat).pendingJobId, "job-old");
});

test("the same words as an earlier answer stay when this page or an old one asked for them", async () => {
  const { store, brain, first, chat } = await secondIsAsked({ words: "Yes." });
  brain.answer({ text: "Yes." });
  await settled();
  const [stored] = JSON.parse(store.getItem("arty.conversations"));
  const third = [{ role: "user", content: "Third", sent: Date.now() + 1, turnId: "old" }, { role: "assistant", content: "Yes.", failed: false, tools: [], phone: null, arty: {}, sent: Date.now() + 2 }];
  store.setItem("arty.conversations", JSON.stringify([{ ...stored, messages: [...stored.messages, ...third] }]));
  assert.deepEqual(contents(first, chat), ["First", "Yes.", "Second", "Yes.", "Third", "Yes."]);
});

async function erasedByTheOther({ isTold = false } = {}) {
  const { store, brain, first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  const chat = first.current.id;
  second.open(chat);
  await settled();
  const [mine, others] = [...brain.turns.values()].at(-1).waits.splice(0);
  const whole = { failed: false, text: WHOLE, toolsUsed: [], arty: {} };
  const before = store.getItem("arty.conversations");
  mine(whole);
  await settled();
  store.setItem("arty.conversations", before);
  others(whole);
  await settled();
  assert.deepEqual(contents(second, chat), ["First", WHOLE]);
  if (isTold) await tell(first);
  return { brain, first, second, chat };
}

test("a tab that writes the answer in the same instant can't erase the waiting message that went out", async () => {
  const { brain, first, second, chat } = await erasedByTheOther({ isTold: true });
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second"]);
  assert.equal(first.current.messages.at(-1).content, "Second");
  assert.equal(first.store.get(chat).pendingJobId, first.turn.jobId);
  await tell(second);
  assert.equal(second.turn.jobId, first.turn.jobId);
  brain.answer({ text: "The second answer." });
  await settled();
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second", "The second answer."]);
  assert.deepEqual(brain.asked.map(({ words }) => words), ["First", "Second"]);
});

test("a question that was erased comes back with its answer, also when nobody told of it", async () => {
  const { brain, first, chat } = await erasedByTheOther();
  brain.answer({ text: "The second answer." });
  await settled();
  assert.deepEqual(contents(first, chat), ["First", WHOLE, "Second", "The second answer."]);
});

test("a question another tab asked again isn't put back by the one that is still behind", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  const chat = first.current.id;
  second.open(chat);
  await settled();
  const [mine, others] = brain.turns.values().next().value.waits.splice(0);
  mine({ failed: true, text: "Arty hit an error: x" });
  await settled();
  first.retry();
  await settled();
  await tell(second);
  others({ failed: true, text: "Arty hit an error: x" });
  await settled();
  assert.deepEqual(contents(first, chat), ["First"]);
  brain.answer();
  await settled();
  assert.deepEqual(contents(first, chat), ["First", WHOLE]);
});

function fillUp(store) {
  const used = () => Object.entries(store).reduce((sum, [key, value]) => sum + key.length + value.length, 0);
  const room = used();
  const setItem = function limited(key, value) {
    if (used() - (key in this ? key.length + this[key].length : 0) + key.length + String(value).length > room) throw new Error("full");
    this[key] = String(value);
  };
  Object.defineProperty(store, "setItem", { value: setItem, enumerable: false, configurable: true });
  return () => delete store.setItem;
}

const thinks = (view) => all(view.messageList).some(({ className }) => className === "thinking");
const FULL = /no room left to save chats/;

test("with full storage the page still starts, says so, and takes over once there is room", async () => {
  const { store, brain, first } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  const chat = first.current.id;
  first.leave();
  const makeRoom = fillUp(store);
  const later = tab(store, brain);
  later.start();
  await settled();
  assert.match(toast.textContent, FULL);
  assert.equal(later.current.id, chat);
  assert.match(later.messageList.textContent, /First/);
  makeRoom();
  later.tendWaiting();
  assert.equal(later.store.waitingMessages()[0].tab, later.tab);
});

test("with full storage a page starts over a message that was being sent or is due", async () => {
  for (const delivery of ["sending", "waiting"]) {
    const { store, brain, first } = await twoTabs();
    first.store.save({ ...first.current, messages: [{ role: "user", content: "First", attachments: [], sent: START, turnId: "t", delivery, risky: false }] });
    fillUp(store);
    const later = tab(store, brain);
    later.start();
    await settled();
    assert.match(toast.textContent, FULL, delivery);
    assert.equal(brain.asked.length, 0, delivery);
    toast.textContent = "";
  }
});

test("with full storage the answer is shown, Thinking ends, and it is saved once there is room", async () => {
  const { store, brain, first } = await twoTabs();
  await say(first, "First");
  const chat = first.current.id;
  const makeRoom = fillUp(store);
  brain.answer();
  await settled();
  assert.equal(first.turn, null);
  assert.equal(thinks(first), false);
  assert.deepEqual(first.current.messages.map(({ content }) => content), ["First", WHOLE]);
  assert.match(toast.textContent, FULL);
  first.catchUp();
  await settled();
  assert.deepEqual(first.current.messages.map(({ content }) => content), ["First", WHOLE]);
  makeRoom();
  first.remove("another chat");
  await settled();
  assert.deepEqual(contents(first, chat), ["First", WHOLE]);
  assert.equal(first.unsaved, null);
});

test("with storage full from the moment of sending the answer or the failure is still shown", async () => {
  for (const [start, result, shown] of [
    [(brain, args) => brain.startChat(...args), {}, /The whole answer/],
    [() => { throw Object.assign(new Error("No way in"), { status: 401 }); }, null, /No way in/],
    [() => { throw Object.assign(new Error("Lost"), { status: 0 }); }, null, /May not have sent/],
  ]) {
    const { store, brain, first } = await twoTabs();
    first.api.startChat = async (...args) => { fillUp(store); return start(brain, args); };
    await say(first, "First");
    if (result) brain.answer(result);
    await settled();
    const words = all(first.messageList).map((element) => `${element.innerHTML}${element.textContent}`).join(" ");
    assert.equal(thinks(first), false);
    assert.match(words, shown);
    assert.match(toast.textContent, FULL);
    toast.textContent = "";
  }
});

test("the button to stop is gone from the waiting message once the answer has ended", async () => {
  const { brain, first } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  brain.answer({ text: "Half", arty: { stopped: true } });
  await settled();
  assert.ok(button(first.queuedBar, "Send now"));
  await say(first, "Third");
  assert.ok(button(first.queuedBar, "Stop and send now"));
  brain.answer();
  await settled();
  assert.equal(button(first.queuedBar, "Stop and send now"), undefined);
  assert.ok(button(first.queuedBar, "Send now"));
});

async function twoTabsInAWindow() {
  const listeners = [];
  globalThis.addEventListener = (type, listener) => listeners.push({ type, listener });
  try {
    const made = await twoTabs();
    const half = listeners.length / 2;
    const fire = (of, type, event = {}) => of.filter((known) => known.type === type).forEach(({ listener }) => listener(event));
    return { ...made, onFirst: (type, event) => fire(listeners.slice(0, half), type, event), onSecond: (type, event) => fire(listeners.slice(half), type, event) };
  } finally {
    delete globalThis.addEventListener;
  }
}

test("a tab hears by itself what another one wrote", async () => {
  const { brain, first, second, onSecond } = await twoTabsInAWindow();
  await say(first, "First");
  second.current = second.store.get(first.current.id);
  brain.answer();
  await settled();
  onSecond("storage", { key: "arty.preferences" });
  assert.equal(second.current.messages.length, 1);
  onSecond("storage", { key: "arty.conversations" });
  assert.deepEqual(second.current.messages.map(({ content }) => content), ["First", WHOLE]);
});

test("a tab that is closed gives its waiting message away at once", async () => {
  const { first, second, onFirst } = await twoTabsInAWindow();
  await say(first, "First");
  await say(first, "Second");
  second.tendWaiting();
  assert.equal(second.store.waitingMessages()[0].tab, first.tab);
  onFirst("pagehide");
  second.tendWaiting();
  assert.equal(second.store.waitingMessages()[0].tab, second.tab);
});

test("a page that comes back from the browser's memory reads the chat again, a new one doesn't need to", async () => {
  const { brain, first, second, onSecond } = await twoTabsInAWindow();
  await say(first, "First");
  second.current = second.store.get(first.current.id);
  brain.answer();
  await settled();
  onSecond("pageshow", { persisted: false });
  assert.equal(second.current.messages.length, 1);
  onSecond("pageshow", { persisted: true });
  assert.deepEqual(second.current.messages.map(({ content }) => content), ["First", WHOLE]);
});

test("a message is taken over after two and a half minutes of silence, not after a missed beat", async () => {
  const { first, second } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  const owner = () => second.store.waitingMessages()[0].tab;
  mock.timers.tick(149 * SECOND_MS);
  second.tendWaiting();
  assert.equal(owner(), first.tab);
  mock.timers.tick(2 * SECOND_MS);
  second.tendWaiting();
  assert.equal(owner(), second.tab);
});

test("a tab gives a sign of life every twenty seconds while its message waits, and stops when none does", async () => {
  const { brain, first } = await twoTabs();
  await say(first, "First");
  await say(first, "Second");
  const realSetTimeout = globalThis.setTimeout;
  const beats = [];
  globalThis.setTimeout = (run, ms, ...rest) => (ms === 20 * SECOND_MS ? beats.push(run) : realSetTimeout(run, ms, ...rest));
  try {
    clearTimeout(first.waitTimer);
    first.tendWaiting();
    for (let beat = 1; beat <= 3; beat += 1) {
      mock.timers.tick(20 * SECOND_MS);
      assert.equal(beats.length, 1);
      beats.pop()();
      assert.equal(first.store.waitingMessages()[0].seen, Date.now());
    }
    beats.pop();
    brain.answer();
    await settled();
    beats.length = 0;
    first.tendWaiting();
    assert.equal(beats.length, 0);
  } finally {
    globalThis.setTimeout = realSetTimeout;
  }
});

test("a failed start leaves a question alone that another tab got through", async () => {
  const { brain, first, second } = await twoTabs();
  let fail;
  first.api.startChat = () => new Promise((_resolve, reject) => { fail = reject; });
  await say(first, "First");
  const chat = first.current.id;
  second.recoverInterruptedSends();
  second.open(chat);
  second.retryHeld();
  await settled();
  const { pendingJobId } = first.store.get(chat);
  assert.ok(pendingJobId);
  fail(Object.assign(new Error("No way in"), { status: 401 }));
  await settled();
  assert.deepEqual(contents(first, chat), ["First"]);
  assert.equal(first.store.get(chat).pendingJobId, pendingJobId);
  brain.answer();
  await settled();
  assert.deepEqual(contents(first, chat), ["First", WHOLE]);
});

test("a tab whose own answer has ended goes on with the job another tab has in the chat it shows", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  await say(second, "Elsewhere");
  first.open(second.current.id);
  const [mine] = [...brain.turns.values()][0].waits.splice(0);
  mine({ failed: false, text: WHOLE, toolsUsed: [], arty: {} });
  await settled();
  assert.equal(first.turn?.conversationId, second.current.id);
  assert.equal(first.turn.isFollowed, true);
});

test("a message for another chat goes out when the answer has ended", async () => {
  const { brain, first } = await twoTabs();
  await say(first, "First");
  first.newChat();
  await say(first, "Elsewhere");
  assert.equal(brain.asked.length, 1);
  brain.answer();
  await settled();
  assert.deepEqual(brain.asked.map(({ words }) => words), ["First", "Elsewhere"]);
});

test("a question whose answer the brain lost says so and isn't followed again", async () => {
  const { brain, first, second } = await twoTabs();
  await say(first, "First");
  brain.answer({ failed: true, text: RESTARTED_MESSAGE });
  await settled();
  await tell(second);
  assert.match(first.messageList.textContent, /May not have sent/);
  assert.equal(first.store.get(first.current.id).pendingJobId, null);
  assert.equal(first.turn, null);
  assert.equal(second.turn, null);
});
