import assert from "node:assert/strict";
import { test } from "node:test";
import { all, button, installPage, settle } from "./fake-page.js";

class FormFields {
  constructor(form) { this.fields = all(form).filter((child) => child.tag === "input").map((input) => [input.attributes.name, input.value]); }
  [Symbol.iterator]() { return this.fields[Symbol.iterator](); }
}

async function submitted(key, answer) {
  const { container } = installPage();
  const asked = [];
  Object.assign(globalThis, { FormData: FormFields, fetch: async (...call) => { asked.push(call); return answer; } });
  const { renderSetup } = await import("../js/setup.js");
  const connected = [];
  renderSetup(container, { setItem() {} }, (...given) => connected.push(given));
  const form = container.querySelector("form");
  form.querySelector("input").value = key;
  form.listeners.submit({ preventDefault() {} });
  await settle();
  return { asked, connected, status: container.children.at(-1).textContent, connect: button(container, "Connect") };
}

const invalidKey = new Response(JSON.stringify({ error: { message: "invalid API key" } }), { status: 401 });

test("a key with letters no key has is told before anything is sent", async () => {
  const { asked, connected, status } = await submitted("ключ");
  assert.equal(asked.length, 0);
  assert.equal(connected.length, 0);
  assert.match(status, /plain letters, digits and signs/);
});

test("a wrong key is told in plain words and the form can be sent again", async () => {
  const { asked, status, connect } = await submitted("sk-wrong", invalidKey);
  assert.equal(asked.length, 1);
  assert.equal(status, "Arty didn't accept that key. Check it and try again.");
  assert.equal(connect.disabled, false);
});

test("the help names the command that shows the key of an easy install on every system", async () => {
  const { container } = installPage();
  const { renderSetup } = await import("../js/setup.js");
  renderSetup(container, {}, () => {});
  assert.match(container.textContent, /sudo arty-install key/);
  for (const command of ["sudo /Library/Arty/arty-install key", 'cmd /c "C:\\Program Files\\Arty\\arty-install.cmd" key']) {
    assert.ok(container.textContent.includes(command), command);
  }
});
