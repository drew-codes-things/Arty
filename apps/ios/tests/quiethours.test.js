import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.textContent = "";
    this.value = "";
    this.checked = false;
    this.hidden = false;
    this.disabled = false;
    this.classList = { add() {}, remove() {} };
    this.dataset = {};
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = children; }
  get innerHTML() { throw new Error("quiet hours must not go through innerHTML"); }
  set innerHTML(value) { throw new Error("quiet hours must not go through innerHTML"); }
}

function fakePage() {
  const made = [];
  const toast = new FakeElement("div");
  globalThis.Node = FakeElement;
  globalThis.document = {
    createElement(tag) { const element = new FakeElement(tag); made.push(element); return element; },
    getElementById() { return toast; },
  };
  return { made, toast };
}

function texts(element) {
  return element.children.flatMap((child) => (typeof child === "string" ? [child] : texts(child)));
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
const labelled = (made, name) => made.find((element) => element.attributes["aria-label"] === name);

const URGENT = [{ id: "needs_you", label: "Arty needs your decision" }, { id: "disk_full", label: "The disk is nearly full" }];

class FakeBrain {
  constructor(state = {}) {
    this.state = { enabled: false, timezone: "UTC", windows: [], held: 0, urgent: URGENT, quiet_now: false, ...state };
    this.saved = [];
  }
  async quietHours() { return this.state; }
  async saveQuietHours(body) {
    this.saved.push(body);
    if (this.refuse) throw this.refuse;
    this.state = { ...this.state, ...body };
    return body;
  }
}

test("the API reads and saves the quiet hours", async () => {
  const { ArtyApi } = await import("../js/api.js");
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, ...options });
    return { status: 200, type: "basic", text: async () => "{}", json: async () => ({}) };
  };
  const api = new ArtyApi({ apiKey: "app-key", accessId: "", accessSecret: "" }, { fetchImpl, base: "https://arty.example" });
  await api.quietHours();
  await api.saveQuietHours({ enabled: true });
  assert.equal(calls[0].url, "https://arty.example/v1/quiet-hours");
  assert.equal(calls[1].method, "PUT");
  assert.deepEqual(JSON.parse(calls[1].body), { enabled: true });
  assert.equal(calls[1].headers.Authorization, "Bearer app-key");
});

test("the form is turned into one quiet window, or none when no day is picked", async () => {
  const { quietBody } = await import("../js/quiethours.js");
  assert.deepEqual(quietBody({ enabled: true, timezone: " Europe/London ", days: ["mon", "tue"], start: "22:00", end: "07:00" }),
    { enabled: true, timezone: "Europe/London", windows: [{ days: ["mon", "tue"], start: "22:00", end: "07:00" }] });
  assert.deepEqual(quietBody({ enabled: false, timezone: "UTC", days: [], start: "22:00", end: "07:00" }),
    { enabled: false, timezone: "UTC", windows: [] });
});

test("the screen lists the urgent alerts and the held count as text, never markup", async () => {
  const { made } = fakePage();
  const { renderQuietHours } = await import("../js/quiethours.js");
  const container = new FakeElement("div");
  await renderQuietHours(container, new FakeBrain({ held: 3, urgent: [{ id: "x", label: "<b>Disk</b> is full" }] }));
  const shown = texts(container).join(" ");
  assert.match(shown, /<b>Disk<\/b> is full/);
  assert.match(shown, /3 held right now/);
  assert.ok(made.some((element) => element.tag === "li"));
});

test("saving sends the picked days, times and zone and shows the saved toast", async () => {
  const { made, toast } = fakePage();
  const { renderQuietHours } = await import("../js/quiethours.js");
  const brain = new FakeBrain();
  await renderQuietHours(new FakeElement("div"), brain);
  labelled(made, "Use quiet hours").checked = true;
  labelled(made, "Time zone").value = "Europe/London";
  labelled(made, "Quiet from").value = "23:00";
  labelled(made, "Quiet until").value = "06:30";
  for (const name of ["Mon", "Sat"]) labelled(made, name).checked = true;
  made.filter((element) => element.tag === "form").at(-1).listeners.submit({ preventDefault() {} });
  await settle();
  await settle();
  assert.deepEqual(brain.saved, [{ enabled: true, timezone: "Europe/London",
    windows: [{ days: ["mon", "sat"], start: "23:00", end: "06:30" }] }]);
  assert.match(toast.textContent, /Saved/);
});

test("a refused save shows the brain's reason", async () => {
  const { made, toast } = fakePage();
  const { renderQuietHours } = await import("../js/quiethours.js");
  const { ArtyError } = await import("../js/api.js");
  const brain = new FakeBrain();
  brain.refuse = new ArtyError(400, "that isn't a time zone I know");
  await renderQuietHours(new FakeElement("div"), brain);
  made.filter((element) => element.tag === "form").at(-1).listeners.submit({ preventDefault() {} });
  await settle();
  assert.match(toast.textContent, /time zone/);
});

test("a window that already exists is shown for editing", async () => {
  const { made } = fakePage();
  const { renderQuietHours } = await import("../js/quiethours.js");
  await renderQuietHours(new FakeElement("div"), new FakeBrain({ enabled: true, timezone: "Asia/Tokyo",
    windows: [{ days: ["fri"], start: "21:00", end: "05:00" }] }));
  assert.equal(labelled(made, "Time zone").value, "Asia/Tokyo");
  assert.equal(labelled(made, "Quiet from").value, "21:00");
  assert.equal(labelled(made, "Quiet until").value, "05:00");
  assert.equal(labelled(made, "Fri").attributes.checked, "");
  assert.equal(labelled(made, "Mon").attributes.checked, undefined);
});

test("More opens Quiet hours and the worker caches the new script under the new name", () => {
  const app = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");
  const worker = readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  assert.match(app, /quiethours: renderQuietHours/);
  assert.match(app, /page\("quiethours", "Quiet hours"\)/);
  assert.match(worker, /"js\/quiethours\.js"/);
  assert.match(worker, /const CACHE = "arty-ios-v35";/);
});
