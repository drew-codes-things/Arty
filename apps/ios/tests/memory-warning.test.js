import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { withMemoryWarning } from "../js/live.js";

const WARNING = "It's out of my memory, but not everything worked.";

test("a memory change or forget that was only partly applied says so after the done words", () => {
  assert.equal(withMemoryWarning("Forgotten", { entity: "Rowan", warning: WARNING }), `Forgotten. ${WARNING}`);
  assert.equal(withMemoryWarning("Forgot 1 fact from the last 10 minutes.", { removed: 1, warning: WARNING }),
    `Forgot 1 fact from the last 10 minutes. ${WARNING}`);
  assert.equal(withMemoryWarning("Forgotten", { entity: "Rowan" }), "Forgotten");
  assert.equal(withMemoryWarning("Forgotten", { warning: { html: "<b>x</b>" } }), "Forgotten");
  assert.equal(withMemoryWarning("Forgotten", undefined), "Forgotten");
});

test("the memory screens show the warning after a change and after forgetting recent facts", () => {
  const read = (name) => readFileSync(new URL(`../js/${name}`, import.meta.url), "utf8");
  assert.match(read("memoryedit.js"), /showToast\(withMemoryWarning\(done, answer\)\)/);
  assert.match(read("memorylive.js"), /withMemoryWarning\(forgetSummary\(answer, minutes\), answer\)/);
});
