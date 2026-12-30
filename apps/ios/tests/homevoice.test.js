import assert from "node:assert/strict";
import { test } from "node:test";
import { ArtyError } from "../js/api.js";
import { renderHomeVoice } from "../js/homevoicepage.js";
import { all, button, installPage } from "./fake-page.js";

const OWNER_KEY = "made-up-owner-key";
const HOME_KEY = "arty_home_made-up";
const speaker = { id: 4, name: "Kitchen", created: 1000, last_used: 90000, kind: "home_voice" };
const phone = { id: 5, name: "My phone", created: 1000, last_used: null, kind: "phone" };

class FakeArty {
  constructor({ devices = [phone], needsKey = false, key = HOME_KEY, settings = {} } = {}) {
    Object.assign(this, { devices, needsKey, key, settings, sent: [], keys: [], fail: {} });
  }
  withKey(key) {
    this.keys.push(key);
    return { settings: this.settings, request: (method, path, body) => this.request(method, path, body, key) };
  }
  async request(method, path, body, key = "") {
    if (this.fail[method]) throw this.fail[method];
    if (method === "GET") return { devices: this.devices };
    if (this.needsKey && key !== OWNER_KEY) throw new ArtyError(403, "only Arty's own key can make device keys");
    this.sent.push([method, path, body]);
    if (method === "DELETE") {
      this.devices = this.devices.filter((device) => !path.endsWith(`/${device.id}`));
      return { ok: true };
    }
    this.devices = [...this.devices, { ...speaker, id: 9, name: body.name, last_used: null }];
    return { id: 9, name: body.name, api_key: this.key };
  }
}

async function opened(arty) {
  const page = installPage();
  await renderHomeVoice(page.container, arty);
  return page;
}
const settle = async () => { for (let turn = 0; turn < 10; turn += 1) await new Promise((resolve) => setTimeout(resolve, 0)); };
const labelled = (container, label) => all(container).filter((element) => element.tag === "label" && element.textContent.includes(label))
  .flatMap(all).find((element) => element.tag === "input");
const submitWith = async (container, input) => {
  await all(container).find((element) => element.tag === "form" && all(element).includes(input)).listeners.submit({ preventDefault() {} });
  await settle();
};
const make = async (container, name) => {
  const input = labelled(container, "Name of the key");
  input.value = name;
  await submitWith(container, input);
};
const clipboard = (writeText) => {
  globalThis.navigator ??= {};
  Object.defineProperty(globalThis.navigator, "clipboard", { configurable: true, value: { writeText } });
};

test("only the voice keys are listed, with when each was last used", async () => {
  const { container } = await opened(new FakeArty({ devices: [phone, speaker, { ...speaker, id: 6, name: "Hall", last_used: null }] }));
  assert.match(container.textContent, /Keys \(2\)/);
  assert.match(container.textContent, /KitchenMade .*Last used .*HallMade .*Never used/);
  assert.doesNotMatch(container.textContent, /My phone/);
});

test("without a key it says that it is off and how it is switched on", async () => {
  const { container } = await opened(new FakeArty());
  assert.match(container.textContent, /This is off: there is no key.*Make a key above to switch it on/);
});

test("a new key is shown once with a copy button, and is gone from the page after Done", async () => {
  const arty = new FakeArty();
  const { container, toast } = await opened(arty);
  const copied = [];
  clipboard(async (text) => { copied.push(text); });
  await make(container, "Kitchen");
  assert.deepEqual(arty.sent, [["POST", "/v1/devices", { name: "Kitchen", kind: "home_voice" }]]);
  assert.equal(container.textContent.split(HOME_KEY).length, 2);
  assert.ok(all(container).every((element) => !Object.values(element.attributes).some((value) => String(value).includes(HOME_KEY))));
  await button(container, "Copy the key").click();
  await settle();
  assert.deepEqual(copied, [HOME_KEY]);
  assert.match(container.textContent, /Copied\./);
  clipboard(async () => { throw new Error("not allowed"); });
  await button(container, "Copy the key").click();
  await settle();
  assert.match(container.textContent, /couldn't be copied/);
  button(container, "Done, hide it").click();
  assert.ok(!container.textContent.includes(HOME_KEY) && !toast.textContent.includes(HOME_KEY));
  assert.ok(button(container, "Make a key"));
  assert.match(container.textContent, /Keys \(1\)/);
});

test("a key that could do more than chat is taken back at once and never shown", async () => {
  const arty = new FakeArty({ key: "arty_dev_made-up" });
  const { container } = await opened(arty);
  await make(container, "Kitchen");
  assert.deepEqual(arty.sent.at(-1).slice(0, 2), ["DELETE", "/v1/devices/9"]);
  assert.ok(!container.textContent.includes("arty_dev_"));
  assert.match(container.textContent, /was taken back\. Update Arty's server first/);
});

test("a key is taken back only after the question", async () => {
  const arty = new FakeArty({ devices: [speaker] });
  const { container } = await opened(arty);
  button(container, "Take back Kitchen").click();
  assert.deepEqual(arty.sent, []);
  await button(container, "Take it back").click();
  await settle();
  assert.deepEqual(arty.sent, [["DELETE", "/v1/devices/4", undefined]]);
  assert.match(container.textContent, /taken back and stopped working/);
  assert.match(container.textContent, /Keys \(0\)/);
});

test("Arty's own key is asked for where the server asks, once while the page is open", async () => {
  const arty = new FakeArty({ needsKey: true });
  const { container } = await opened(arty);
  await make(container, "Kitchen");
  const input = labelled(container, "Arty's own key");
  assert.equal(document.activeElement, input);
  input.value = "wrong";
  await submitWith(container, input);
  assert.match(container.textContent, /only Arty's own key can make device keys/);
  input.value = OWNER_KEY;
  await submitWith(container, input);
  assert.ok(container.textContent.includes(HOME_KEY));
  assert.equal(labelled(container, "Arty's own key"), undefined);
  button(container, "Done, hide it").click();
  await make(container, "Hall");
  assert.equal(arty.sent.length, 2);
  assert.deepEqual(arty.keys, ["wrong", OWNER_KEY]);
  const inApp = await opened(new FakeArty({ needsKey: true, settings: { native: true } }));
  await make(inApp.container, "Kitchen");
  assert.ok(labelled(inApp.container, "Arty's own key"));
});

test("without a connection the list has Try again, and a lost answer warns of a key nobody saw", async () => {
  const arty = new FakeArty();
  arty.fail.GET = new ArtyError(0, "Can't reach Arty.");
  const { container } = await opened(arty);
  assert.match(container.textContent, /Can't reach Arty\./);
  arty.fail = { POST: new ArtyError(0, "Can't reach Arty.") };
  await button(container, "Try again").click();
  await settle();
  assert.match(container.textContent, /Keys \(0\)/);
  await make(container, "Kitchen");
  assert.match(container.textContent, /Can't reach Arty\. If a key you never saw is in the list below, take it back\./);
  arty.fail = { POST: new ArtyError(429, "too many device keys are live") };
  await make(container, "Kitchen");
  assert.match(container.textContent, /too many device keys are live/);
  assert.doesNotMatch(container.textContent, /never saw/);
});

test("a hundred keys with long names are all listed", async () => {
  const devices = Array.from({ length: 100 }, (_, place) => ({ ...speaker, id: place, name: `${"k".repeat(77)}${place}` }));
  const { container } = await opened(new FakeArty({ devices }));
  assert.match(container.textContent, /Keys \(100\)/);
  assert.ok(devices.every(({ name }) => button(container, `Take back ${name}`)));
});
