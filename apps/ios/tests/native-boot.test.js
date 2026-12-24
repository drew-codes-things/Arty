import assert from "node:assert/strict";
import { after, test } from "node:test";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.dataset = {};
    this.textContent = "";
    this.hidden = true;
    this.value = "";
    this.style = { setProperty() {} };
    this.classList = { add() {}, remove() {} };
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = []; this.append(...children); }
  prepend() {}
  remove() {}
  querySelector() { return null; }
  querySelectorAll() { return []; }
}

const everyone = (element) => element.children.filter((child) => typeof child !== "string").flatMap((child) => [child, ...everyone(child)]);
const texts = (element) => element.children.flatMap((child) => (typeof child === "string" ? [child] : texts(child)));
const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

const elements = new Map();
const stored = new Map([["arty.conversations", JSON.stringify([{ id: "c1", title: "Saved chat", model: "Arty", updated: 1000, messages: [{ role: "user", content: "Kept words" }, { role: "user", content: "For the old server", delivery: "waiting", sent: Date.now(), risky: false }] }])],
  ["arty.preferences", JSON.stringify({ lastChat: "c1", quietCategories: ["email"] })]]);
const posted = [];
const fetched = [];
const byId = (id) => {
  if (!elements.has(id)) elements.set(id, new FakeElement(id));
  return elements.get(id);
};
const moreTab = Object.assign(new FakeElement("button"), { dataset: { view: "more" } });
const page = new FakeElement("document");
Object.assign(page, { createElement: (tag) => new FakeElement(tag), getElementById: byId, querySelectorAll: (selector) => (selector === ".tab" ? [moreTab] : []), hidden: false, visibilityState: "visible" });
const refusals = {};
const answers = { probe: { reason: "unreachable" }, inbox: { items: [] } };
Object.assign(globalThis, {
  Node: FakeElement, document: page, window: globalThis, requestAnimationFrame: () => {},
  localStorage: { getItem: (key) => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, value), removeItem: (key) => stored.delete(key) },
  location: { protocol: "arty-app:", search: "", href: "arty-app://app/index.html" },
  webkit: { messageHandlers: { arty: { postMessage: async (message) => {
    posted.push(message);
    if (message.kind === "request") queueMicrotask(() => globalThis.artyNative.receive({ kind: "failed", id: message.id, reason: "unreachable", neverSent: true, message: "off" }));
    if (refusals[message.kind]) throw new Error(refusals[message.kind]);
    return answers[message.kind];
  } } } },
  artyAddressChanged: true,
  fetch: async (address) => { fetched.push(address); throw new Error("the page must not fetch by itself"); },
});
Object.defineProperty(globalThis, "navigator", { value: { onLine: true }, configurable: true });

after(() => setImmediate(() => process.exit()));

test("in the app the page starts without setup, shows its saved chats and says Arty can't be reached", async () => {
  await import("../js/app.js");
  await settle();
  assert.equal(byId("shell").hidden, false);
  assert.equal(byId("setup").children.length, 0);
  assert.equal(byId("title").textContent, "Saved chat");
  assert.match(texts(byId("connection-notice")).join(" "), /Can't reach Arty/);
  assert.equal(byId("connection-notice").hidden, false);
  assert.deepEqual(fetched, []);
  assert.doesNotMatch(stored.get("arty.conversations"), /For the old server/);
  assert.match(texts(byId("update-notice")).join(" "), /address changed/);
  assert.equal(byId("update-notice").hidden, false);
  const kinds = new Set(posted.map((message) => message.kind));
  for (const kind of ["probe", "standing", "inbox", "request"]) assert.ok(kinds.has(kind), kind);
  assert.deepEqual(posted.find((message) => message.kind === "standing").quietCategories, ["email"]);
});

test("the native part hears when the page is put away", async () => {
  posted.length = 0;
  page.hidden = true;
  page.listeners.visibilitychange();
  assert.equal(posted.find((message) => message.kind === "standing").hidden, true);
});

test("a recording that stopped by itself is told on whatever page is open", () => {
  globalThis.artyNative.receive({ kind: "lecture", recording: false, saved: [], problem: "The recording stopped by itself." });
  assert.match(texts(byId("update-notice")).join(" "), /stopped by itself/);
  assert.equal(byId("update-notice").hidden, false);
});

test("a refused ArtyBox says why", async () => {
  moreTab.listeners.click();
  const found = everyone(byId("view-more")).find((element) => element.tag === "button" && element.children.includes("ArtyBox"));
  refusals.openArtyBox = "A lecture is being recorded.";
  await found.listeners.click({ currentTarget: found });
  await settle();
  delete refusals.openArtyBox;
  assert.equal(byId("toast").textContent, "A lecture is being recorded.");
});

test("More opens ArtyBox and the server settings through the app, and forgets the key there", async () => {
  moreTab.listeners.click();
  const press = async (label) => {
    posted.length = 0;
    const found = everyone(byId("view-more")).find((element) => element.tag === "button" && element.children.includes(label));
    await found.listeners.click({ currentTarget: found });
    return { found, kinds: posted.map((message) => message.kind).filter((kind) => kind !== "request") };
  };
  assert.deepEqual((await press("ArtyBox")).kinds, ["openArtyBox"]);
  assert.deepEqual((await press("Server settings")).kinds, ["openSettings"]);
  const { found, kinds } = await press("Forget everything on this iPhone");
  assert.deepEqual(kinds, []);
  assert.equal(found.textContent, "Tap again: keys, chats, recordings and settings go");
  await found.listeners.click();
  assert.deepEqual(posted.at(-1), { kind: "forget", everything: true });
  assert.equal(stored.has("arty.conversations"), false);
});
