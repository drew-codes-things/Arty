import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const styles = readFileSync(new URL("../app.css", import.meta.url), "utf8");
const LEAST_CONTRAST = 4.5;
const SOLID = 1;
const colours = Object.fromEntries([...styles.matchAll(/--([\w-]+): (#[\da-f]{6});/g)].map(([, name, value]) => [name, value]));
const rules = [...styles.matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(([, selectors, body]) => ({ selectors: selectors.split(",").map((one) => one.trim()), body }));
const rulesFor = (selector) => rules.filter(({ selectors }) => selectors.includes(selector)).map(({ body }) => body).join(";");
const valueIn = (selector, property) => rulesFor(selector).match(new RegExp(`(?:^|[;\\s])${property}: ([^;]+);`))?.[1];

const rgb = (hex) => [1, 3, 5].map((at) => Number.parseInt(hex.slice(at, at + 2), 16));
const mixed = (over, share, under) => over.map((value, index) => value * share + under[index] * (SOLID - share));

function light(values) {
  const [red, green, blue] = values.map((value) => value / 255).map((value) => (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4));
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

function contrast(one, other) {
  const [darker, lighter] = [light(one), light(other)].sort((a, b) => a - b);
  return (lighter + 0.05) / (darker + 0.05);
}

function contrastOf(selector, base, on) {
  const name = (valueIn(selector, "color") ?? valueIn(base, "color")).match(/var\(--([\w-]+)\)/)[1];
  const share = Number(valueIn(selector, "opacity") ?? SOLID);
  return contrast(mixed(rgb(colours[name]), share, rgb(colours[on])), rgb(colours[on]));
}

test("small grey text has a contrast of at least 4.5 on every ground of the page", () => {
  for (const [selector, base, on] of [
    [".reply-option.unavailable", ".reply-option", "bg"], [".status-part", ".status-bar", "bg"], [".thinking .elapsed", ".thinking", "bg"],
    [".message-time", ".message-time", "bg"], [".message-model", ".message-model", "bg"], [".model-choice-detail", ".model-choice-detail", "surface"],
    [".tab", ".tab", "bg-sunken"], [".send:disabled", ".send", "raised"], [".delivery-label", ".delivery-label", "bg"], [".table-frame th", "body", "raised"],
  ]) {
    const found = contrastOf(selector, base, on);
    assert.ok(found >= LEAST_CONTRAST, `${selector}: ${found.toFixed(2)}`);
  }
});

test("a reply choice that can't be used looks different without being faint", () => {
  assert.match(rulesFor(".reply-option.unavailable span"), /border: 1px dashed/);
});

test("the tabs share the width, and go on a second row when the text is too large for one", () => {
  assert.match(valueIn(".tabs", "grid-template-columns"), /^repeat\(auto-fit, minmax\(min\([\d.]+rem, 100%\), 1fr\)\)$/);
  assert.match(rulesFor(".tab"), /min-width: 0;/);
  assert.match(rulesFor(".tab"), /padding: 0;/);
  assert.match(rulesFor(".tab"), /min-height: var\(--tab-height\);/);
});

test("a wide table scrolls inside its own box", () => {
  assert.match(rulesFor(".table-frame"), /overflow-x: auto;/);
  assert.match(rulesFor(".table-frame"), /max-width: 100%;/);
  assert.match(rulesFor(".table-frame td"), /overflow-wrap: break-word;/);
});

test("a chat that is too tall for the screen scrolls and keeps the message box and Stop in view", () => {
  assert.match(rulesFor(".chat-view"), /overflow: hidden auto;/);
  assert.match(rulesFor(".messages"), /min-height: 4\.5rem;/);
  assert.match(rulesFor(".composer"), /position: sticky;/);
  assert.match(rulesFor(".composer"), /bottom: 0;/);
});
