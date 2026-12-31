import assert from "node:assert/strict";
import { test } from "node:test";
import { World, withStoppedTimers } from "./shared-pages.js";
import { ConversationStore, isChatKey } from "../js/conversations.js";
import { forgetEverything } from "../js/settings.js";

const jobOf = (world, words) => world.brain.runs.findLast((run) => run.words === words);

function shown(world, chat = 0) {
  return world.chats()[chat].messages.map(({ content, delivery }) => (delivery ? `${content} (${delivery})` : content));
}

function chatOf(world, words) {
  return world.chats().find(({ messages }) => messages.some(({ content }) => content === words)).messages.map(({ content, delivery }) => (delivery ? `${content} (${delivery})` : content));
}

function inTheRoom(name, run) {
  test(name, () => withStoppedTimers((passTime) => run(new World(), passTime)));
}

async function answer(world, words, text) {
  world.finish(jobOf(world, words), false, text);
  await world.readAll();
}

async function fail(world, words) {
  world.finish(jobOf(world, words), true);
  await world.readAll();
}

inTheRoom("a waiting question stays waiting when an old page puts the earlier answer under it, and then goes out", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await world.readAll();
  const old = await world.open("old");
  await world.act(page, "begins a chat", () => page.view.newChat());
  await world.say(page, "Elsewhere");
  world.fallAsleep(old);
  await answer(world, "Q1", "A1");
  await world.act(page, "opens the first chat", () => page.view.open(world.chats().find(({ messages }) => messages[0].content === "Q1").id));
  assert.equal(page.view.turn?.conversationId === page.view.current.id, false);
  await world.say(page, "Q2");
  assert.deepEqual(chatOf(world, "Q2"), ["Q1", "A1", "Q2 (waiting)"]);
  await world.wake(old);
  await world.readAll();
  assert.deepEqual(chatOf(world, "Q2"), ["Q1", "A1", "Q2 (waiting)"]);
  await answer(world, "Elsewhere", "There");
  await answer(world, "Q2", "A2");
  assert.deepEqual(chatOf(world, "Q2"), ["Q1", "A1", "Q2", "A2"]);
});

function writeAsAnOldPage(world, change) {
  const [stored] = world.chats();
  world.storage.setItem("arty.conversations", JSON.stringify([{ ...stored, ...change(stored.messages) }]));
}

inTheRoom("a message that waits for its next try is neither answered nor doubted by what an old page writes", async (world, passTime) => {
  const page = await world.open("new");
  world.nextStart = "busy";
  await world.say(page, "Q1");
  await world.readAll();
  const writings = [
    (messages) => ({ messages: [...messages, { role: "assistant", content: "Another answer", failed: false, tools: [], phone: null, sent: 5 }] }),
    (messages) => ({ messages: [...messages, { role: "assistant", content: "An error", failed: true, tools: [], phone: null, sent: 5 }] }),
    ([{ risky, ...message }]) => ({ messages: [{ ...message, delivery: "unsure", retryAt: null }] }),
  ];
  for (const write of writings) {
    writeAsAnOldPage(world, write);
    await world.act(page, "hears of it", () => page.view.hearOtherTab({ key: "arty.conversations" }));
    assert.deepEqual(shown(world), ["Q1 (waiting)"]);
    world.pages = [];
    writeAsAnOldPage(world, write);
  }
  passTime();
  await world.open("new");
  await world.readAll();
  await answer(world, "Q1", "A1");
  assert.deepEqual(shown(world), ["Q1", "A1"]);
  assert.equal(world.brain.runs.length, 1);
});

inTheRoom("what a page hears of an earlier try changes nothing while the next one is on its way", async (world) => {
  const first = await world.open("new");
  await world.say(first, "Q1");
  await world.readAll();
  const second = await world.open("new");
  await world.readAll();
  world.fallAsleep(second);
  world.restart();
  await world.readAll();
  world.nextStart = "busy";
  await world.pressRetry(first);
  world.fallAsleep(first);
  await world.wake(second);
  await world.readAll();
  assert.deepEqual(shown(world), ["Q1 (sending)"]);
});

inTheRoom("an old page that asks again isn't given its error back before the brain took the question", async (world) => {
  const page = await world.open("new");
  const old = await world.open("old");
  await world.say(page, "Q1");
  await world.readAll();
  await fail(world, "Q1");
  await world.act(old, "opens the chat", () => old.view.open(world.chats()[0].id));
  await world.pressRetry(old);
  await world.hear(page);
  assert.deepEqual(shown(world), ["Q1 (sending)"]);
});

inTheRoom("a question an old page asked again before it was closed says that it may not have sent", async (world) => {
  const old = await world.open("old");
  await world.say(old, "Q1");
  await world.readAll();
  await fail(world, "Q1");
  await world.pressRetry(old);
  world.pages = [];
  await world.open("new");
  assert.deepEqual(shown(world), ["Q1 (unsure)"]);
});

inTheRoom("nothing goes out over a question that is on its way when an old page wrote other words under it", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await answerAfterAll(world, "Q1", "A1");
  const other = await world.open("new");
  await world.say(page, "Q2");
  writeAsAnOldPage(world, (messages) => ({ messages: [...messages.slice(0, -1), { ...messages.at(-1), delivery: undefined }, { ...messages[1], job: undefined, content: "Other words" }] }));
  await world.act(page, "hears of it", () => page.view.hearOtherTab({ key: "arty.conversations" }));
  await world.hear(other);
  await world.say(other, "Q3");
  await world.letTimersRun(other);
  assert.equal(other.view.store.waitingMessages().length, 1);
  assert.deepEqual(shown(world), ["Q1", "A1", "Q2 (sending)", "Other words"]);
  assert.deepEqual(world.brain.runs.map(({ words }) => words), ["Q1", "Q2"]);
  page.view.store.dropWaiting(page.view.store.waitingMessages()[0].id);
  world.pages = [];
  await world.open("new");
  assert.deepEqual(shown(world), ["Q1", "A1", "Q2", "Other words"]);
});

inTheRoom("a line of the live camera that an old page writes under an open question goes above it", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await world.readAll();
  const old = await world.open("old");
  await world.act(old, "hears the camera", () => old.view.keepLiveLine("Seen", old.view.current.id));
  await world.readAll();
  assert.deepEqual(shown(world), ["Seen", "Q1"]);
  await answer(world, "Q1", "A1");
  assert.deepEqual(shown(world), ["Seen", "Q1", "A1"]);
});

async function askedAgainAfterARestart(world) {
  const first = await world.open("new");
  await world.say(first, "Q1");
  await world.readAll();
  const second = await world.open("new");
  await world.readAll();
  world.fallAsleep(second);
  world.restart();
  await world.readAll();
  assert.deepEqual(shown(world), ["Q1 (unsure)"]);
  await world.pressRetry(first);
  await world.readAll();
  return { first, second };
}

inTheRoom("a page that wakes after a restart leaves a question alone that another page is asking again", async (world) => {
  const { first, second } = await askedAgainAfterARestart(world);
  await world.wake(second);
  await world.readAll();
  assert.deepEqual(shown(world), ["Q1"]);
  await world.close(first);
  await world.open("new");
  await answer(world, "Q1", "A1");
  assert.deepEqual(shown(world), ["Q1", "A1"]);
});

inTheRoom("a page that wakes after a restart fetches the answer when the page that asked again is gone", async (world) => {
  const { first, second } = await askedAgainAfterARestart(world);
  await world.close(first);
  await world.wake(second);
  await world.readAll();
  await answer(world, "Q1", "A1");
  assert.deepEqual(shown(world), ["Q1", "A1"]);
});

for (const isClosed of [false, true]) {
  inTheRoom(`an error isn't saved again above the answer to what an old page asked again${isClosed ? ", also when that page closes" : ""}`, async (world) => {
    const page = await world.open("new");
    await world.say(page, "Q1");
    await world.readAll();
    const old = await world.open("old");
    world.fallAsleep(page);
    await fail(world, "Q1");
    await world.pressRetry(old);
    await world.hear(old);
    await world.wake(page);
    await world.readAll();
    assert.deepEqual(shown(world), ["Q1"]);
    if (isClosed) await world.close(old);
    await answer(world, "Q1", "A1");
    assert.deepEqual(shown(world), ["Q1", "A1"]);
  });
}

inTheRoom("a page that is loaded again fetches the answer an old page wrote over before it asked the next question", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await world.readAll();
  const old = await world.open("old");
  world.fallAsleep(old);
  await answer(world, "Q1", "A1");
  await world.say(page, "Q2");
  await world.readAll();
  world.fallAsleep(page);
  await world.wake(old);
  await world.hear(old);
  assert.deepEqual(shown(world), ["Q1", "A1", "Q2", "A1"]);
  await world.say(old, "Q3");
  await world.hear(old);
  world.finish(jobOf(world, "Q2"), false, "A2");
  world.finish(jobOf(world, "Q3"), false, "A3");
  world.pages = [];
  await world.open("new");
  await world.readAll();
  assert.deepEqual(shown(world), ["Q1", "A1", "Q2", "A2", "Q3", "A3"]);
});

inTheRoom("a page fetches the answer another page left behind in a chat it doesn't show", async (world, passTime) => {
  const page = await world.open("new");
  const other = await world.open("new");
  await world.say(page, "Q1");
  await world.readAll();
  await world.close(page);
  await world.letTimersRun(other);
  assert.equal(other.mail.length, 0);
  passTime();
  await world.letTimersRun(other);
  assert.equal(other.view.turn, null);
  await answer(world, "Q1", "A1");
  assert.deepEqual(shown(world), ["Q1", "A1"]);
});

inTheRoom("both chats that are being answered are fetched by the page that is loaded next", async (world) => {
  const first = await world.open("new");
  const second = await world.open("new");
  await world.say(first, "Q1");
  await world.say(second, "Q2");
  await world.readAll();
  world.pages = [];
  await world.open("new");
  await answer(world, "Q1", "A1");
  await answer(world, "Q2", "A2");
  assert.deepEqual(chatOf(world, "Q1"), ["Q1", "A1"]);
  assert.deepEqual(chatOf(world, "Q2"), ["Q2", "A2"]);
});

inTheRoom("a question that may not have sent isn't sent by itself when an old page takes its own failure for it", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await world.readAll();
  const old = await world.open("old");
  world.restart();
  await world.readAll();
  const stored = world.chats();
  stored[0].messages[0] = { ...stored[0].messages[0], delivery: "waiting", attempts: 1, retryAt: 0, risky: false };
  await world.act(old, "writes", () => old.view.store.writeAll(stored));
  await world.readAll();
  await world.letTimersRun(page);
  assert.deepEqual(shown(world), ["Q1 (unsure)"]);
  assert.equal(world.brain.runs.length, 1);
});

inTheRoom("a deleted message stays deleted when an old page writes its old view", async (world) => {
  const page = await world.open("new");
  world.nextStart = "lost";
  await world.say(page, "Q1");
  await world.readAll();
  const old = await world.open("old");
  await world.pressDelete(page);
  await world.act(old, "picks a model", () => old.view.chooseModel("other"));
  await world.readAll();
  assert.deepEqual(shown(world), []);
});

async function erasedWhileAsked(world, taken) {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await answerAfterAll(world, "Q1", "A1");
  const before = world.storage.getItem("arty.conversations");
  await world.say(page, "Q2");
  if (taken) await world.hear(page);
  world.storage.setItem("arty.conversations", before);
  return page;
}

async function answerAfterAll(world, words, text) {
  await world.readAll();
  await answer(world, words, text);
}

inTheRoom("a question that was erased after the brain took it comes back with its job", async (world) => {
  const page = await erasedWhileAsked(world, true);
  await world.act(page, "hears of it", () => page.view.hearOtherTab({ key: "arty.conversations" }));
  assert.deepEqual(shown(world), ["Q1", "A1", "Q2"]);
  assert.equal(world.chats()[0].pendingJobId, jobOf(world, "Q2").id);
  world.pages = [];
  await world.open("new");
  await answer(world, "Q2", "A2");
  assert.deepEqual(shown(world), ["Q1", "A1", "Q2", "A2"]);
});

inTheRoom("an erased question whose job is still known goes to the end, under the last answer", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await answerAfterAll(world, "Q1", "A1");
  await world.say(page, "Q2");
  await world.readAll();
  const [stored] = world.chats();
  await world.act(page, "hears of it", () => {
    world.storage.setItem("arty.conversations", JSON.stringify([{ ...stored, messages: stored.messages.slice(0, 1) }]));
    page.view.hearOtherTab({ key: "arty.conversations" });
  });
  assert.deepEqual(shown(world), ["Q1", "A1", "Q2"]);
});

inTheRoom("a question that is in another branch isn't put into the one that is shown", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await answerAfterAll(world, "Q1", "A1");
  await world.act(page, "fixes the question", () => page.view.fixTurn(0, "Better"));
  await world.readAll();
  const [stored] = world.chats();
  const { branches: [first], messages } = stored;
  const switched = { ...stored, branchId: first.id, branchCreated: first.created, messages: first.messages, branches: [{ id: stored.branchId, created: stored.branchCreated, messages }], pendingJobId: null };
  world.storage.setItem("arty.conversations", JSON.stringify([switched]));
  await world.act(page, "hears of it", () => page.view.hearOtherTab({ key: "arty.conversations" }));
  await answer(world, "Better", "Best");
  const [kept] = world.chats();
  assert.deepEqual(kept.messages.map(({ content }) => content), ["Q1", "A1"]);
  assert.deepEqual(kept.branches[0].messages.map(({ content }) => content), ["Better", "Best"]);
});

inTheRoom("an old view from before a question was fixed doesn't take the fixed one away", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await answerAfterAll(world, "Q1", "A1");
  const old = await world.open("old");
  await world.act(page, "fixes the question", () => page.view.fixTurn(0, "Better"));
  await answerAfterAll(world, "Better", "Best");
  await world.act(old, "picks a model", () => old.view.chooseModel("other"));
  await world.readAll();
  const [{ messages, branches }] = world.chats();
  assert.deepEqual([messages, ...branches.map((branch) => branch.messages)].map((said) => said.map(({ content }) => content)), [["Q1", "A1"], ["Better", "Best"]]);
});

inTheRoom("the words of an old page stay when only an answer of unknown origin says the same", async (world) => {
  const old = await world.open("old");
  await world.say(old, "Q1");
  await world.readAll();
  await answer(world, "Q1", "Yes.");
  const page = await world.open("new");
  await world.say(page, "Q2");
  await world.readAll();
  const [stored] = world.chats();
  const { delivery, ...asked } = stored.messages.at(-1);
  const heard = { ...stored.messages[1], sent: 5 };
  world.storage.setItem("arty.conversations", JSON.stringify([{ ...stored, messages: [...stored.messages.slice(0, -1), asked, heard], pendingJobId: null }]));
  await world.act(page, "hears of it", () => page.view.hearOtherTab({ key: "arty.conversations" }));
  assert.deepEqual(shown(world), ["Q1", "Yes.", "Q2", "Yes."]);
  world.restart();
  await world.readAll();
  assert.deepEqual(shown(world), ["Q1", "Yes.", "Q2", "Yes."]);
});

inTheRoom("a retry is a new try, so nobody takes the job of the one before for its own", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await world.readAll();
  await fail(world, "Q1");
  await world.pressRetry(page);
  const [question] = world.chats()[0].messages;
  assert.deepEqual([question.job, question.tries, question.delivery], [null, 2, "sending"]);
  await world.hear(page);
  await answer(world, "Q1", "A1");
  await world.act(page, "fixes the question", () => page.view.fixTurn(0, "Better"));
  const [fixed] = world.chats()[0].messages;
  assert.deepEqual([fixed.job, fixed.tries, fixed.delivery], [null, 1, "sending"]);
  world.pages = [];
  await world.open("new");
  await world.readAll();
  assert.deepEqual(shown(world), ["Better (unsure)"]);
});

inTheRoom("nothing else goes out while an answer has no room to be saved", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await answerAfterAll(world, "Q1", "A1");
  const quiet = page.view.current.id;
  await world.act(page, "begins a chat", () => page.view.newChat());
  await world.say(page, "Q2");
  await world.readAll();
  const after = page.view.store.get(quiet).messages[0].sent;
  page.view.store.keepWaiting({ id: "left", tab: page.view.tab, chat: quiet, after, content: "Left", attachments: [], written: 1, seen: Date.now() });
  world.storage.room = world.storage.used + 600;
  world.finish(jobOf(world, "Q2"), false, "long ".repeat(400));
  await world.readAll();
  assert.equal(page.view.store.waitingMessages().length, 1);
  assert.equal(world.chats().find(({ id }) => id === quiet).messages.length, 2);
  world.makeRoom();
  await world.act(page, "comes back", () => page.view.catchUp());
  await world.readAll();
  assert.equal(page.view.store.waitingMessages().length, 0);
  assert.equal(world.brain.runs.at(-1).words, "Left");
});

inTheRoom("a chat with nothing new is neither changed nor written by reading it", async (world) => {
  const page = await world.open("new");
  const messages = [{ role: "user", content: "Hi" }, { role: "assistant", content: "Hello" }, { role: "assistant", content: "And more" }, { role: "user", content: "Hi" }, { role: "assistant", content: "Again" }];
  const text = JSON.stringify([{ id: "past", title: "Past", model: "Arty", messages, updated: 1 }]);
  world.storage.setItem("arty.conversations", text);
  await world.act(page, "comes back", () => page.view.catchUp());
  assert.equal(world.storage.getItem("arty.conversations"), text);
});

inTheRoom("the job of a question an old page asks again isn't taken for the one it deleted and that came back", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await world.readAll();
  await fail(world, "Q1");
  const old = await world.open("old");
  await world.act(old, "opens the chat", () => old.view.open(world.chats()[0].id));
  await world.pressRetry(old);
  const [stored] = world.chats();
  const held = { role: "user", id: "q2", content: "Q2", attachments: [], sent: 7, turnId: "q2", delivery: "unsure", retryAt: null, tries: 1, written: { turnId: "q2", delivery: "unsure" } };
  world.storage.setItem("arty.conversations", JSON.stringify([{ ...stored, messages: [...stored.messages, held] }]));
  await world.hear(page);
  assert.deepEqual(shown(world), ["Q1 (sending)", "Q2 (unsure)"]);
  await world.hear(old);
  await world.hear(page);
  assert.deepEqual(shown(world), ["Q1", "Q2 (unsure)"]);
  await answer(world, "Q1", "A1");
  assert.deepEqual(shown(world), ["Q1", "A1", "Q2 (unsure)"]);
});

inTheRoom("an error an old page writes a second time isn't taken for the reply to the next question", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await world.readAll();
  world.fallAsleep(page);
  const [stored] = world.chats();
  const error = { role: "assistant", content: "An error", failed: true, tools: [], phone: null, sent: 5 };
  const next = { role: "user", content: "Q2", attachments: [], sent: 7, turnId: "q2", tries: 1, written: { turnId: "q2", delivery: "sending" } };
  world.storage.setItem("arty.conversations", JSON.stringify([{ ...stored, messages: [...stored.messages, error, next, error], pendingJobId: null }]));
  await world.open("new");
  assert.deepEqual(shown(world), ["Q1", "An error", "Q2 (unsure)"]);
});

const HEARD = { key: "arty.conversations" };
const ENDLESS_DAYS = 400 * 24 * 60 * 60 * 1000;
const unsent = (world) => Object.keys(world.storage).filter((key) => key.startsWith("arty.waiting."));

async function waitingInBoth(world, start = "busy") {
  const [page, slept, old, other] = [await world.open("new"), await world.open("new"), await world.open("old"), await world.open("old")];
  world.fallAsleep(slept);
  world.nextStart = start;
  await world.say(page, "Q1");
  await world.readAll();
  for (const view of [old, other]) {
    await world.act(view, "opens the chat", () => view.view.open(world.chats()[0].id));
    world.fallAsleep(view);
  }
  assert.deepEqual(shown(world), [start === "busy" ? "Q1 (waiting)" : "Q1 (unsure)"]);
  return { page, slept, old, other };
}

inTheRoom("a waiting message deleted in an old page is kept as not sent and goes out only when it is pressed", async (world, passTime) => {
  const { page, old, other } = await waitingInBoth(world);
  const stale = world.storage.getItem("arty.conversations");
  await world.pressDelete(old);
  await world.hear(page);
  assert.deepEqual(shown(world), ["Q1 (unsure)"]);
  await world.act(other, "writes its old view", () => world.storage.setItem("arty.conversations", stale));
  await world.hear(page);
  assert.deepEqual(shown(world), ["Q1 (unsure)"]);
  passTime();
  await world.letTimersRun(page);
  world.pages = [];
  const next = await world.open("new");
  assert.deepEqual(shown(world), ["Q1 (unsure)"]);
  assert.equal(world.brain.runs.length, 0);
  await world.pressRetry(next);
  await world.readAll();
  await answer(world, "Q1", "A1");
  assert.deepEqual(shown(world), ["Q1", "A1"]);
});

inTheRoom("a message deleted in an old page while it was on its way isn't tried again by itself", async (world, passTime) => {
  const { page, old } = await waitingInBoth(world);
  passTime();
  world.nextStart = "busy";
  await world.act(page, "runs its timers", () => page.view.flushOutbox(false));
  assert.deepEqual(shown(world), ["Q1 (sending)"]);
  await world.pressDelete(old);
  await world.hear(page);
  assert.deepEqual(shown(world), ["Q1 (unsure)"]);
  passTime();
  await world.letTimersRun(page);
  assert.equal(world.brain.runs.length, 0);
});

inTheRoom("a message deleted in an old page isn't sent when the page that asked learns that it never arrived", async (world, passTime) => {
  const page = await world.open("new");
  const other = await world.open("new");
  world.nextStart = "neverSent";
  await world.say(page, "Q1");
  await world.hear(other);
  world.fallAsleep(page);
  const old = await world.open("old");
  await world.hear(other);
  await world.pressDelete(old);
  await world.hear(other);
  await world.wake(page);
  await world.readAll();
  assert.deepEqual(shown(world), ["Q1 (unsure)"]);
  passTime();
  await world.letTimersRun(page);
  assert.equal(world.brain.runs.length, 0);
});

inTheRoom("a waiting message that never had room in the storage still goes out by itself", async (world, passTime) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await answerAfterAll(world, "Q1", "A1");
  const before = world.storage.getItem("arty.conversations");
  const { current, store } = page.view;
  store.remember({ ...current, messages: [...current.messages, page.view.waitingMessage({ content: "Q2", attachments: [] })] });
  await world.act(page, "hears of it", () => {
    world.storage.setItem("arty.conversations", before.replace("A1", "A2"));
    page.view.hearOtherTab(HEARD);
  });
  assert.deepEqual(shown(world), ["Q1", "A2", "Q2 (waiting)"]);
  passTime();
  await world.letTimersRun(page);
  assert.equal(world.brain.runs.at(-1).words, "Q2");
});

inTheRoom("a chat deleted in an old page sends nothing when another old page brings it back", async (world, passTime) => {
  const { page, old, other } = await waitingInBoth(world);
  await world.deleteChat(old);
  await world.hear(page);
  assert.deepEqual(world.chats(), []);
  await world.act(other, "picks a model", () => other.view.store.save(other.view.current));
  await world.hear(page);
  assert.deepEqual(shown(world), ["Q1 (unsure)"]);
  passTime();
  await world.letTimersRun(page);
  assert.equal(world.brain.runs.length, 0);
});

inTheRoom("words in line for a chat that an old page deleted don't go out by themselves when it comes back", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await world.readAll();
  await world.say(page, "Q2");
  const old = await world.open("old");
  const other = await world.open("old");
  await world.deleteChat(old);
  await world.tellTheNewPages();
  await world.act(other, "picks a model", () => other.view.store.save(other.view.current));
  await answerAfterAll(world, "Q1", "A1");
  await world.letTimersRun(page);
  assert.equal(unsent(world).length, 1);
  assert.deepEqual(world.brain.runs.map(({ words }) => words), ["Q1"]);
});

for (const isWoken of [true, false]) {
  inTheRoom(`a message a new page deleted stays deleted in ${isWoken ? "a page that slept" : "a page opened later"} when an old page writes it again`, async (world, passTime) => {
    const { page, slept, old } = await waitingInBoth(world);
    const stale = world.storage.getItem("arty.conversations");
    await world.pressDelete(page);
    await world.close(page);
    if (!isWoken) world.pages = [];
    await world.act(old, "writes its old view", () => world.storage.setItem("arty.conversations", stale));
    passTime();
    if (isWoken) await world.wake(slept, true);
    else await world.open("new");
    await world.readAll();
    assert.deepEqual(shown(world), []);
    assert.equal(world.brain.runs.length, 0);
  });
}

inTheRoom("a chat a new page deleted stays deleted in a page opened later when an old page writes it again", async (world) => {
  const { page, old } = await waitingInBoth(world);
  await world.deleteChat(page);
  world.pages = [];
  await world.act(old, "picks a model", () => old.view.chooseModel("other"));
  assert.equal(world.chats().length, 1);
  await world.open("new");
  await world.readAll();
  assert.deepEqual(world.chats(), []);
  assert.equal(world.brain.runs.length, 0);
});

inTheRoom("the mark of a deletion holds ids and times only, and goes when everything is forgotten", async (world) => {
  const { page } = await waitingInBoth(world);
  const [{ id, messages: [question] }] = world.chats();
  await world.pressDelete(page);
  await world.say(page, "Q2");
  await world.deleteChat(page);
  const marks = JSON.parse(world.storage.getItem("arty.deleted"));
  assert.deepEqual(Object.keys(marks).sort(), [id, question.id].sort());
  assert.ok(Object.values(marks).every(Number.isFinite));
  forgetEverything(world.storage);
  await world.act(page, "comes back", () => page.view.catchUp());
  assert.equal(world.storage.getItem("arty.deleted"), null);
});

inTheRoom("a message without an id or a time leaves no mark, as only its words would be left to name it", async (world) => {
  const store = new ConversationStore(world.storage);
  store.save({ ...store.create(), messages: [{ role: "user", content: "Private words", delivery: "waiting" }] });
  store.dropHeldMessages();
  assert.doesNotMatch(JSON.stringify(world.storage), /Private words/);
});

inTheRoom("the mark of a deletion is dropped after a long time", async (world, passTime) => {
  const { page } = await waitingInBoth(world);
  await world.pressDelete(page);
  passTime(ENDLESS_DAYS);
  await world.act(page, "comes back", () => page.view.catchUp());
  assert.equal(world.storage.getItem("arty.deleted"), "{}");
});

inTheRoom("a new mark is written also when an old one runs out at the same moment", async (world, passTime) => {
  const { page } = await waitingInBoth(world);
  await world.act(page, "marks another", () => page.view.store.markDeleted(["earlier"]));
  passTime(ENDLESS_DAYS);
  const [{ messages: [question] }] = world.chats();
  await world.pressDelete(page);
  assert.deepEqual(Object.keys(JSON.parse(world.storage.getItem("arty.deleted"))), [question.id]);
});

inTheRoom("a chat whose only message another page deleted stays the chat that is shown", async (world) => {
  const { page, slept: other } = await waitingInBoth(world);
  const [{ id, title }] = world.chats();
  await world.act(other, "opens the chat", () => other.view.open(id));
  await world.pressDelete(page);
  await world.wake(other);
  await world.hear(other);
  assert.deepEqual([other.view.current.id, other.view.current.title, other.view.current.messages], [id, title, []]);
});

for (const [kind, end] of [["that may not have sent", { delivery: "unsure", retryAt: null }], ["that got an error", {}]]) {
  inTheRoom(`a message from before tries were counted ${kind} is on its way as soon as Retry is pressed`, async (world) => {
    const question = { role: "user", content: "Q1", attachments: [], sent: Date.now(), ...end };
    const error = { role: "assistant", content: "An error", failed: true, tools: [], sent: Date.now() };
    world.storage.setItem("arty.conversations", JSON.stringify([{ id: "first", title: "Q1", model: "Arty", updated: Date.now(), messages: end.delivery ? [question] : [question, error] }]));
    const page = await world.open("new");
    await world.act(page, "opens the chat", () => page.view.open("first"));
    await world.pressRetry(page);
    assert.deepEqual(shown(world), ["Q1 (sending)"]);
    await world.readAll();
    await answer(world, "Q1", "A1");
    assert.deepEqual(shown(world), ["Q1", "A1"]);
  });
}

inTheRoom("a full storage drops the marks to save a message, and the page that deleted still knows", async (world) => {
  const { page, old } = await waitingInBoth(world);
  const stale = world.storage.getItem("arty.conversations");
  await world.pressDelete(page);
  assert.notEqual(world.storage.getItem("arty.deleted"), null);
  const longer = "x".repeat(world.storage.getItem("arty.deleted").length);
  world.fill();
  await world.act(page, "saves more", () => { page.view.current = page.view.store.save({ ...page.view.current, title: `Q1${longer}` }); });
  assert.equal(world.storage.getItem("arty.deleted"), null);
  assert.equal(world.chats()[0].title, `Q1${longer}`);
  world.makeRoom();
  await world.act(old, "writes its old view", () => world.storage.setItem("arty.conversations", stale));
  await world.hear(page);
  assert.deepEqual(shown(world), []);
  assert.notEqual(world.storage.getItem("arty.deleted"), null);
});

inTheRoom("a deletion holds when the storage was full at that moment", async (world) => {
  const { page, old } = await waitingInBoth(world);
  const stale = world.storage.getItem("arty.conversations");
  world.fill();
  await world.pressDelete(page);
  world.makeRoom();
  world.pages = [];
  await world.act(old, "writes its old view", () => world.storage.setItem("arty.conversations", stale));
  await world.open("new");
  assert.deepEqual(shown(world), []);
});

inTheRoom("an answer that comes for a deleted question isn't saved", async (world) => {
  const { page, slept: other, old } = await waitingInBoth(world, "lost");
  await world.wake(other);
  await world.wake(old);
  await world.pressRetry(old);
  await world.readAll();
  assert.deepEqual(shown(world), ["Q1"]);
  await world.act(page, "deletes it", () => page.view.store.deleteHeld({ ...page.view.current, messages: page.view.current.messages.map((message) => ({ ...message, delivery: "unsure" })) }));
  await world.close(old);
  await answer(world, "Q1", "A1");
  assert.deepEqual(shown(world), []);
  assert.equal(world.chats()[0].pendingJobId ?? null, null);
  assert.equal(other.view.turn, null);
});

inTheRoom("a line of the live camera under a deleted message stays, once", async (world) => {
  const { page, old } = await waitingInBoth(world);
  const stale = world.chats();
  stale[0].messages.push({ role: "assistant", content: "Seen", sent: 5, noRating: true });
  for (const write of [1, 2]) {
    await world.act(old, `writes ${write}`, () => world.storage.setItem("arty.conversations", JSON.stringify(stale)));
    if (write === 1) await world.pressDelete(page);
    await world.hear(page);
    assert.deepEqual(shown(world), ["Seen"]);
  }
});

inTheRoom("what was dropped because the address changed isn't brought back by an open page", async (world) => {
  const { page, old } = await waitingInBoth(world);
  world.fallAsleep(page);
  await world.act(old, "drops what is held", () => new ConversationStore(world.storage).dropHeldMessages());
  await world.wake(page, true);
  assert.deepEqual(shown(world), []);
});

for (const kind of ["old", "new"]) {
  inTheRoom(`a message that came back waits and goes out like any other once it is sent again in ${kind === "old" ? "an old" : "a new"} page`, async (world, passTime) => {
    const { page, old } = await waitingInBoth(world);
    await world.pressDelete(old);
    await world.hear(page);
    await world.wake(old);
    await world.act(old, "opens the chat", () => old.view.open(world.chats()[0].id));
    world.nextStart = "busy";
    await world.pressRetry(kind === "old" ? old : page);
    await world.readAll();
    assert.deepEqual(shown(world), ["Q1 (waiting)"]);
    passTime();
    await world.letTimersRun(page);
    assert.equal(world.brain.runs.length, 1);
  });
}

inTheRoom("a page drops a message as soon as it hears of the mark", async (world) => {
  const { page } = await waitingInBoth(world);
  const [{ messages: [question] }] = world.chats();
  assert.ok(isChatKey("arty.deleted"));
  await world.act(page, "hears of the mark", () => {
    world.storage.setItem("arty.deleted", JSON.stringify({ [question.id]: Date.now() }));
    page.view.hearOtherTab({ key: "arty.deleted" });
  });
  assert.deepEqual(shown(world), []);
});

inTheRoom("an answer for a deleted question isn't settled into the open steps", async (world) => {
  const page = await world.open("new");
  await world.say(page, "Q1");
  await world.readAll();
  page.view.store.markDeleted([world.chats()[0].messages[0].id]);
  const settled = [];
  page.view.settleOpenSteps = (_conversation, index) => settled.push(index);
  await answer(world, "Q1", "A1");
  assert.deepEqual(shown(world), []);
  assert.deepEqual(settled, []);
});

inTheRoom("a waiting message is missed at the first look after it was saved", async (world) => {
  const store = new ConversationStore(world.storage);
  const chat = store.create();
  const question = { role: "user", id: "q1", content: "Q1", sent: 1, turnId: "q1", delivery: "waiting", retryAt: 0, risky: false, attempts: 0, tries: 0, job: null };
  store.save({ ...chat, messages: [question] });
  world.storage.setItem("arty.conversations", JSON.stringify([chat]));
  assert.equal(store.get(chat.id).messages[0].delivery, "unsure");
});

inTheRoom("a message in line finds room in the marks, and the mark of a chat is kept once the chat made room", async (world) => {
  const { page } = await waitingInBoth(world);
  const { store } = page.view;
  await world.pressDelete(page);
  const line = { id: "line", tab: page.view.tab, chat: "none", content: "Q2", attachments: [], written: 1, seen: 1 };
  world.fill();
  world.storage.room += JSON.stringify(line).length;
  store.keepWaiting(line);
  assert.equal(world.storage.getItem("arty.deleted"), null);
  assert.equal(store.waitingMessages("none").length, 1);
  const [{ id }] = world.chats();
  store.dropWaiting("line");
  world.fill();
  store.remove(id);
  assert.ok(id in JSON.parse(world.storage.getItem("arty.deleted")));
});
