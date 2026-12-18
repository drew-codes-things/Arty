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
  get innerHTML() { throw new Error("watchers must not go through innerHTML"); }
  set innerHTML(value) { throw new Error("watchers must not go through innerHTML"); }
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
const buttonNamed = (made, text) => made.filter((element) => element.tag === "button" && texts(element).includes(text)).at(-1);

const KINDS = { model_server: { label: "Model server answers", takes: "url", min_minutes: 5 },
  disk_space: { label: "Disk has room", takes: null, min_minutes: 10 } };
const LIMITS = { max_watchers: 10, max_checks_per_hour: 60, cooldown_minutes: 30 };

class FakeBrain {
  constructor(watchers) {
    this.items = watchers;
    this.calls = [];
  }
  async watchers() { return { watchers: this.items, kinds: KINDS, limits: LIMITS }; }
  async addWatcher(body) {
    this.calls.push(["add", body]);
    if (this.refuse) throw this.refuse;
    this.items = [...this.items, { id: 9, enabled: true, state: "unknown", detail: "", name: body.name }];
    return this.items.at(-1);
  }
  async changeWatcher(id, changes) {
    this.calls.push(["change", id, changes]);
    this.items = this.items.map((item) => (item.id === id ? { ...item, ...changes } : item));
    return {};
  }
  async deleteWatcher(id) {
    this.calls.push(["delete", id]);
    this.items = this.items.filter((item) => item.id !== id);
    return { ok: true };
  }
}

const SERVER = { id: 1, name: "<i>Models</i>", kind: "model_server", enabled: true, state: "failing", detail: "no answer" };

test("the API has the watcher calls", async () => {
  const { ArtyApi } = await import("../js/api.js");
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, ...options });
    return { status: 200, type: "basic", text: async () => "{}", json: async () => ({}) };
  };
  const api = new ArtyApi({ apiKey: "app-key", accessId: "", accessSecret: "" }, { fetchImpl, base: "https://arty.example" });
  await api.watchers();
  await api.addWatcher({ name: "x" });
  await api.changeWatcher(3, { enabled: false });
  await api.deleteWatcher(3);
  assert.deepEqual(calls.map((call) => [call.method, call.url]), [
    ["GET", "https://arty.example/v1/watchers"], ["POST", "https://arty.example/v1/watchers"],
    ["PUT", "https://arty.example/v1/watchers/3"], ["DELETE", "https://arty.example/v1/watchers/3"]]);
});

test("the form fields become the body, leaving blanks out", async () => {
  const { newWatcherBody, stateLine } = await import("../js/watchersettings.js");
  assert.deepEqual(newWatcherBody({ kind: "model_server", name: " Models ", target: " http://a.example ", interval: "10", threshold: "", urgent: true }),
    { kind: "model_server", name: "Models", urgent: true, target: "http://a.example", interval_minutes: 10 });
  assert.deepEqual(newWatcherBody({ kind: "disk_space", name: "Disk", target: "", interval: "", threshold: "92", urgent: false }),
    { kind: "disk_space", name: "Disk", urgent: false, threshold: 92 });
  assert.equal(stateLine({ enabled: true, state: "failing", detail: "no answer" }), "failing: no answer");
  assert.equal(stateLine({ enabled: false, state: "ok", detail: "" }), "paused");
  assert.equal(stateLine({ enabled: true, state: "unknown", detail: "" }), "not checked yet");
});

test("watchers are shown as text, never markup, with the limits", async () => {
  fakePage();
  const { renderWatchers } = await import("../js/watchersettings.js");
  const container = new FakeElement("div");
  await renderWatchers(container, new FakeBrain([SERVER]));
  const shown = texts(container).join(" ");
  assert.match(shown, /<i>Models<\/i>/);
  assert.match(shown, /failing: no answer/);
  assert.match(shown, /Up to 10 watchers and 60 checks an hour/);
});

test("Pause changes the watcher and the list refreshes", async () => {
  const { made } = fakePage();
  const { renderWatchers } = await import("../js/watchersettings.js");
  const brain = new FakeBrain([SERVER]);
  await renderWatchers(new FakeElement("div"), brain);
  buttonNamed(made, "Pause").listeners.click({ currentTarget: buttonNamed(made, "Pause") });
  await settle();
  await settle();
  assert.deepEqual(brain.calls, [["change", 1, { enabled: false }]]);
  assert.ok(buttonNamed(made, "Resume"));
});

test("Delete needs a second tap", async () => {
  const { made } = fakePage();
  const { renderWatchers } = await import("../js/watchersettings.js");
  const brain = new FakeBrain([SERVER]);
  await renderWatchers(new FakeElement("div"), brain);
  const button = buttonNamed(made, "Delete");
  await button.listeners.click();
  assert.deepEqual(brain.calls, []);
  await button.listeners.click();
  await settle();
  assert.deepEqual(brain.calls, [["delete", 1]]);
});

test("adding sends the form and a refusal shows the brain's reason", async () => {
  const { made, toast } = fakePage();
  const { renderWatchers } = await import("../js/watchersettings.js");
  const { ArtyError } = await import("../js/api.js");
  const brain = new FakeBrain([]);
  await renderWatchers(new FakeElement("div"), brain);
  labelled(made, "What to watch").value = "model_server";
  labelled(made, "Name").value = "Models";
  labelled(made, "Address or owner/name").value = "http://a.example";
  labelled(made, "Urgent").checked = true;
  const submit = () => made.filter((element) => element.tag === "form").at(-1).listeners.submit({ preventDefault() {} });
  submit();
  await settle();
  await settle();
  assert.deepEqual(brain.calls[0], ["add", { kind: "model_server", name: "Models", urgent: true, target: "http://a.example" }]);
  assert.match(toast.textContent, /Saved/);
  brain.refuse = new ArtyError(400, "I check this at most every 5 minutes");
  submit();
  await settle();
  assert.match(toast.textContent, /at most every 5 minutes/);
});

test("More opens Watchers and the worker caches the new script", () => {
  const app = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");
  const worker = readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  assert.match(app, /watchers: renderWatchers/);
  assert.match(app, /page\("watchers", "Watchers"\)/);
  assert.match(worker, /"js\/watchersettings\.js"/);
});
