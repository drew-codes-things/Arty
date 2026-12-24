import assert from "node:assert/strict";
import { test } from "node:test";
import { all, button, installPage, settle } from "./fake-page.js";
import { renderLater } from "../js/laterpage.js";
import { renderMemory } from "../js/manage.js";
import { ChatView } from "../js/chat.js";
import { ratingRequest, waitNote } from "../js/live.js";

const STILL = { schedule: () => 0, cancel: () => {}, onVisibility: () => {} };

test("the wait note says what the brain says, and offers later only when Arty is busy", () => {
  const words = "Arty is busy training, so replies are slow. A reply would take about 3 minutes.";
  assert.equal(waitNote({ delayed: true, busy: true, words }), `${words} Arty may offer to answer later: say yes and the answer shows up under More > Answer later.`);
  assert.equal(waitNote({ delayed: true, busy: false, words: "Arty is answering another chat first." }), "Arty is answering another chat first.");
  assert.equal(waitNote({ delayed: false, words }), "");
});

test("questions and jobs show the brain's words, and the answer opens on request", async () => {
  const { container } = installPage();
  await renderLater(container, { shares: async () => [], later: async () => ({
    items: [{ id: 1, message: "Why?", status: "waiting", state_words: "Waiting, number 2 in line, starts in 3 minutes", place: 2, answer: null, created: 1 },
      { id: 2, message: "When?", status: "waiting", place: 1, answer: null, created: 1 }],
    jobs: [{ id: 5, title: "Tidy notes", status: "done", state_words: "Done", answer: "**Tidied**", created: 1 }] }) }, STILL);
  assert.match(container.textContent, /number 2 in line, starts in 3 minutes/);
  assert.match(container.textContent, /Tidy notes/);
  const answer = all(container).find((child) => child.tag === "details");
  assert.equal(answer.querySelector("summary").textContent, "Open the answer");
  assert.match(answer.querySelector("div").innerHTML, /<strong>Tidied<\/strong>/);
  assert.ok(button(container, "Answer next: Why?"));
  assert.equal(button(container, "Answer next: When?"), undefined);
});

test("a waiting question moves to the front and a waiting job is cancelled", async () => {
  const { container, toast } = installPage();
  const did = [];
  const api = { shares: async () => [], answerNext: async (id) => did.push(["front", id]), decideTask: async (id, action) => did.push([action, id]),
    later: async () => ({ items: [{ id: 1, message: "Why?", status: "waiting", place: 2, created: 1 }], jobs: [{ id: 5, title: "Tidy", status: "queued", created: 1 }] }) };
  await renderLater(container, api, STILL);
  await button(container, "Answer next: Why?").click();
  assert.equal(toast.textContent, "Moved to the front");
  const cancelJob = all(container).filter((child) => child.tag === "button" && child.textContent === "Cancel").at(-1);
  await cancelJob.click();
  await cancelJob.click();
  assert.deepEqual(did, [["front", 1], ["cancel", 5]]);
});

test("the page keeps asking while a job goes on, and stops when it has ended", async () => {
  const { container } = installPage();
  const pending = [];
  let status = "queued";
  const api = { shares: async () => [], later: async () => ({ items: [], jobs: [{ id: 5, title: "Tidy", status, created: 1 }] }) };
  await renderLater(container, api, { ...STILL, schedule: (work) => pending.push(work), isShowing: () => true });
  for (status of ["running", "waiting"]) {
    assert.equal(pending.length, 1);
    await pending.shift()();
  }
  assert.equal(pending.length, 1);
  status = "done";
  await pending.shift()();
  assert.equal(pending.length, 0);
});

test("an answer that was opened stays open when the page refreshes", async () => {
  const { container } = installPage();
  const api = { shares: async () => [], later: async () => ({ items: [{ id: 71, message: "Why?", status: "done", answer: "Because", created: 1 }], jobs: [] }) };
  await renderLater(container, api, STILL);
  const answer = container.querySelector("details");
  assert.equal("open" in answer.attributes, false);
  answer.open = true;
  answer.listeners.toggle();
  await renderLater(container, api, STILL);
  assert.equal("open" in container.querySelector("details").attributes, true);
});

function memoryApi(changes = {}) {
  return { memory: async () => [{ name: "Robin", entityType: "person", observations: ["Likes tea", "Has a dog"] }],
    memoryFacts: async ({ offset, limit }) => (limit === 200
      ? { facts: [{ entity: "Robin", fact: offset ? "Has a dog" : "Likes tea", came_from: offset ? null : "you said on 18 Dec 2026, sure" }], next_offset: offset ? null : 1 }
      : { facts: [], next_offset: null }), ...changes };
}

test("each fact says where it came from, over every page of facts", async () => {
  const { container } = installPage();
  await renderMemory(container, memoryApi());
  assert.match(container.textContent, /You said on 18 Dec 2026, sure/);
  assert.match(container.textContent, /No record of where this came from/);
  await renderMemory(container, memoryApi({ memoryFacts: async () => { throw new Error("off"); } }));
  assert.match(container.textContent, /Likes tea/);
  assert.doesNotMatch(container.textContent, /No record/);
});

test("forgetting asks once, says what goes, and can be kept", async () => {
  const { container } = installPage();
  const forgotten = [];
  await renderMemory(container, memoryApi({ deleteMemory: async (...what) => { forgotten.push(what); return {}; } }));
  button(container, "Forget: Likes tea").click();
  assert.match(container.textContent, /Forget "Likes tea" about Robin\? .*can't be brought back/);
  assert.equal(document.activeElement.textContent, "Keep it");
  button(container, "Keep it").click();
  assert.doesNotMatch(container.textContent, /can't be brought back/);
  assert.equal(document.activeElement, button(container, "Forget: Likes tea"));
  assert.deepEqual(forgotten, []);
  button(container, "Forget all about Robin").click();
  assert.match(container.textContent, /Forget Robin and all 2 facts/);
  await button(container, "Forget it").click();
  assert.deepEqual(forgotten, [["Robin"]]);
});

test("a rating asks for a reason, keeps the typed words while the chat redraws, and sends them", async () => {
  const { container, toast } = installPage();
  globalThis.requestAnimationFrame = () => {};
  const kept = [];
  const chat = { id: "mine", title: "t", model: "Arty", updated: 1, messages: [{ role: "user", content: "Weather?" }, { role: "assistant", content: "Dry." }] };
  const values = new Map([["arty.conversations", JSON.stringify([chat])]]);
  const storage = { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
  const view = new ChatView({ api: { held: async () => [], models: async () => [], rate: async (rating) => { kept.push(rating); return { id: 9 }; } },
    storage, container, titleElement: container, onConversationsChanged: () => {} });
  view.current = view.store.get("mine");
  view.modelsLoaded = true;
  await view.rateReply(1, "down");
  const box = view.messageList.querySelector("textarea");
  box.value = "Wrong town";
  box.focus();
  view.render();
  assert.equal(view.messageList.querySelector("textarea").value, "Wrong town");
  assert.equal(document.activeElement, box);
  await view.messageList.querySelector("form").listeners.submit({ preventDefault() {} });
  await settle();
  assert.equal(kept.length, 2);
  assert.equal("note" in kept[0], false);
  assert.deepEqual(kept[1], { ...kept[0], note: "Wrong town" });
  assert.equal(view.messageList.querySelector("form"), null);
  assert.equal(toast.textContent, "Thanks, Arty kept your reason");
  assert.equal(view.current.messages[1].rating, "down");
});

test("a rating carries a reason only when there is one", () => {
  const messages = [{ role: "user", content: "Q" }, { role: "assistant", content: "A" }];
  assert.equal("note" in ratingRequest(messages, 1, "up", ""), false);
  assert.equal(ratingRequest(messages, 1, "up", "Clear").note, "Clear");
});
