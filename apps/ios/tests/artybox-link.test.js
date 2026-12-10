import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { ARTYBOX_PATH } from "../js/artybox.js";

const app = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");
const module = readFileSync(new URL("../js/artybox.js", import.meta.url), "utf8");

test("the link is the plain page on the same origin", () => {
  assert.equal(ARTYBOX_PATH, "/artybox/");
});

test("More links ArtyBox with no key, token or fragment in the address", () => {
  assert.match(app, /h\("a", \{ href: ARTYBOX_PATH, class: "menu-link" \}, "ArtyBox"\)/);
  assert.doesNotMatch(app, /artyboxLink/);
  assert.doesNotMatch(module, /#|apiKey|accessSecret|btoa/);
});

test("the worker caches the module", () => {
  const worker = readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  assert.match(worker, /"js\/artybox\.js"/);
});
