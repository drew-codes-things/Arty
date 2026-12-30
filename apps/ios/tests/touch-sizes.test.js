import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const styles = readFileSync(new URL("../app.css", import.meta.url), "utf8");
const rulesFor = (selector) => [...styles.matchAll(/([^{}]+)\{([^{}]*)\}/g)]
  .filter(([, selectors]) => selectors.split(",").some((one) => one.trim() === selector)).map(([, , rules]) => rules).join(";");

test("what is pressed is at least 44 pixels high", () => {
  assert.match(styles, /--touch: 44px;/);
  for (const selector of [".model-pill", ".model-tab", ".button.small", ".chat-list .delete-chat", ".remote-tools > summary", ".remote-step > summary",
    ".remote-jump", "summary"]) {
    assert.match(rulesFor(selector), /(?:^|[\s;])(?:min-)?height: var\(--touch\);/, selector);
  }
});

test("time, date, file and untyped fields look like the other fields", () => {
  for (const kind of ["input:not([type])", 'input[type="time"]', 'input[type="datetime-local"]', 'input[type="file"]']) {
    assert.match(rulesFor(kind), /min-height: var\(--control-h\)/, kind);
  }
});

test("hidden words for screen readers scroll with the messages and can't push the chat up", () => {
  assert.match(rulesFor(".messages"), /position: relative;/);
});

test("a switch in a form keeps its words beside it, and the actions under an answer wrap between buttons", () => {
  assert.match(rulesFor(".form .toggle"), /display: flex;/);
  assert.match(rulesFor(".message-actions"), /flex-wrap: wrap;/);
  assert.match(rulesFor(".message-actions .link-button"), /white-space: nowrap;/);
});

test("a refused key is told in red, a chosen model's details are readable and buttons side by side don't overlap", () => {
  assert.match(rulesFor(".setup .error-text"), /color: var\(--danger\);/);
  assert.match(rulesFor('.model-choice[aria-selected="true"] .model-choice-detail'), /color: var\(--muted\);/);
  assert.match(rulesFor(".card .row .link-button + .link-button"), /margin-left: 0;/);
});

test("a file field with large text shrinks with its form", () => {
  assert.match(rulesFor(".form > div"), /min-width: 0;/);
  assert.match(rulesFor('.form input[type="file"]'), /min-width: 0;/);
});

test("a button goes below a page title that leaves it no room", () => {
  assert.match(rulesFor(".section-head"), /flex-wrap: wrap;/);
});

test("a very long name in a question wraps", () => {
  assert.match(rulesFor(".forget-confirm .notice"), /overflow-wrap: anywhere;/);
});
