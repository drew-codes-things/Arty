import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const OWNER_KEY = "made-up-owner-key";
const SENTENCE = "Arty could change lock.front after a yes from you each time.";
const MAY_CHANGE = "Arty may also lock or unlock it, which can do harm if it goes wrong, so it asks you every time.";

class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, children: [], listeners: {}, attributes: {}, textContent: "", value: "", checked: false, hidden: false,
      disabled: false, dataset: {}, classList: { add() {}, remove() {} } });
  }
  get id() { return this.attributes.id ?? ""; }
  setAttribute(name, value) {
    this.attributes[name] = value;
    if (name === "hidden" || name === "disabled") this[name] = true;
  }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = children; }
  focus() { globalThis.document.focused = this; }
  scrollIntoView() {}
  set innerHTML(value) { throw new Error("names of the home must not go through innerHTML"); }
}

const inside = (element) => element.children.filter((child) => typeof child !== "string").flatMap((child) => [child, ...inside(child)]);
const wordsOf = (element) => [element.textContent, ...element.children.map((child) => (typeof child === "string" ? child : wordsOf(child)))].join("");
const settle = async () => { for (let turn = 0; turn < 6; turn += 1) await new Promise((resolve) => setTimeout(resolve, 0)); };
const press = async (container, label) => {
  inside(container).find((element) => element.tag === "button" && wordsOf(element) === label).listeners.click();
  await settle();
};
const submit = async (container, place = 0) => {
  inside(container).filter((element) => element.tag === "form").at(place).listeners.submit({ preventDefault() {} });
  await settle();
};
const cards = (container) => inside(container).filter((element) => element.attributes.role === "group" && wordsOf(element).includes("Arty may use"));
const card = (container, name) => cards(container).find((element) => wordsOf(element).startsWith(name));
const ticks = (container, name) => inside(card(container, name)).filter((element) => element.tag === "label")
  .map((label) => ({ label, box: inside(label).find((element) => element.tag === "input") }));
const setTick = (box, isOn) => {
  box.checked = isOn;
  box.listeners.change?.();
};
const search = (container) => inside(container).find((element) => element.attributes.type === "search");

const LAMP = { id: "light.desk", name: "Desk lamp", room: "Study", kind: "Light", may: "Arty can read it and, after your yes, turn it on or off.", change: "" };
const LOCK = { id: "lock.front", name: "Front lock", room: "Hall", kind: "Lock", may: "Arty can read it.", change: MAY_CHANGE };
const many = (count) => Array.from({ length: count }, (_, place) => ({ ...LAMP, id: `light.a${place}`, name: `Lamp ${place}`, room: place % 2 ? "Attic" : "Cellar" }));
const view = (value = {}, more = {}) => ({ group: "home", revision: "h1", can_change: true, why_not: "", home_answers: true, why_no_list: "", notes: [], devices: [LAMP, LOCK],
  settings: [{ name: "home_devices", label: "Devices Arty may use", help: "Tick what Arty may use.", kind: "home_devices", value, is_set: true, limits: { most: 60 }, fixed: [] }], ...more });

class FakeArty {
  constructor(shown, answers = []) { Object.assign(this, { shown, answers, sent: [] }); }
  async settingsOverview() { return { groups: [{ id: "home", label: "Home devices" }], can_change: true, why_not: "", safety_floors: [], file_only: [], services: [] }; }
  async settingsGroup() { return this.shown; }
  async saveSettings(group, change) {
    this.sent.push({ group, ...change });
    const answer = this.answers.shift();
    if (answer instanceof Error) throw answer;
    return answer;
  }
}

async function refusal(status, answer) {
  const { ArtyError } = await import("../js/api.js");
  return Object.assign(new ArtyError(status, answer.error?.message ?? "refused"), { answer });
}

async function opened(arty) {
  const toast = new FakeElement("div");
  globalThis.Node = FakeElement;
  globalThis.document = { focused: null, createElement: (tag) => new FakeElement(tag), getElementById: () => toast };
  const container = new FakeElement("div");
  const { renderSettingsHome } = await import("../js/settingspages.js");
  await renderSettingsHome(container, arty);
  await press(container, "Home devices");
  return container;
}

test("each device shows its name, room, kind and what Arty may do, and nothing is ticked at the start", async () => {
  const container = await opened(new FakeArty(view()));
  assert.equal(cards(container).length, 2);
  for (const part of ["Desk lamp", "Study", "Light", "light.desk", LAMP.may]) assert.ok(wordsOf(card(container, "Desk lamp")).includes(part), part);
  assert.deepEqual(["Desk lamp", "Front lock"].flatMap((name) => ticks(container, name).map(({ box }) => box.checked)), [false, false, false]);
});

test("only a device that can do harm has a second tick, which shows once the first is on and is off again after it", async () => {
  const container = await opened(new FakeArty(view()));
  assert.equal(ticks(container, "Desk lamp").length, 1);
  const [use, change] = ticks(container, "Front lock");
  assert.equal(change.label.hidden, true);
  setTick(use.box, true);
  assert.equal(change.label.hidden, false);
  assert.equal(change.box.checked, false);
  assert.equal(wordsOf(change.label), MAY_CHANGE);
  setTick(change.box, true);
  setTick(use.box, false);
  setTick(use.box, true);
  assert.equal(change.box.checked, false);
});

test("the second tick is only shown on and only sent when the user put it there", async () => {
  const arty = new FakeArty(view({ "lock.front": "allowed" }), [view(), view()]);
  const container = await opened(arty);
  const [use, change] = ticks(container, "Front lock");
  assert.deepEqual([use.box.checked, change.box.checked, change.label.hidden], [true, false, false]);
  setTick(ticks(container, "Desk lamp")[0].box, true);
  await submit(container);
  assert.deepEqual(arty.sent[0].values, { home_devices: { "light.desk": "allowed", "lock.front": "allowed" } });
});

test("a second tick given before stays, and goes with the first", async () => {
  const arty = new FakeArty(view({ "lock.front": "may change" }), [view()]);
  const container = await opened(arty);
  const [use, change] = ticks(container, "Front lock");
  assert.deepEqual([use.box.checked, change.box.checked, change.label.hidden], [true, true, false]);
  setTick(use.box, false);
  assert.deepEqual([change.box.checked, change.label.hidden], [false, true]);
  setTick(use.box, true);
  setTick(ticks(container, "Desk lamp")[0].box, true);
  await submit(container);
  assert.deepEqual(arty.sent[0].values, { home_devices: { "light.desk": "allowed", "lock.front": "allowed" } });
});

test("saving sends every tick, and the second one asks and wants the key typed", async () => {
  const saved = { ...view({ "light.desk": "allowed", "lock.front": "may change" }, { revision: "h2" }), saved: true, warning: "" };
  const arty = new FakeArty(view({ "light.desk": "allowed" }), [
    await refusal(409, { error: { message: SENTENCE }, type: "needs_yes", asks: [{ setting: "home_devices", sentence: SENTENCE }] }), saved]);
  const container = await opened(arty);
  const [use, change] = ticks(container, "Front lock");
  setTick(use.box, true);
  setTick(change.box, true);
  await submit(container);
  assert.deepEqual(arty.sent[0], { group: "home", revision: "h1", values: { home_devices: { "light.desk": "allowed", "lock.front": "may change" } } });
  assert.ok(wordsOf(container).includes(SENTENCE));
  inside(container).find((element) => element.attributes.type === "password").value = OWNER_KEY;
  await submit(container, 1);
  assert.deepEqual([arty.sent[1].agreed, arty.sent[1].owner_key], [[SENTENCE], OWNER_KEY]);
  assert.equal(ticks(container, "Front lock")[1].box.checked, true);
});

test("the search shows with more than 20 devices, looks at name, room, kind and id, and keeps what is ticked", async () => {
  assert.equal(search(await opened(new FakeArty(view({}, { devices: many(20) })))), undefined);
  const arty = new FakeArty(view({}, { devices: many(21) }), [view()]);
  const container = await opened(arty);
  const told = () => wordsOf(inside(container).find((element) => element.attributes.role === "status"));
  const type = (text) => {
    search(container).value = text;
    search(container).listeners.input();
  };
  const seen = () => cards(container).filter((element) => !element.hidden).length;
  assert.equal(told(), "21 devices");
  setTick(ticks(container, "Lamp 0")[0].box, true);
  type("attic LAMP");
  assert.deepEqual([seen(), told()], [10, "10 of 21 devices"]);
  type("light.a7");
  assert.equal(seen(), 1);
  type("no such thing");
  assert.deepEqual([seen(), told()], [0, "No device matches."]);
  let isStopped = false;
  search(container).listeners.keydown({ key: "Enter", preventDefault() { isStopped = true; } });
  assert.equal(isStopped, true);
  await submit(container);
  assert.deepEqual(arty.sent[0].values, { home_devices: { "light.a0": "allowed" } });
});

test("why there is no list and what is missing are said in the brain's words", async () => {
  const off = await opened(new FakeArty(view({ "light.desk": "allowed" }, { home_answers: false, why_no_list: "Home Assistant can't be reached.", devices: [LAMP] })));
  assert.ok(wordsOf(off).includes("Home Assistant can't be reached."));
  assert.equal(ticks(off, "Desk lamp")[0].box.checked, true);
  assert.ok(wordsOf(await opened(new FakeArty(view({}, { notes: ["The rooms aren't shown."] })))).includes("The rooms aren't shown."));
  assert.ok(wordsOf(await opened(new FakeArty(view({}, { devices: [] })))).includes("has no devices"));
});

test("a refused device is told beside it, also when the search hid it", async () => {
  const arty = new FakeArty(view({}, { devices: [...many(21), LOCK] }), [await refusal(400, { problems: { "home_devices/lock.front": "Not this one." } })]);
  const container = await opened(arty);
  setTick(ticks(container, "Front lock")[0].box, true);
  search(container).value = "attic";
  search(container).listeners.input();
  await submit(container);
  assert.ok(wordsOf(card(container, "Front lock")).includes("Not this one."));
  assert.equal(card(container, "Front lock").hidden, false);
});

test("each tick names its device, and a screen reader hears what it does", async () => {
  const container = await opened(new FakeArty(view()));
  const ids = new Map(inside(container).filter((element) => element.id).map((element) => [element.id, wordsOf(element)]));
  const [use, change] = ticks(container, "Front lock");
  assert.equal(wordsOf(use.label), "Arty may use Front lock");
  const described = ({ box }) => box.attributes["aria-describedby"].split(" ").map((id) => ids.get(id)).join(" ");
  assert.ok(described(use).includes("Arty can read it."));
  assert.ok(described(change).includes("Front lock"));
  assert.equal(ids.get(card(container, "Front lock").attributes["aria-labelledby"]), "Front lock");
});

test("the page works offline and names of the home are only ever text", () => {
  assert.ok(readFileSync(new URL("../sw.js", import.meta.url), "utf8").includes('"js/homedevices.js"'));
  assert.doesNotMatch(readFileSync(new URL("../js/homedevices.js", import.meta.url), "utf8"), /innerHTML/);
});
