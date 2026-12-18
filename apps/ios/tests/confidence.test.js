import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { ArtyApi } from "../js/api.js";
import { DEFAULT_PERCENT, HELD_TOOL, HIGHEST_PERCENT, LOWEST_PERCENT, PERCENT_CHOICES, confidenceFor, shownTools, storedPercent } from "../js/confidence.js";
import { SWITCH_TITLE, renderConfidenceSetting } from "../js/confidencesetting.js";
import { loadPreferences, savePreferences } from "../js/settings.js";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.attributes = {};
    this.listeners = {};
    this.textContent = "";
    this.className = "";
    this.dataset = {};
    this.checked = false;
    this.disabled = false;
    this.value = "";
  }
  setAttribute(name, value) {
    this.attributes[name] = value;
    if (name === "checked") this.checked = true;
    if (name === "disabled") this.disabled = true;
    if (name === "value") this.value = value;
  }
  getAttribute(name) { return this.attributes[name] ?? null; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
}

function descendants(element) {
  return element.children.filter((child) => typeof child !== "string").flatMap((child) => [child, ...descendants(child)]);
}

function memoryStorage() {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, String(value)), removeItem: (key) => values.delete(key) };
}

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

function renderedSetting(storage) {
  globalThis.Node = FakeElement;
  globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: () => new FakeElement("div") };
  const parts = renderConfidenceSetting(storage);
  const everything = parts.flatMap((part) => [part, ...descendants(part)]);
  return {
    toggle: everything.find((element) => element.tag === "input"),
    percent: everything.find((element) => element.tag === "select"),
    options: everything.filter((element) => element.tag === "option"),
  };
}

test("the setting is off by default at 80 percent, from 50 to 95 in steps of 5", () => {
  const saved = loadPreferences(memoryStorage());
  assert.equal(saved.confidenceOn, false);
  assert.equal(saved.confidencePercent, DEFAULT_PERCENT);
  assert.equal(DEFAULT_PERCENT, 80);
  assert.deepEqual(PERCENT_CHOICES, [50, 55, 60, 65, 70, 75, 80, 85, 90, 95]);
  assert.deepEqual([PERCENT_CHOICES[0], PERCENT_CHOICES.at(-1)], [LOWEST_PERCENT, HIGHEST_PERCENT]);
  assert.equal(confidenceFor(saved), null);
});

test("the setting is saved and read back, and unreadable saved values fall back to off at 80", () => {
  const storage = memoryStorage();
  savePreferences(storage, { confidenceOn: true, confidencePercent: 90 });
  assert.deepEqual([loadPreferences(storage).confidenceOn, loadPreferences(storage).confidencePercent], [true, 90]);
  assert.equal(confidenceFor(loadPreferences(storage)), 90);
  storage.setItem("arty.preferences", JSON.stringify({ confidenceOn: "yes", confidencePercent: 97 }));
  assert.deepEqual([loadPreferences(storage).confidenceOn, loadPreferences(storage).confidencePercent], [false, 80]);
  for (const value of [undefined, null, "80", 81, 45, 100, 80.5, true]) assert.equal(storedPercent(value), DEFAULT_PERCENT, String(value));
});

test("only a switched-on setting gives a percentage to send", () => {
  assert.equal(confidenceFor({ confidenceOn: true, confidencePercent: 65 }), 65);
  assert.equal(confidenceFor({ confidenceOn: true, confidencePercent: 3 }), DEFAULT_PERCENT);
  assert.equal(confidenceFor({ confidenceOn: false, confidencePercent: 65 }), null);
  assert.equal(confidenceFor({ confidenceOn: "true", confidencePercent: 65 }), null);
});

test("a chat job carries the percentage only when the setting is on", async () => {
  const { api, calls } = apiAnswering(reply(202, { id: "a" }), reply(202, { id: "b" }), reply(202, { id: "c" }));
  await api.startChat([{ role: "user", content: "hi" }], "Arty", "chat-1", null, 85);
  await api.startChat([{ role: "user", content: "hi" }], "Arty", "chat-1", true, null);
  await api.startChat([{ role: "user", content: "hi" }], "Arty", "chat-1");
  const bodies = calls.map((call) => JSON.parse(call.body));
  assert.equal(bodies[0].arty_confidence, 85);
  assert.equal("arty_confidence" in bodies[1], false);
  assert.equal("arty_confidence" in bodies[2], false);
});

test("the chat screen sends the saved setting with each message", async () => {
  globalThis.Node = FakeElement;
  globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: () => new FakeElement("div") };
  const { ChatView } = await import("../js/chat.js");
  const storage = memoryStorage();
  const sent = [];
  const api = {
    held: async () => [], models: async () => [],
    startChat: async (messages, model, chatId, thinking, confidence) => { sent.push(confidence); throw new Error("offline"); },
  };
  const view = new ChatView({ api, storage, container: new FakeElement("section"), titleElement: new FakeElement("h1"), onConversationsChanged: () => {} });
  view.current = view.store.create("Arty");
  view.beginTurn = () => {};
  view.finishTurn = () => {};
  await view.startTurn(view.current);
  savePreferences(storage, { confidenceOn: true, confidencePercent: 70 });
  await view.startTurn(view.current);
  assert.deepEqual(sent, [null, 70]);
});

test("the More screen switch and percentage save the setting", () => {
  const storage = memoryStorage();
  const { toggle, percent, options } = renderedSetting(storage);
  assert.equal(toggle.getAttribute("aria-label"), SWITCH_TITLE);
  assert.equal(toggle.checked, false);
  assert.equal(percent.disabled, true);
  assert.deepEqual(options.map((option) => option.value), PERCENT_CHOICES.map(String));
  assert.equal(options.find((option) => option.getAttribute("selected") !== null).value, "80");
  toggle.checked = true;
  toggle.listeners.change();
  assert.equal(percent.disabled, false);
  percent.value = "90";
  percent.listeners.change();
  assert.equal(confidenceFor(loadPreferences(storage)), 90);
  toggle.checked = false;
  toggle.listeners.change();
  assert.equal(confidenceFor(loadPreferences(storage)), null);
  assert.equal(loadPreferences(storage).confidencePercent, 90);
});

test("a reopened More screen shows the saved setting", () => {
  const storage = memoryStorage();
  savePreferences(storage, { confidenceOn: true, confidencePercent: 60 });
  const { toggle, percent, options } = renderedSetting(storage);
  assert.equal(toggle.checked, true);
  assert.equal(percent.disabled, false);
  assert.equal(options.find((option) => option.getAttribute("selected") !== null).value, "60");
});

test("the new scripts are cached for offline use and the More screen shows the setting", () => {
  const worker = readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  for (const script of ["js/confidence.js", "js/confidencesetting.js"]) assert.ok(worker.includes(`"${script}"`), script);
  const app = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");
  assert.match(app, /\.\.\.renderConfidenceSetting\(storage\)/);
});

test("the held-answer marker never shows as a tool chip", () => {
  assert.equal(HELD_TOOL, "confidence_held");
  assert.deepEqual(shownTools(["research__web_search", HELD_TOOL, "later_queued"]), ["research__web_search", "later_queued"]);
  assert.deepEqual(shownTools([HELD_TOOL]), []);
  assert.deepEqual(shownTools(["research__web_search", "unknowable_held"]), ["research__web_search"]);
  assert.deepEqual(shownTools(undefined), []);
  const chat = readFileSync(new URL("../js/chat.js", import.meta.url), "utf8");
  assert.match(chat, /shownTools\(message\.tools\)/);
  assert.doesNotMatch(chat, /message\.tools\.map/);
});
