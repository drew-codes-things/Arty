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
    this.value = "";
    this.className = "";
    this.dataset = {};
    this.style = { setProperty() {} };
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = []; this.append(...children); }
  remove() {}
  click() { this.listeners.click?.(); }
  querySelector() { return null; }
  querySelectorAll() { return []; }
}

const everyone = (element) => element.children.filter((child) => typeof child !== "string").flatMap((child) => [child, ...everyone(child)]);
const buttonsIn = (element, text) => everyone(element).filter((child) => child.tag === "button" && child.children.includes(text));
const textsIn = (element) => everyone(element).flatMap((child) => child.children.filter((part) => typeof part === "string"));
const settle = async () => {
  for (let round = 0; round < 6; round += 1) await new Promise((resolve) => setImmediate(resolve));
};
const toasts = [];

function storage(initial = []) {
  const values = new Map([["arty.conversations", JSON.stringify(initial)]]);
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
}

const SAVED_FILE = { tool: "write_file", arguments: { path: "notes.txt" }, state: "ran", summary: "Saved notes.txt", action: true };
const LISTING = { available: true, reason: "", models: [{ model: "bonsai:8b", quantization: "Q1_0" }, { model: "qwen3:4b", quantization: null }] };
const REPORT = {
  id: "cmp-1", state: "done", context: { messages: [{ role: "user", content: "meet at ten" }], left_out: 0, sha256: "s" },
  results: [{ model: "bonsai:8b", quantization: "Q1_0", answer: "Ten it is.", held: [], context_sha256: "s" },
    { model: "qwen3:4b", quantization: null, answer: "I'd save it.", held: [{ name: "write_file" }], context_sha256: "s" }],
};

async function chatView({ listing = LISTING, reports = [REPORT] } = {}) {
  globalThis.Node = FakeElement;
  globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: () => ({ set textContent(value) { toasts.push(value); }, set hidden(value) {} }) };
  globalThis.requestAnimationFrame = () => {};
  Object.defineProperty(globalThis, "navigator", { value: { onLine: true }, configurable: true, writable: true });
  const { ChatView } = await import("../js/chat.js");
  const sent = [];
  const compared = [];
  const api = {
    held: async () => [], models: async () => [],
    startChat: async (...args) => { sent.push(args); return `job${sent.length}`; },
    waitForAnswer: async () => ({ failed: false, text: "Noted for ten.", toolsUsed: [], arty: { fix: { heard: "meet at two", receipts: [SAVED_FILE], note: "This message was corrected, so an OK given before the correction doesn't carry over." } } }),
    compareModels: async () => listing,
    startCompare: async (...args) => {
      compared.push(args);
      if (compared.length > 1) throw new Error("Another comparison or failure-case replay is running. Try again when it's done.");
      return { id: "cmp-1", state: "running" };
    },
    compareReport: async () => reports.shift(),
  };
  const view = new ChatView({ api, storage: storage(), container: new FakeElement("section"), titleElement: new FakeElement("h1"), onConversationsChanged: () => {} });
  view.held = { setTurnActive() {}, refresh() {} };
  view.current = view.store.create("Arty");
  view.compareListing = listing;
  return { view, sent, compared };
}

async function answeredTurn(view, text) {
  view.textInput.value = text;
  view.send();
  await settle();
}

async function fixFirstTurn(view, corrected) {
  buttonsIn(view.messageList, "Fix and retry")[0].click();
  const editor = everyone(view.messageList).find((element) => element.tag === "textarea");
  assert.equal(editor.value, "meet at two");
  editor.value = corrected;
  buttonsIn(view.messageList, "Send fix")[0].click();
  await settle();
}

afterEach(() => { toasts.length = 0; });

test("fix and retry sends the corrected words as a fix and keeps the original branch to switch back to", async () => {
  const { view, sent } = await chatView();
  await answeredTurn(view, "meet at two");
  const originalTurn = sent[0][5];
  await fixFirstTurn(view, "meet at ten");
  assert.equal(sent.length, 2);
  const [history, , , , , turnId, fix] = sent[1];
  assert.deepEqual(history.map((message) => message.content), ["meet at ten"]);
  assert.notEqual(turnId, originalTurn);
  assert.deepEqual(fix, { heard: "meet at two", voice: false, turn_ids: [originalTurn], tools: [] });
  const stored = view.store.get(view.current.id);
  assert.deepEqual(stored.messages.map((message) => message.content), ["meet at ten", "Noted for ten."]);
  assert.deepEqual(stored.branches[0].messages.map((message) => message.content), ["meet at two", "Noted for ten."]);
  assert.ok(textsIn(view.messageList).includes("First sent as: meet at two"));
  assert.ok(textsIn(view.messageList).includes("write_file: Saved notes.txt (ran, not run again)"));
  assert.ok(textsIn(view.messageList).includes("This message was corrected, so an OK given before the correction doesn't carry over."));
  buttonsIn(view.branchRow, "1")[0].click();
  assert.deepEqual(view.store.get(view.current.id).messages.map((message) => message.content), ["meet at two", "Noted for ten."]);
  buttonsIn(view.branchRow, "2")[0].click();
  assert.deepEqual(view.store.get(view.current.id).messages.map((message) => message.content), ["meet at ten", "Noted for ten."]);
});

test("a fix with the same words is refused and nothing is sent", async () => {
  const { view, sent } = await chatView();
  await answeredTurn(view, "meet at two");
  await fixFirstTurn(view, "meet at two");
  assert.equal(sent.length, 1);
  assert.equal(view.store.get(view.current.id).branches, undefined);
  assert.match(toasts.at(-1), /Change the words/);
});

test("compare from here runs the fixed turn on two models and shows names, quantisation, held actions and the shared context", async () => {
  const { view, compared } = await chatView();
  await answeredTurn(view, "meet at two");
  await fixFirstTurn(view, "meet at ten");
  buttonsIn(view.messageList, "Compare from here")[0].click();
  buttonsIn(view.messageList, "Compare")[0].click();
  await settle();
  const [messages, models, chatId] = compared[0];
  assert.deepEqual(models, ["bonsai:8b", "qwen3:4b"]);
  assert.equal(chatId, view.current.id);
  assert.deepEqual(messages.map((message) => message.content), ["meet at ten"]);
  assert.equal(messages[0].fix.heard, "meet at two");
  const shown = textsIn(view.messageList);
  for (const line of ["bonsai:8b · Q1_0", "qwen3:4b · quantisation not reported", "Held, not run: write_file",
    "Shared context: 1 messages, personal details hidden", "user: meet at ten", "Both models got exactly the same context."]) {
    assert.ok(shown.includes(line), line);
  }
});

test("on one model compare from here says why instead of running", async () => {
  const reason = "Comparing needs two models, and this Arty is set to run on one model. Fix and retry still works.";
  const { view, compared } = await chatView({ listing: { available: false, reason, models: [] } });
  await answeredTurn(view, "meet at two");
  await fixFirstTurn(view, "meet at ten");
  buttonsIn(view.messageList, "Compare from here")[0].click();
  assert.equal(toasts.at(-1), reason);
  assert.equal(buttonsIn(view.messageList, "Compare").length, 0);
  assert.equal(compared.length, 0);
});

test("a second Compare tap while one runs keeps showing the running comparison", async () => {
  const { view, compared } = await chatView();
  await answeredTurn(view, "meet at two");
  await fixFirstTurn(view, "meet at ten");
  buttonsIn(view.messageList, "Compare from here")[0].click();
  buttonsIn(view.messageList, "Compare")[0].click();
  buttonsIn(view.messageList, "Compare")[0]?.click();
  await settle();
  assert.equal(compared.length, 1);
  const shown = textsIn(view.messageList);
  assert.ok(shown.includes("bonsai:8b · Q1_0"));
  assert.equal(shown.some((line) => line.includes("Try again")), false);
});
