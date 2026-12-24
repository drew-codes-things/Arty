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
    this.files = [];
    this.disabled = false;
    this.clicked = 0;
    this.classList = { add() {}, remove() {}, toggle() {} };
    this.dataset = {};
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = children; }
  click() { this.clicked += 1; }
  get innerHTML() { throw new Error("a persona file must not go through innerHTML"); }
  set innerHTML(value) { throw new Error("a persona file must not go through innerHTML"); }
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

function find(element, wanted) {
  if (typeof element === "string") return null;
  if (wanted(element)) return element;
  for (const child of element.children) {
    const found = find(child, wanted);
    if (found) return found;
  }
  return null;
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 5));
const labelled = (page, name) => find(page, (element) => element.attributes["aria-label"] === name);
const button = (page, label) => find(page, (element) => element.tag === "button" && texts(element).join("") === label);
const FILE = { kind: "arty-persona", version: 1, persona: "Speak like a pirate <b>now</b>" };
const chosen = (file) => ({ name: "pirate.json", size: 90, text: async () => JSON.stringify(file) });
const IMPORT = { id: "aa11", from: "Pirate", time: 1766390000, persona: FILE.persona, settings: ["think"], facts: 2 };

class FakeBrain {
  constructor(imports = []) {
    this.state = { imports, memory_waiting: false };
    this.calls = [];
  }
  async personaImports() {
    if (this.refuse) throw this.refuse;
    return this.state;
  }
  async exportPersona(memory) {
    this.calls.push(["export", memory]);
    return { file: FILE, filename: "arty-persona-2026-12-22.json", warning: "Read the file first.", hidden: 2, left_out: 0, would_be_refused: [] };
  }
  async previewPersona(file, memory) {
    this.calls.push(["preview", file, memory]);
    if (this.previewError) throw this.previewError;
    return { preview: "token-1", from: "Pirate", changes: ["Arty will talk in the style shown here."], nothing: false, persona: file.persona,
      settings: [{ name: "think", label: "Thinking before it answers", now: "auto", after: "on" }],
      memory: memory ? [{ name: "Robin (imported)", facts: ["Keeps a parrot"] }] : [], left_out: ["Settings that stay: approval."], undo: "Undo puts it back." };
  }
  async importPersona(file, memory, preview) {
    this.calls.push(["import", file, memory, preview]);
    if (this.importError) throw this.importError;
    this.state = { ...this.state, imports: [IMPORT] };
    return { import: IMPORT };
  }
  async undoPersona(id) {
    this.calls.push(["undo", id]);
    this.state = { ...this.state, imports: [] };
    return { imports: [], warning: "1 fact you had confirmed stayed." };
  }
  async forgetPersonaMemory() {
    this.calls.push(["forget"]);
    return { imports: this.state.imports };
  }
}

async function opened(brain) {
  const { toast } = fakePage();
  const { renderPersonaFile } = await import("../js/personafilepage.js");
  const page = new FakeElement("div");
  await renderPersonaFile(page, brain);
  return { page, toast };
}

async function choose(page, file) {
  const input = labelled(page, "Persona file to load");
  input.files = [file];
  input.listeners.change();
  await settle();
}

test("the API calls the persona routes", async () => {
  const { ArtyApi } = await import("../js/api.js");
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push([options.method, url.replace("https://arty.example", ""), options.body ? JSON.parse(options.body) : null]);
    return { status: 200, type: "basic", text: async () => "{}", json: async () => ({}) };
  };
  const api = new ArtyApi({ apiKey: "app-key", accessId: "", accessSecret: "" }, { fetchImpl, base: "https://arty.example" });
  await api.personaImports();
  await api.exportPersona(true);
  await api.previewPersona(FILE, false);
  await api.importPersona(FILE, true, "token-1");
  await api.undoPersona("aa11");
  await api.forgetPersonaMemory();
  assert.deepEqual(calls, [
    ["GET", "/v1/persona", null], ["POST", "/v1/persona/export", { memory: true }],
    ["POST", "/v1/persona/preview", { file: FILE, memory: false }],
    ["POST", "/v1/persona/import", { file: FILE, memory: true, preview: "token-1" }],
    ["POST", "/v1/persona/undo", { id: "aa11" }], ["POST", "/v1/persona/forget-memory", {}],
  ]);
});

test("a file that is too large or isn't JSON is refused before it is sent", async () => {
  const { readPersonaFile, MOST_FILE_BYTES } = await import("../js/personafile.js");
  await assert.rejects(readPersonaFile({ size: MOST_FILE_BYTES + 1, text: async () => "{}" }), /too large/);
  await assert.rejects(readPersonaFile({ size: 5, text: async () => "hello" }), /isn't a persona file/);
  await assert.rejects(readPersonaFile({ size: 5, text: async () => "[1]" }), /isn't a persona file/);
  assert.deepEqual(await readPersonaFile(chosen(FILE)), FILE);
});

test("saving leaves the memory out unless ticked, and warns when it is ticked", async () => {
  const brain = new FakeBrain();
  const { page } = await opened(brain);
  const saved = [];
  globalThis.URL.createObjectURL = (blob) => { saved.push(blob); return "blob:1"; };
  assert.equal(labelled(page, "Include what Arty remembers").checked, false);
  await button(page, "Save the file").listeners.click();
  labelled(page, "Include what Arty remembers").checked = true;
  await button(page, "Save the file").listeners.click();
  assert.deepEqual(brain.calls, [["export", false], ["export", true]]);
  assert.deepEqual(JSON.parse(await saved[0].text()), FILE);
  assert.match(texts(page).join(" "), /Anyone who gets the file can read it/);
  assert.match(texts(page).join(" "), /Read the file first\..*2 private things were hidden/);
});

test("choosing a file shows the whole preview and changes nothing yet", async () => {
  const brain = new FakeBrain();
  const { page } = await opened(brain);
  await choose(page, chosen(FILE));
  const shown = texts(page).join(" ");
  for (const part of ["Arty will talk in the style shown here.", FILE.persona, "Settings that stay: approval.", "Undo puts it back."]) {
    assert.ok(shown.includes(part), part);
  }
  assert.deepEqual(brain.calls, [["preview", FILE, false]]);
});

test("one tap uses exactly the file and the preview that were shown", async () => {
  const brain = new FakeBrain();
  const { page } = await opened(brain);
  await choose(page, chosen(FILE));
  labelled(page, "Also use the memory in the file").checked = true;
  labelled(page, "Also use the memory in the file").listeners.change();
  await settle();
  assert.ok(texts(page).includes("Keeps a parrot"));
  await button(page, "Use this").listeners.click();
  assert.deepEqual(brain.calls.at(-1), ["import", FILE, true, "token-1"]);
  assert.equal(button(page, "Use this"), null);
  assert.ok(button(page, "Undo"));
});

test("a preview that comes back late doesn't replace the newer one", async () => {
  const brain = new FakeBrain();
  const waiting = [];
  brain.previewPersona = (file) => new Promise((resolve) => waiting.push(() => resolve({ preview: file.persona, from: file.persona, changes: [],
    nothing: false, persona: file.persona, settings: [], memory: [], left_out: [], undo: "" })));
  const { page } = await opened(brain);
  await choose(page, chosen({ ...FILE, persona: "older" }));
  await choose(page, chosen({ ...FILE, persona: "newer" }));
  waiting[1]();
  await settle();
  waiting[0]();
  await settle();
  await button(page, "Use this").listeners.click();
  assert.deepEqual(brain.calls.at(-1), ["import", { ...FILE, persona: "newer" }, false, "newer"]);
});

test("a refused file says why and can't be used", async () => {
  const brain = new FakeBrain();
  brain.previewError = new Error("This persona does more than set a style.");
  const { page } = await opened(brain);
  await choose(page, chosen(FILE));
  assert.ok(texts(page).join(" ").includes("This persona does more than set a style."));
  assert.equal(button(page, "Use this"), null);
});

test("a file that would change nothing has no button to use it", async () => {
  const brain = new FakeBrain();
  const { page } = await opened(brain);
  brain.previewPersona = async () => ({ preview: "x", from: "Pirate", changes: ["This file would change nothing."], nothing: true, persona: "",
    settings: [], memory: [], left_out: [], undo: "" });
  await choose(page, chosen(FILE));
  assert.equal(button(page, "Use this"), null);
});

test("undo takes the newest import and tells what stayed", async () => {
  const older = { ...IMPORT, id: "bb22", from: "Older" };
  const brain = new FakeBrain([IMPORT, older]);
  const { page } = await opened(brain);
  assert.ok(texts(page).join(" ").includes("Older"));
  const undo = button(page, "Undo");
  await undo.listeners.click();
  await undo.listeners.click();
  assert.deepEqual(brain.calls, [["undo", "aa11"]]);
  assert.ok(texts(page).join(" ").includes("1 fact you had confirmed stayed."));
});

test("all imported memory can be removed at once", async () => {
  const brain = new FakeBrain([IMPORT]);
  const { page } = await opened(brain);
  const remove = button(page, "Remove all imported memory");
  await remove.listeners.click();
  await remove.listeners.click();
  assert.deepEqual(brain.calls, [["forget"]]);
});

test("a phone with its own key is told what is missing", async () => {
  const brain = new FakeBrain();
  brain.refuse = new Error("only Arty's own key can share, load or undo a persona");
  const { page } = await opened(brain);
  assert.ok(texts(page).join(" ").includes("only Arty's own key"));
  assert.equal(button(page, "Save the file"), null);
});

test("More opens Persona file and the worker caches the new scripts under the new name", () => {
  const app = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");
  const worker = readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  assert.match(app, /personafile: renderPersonaFile/);
  assert.match(app, /page\("personafile", "Persona file"\)/);
  assert.match(worker, /"js\/personafile\.js", "js\/personafilepage\.js"/);
  assert.match(worker, /const CACHE = "arty-ios-v40";/);
});
