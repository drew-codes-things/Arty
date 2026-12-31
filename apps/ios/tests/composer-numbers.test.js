import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { FakeElement, all } from "./fake-page.js";

const STYLE = readFileSync(new URL("../app.css", import.meta.url), "utf8");
const REPLY = {
  role: "assistant", content: "Done.",
  arty: { model: "qwen3:14b", context_window: 24576, steps: 2,
    usage: { prompt_tokens: 1200, completion_tokens: 60, context_tokens: 11260, cached_tokens: 1100, tokens_per_second: 27.4 } },
};

function memoryStorage() {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
}

async function chatView() {
  globalThis.Node = FakeElement;
  globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: () => new FakeElement("div") };
  const { ChatView } = await import("../js/chat.js");
  const container = new FakeElement("section");
  const view = new ChatView({ api: { held: async () => [], models: async () => [] }, storage: memoryStorage(), container,
    titleElement: new FakeElement("h1"), onConversationsChanged: () => {} });
  return { view, container };
}

const texts = (element) => element.children.map((child) => child.textContent);

test("the chat's numbers are with the thinking options and nothing is left below the message box", async () => {
  const { view, container } = await chatView();
  assert.equal(container.children.at(-1), view.composer);
  const top = all(view.composer).find((element) => element.className === "composer-top");
  assert.ok(top.children.includes(view.statusBar));
  assert.equal(top.children.at(-1), view.statusBar);
});

test("each number is a part of its own, so a narrow line breaks between them", async () => {
  const { view } = await chatView();
  view.current = { messages: [{ role: "user", content: "hi" }, REPLY] };
  view.renderStatus();
  assert.deepEqual(texts(view.statusBar).slice(0, 4), ["1 turn 2 steps", "27 tok/s", "11.3K tok", "Cache hit 91%"]);
});

test("an empty chat keeps the room of the numbers, so the box does not move when they appear", async () => {
  const { view } = await chatView();
  view.current = { messages: [] };
  view.renderStatus();
  assert.equal(view.statusBar.hidden, false);
  assert.equal(view.statusBar.children.length, 0);
  assert.match(STYLE, /\.status-bar \{[^}]*min-height: calc\(3em \+ 2 \* var\(--s-1\)\);/);
});
