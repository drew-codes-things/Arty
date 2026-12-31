import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { FakeElement } from "../../authorise/tests/fake_page.js";
import { ConversationStore } from "../../ios/js/conversations.js";
import { endOldWorker, heldNotice, start } from "../moved.js";
import { messagesNotSent } from "../oldchats.js";

const ORIGIN = "https://arty.example";
const OLD_CACHES = ["arty-ios-v1", "arty-ios-v51"];
const OTHER_CACHES = ["artybox-v3", "someone-else"];

function fakeStores() {
  const names = new Set([...OLD_CACHES, ...OTHER_CACHES]);
  return { names, keys: async () => [...names], delete: async (name) => names.delete(name) };
}

function storageWith(entries) {
  const storage = { ...entries };
  const hidden = { getItem: (key) => storage[key] ?? null, setItem: (key, value) => { storage[key] = value; }, removeItem: (key) => { delete storage[key]; } };
  for (const [name, value] of Object.entries(hidden)) Object.defineProperty(storage, name, { value, enumerable: false });
  return storage;
}

async function runWorker({ pages = [], stores = fakeStores() } = {}) {
  const handlers = {};
  const done = [];
  const self = {
    addEventListener: (name, handler) => { handlers[name] = handler; },
    skipWaiting: () => done.push("skipWaiting"),
    registration: { unregister: async () => { done.push("unregister"); return true; } },
    clients: { matchAll: async (wanted) => { assert.equal(wanted.type, "window"); return pages; } },
  };
  vm.runInNewContext(readFileSync(new URL("../sw.js", import.meta.url), "utf8"), { self, caches: stores, console });
  handlers.install({});
  let ending;
  handlers.activate({ waitUntil: (promise) => { ending = promise; } });
  await ending;
  return { handlers, done, stores };
}

test("the old worker takes over at once, unregisters itself and clears only its own caches", async () => {
  const { handlers, done, stores } = await runWorker();
  assert.deepEqual(done, ["skipWaiting", "unregister"]);
  assert.deepEqual([...stores.names], OTHER_CACHES);
  assert.deepEqual(Object.keys(handlers).sort(), ["activate", "install"]);
});

test("an open page of the old app is loaded again, so the person sees what changed", async () => {
  const opened = [];
  const page = { url: `${ORIGIN}/ios/`, navigate: async (url) => { opened.push(url); } };
  const refusing = { url: `${ORIGIN}/ios/#x`, navigate: async () => { throw new Error("not controlled"); } };
  await runWorker({ pages: [page, refusing, { url: `${ORIGIN}/ios/` }] });
  assert.deepEqual(opened, [`${ORIGIN}/ios/`]);
});

test("the page itself ends the old worker too, and leaves the workers of other pages", async () => {
  const ended = [];
  const registration = (scope) => ({ scope, unregister: async () => ended.push(scope) });
  const workers = { getRegistrations: async () => [registration(`${ORIGIN}/ios/`), registration(`${ORIGIN}/artybox/`)] };
  const stores = fakeStores();
  await endOldWorker({ workers, stores, origin: ORIGIN });
  assert.deepEqual(ended, [`${ORIGIN}/ios/`]);
  assert.deepEqual([...stores.names], OTHER_CACHES);
  await endOldWorker({ workers: undefined, stores: undefined, origin: ORIGIN });
});

test("messages that wait on this device are found where the old page kept them", () => {
  const storage = storageWith({ "arty.conversations": JSON.stringify([{ id: "c", updated: 1, branches: [{ messages: [{ id: "4", delivery: "waiting", content: "In a branch" }] }], messages: [
    { id: "1", role: "user", content: "Arrived" }, { id: "2", role: "user", content: "Held", delivery: "waiting" },
    { id: "3", role: "user", content: "Maybe", delivery: "unsure" }, { id: "5", role: "user", content: "", delivery: "sending" }] }]) });
  new ConversationStore(storage).keepWaiting({ id: "6", chat: "c", content: "Typed meanwhile", written: 1 });
  assert.deepEqual(messagesNotSent(storage), ["Held", "Maybe", "(a message with files only)", "In a branch", "Typed meanwhile"]);
  for (const broken of ["{", "null", "{}", "[null]", '[{"messages":[null]}]', '[{"messages":[],"branches":{}}]', '[{"messages":[],"branches":[5]}]']) assert.deepEqual(messagesNotSent(storageWith({ "arty.conversations": broken })), []);
});

function openedPage(storage, search = "") {
  const elements = { chats: new FakeElement("div"), held: new FakeElement("div"), signin: new FakeElement("div") };
  globalThis.document = { getElementById: (id) => elements[id], createElement: (tag) => new FakeElement(tag) };
  start({ storage, location: new URL(`${ORIGIN}/ios/${search}`) });
  return elements;
}

test("waiting messages are shown as plain text with their number, and nothing is deleted", () => {
  const text = JSON.stringify([{ messages: [{ id: "2", content: "<b>Held</b>", delivery: "waiting" }] }]);
  const storage = storageWith({ "arty.conversations": text });
  const { held } = openedPage(storage);
  assert.ok(held.textContent.startsWith(heldNotice(1)));
  assert.deepEqual(held.all("li").map((line) => line.textContent), ["<b>Held</b>"]);
  assert.equal(storage.getItem("arty.conversations"), text);
  assert.match(heldNotice(2), /^2 messages .* were .* them /);
});

test("without waiting messages, or without storage, the page says nothing about them", () => {
  assert.equal(openedPage(storageWith({})).held.textContent, "");
  assert.equal(openedPage(null).held.textContent, "");
});

test("an old approve link leads on to the sign-in page", () => {
  const [link] = openedPage(null, "?authorise=ABCD-EFGH&x=1").signin.all("a");
  assert.equal(link.attributes.href, "/authorise?code=ABCD-EFGH");
  const [odd] = openedPage(null, "?authorise=A%26next%3D1%23x").signin.all("a");
  assert.equal(odd.attributes.href, "/authorise?code=A%26next%3D1%23x");
  assert.equal(openedPage(null).signin.all("a").length, 0);
});
