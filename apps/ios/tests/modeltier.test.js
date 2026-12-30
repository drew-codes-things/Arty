import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { ArtyApi } from "../js/api.js";
import { savePreferences } from "../js/settings.js";

class FakeElement {
  constructor(tag) { Object.assign(this, { tag, children: [], attributes: {}, textContent: "" }); }
  setAttribute(name, value) { this.attributes[name] = value; }
  append(...children) { this.children.push(...children); }
}

globalThis.Node = FakeElement;
globalThis.document = { createElement: (tag) => new FakeElement(tag) };

const { TIER_UNKNOWN, renderModelTier } = await import("../js/modeltier.js");

const LISTED = [{ id: "Arty", model: "main:latest", tier: "proven", tier_words: "passed its check-up." },
  { id: "arty/small:3b", model: "small:3b", label: "Small 3B", tier: "unchecked", tier_words: "not checked yet." }, { id: "solo/plain", model: "plain" }];

function memoryStorage() {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, String(value)) };
}

async function shownFor(listed, choice, status = 200) {
  const storage = memoryStorage();
  if (choice) savePreferences(storage, { modelChoice: choice });
  const body = { data: listed, auto: { id: "auto", name: "Arty Auto" }, error: { message: "down" } };
  const fetchImpl = async () => new Response(JSON.stringify(body), { status });
  const line = renderModelTier(new ArtyApi({ apiKey: "k" }, { fetchImpl, base: "https://arty.example" }), storage);
  await new Promise((resolve) => { setTimeout(resolve, 10); });
  return line.textContent;
}

test("the settings page tells the tier of the main model in plain words", async () => {
  assert.equal(await shownFor(LISTED, ""), "Model in use: main:latest, passed its check-up.");
  assert.equal(await shownFor(LISTED, "auto"), "Model in use: main:latest, passed its check-up.");
});

test("a model picked on this phone is the one the line is about", async () => {
  assert.equal(await shownFor(LISTED, "arty/small:3b"), "Model in use: Small 3B, not checked yet.");
});

test("a picked model that has no tier is never told as the main one", async () => {
  assert.equal(await shownFor(LISTED, "solo/plain"), TIER_UNKNOWN);
  assert.equal(await shownFor(LISTED, "arty/gone:7b"), TIER_UNKNOWN);
});

test("a brain that tells no tier, or can't be reached, never makes a model look proven", async () => {
  assert.equal(await shownFor([{ id: "Arty", model: "main:latest" }], ""), TIER_UNKNOWN);
  assert.equal(await shownFor(LISTED, "", 503), TIER_UNKNOWN);
});

test("the More page shows the line", () => {
  assert.match(readFileSync(new URL("../js/app.js", import.meta.url), "utf8"), /renderModelTier\(state\.api, storage\),/);
});
