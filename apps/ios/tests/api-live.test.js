import assert from "node:assert/strict";
import { test } from "node:test";
import { ArtyApi } from "../js/api.js";
import { deletedFromArty, factsOfferLine, forgottenFactsLine } from "../js/live.js";

function reply(status, body) {
  const text = JSON.stringify(body);
  return { status, type: "basic", text: async () => text, json: async () => JSON.parse(text) };
}

function apiAnswering(...replies) {
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, ...options });
    return replies.shift();
  };
  return { calls, api: new ArtyApi({ apiKey: "app-key", accessId: "", accessSecret: "" }, { fetchImpl, base: "https://arty.example" }) };
}

test("a chat job carries the chat id only when there is one", async () => {
  const { api, calls } = apiAnswering(reply(202, { id: "job1" }), reply(202, { id: "job2" }));
  await api.startChat([{ role: "user", content: "hi" }], "Arty", "chat-1");
  await api.startChat([{ role: "user", content: "hi" }], "Arty");
  assert.equal(JSON.parse(calls[0].body).chat_id, "chat-1");
  assert.equal("chat_id" in JSON.parse(calls[1].body), false);
});

test("held items are listed and one is undone by id", async () => {
  const { api, calls } = apiAnswering(reply(200, { held: [{ id: "h1", state: "counting" }] }), reply(200, { undone: [{ id: "h1" }] }));
  assert.deepEqual(await api.held(), [{ id: "h1", state: "counting" }]);
  await api.undoHeld("h/1");
  assert.equal(calls[0].url, "https://arty.example/v1/held");
  assert.equal(calls[1].url, "https://arty.example/v1/held/h%2F1/undo");
  assert.equal(calls[1].method, "POST");
  assert.equal(calls[1].headers.Authorization, "Bearer app-key");
});

test("the later queue is read and a waiting item cancelled", async () => {
  const { api, calls } = apiAnswering(reply(200, { items: [{ id: 3 }], waiting: 1, jobs: [{ id: 8 }] }), reply(200, { id: 3 }));
  assert.deepEqual(await api.later(), { items: [{ id: 3 }], jobs: [{ id: 8 }] });
  await api.cancelLater(3);
  assert.equal(calls[0].url, "https://arty.example/v1/later");
  assert.equal(calls[1].url, "https://arty.example/v1/later/3");
  assert.equal(calls[1].method, "DELETE");
});

test("a running chat job hands on its own wait object, and a poll reports it", async () => {
  const wait = { delayed: true, reason: "training", estimate: "about 3 minutes" };
  const { api } = apiAnswering(reply(200, { status: "running", wait }), reply(200, { status: "done", answer: "ok", tools_used: [] }));
  const seen = [];
  const result = await api.waitForAnswer("job1", { onWait: (value) => seen.push(value), sleep: async () => {} });
  assert.deepEqual(seen, [wait]);
  assert.equal(result.text, "ok");
});

test("the held check gives up quickly so a slow network cannot freeze the countdown", async () => {
  let signal = null;
  const api = new ArtyApi({ apiKey: "k", accessId: "", accessSecret: "" }, {
    fetchImpl: async (url, options) => { signal = options.signal; return reply(200, { held: [] }); },
  });
  await api.held();
  assert.ok(signal instanceof AbortSignal);
});

test("the memory page and forget-recent use their own routes", async () => {
  const { api, calls } = apiAnswering(reply(200, { facts: [], total: 0, next_offset: null }), reply(200, { removed: 2 }));
  await api.memoryFacts({ offset: 20, limit: 10 });
  await api.forgetRecent(15);
  assert.equal(calls[0].url, "https://arty.example/v1/memory/facts?offset=20&limit=10");
  assert.equal(calls[1].url, "https://arty.example/v1/memory/forget-recent");
  assert.deepEqual(JSON.parse(calls[1].body), { minutes: 15 });
});

test("a rating is sent and removed, and the brain's refusal says so instead of throwing", async () => {
  const { api, calls } = apiAnswering(reply(201, { id: 9 }), reply(200, {}), reply(403, { error: { message: "no ratings from a private chat" } }),
    reply(404, { error: { message: "not in the history" } }), reply(500, { error: { message: "boom" } }));
  assert.deepEqual(await api.rate({ reply: "Dry.", rating: "up" }), { id: 9 });
  await api.removeRating(9);
  assert.equal(calls[0].url, "https://arty.example/v1/ratings");
  assert.equal(calls[1].url, "https://arty.example/v1/ratings/9");
  assert.equal(calls[1].method, "DELETE");
  assert.deepEqual(await api.rate({ reply: "x", rating: "up" }), { refused: true, status: 403 });
  assert.deepEqual(await api.rate({ reply: "x", rating: "up" }), { refused: true, status: 404 });
  await assert.rejects(api.rate({ reply: "x", rating: "up" }), /boom/);
});

test("a chat is deleted from Arty's history by its id, a chat Arty never saved counts as gone, and other errors are thrown", async () => {
  const { api, calls } = apiAnswering(reply(200, { ok: true }), reply(404, { error: { message: "no such conversation" } }),
    reply(409, { error: { message: "Arty is still replying in that chat." } }));
  assert.deepEqual(await api.deleteConversation("chat/1"), { deleted: true, facts: [] });
  assert.equal(calls[0].url, "https://arty.example/v1/conversations/chat%2F1");
  assert.equal(calls[0].method, "DELETE");
  assert.deepEqual(await api.deleteConversation("chat-2"), { deleted: false, facts: [] });
  await assert.rejects(api.deleteConversation("chat-3"), /still replying/);
});

test("the chat list deletes locally after Arty's 200 or 404 and keeps the chat with the message after a 409 or a lost connection", async () => {
  const shown = [];
  const lostConnection = () => { throw new TypeError("offline"); };
  const withReplies = (...replies) => apiAnswering(...replies).api;
  assert.deepEqual(await deletedFromArty(withReplies(reply(200, { ok: true })), "chat-1", (text) => shown.push(text)), { deleted: true, facts: [] });
  assert.deepEqual(await deletedFromArty(withReplies(reply(404, { error: { message: "no such conversation" } })), "chat-1", (text) => shown.push(text)),
    { deleted: true, facts: [] });
  assert.deepEqual(shown, []);
  assert.deepEqual(await deletedFromArty(withReplies(reply(409, { error: { message: "Arty is still replying in that chat." } })), "chat-1", (text) => shown.push(text)),
    { deleted: false, facts: [] });
  assert.deepEqual(shown, ["Arty is still replying in that chat."]);
  const offline = new ArtyApi({ apiKey: "app-key", accessId: "", accessSecret: "" }, { fetchImpl: lostConnection, base: "https://arty.example" });
  assert.deepEqual(await deletedFromArty(offline, "chat-1", (text) => shown.push(text)), { deleted: false, facts: [] });
  assert.match(shown[1], /Can't reach Arty/);
  assert.deepEqual(await deletedFromArty(offline, "not a plain id!", (text) => shown.push(text)), { deleted: true, facts: [] });
  assert.equal(shown.length, 2);
});

test("the facts Arty learned from a deleted chat are offered, and Forget these sends only them", async () => {
  const facts = [{ entity: "Robin", fact: "Has a bike" }];
  const { api, calls } = apiAnswering(reply(200, { ok: true, facts_learned: facts }), reply(200, { removed: 1 }), reply(200, { removed: 2 }));
  assert.deepEqual(await deletedFromArty(api, "chat-1", () => {}), { deleted: true, facts });
  assert.deepEqual(factsOfferLine(facts), ["Robin: Has a bike"]);
  assert.deepEqual(await api.forgetLearnedFacts(facts), { removed: 1 });
  assert.equal(calls[1].url, "https://arty.example/v1/memory/forget-learned");
  assert.equal(calls[1].method, "POST");
  assert.deepEqual(JSON.parse(calls[1].body), { facts });
  assert.equal(forgottenFactsLine({ removed: 1 }), "Forgot 1 fact.");
  assert.equal(forgottenFactsLine({ removed: 2 }), "Forgot 2 facts.");
});

test("a lapsed Cloudflare sign-in is an error, not a refusal", async () => {
  const { api } = apiAnswering({ status: 302, type: "opaqueredirect", text: async () => "" });
  await assert.rejects(api.rate({ reply: "x", rating: "up" }), (error) => error.cloudflare === true && /Cloudflare/.test(error.message));
});
