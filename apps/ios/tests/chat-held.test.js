import assert from "node:assert/strict";
import { test } from "node:test";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.textContent = "";
    this.hidden = false;
    this.parent = null;
    this.className = "";
    this.value = "";
    this.style = { setProperty() {} };
  }
  setAttribute(name, value) {
    this.attributes[name] = value;
    if (name === "hidden") this.hidden = true;
  }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) {
    for (const child of children) if (typeof child !== "string") child.parent = this;
    this.children.push(...children);
  }
  replaceChildren(...children) { this.children = []; this.append(...children); }
  querySelectorAll() { return []; }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this); }
}

function installPage() {
  globalThis.Node = FakeElement;
  globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: () => new FakeElement("div") };
}

function descendants(element) {
  return element.children.filter((child) => typeof child !== "string").flatMap((child) => [child, ...descendants(child)]);
}

function memoryStorage(conversations) {
  const values = new Map([["arty.conversations", JSON.stringify(conversations)]]);
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
}

async function chatWith(conversations) {
  installPage();
  const { ChatView } = await import("../js/chat.js");
  const view = new ChatView({
    api: { held: async () => [], models: async () => [] }, storage: memoryStorage(conversations), container: new FakeElement("section"),
    titleElement: new FakeElement("h1"), onConversationsChanged: () => {},
  });
  return view;
}

const TRAINING = { delayed: true, reason: "training", estimate: "about 3 minutes" };

test("the wait note shows for Arty's own models and never for a remote one", async () => {
  const view = await chatWith([{ id: "mine", model: "Arty", messages: [], updated: 1 }, { id: "far", model: "remote/big", messages: [], updated: 2 },
    { id: "far2", model: "arty/remote/big", messages: [], updated: 3 }]);
  view.turn = { conversationId: "mine" };
  view.noteWait("mine", TRAINING);
  assert.equal(view.waitNote.hidden, false);
  assert.match(view.waitNote.textContent, /Arty is busy training its own model/);
  view.noteWait("far", TRAINING);
  assert.equal(view.waitNote.hidden, true);
  assert.equal(view.waitNote.textContent, "");
  view.noteWait("mine", TRAINING);
  view.noteWait("far2", TRAINING);
  assert.equal(view.waitNote.hidden, true);
});

test("the wait note is ignored when no turn is running", async () => {
  const view = await chatWith([{ id: "mine", model: "Arty", messages: [], updated: 1 }]);
  view.turn = null;
  view.noteWait("mine", TRAINING);
  assert.equal(view.waitNote.hidden, true);
});

test("the Undo bar keeps the same button across countdown ticks and has one live region", async () => {
  const view = await chatWith([]);
  const now = performance.now();
  const hold = (secondsAgo, left) => ({ id: "h1", tool: "email_send", kind: "send", summary: "Email to Robin", state: "counting", seconds_left: left, receivedAt: now - secondsAgo * 1000 });
  view.renderHeld([hold(0, 10)]);
  const rows = () => descendants(view.heldList).filter((element) => element.className === "held-item");
  const buttonOf = () => rows()[0].children.find((child) => child.tag === "button");
  const button = buttonOf();
  const lineOf = () => rows()[0].children[0].textContent;
  assert.equal(rows().length, 1);
  assert.match(lineOf(), /^Sending in (10|9) seconds: Email to Robin$/);
  view.renderHeld([hold(4, 10)]);
  assert.equal(buttonOf(), button);
  assert.match(lineOf(), /^Sending in (6|5) seconds/);
  view.updateHeldText();
  assert.equal(buttonOf(), button);
  const live = descendants(view.heldBar).filter((element) => element.attributes["aria-live"] || element.attributes.role === "status");
  assert.equal(live.length, 1);
  assert.equal(live[0].textContent, "Arty is holding 1 send. Undo is available.");
  view.renderHeld([hold(4, 10), { ...hold(0, 8), id: "h2", kind: "delete" }]);
  assert.equal(rows().length, 2);
  assert.equal(rows()[0].children.find((child) => child.tag === "button"), button);
  view.renderHeld([]);
  assert.equal(rows().length, 0);
  assert.equal(view.heldBar.hidden, true);
  assert.equal(view.heldTick, null);
});

test("a reply that started a picture carries its card, and other replies have none", async () => {
  const picture = { id: "p1", state: "waiting", description: "a boat", made_by: "Drawn by Arty" };
  const view = await chatWith([{ id: "mine", model: "Arty", updated: 1, messages: [{ role: "user", content: "draw me a boat" },
    { role: "assistant", content: "I'm starting.", arty: { picture } }, { role: "assistant", content: "Hello.", arty: {} }] }]);
  view.api.picture = async () => ({ ...picture, state: "stopped", note: "Stopped." });
  view.hydrateFiles = () => {};
  view.updateElapsed = () => {};
  globalThis.requestAnimationFrame = () => {};
  view.open("mine");
  const cards = descendants(view.messageList).filter((element) => element.className === "picture-card");
  assert.equal(cards.length, 1);
});
