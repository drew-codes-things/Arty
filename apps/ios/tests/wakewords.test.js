import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.textContent = "";
    this.value = "";
    this.hidden = false;
    this.disabled = false;
    this.classList = { add() {}, remove() {} };
    this.dataset = {};
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = children; }
  get innerHTML() { throw new Error("wake words must not go through innerHTML"); }
  set innerHTML(value) { throw new Error("wake words must not go through innerHTML"); }
}

function fakePage() {
  const made = [];
  const toast = new FakeElement("div");
  globalThis.Node = FakeElement;
  globalThis.document = {
    createElement(tag) { const element = new FakeElement(tag); made.push(element); return element; },
    getElementById() { return toast; },
  };
  return { made, toast };
}

function texts(element) {
  return element.children.flatMap((child) => (typeof child === "string" ? [child] : texts(child)));
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const last = (made, tag) => made.filter((element) => element.tag === tag).at(-1);

function reply(status, body) {
  const text = JSON.stringify(body);
  return { status, type: "basic", text: async () => text, json: async () => JSON.parse(text) };
}

class FakeBrain {
  constructor(words = ["Arty", "Artie"], version = 0) {
    this.state = { words, version, default: version === 0 };
    this.saved = [];
  }
  async wakeWords() { return this.state; }
  async saveWakeWords(words, version) {
    this.saved.push({ words, version });
    if (this.refuse) throw this.refuse;
    this.state = { words, version: this.state.version + 1, default: false };
    return this.state;
  }
}

async function submit(made, typed) {
  last(made, "input").value = typed;
  last(made, "form").listeners.submit({ preventDefault() {} });
  await settle();
  await settle();
}

test("the API reads the shared list and saves it with the version it was shown", async () => {
  const { ArtyApi } = await import("../js/api.js");
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, ...options });
    return calls.length === 1 ? reply(200, { words: ["Arty"], version: 2 }) : reply(200, { words: ["Jarvis"], version: 3 });
  };
  const api = new ArtyApi({ apiKey: "app-key", accessId: "", accessSecret: "" }, { fetchImpl, base: "https://arty.example" });
  assert.deepEqual(await api.wakeWords(), { words: ["Arty"], version: 2 });
  assert.deepEqual(await api.saveWakeWords(["Jarvis"], 2), { words: ["Jarvis"], version: 3 });
  assert.equal(calls[0].url, "https://arty.example/v1/wake-words");
  assert.equal(calls[1].method, "PUT");
  assert.deepEqual(JSON.parse(calls[1].body), { words: ["Jarvis"], version: 2 });
  assert.equal(calls[1].headers.Authorization, "Bearer app-key");
});

test("typed names are split on commas and new lines, trimmed, and blanks dropped", async () => {
  const { parseWakeWords } = await import("../js/wakewords.js");
  assert.deepEqual(parseWakeWords("Arty,  Jarvis\nFriday,, \n "), ["Arty", "Jarvis", "Friday"]);
  assert.deepEqual(parseWakeWords("  "), []);
});

test("the screen shows the shared list as text, never as markup", async () => {
  const { made } = fakePage();
  const { renderWakeWords } = await import("../js/wakewords.js");
  const container = new FakeElement("div");
  await renderWakeWords(container, new FakeBrain(["Arty", "<b>Jarvis</b>"], 4));
  assert.equal(last(made, "input").value, "Arty, <b>Jarvis</b>");
  assert.match(texts(container).join(" "), /every device/);
});

test("saving writes the edit to the brain with the shown version and shows the saved list", async () => {
  const { made, toast } = fakePage();
  const { renderWakeWords } = await import("../js/wakewords.js");
  const brain = new FakeBrain(["Arty"], 4);
  const container = new FakeElement("div");
  await renderWakeWords(container, brain);
  await submit(made, "Jarvis, Friday");
  assert.deepEqual(brain.saved, [{ words: ["Jarvis", "Friday"], version: 4 }]);
  assert.equal(last(made, "input").value, "Jarvis, Friday");
  assert.match(toast.textContent, /Saved/);
});

test("an empty edit is refused here and nothing is sent", async () => {
  const { made, toast } = fakePage();
  const { renderWakeWords } = await import("../js/wakewords.js");
  const brain = new FakeBrain();
  await renderWakeWords(new FakeElement("div"), brain);
  await submit(made, " , ");
  assert.deepEqual(brain.saved, []);
  assert.match(toast.textContent, /at least one/);
});

test("a change made on another device reloads the latest list and says why", async () => {
  const { made, toast } = fakePage();
  const { renderWakeWords } = await import("../js/wakewords.js");
  const { ArtyError } = await import("../js/api.js");
  const brain = new FakeBrain(["Arty"], 4);
  await renderWakeWords(new FakeElement("div"), brain);
  brain.state = { words: ["Friday"], version: 5, default: false };
  brain.refuse = new ArtyError(409, "the wake words changed on another device; load them again and retry");
  await submit(made, "Jarvis");
  assert.equal(last(made, "input").value, "Friday");
  assert.match(toast.textContent, /another device/);
});

test("a refused list keeps what was typed and shows the brain's reason", async () => {
  const { made, toast } = fakePage();
  const { renderWakeWords } = await import("../js/wakewords.js");
  const { ArtyError } = await import("../js/api.js");
  const brain = new FakeBrain(["Arty"], 4);
  await renderWakeWords(new FakeElement("div"), brain);
  brain.refuse = new ArtyError(400, "each wake word can be at most 40 characters");
  await submit(made, "Jarvis");
  assert.equal(last(made, "input").value, "Jarvis");
  assert.match(toast.textContent, /40 characters/);
});

test("More opens the Wake words page and the offline cache has the new script under a new name", () => {
  const app = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");
  const worker = readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  assert.match(app, /wakewords: renderWakeWords/);
  assert.match(app, /page\("wakewords", "Wake words"\)/);
  assert.match(worker, /"js\/wakewords\.js"/);
  assert.match(worker, /const CACHE = "arty-ios-v37";/);
});
