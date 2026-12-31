import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { ArtyApi } from "../js/api.js";
import { REPLY_MODES, nextReplyMode, storedReplyMode, thinksFor } from "../js/replymode.js";
import { loadPreferences, savePreferences } from "../js/settings.js";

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
    this.dataset = {};
    this.style = { setProperty() {} };
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name] ?? null; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) {
    for (const child of children) if (typeof child !== "string") child.parent = this;
    this.children.push(...children);
  }
  replaceChildren(...children) { this.children = []; this.append(...children); }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this); }
  focus() {}
  get text() { return [this.textContent, ...this.children.map((child) => (typeof child === "string" ? child : child.text))].join(""); }
}

function descendants(element) {
  return element.children.filter((child) => typeof child !== "string").flatMap((child) => [child, ...descendants(child)]);
}

function memoryStorage() {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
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

async function chatView(storage) {
  globalThis.Node = FakeElement;
  globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: () => new FakeElement("div") };
  const { ChatView } = await import("../js/chat.js");
  const started = [];
  const api = {
    held: async () => [], models: async () => [],
    startChat: async (messages, model, chatId, thinking) => { started.push(thinking); throw new Error("offline"); },
  };
  const view = new ChatView({ api, storage, container: new FakeElement("section"), titleElement: new FakeElement("h1"), onConversationsChanged: () => {} });
  view.current = view.store.create("Arty");
  view.beginTurn = () => {};
  view.finishTurn = () => {};
  return { view, started };
}

const switchButtons = (view) => descendants(view.replyModeSwitch).filter((element) => element.tag === "button");

test("a phone that never chose starts on Instant, and an unreadable saved value is Instant too", () => {
  for (const value of [undefined, null, "", "Thinking", "true", true, "__proto__", "constructor"]) assert.equal(storedReplyMode(value), "instant", String(value));
  assert.equal(storedReplyMode("thinking"), "thinking");
  assert.equal(loadPreferences(memoryStorage()).replyMode, "instant");
});

test("the choice is remembered in the app's preferences", () => {
  const storage = memoryStorage();
  savePreferences(storage, { replyMode: "thinking" });
  assert.equal(loadPreferences(storage).replyMode, "thinking");
  storage.setItem("arty.preferences", JSON.stringify({ replyMode: 7 }));
  assert.equal(loadPreferences(storage).replyMode, "instant");
});

test("only Thinking asks the brain to think, and the two options are labelled Instant and Thinking", () => {
  assert.deepEqual([thinksFor("instant"), thinksFor("thinking"), thinksFor("nonsense")], [false, true, false]);
  assert.deepEqual(Object.values(REPLY_MODES).map((mode) => mode.label), ["Instant", "Thinking"]);
  for (const mode of Object.values(REPLY_MODES)) assert.ok(mode.description.startsWith(`${mode.label}:`));
});

test("a chat job carries the choice as a real boolean, and none when there is no choice", async () => {
  const { api, calls } = apiAnswering(reply(202, { id: "a" }), reply(202, { id: "b" }), reply(202, { id: "c" }));
  await api.startChat([{ role: "user", content: "hi" }], "Arty", "chat-1", true);
  await api.startChat([{ role: "user", content: "hi" }], "Arty", "chat-1", false);
  await api.startChat([{ role: "user", content: "hi" }], "Arty", "chat-1");
  assert.deepEqual(calls.map((call) => JSON.parse(call.body).arty_thinking), [true, false, undefined]);
  assert.equal("arty_thinking" in JSON.parse(calls[2].body), false);
});

const checked = (buttons) => buttons.map((button) => button.getAttribute("aria-checked"));
const tabStops = (buttons) => buttons.map((button) => button.getAttribute("tabindex"));

function pressed(view, key) {
  let prevented = false;
  view.replyModeSwitch.listeners.keydown({ key, preventDefault: () => { prevented = true; } });
  return prevented;
}

test("the switch beside the composer is a labelled radio group, starts on Instant and sends the choice with each chat", async () => {
  const storage = memoryStorage();
  const { view, started } = await chatView(storage);
  const [instant, thinking] = switchButtons(view);
  assert.equal(view.replyModeSwitch.getAttribute("role"), "radiogroup");
  assert.equal(view.replyModeSwitch.getAttribute("aria-label"), "Reply mode");
  assert.deepEqual([instant.getAttribute("role"), thinking.getAttribute("role")], ["radio", "radio"]);
  assert.deepEqual([instant.text, thinking.text], ["Instant", "Thinking"]);
  assert.equal(instant.getAttribute("aria-label"), REPLY_MODES.instant.description);
  assert.deepEqual(checked([instant, thinking]), ["true", "false"]);
  assert.deepEqual(tabStops([instant, thinking]), ["0", "-1"]);
  assert.equal(instant.getAttribute("aria-pressed"), null);
  await view.startTurn(view.current);
  thinking.listeners.click();
  assert.deepEqual(checked([instant, thinking]), ["false", "true"]);
  assert.deepEqual(tabStops([instant, thinking]), ["-1", "0"]);
  assert.equal(loadPreferences(storage).replyMode, "thinking");
  await view.startTurn(view.current);
  const reopened = await chatView(storage);
  assert.equal(switchButtons(reopened.view)[1].getAttribute("aria-checked"), "true");
  await reopened.view.startTurn(reopened.view.current);
  assert.deepEqual([...started, ...reopened.started], [false, true, true]);
});

test("each option is at least a 48 pixel touch target and the new script is cached for offline use", () => {
  const styles = readFileSync(new URL("../app.css", import.meta.url), "utf8");
  assert.match(styles, /--touch-target: 48px;/);
  assert.match(styles, /\.reply-option \{[^}]*min-width: var\(--touch-target\); min-height: var\(--touch-target\);/);
  assert.match(readFileSync(new URL("../sw.js", import.meta.url), "utf8"), /"js\/replymode\.js"/);
});

test("the arrow keys move the choice round the group and focus the chosen option, like Android's radio buttons", async () => {
  const storage = memoryStorage();
  const { view } = await chatView(storage);
  const buttons = switchButtons(view);
  const focused = [];
  for (const button of buttons) button.focus = () => focused.push(button.text);
  assert.equal(pressed(view, "ArrowRight"), true);
  assert.deepEqual(checked(buttons), ["false", "true"]);
  assert.equal(pressed(view, "ArrowDown"), true);
  assert.deepEqual(checked(buttons), ["true", "false"]);
  assert.equal(pressed(view, "ArrowLeft"), true);
  assert.equal(pressed(view, "Home"), true);
  assert.equal(pressed(view, "End"), true);
  assert.deepEqual(focused, ["Thinking", "Instant", "Thinking", "Instant", "Thinking"]);
  assert.equal(loadPreferences(storage).replyMode, "thinking");
  assert.equal(pressed(view, "a"), false);
  assert.equal(pressed(view, "Tab"), false);
  assert.deepEqual(checked(buttons), ["false", "true"]);
});

test("the next option wraps round, and an unknown key or mode moves nothing", () => {
  assert.equal(nextReplyMode("instant", "ArrowRight"), "thinking");
  assert.equal(nextReplyMode("thinking", "ArrowRight"), "instant");
  assert.equal(nextReplyMode("instant", "ArrowUp"), "thinking");
  assert.equal(nextReplyMode("thinking", "Home"), "instant");
  assert.equal(nextReplyMode("instant", "End"), "thinking");
  assert.equal(nextReplyMode("nonsense", "ArrowRight"), "thinking");
  assert.equal(nextReplyMode("instant", "Enter"), null);
});

import { CANT_THINK_NOTE, shownReplyMode, thinkingAvailable, thinkingNotUsed } from "../js/replymode.js";

test("only a model the brain says can't think makes Thinking unavailable", () => {
  const models = [{ id: "a", canThink: true }, { id: "b", canThink: false }, { id: "auto", canThink: null }];
  assert.deepEqual(["a", "b", "auto", "missing"].map((id) => thinkingAvailable(models, id)), [true, false, true, true]);
  assert.equal(thinkingAvailable([], "a"), true);
});

test("an unavailable Thinking shows as Instant without losing the stored choice", () => {
  assert.equal(shownReplyMode("thinking", false), "instant");
  assert.equal(shownReplyMode("thinking", true), "thinking");
  assert.equal(shownReplyMode("instant", false), "instant");
});

test("a reply that did not think after Thinking was asked is flagged", () => {
  assert.equal(thinkingNotUsed({ thinking_used: false }, true), true);
  assert.equal(thinkingNotUsed({ thinking_used: true }, true), false);
  assert.equal(thinkingNotUsed({ thinking_used: false }, false), false);
  assert.equal(thinkingNotUsed({}, true), false);
  assert.equal(thinkingNotUsed(undefined, true), false);
});

test("the models list carries can_think through, and null when the brain doesn't say", async () => {
  const { api } = apiAnswering(reply(200, { data: [{ id: "x", can_think: false }, { id: "y", can_think: true }, { id: "z" }] }));
  assert.deepEqual((await api.models()).map((model) => model.canThink), [false, true, null]);
});

test("a model that is too small for tools says so in the list, and can still be picked", async () => {
  const label = "Chat only: too small for tools";
  const { api } = apiAnswering(reply(200, { data: [{ id: "x", tier_label: label }, { id: "y", tier_label: "" }, { id: "z" }] }));
  assert.deepEqual((await api.models()).map((model) => model.tierLabel), [label, "", ""]);
  const { view } = await chatView(memoryStorage());
  const lines = (model) => descendants(view.modelChoice(model)).map((element) => element.children.join("")).filter(Boolean);
  assert.deepEqual(lines({ id: "x", name: "Tiny", tierLabel: label }), ["Tiny", label]);
  assert.deepEqual(lines({ id: "y", name: "Big", tierLabel: "" }), ["Big"]);
  assert.notEqual(view.modelChoice({ id: "x", name: "Tiny", tierLabel: label }).disabled, true);
});

test("picking a model that can't think greys out Thinking, keeps the stored choice, sends Instant, and re-enables on switching back", async () => {
  const storage = memoryStorage();
  savePreferences(storage, { replyMode: "thinking" });
  const { view, started } = await chatView(storage);
  view.models = [{ id: "Arty", canThink: true }, { id: "remote/x", canThink: false }];
  const [instant, thinking] = switchButtons(view);
  view.current = { ...view.current, model: "remote/x" };
  view.showReplyMode(loadPreferences(storage).replyMode);
  assert.equal(thinking.getAttribute("aria-disabled"), "true");
  assert.equal(instant.getAttribute("aria-checked"), "true");
  assert.equal(view.replyModeNote.hidden, false);
  assert.equal(view.replyModeNote.text, CANT_THINK_NOTE);
  thinking.listeners.click();
  assert.equal(loadPreferences(storage).replyMode, "thinking");
  await view.startTurn(view.current);
  view.current = { ...view.current, model: "Arty" };
  view.showReplyMode(loadPreferences(storage).replyMode);
  assert.equal(thinking.getAttribute("aria-disabled"), "false");
  assert.equal(thinking.getAttribute("aria-checked"), "true");
  assert.equal(view.replyModeNote.hidden, true);
  await view.startTurn(view.current);
  assert.deepEqual(started, [false, true]);
});

test("a resumed pending job keeps whether Thinking was asked, so the not-used note still shows", async () => {
  const { view } = await chatView(memoryStorage());
  view.store.save({ ...view.current, pendingJobId: "job-1", pendingThinking: true });
  view.beginTurn = () => { view.turn = {}; };
  view.awaitReply = () => {};
  view.resumePendingTurn();
  assert.equal(view.turn.askedThinking, true);
});

test("the switch is redrawn when the models load and the chat falls back to the default model", async () => {
  const storage = memoryStorage();
  savePreferences(storage, { replyMode: "thinking" });
  const { view } = await chatView(storage);
  view.models = [{ id: "Arty", canThink: true }, { id: "remote/x", canThink: false }];
  view.current = { ...view.current, model: "remote/x", messages: [] };
  view.renderModels();
  assert.equal(view.replyModeNote.hidden, false);
  view.models = [{ id: "Arty", canThink: false }];
  view.renderModels();
  assert.equal(view.current.model, "Arty");
  assert.equal(view.replyModeNote.hidden, false);
  assert.equal(switchButtons(view)[1].getAttribute("aria-disabled"), "true");
});
