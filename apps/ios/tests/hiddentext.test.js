import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { hasHidden, marked } from "../js/hiddentext.js";

const cases = JSON.parse(readFileSync(new URL("./fixtures/hidden-text.json", import.meta.url), "utf8"));

for (const { name, text, marked: expected, hidden } of cases) {
  test(`hidden characters are marked: ${name}`, () => {
    assert.equal(marked(text), expected);
    assert.equal(hasHidden(text), hidden);
    assert.equal(marked(expected), expected);
    assert.equal(hasHidden(expected), false);
  });
}

test("half a letter is marked", () => {
  assert.equal(marked("a\ud83db"), "a[U+D83D]b");
});

test("the end of a very long text is kept", () => {
  const shown = marked(`\u001b]${"a".repeat(500_000)}\u001b[; rm -rf ~`);
  assert.ok(shown.endsWith("a^[[; rm -rf ~"));
  assert.equal(shown.length, 500_000 + "^[]^[[; rm -rf ~".length);
});

test("nothing given is nothing shown", () => {
  assert.equal(marked(undefined), "");
  assert.equal(hasHidden(null), false);
});
