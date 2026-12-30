import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const PAGE = "Extra runtimes";
const QUESTION = 'Install "Quick runtime"? The engine says the download is "1.2 GB" and its licence is "Apache-2.0".';
const TOO_LITTLE = "needs 512 GB of memory, you have 31 GB";

class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, children: [], listeners: {}, attributes: {}, textContent: "", value: "", className: "", hidden: false, disabled: false,
      dataset: {}, classList: { add() {}, remove() {} } });
  }
  setAttribute(name, value) {
    this.attributes[name] = value;
    if (name === "hidden" || name === "disabled") this[name] = true;
  }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = children; }
  focus() { globalThis.document.focused = this; }
  scrollIntoView() {}
  set innerHTML(value) { throw new Error("the engine's words must not go through innerHTML"); }
}

const inside = (element) => element.children.filter((child) => typeof child !== "string").flatMap((child) => [child, ...inside(child)]);
const wordsOf = (element) => [element.textContent, ...element.children.map((child) => (typeof child === "string" ? child : wordsOf(child)))].join("");
const settle = async () => { for (let turn = 0; turn < 6; turn += 1) await new Promise((resolve) => setTimeout(resolve, 0)); };
const buttons = (container, label) => inside(container).filter((element) => element.tag === "button" && wordsOf(element) === label);
const press = async (container, label) => {
  const [found] = buttons(container, label);
  assert.ok(found && !found.disabled, label);
  found.listeners.click();
  await settle();
};
const cards = (container) => inside(container).filter((element) => element.tag === "section");
const states = (card) => inside(card).filter((element) => element.className.startsWith("requirement-state ")).map(wordsOf);

const marksOf = (card) => inside(card).filter((element) => element.className === "runtime-marks").flatMap((element) => element.children.map(wordsOf));

const RECORDED = JSON.parse(readFileSync(new URL("../../../brain/tests/fixtures/engine_extra_runtimes.json", import.meta.url), "utf8"));
const [QUICK, ODD, BIG, LATER] = RECORDED.runtimes;
const quick = (more = {}) => ({ ...QUICK, ...more });
const big = (more = {}) => ({ ...BIG, requirements: [...BIG.requirements, ...ODD.requirements], ...more });
const later = (more = {}) => ({ ...LATER, ...more });
const listing = (more = {}) => ({ ...RECORDED, runtimes: [quick(), big()], models: [{ name: "home:14b", label: "Home" }, { name: "tiny:1b", label: "tiny:1b" }],
  installing: null, last_install: null, ...more });
const NONE_BEST = { id: null, why: "nothing fits" };

async function refusal(status, error) {
  const { ArtyError } = await import("../js/api.js");
  return Object.assign(new ArtyError(status, error.message), { answer: { error } });
}

class FakeArty {
  constructor(lists, answers = []) { Object.assign(this, { lists, answers, asked: [], sent: [] }); }
  async settingsOverview() { return { groups: [], can_change: true, why_not: "", safety_floors: [], file_only: [], services: [] }; }
  async extraRuntimes(model) {
    this.asked.push(model);
    const found = this.lists.length > 1 ? this.lists.shift() : this.lists[0];
    if (found instanceof Error) throw found;
    return found;
  }
  async changeExtraRuntimes(change) {
    this.sent.push(change);
    const answer = this.answers.shift();
    if (answer instanceof Error) throw answer;
    return answer;
  }
}

async function opened(arty) {
  const toast = new FakeElement("div");
  globalThis.Node = FakeElement;
  globalThis.document = { focused: null, createElement: (tag) => new FakeElement(tag), getElementById: () => toast };
  const container = new FakeElement("div");
  const { renderSettingsHome } = await import("../js/settingspages.js");
  await renderSettingsHome(container, arty);
  await press(container, PAGE);
  return { container, toast };
}

async function pick(container, model) {
  const select = inside(container).find((element) => element.tag === "select");
  select.value = model;
  select.listeners.change();
  await settle();
}

test("every requirement says in words whether it is met and what this machine has", async () => {
  const { container } = await opened(new FakeArty([listing()]));
  const [first, second] = cards(container);
  assert.deepEqual(states(first), ["\u2713 Met", "\u2713 Met"]);
  assert.deepEqual(states(second), ["\u2715 Not met", "\u2713 Met", "? Not sure"]);
  assert.match(wordsOf(second), /Needs 512 GB of memory\. This machine: 31 GB/);
  assert.match(wordsOf(second), /Needs NVIDIA driver 580 or newer\. This machine: the driver version could not be read/);
  assert.match(wordsOf(container), /come from the engine/);
});

test("what can't be picked is greyed out with the reason and still shows its list", async () => {
  const { container } = await opened(new FakeArty([listing()]));
  const [first, second] = cards(container);
  assert.ok(second.className.includes("unavailable") && !first.className.includes("unavailable"));
  assert.ok(wordsOf(second).includes(`Can't be picked. The engine says: "${TOO_LITTLE}"`));
  assert.equal(buttons(second, "Install")[0].disabled, true);
  assert.equal(states(second).length, 3);
  const { container: without } = await opened(new FakeArty([listing({ runtimes: [big({ why_not: "" })], best_pick: NONE_BEST })]));
  assert.match(wordsOf(cards(without)[0]), /Can't be picked\. Not every requirement is met for certain\./);
});

test("the best pick is marked in words, and none is said as well", async () => {
  const { container } = await opened(new FakeArty([listing()]));
  assert.deepEqual(cards(container).map((card) => wordsOf(card).includes("Best pick")), [true, false]);
  assert.ok(!wordsOf(container).includes("stays the best choice"));
  const { container: without } = await opened(new FakeArty([listing({ best_pick: NONE_BEST })]));
  assert.match(wordsOf(without), /the normal runtime stays the best choice\. The engine says: "nothing fits"/);
});

test("installing asks with the server's question first and sends its code only after yes", async () => {
  const asks = await refusal(409, { type: "needs_approval", message: QUESTION, agree: "one-time" });
  const arty = new FakeArty([listing(), listing({ runtimes: [quick({ installed: true })], last_install: { id: "extra-3", name: "Quick runtime", ok: true, message: "" } })],
    [asks, { done: true }]);
  const { container } = await opened(arty);
  await press(container, "Install");
  assert.ok(wordsOf(container).includes(QUESTION));
  assert.deepEqual(arty.sent, [{ action: "install", id: "extra-3" }]);
  await press(container, "Yes, install it");
  assert.deepEqual(arty.sent[1], { action: "install", id: "extra-3", agreed: "one-time" });
  assert.match(wordsOf(container), /Quick runtime was installed\./);
  assert.ok(!wordsOf(container).includes(QUESTION));
});

test("no leaves everything as it is, and a new question is shown anew", async () => {
  const asks = (agree, message) => refusal(409, { type: "needs_approval", message, agree });
  const arty = new FakeArty([listing()], [await asks("a", "First?"), await asks("b", "Second?"), { done: true }]);
  const { container } = await opened(arty);
  await press(container, "Install");
  await press(container, "Yes, install it");
  assert.ok(wordsOf(container).includes("Second?") && !wordsOf(container).includes("First?"));
  await press(container, "No, leave it");
  assert.ok(!wordsOf(container).includes("Second?"));
  assert.equal(arty.sent.length, 2);
});

test("a running or failed install is told, and nothing else can be installed meanwhile", async () => {
  const { container } = await opened(new FakeArty([listing({ installing: { id: "extra-3", name: "Quick runtime" } })]));
  assert.match(wordsOf(container), /Quick runtime is being installed/);
  assert.ok(buttons(container, "Install").every((button) => button.disabled));
  const message = 'The engine says: "the disk is too full"';
  const { container: failed } = await opened(new FakeArty([listing({ last_install: { id: "extra-3", name: "Quick runtime", ok: false, message } })]));
  assert.ok(wordsOf(failed).includes(`Installing Quick runtime failed or broke off. ${message}`));
});

test("a model is picked first, then put on a runtime or back to normal", async () => {
  const arty = new FakeArty([listing({ runtimes: [quick({ installed: true })] })], [{ done: true }, { done: true }]);
  const { container, toast } = await opened(arty);
  assert.equal(buttons(container, "Use for this model")[0].disabled, true);
  assert.equal(buttons(container, "Back to the normal runtime")[0].disabled, true);
  assert.match(wordsOf(container), /Pick a model/);
  await pick(container, "home:14b");
  assert.deepEqual(arty.asked, ["", "home:14b"]);
  await press(container, "Use for this model");
  assert.match(toast.textContent, /Home runs on Quick runtime from its next start/);
  assert.deepEqual(arty.asked, ["", "home:14b", "home:14b"], "the page shows who uses it now");
  await press(container, "Back to the normal runtime");
  assert.deepEqual(arty.sent, [{ action: "use", id: "extra-3", model: "home:14b" }, { action: "normal", model: "home:14b" }]);
  assert.match(toast.textContent, /Home runs on the normal runtime/);
});

test("check again asks the engine to look again, for the picked model", async () => {
  const arty = new FakeArty([listing()], [listing({ runtimes: [big()] }), listing()]);
  const { container } = await opened(arty);
  await press(container, "Check again");
  assert.equal(cards(container).length, 1);
  await pick(container, "tiny:1b");
  await press(container, "Check again");
  assert.deepEqual(arty.sent, [{ action: "check" }, { action: "check", model: "tiny:1b" }]);
});

test("a refusal stands beside what was pressed, and an engine without a list is told with a way back", async () => {
  const arty = new FakeArty([listing()], [await refusal(409, { message: "The engine refused this." })]);
  const { container } = await opened(arty);
  await press(container, "Install");
  assert.match(wordsOf(cards(container)[0]), /The engine refused this\./);
  const { container: without } = await opened(new FakeArty([await refusal(404, { message: "This engine doesn't know extra runtimes." }), listing()]));
  assert.match(wordsOf(without), /doesn't know extra runtimes/);
  await press(without, "Try again");
  assert.equal(cards(without).length, 2);
});

test("it says which models use a runtime and why one went back", async () => {
  const runtime = quick({ installed: true, models: ["home:14b", "gone:3b"], went_back: { "tiny:1b": "it exited with 3 while loading" } });
  const { container } = await opened(new FakeArty([listing({ runtimes: [runtime] })]));
  assert.match(wordsOf(container), /Used by: Home, gone:3b/);
  assert.match(wordsOf(container), /tiny:1b went back to the normal runtime\. The engine says: "it exited with 3 while loading"/);
});

test("a switch that is off is told with how to turn it on, and nothing can be installed or used", async () => {
  const off = { switched_on: false, switch_note: "set extra_runtimes to true in engine.json" };
  const arty = new FakeArty([listing({ ...off, runtimes: [quick(), { ...quick(), id: "extra-9", installed: true }] })]);
  const { container } = await opened(arty);
  assert.match(wordsOf(container), /switched off\. To turn it on, put "extra_runtimes": true in the engine's own engine\.json and restart the engine\. The engine says: "set extra_runtimes/);
  await pick(container, "home:14b");
  assert.equal(buttons(container, "Install")[0].disabled, true);
  assert.equal(buttons(container, "Use for this model")[0].disabled, true);
  assert.equal(buttons(container, "Back to the normal runtime")[0].disabled, false);
  const { container: on } = await opened(new FakeArty([listing()]));
  assert.doesNotMatch(wordsOf(on), /switched off/);
});

test("a runtime without a pinned download is not ready yet and greyed out", async () => {
  const { container } = await opened(new FakeArty([listing({ runtimes: [later(), quick()] })]));
  const [notReady, ready] = cards(container);
  assert.ok(notReady.className.includes("unavailable"));
  assert.match(wordsOf(notReady), /Not ready yet\. The engine says: "it needs pinning/);
  assert.doesNotMatch(wordsOf(notReady), /Can't be picked/);
  assert.equal(buttons(notReady, "Install")[0].disabled, true);
  assert.doesNotMatch(wordsOf(ready), /Not ready yet/);
});

test("a runtime that is not ready says so without a reason too", async () => {
  const unmet = big({ install_note: "" });
  const { container } = await opened(new FakeArty([listing({ runtimes: [later({ install_note: "" }), unmet] })]));
  const [notReady, cannotRun] = cards(container);
  assert.equal(buttons(notReady, "Install")[0].disabled, true);
  assert.deepEqual(marksOf(notReady), ["Not ready yet"]);
  assert.match(wordsOf(notReady), /Not ready yet\./);
  assert.ok(notReady.className.includes("unavailable"));
  assert.doesNotMatch(wordsOf(cannotRun), /Not ready yet/);
  assert.match(wordsOf(cannotRun), /Can't be picked/);
});

test("what is greyed out can neither be installed nor used, whatever else is said of it", async () => {
  const greyed = { greyed_out: true, can_be_installed: true, why_not: TOO_LITTLE };
  const { container } = await opened(new FakeArty([listing({ runtimes: [quick(greyed), quick({ ...greyed, installed: true }), quick({ installed: true })] })]));
  await pick(container, "home:14b");
  assert.equal(buttons(container, "Install")[0].disabled, true);
  assert.deepEqual(buttons(container, "Use for this model").map((button) => button.disabled), [true, false]);
});

test("the marks say not ready yet, but not of an installed runtime", async () => {
  const { container } = await opened(new FakeArty([listing({ runtimes: [later(), later({ installed: true }), quick()] })]));
  const [notReady, installed, best] = cards(container);
  assert.deepEqual([notReady, installed, best].map(marksOf), [["Not ready yet"], ["Installed"], ["Best pick"]]);
  assert.doesNotMatch(wordsOf(installed), /Not ready yet/);
  assert.ok(!installed.className.includes("unavailable"));
});

test("a state the page doesn't know is shown as not sure", async () => {
  const [line] = QUICK.requirements;
  const requirements = ["perhaps", undefined, "met"].map((status) => ({ ...line, status }));
  const { container } = await opened(new FakeArty([listing({ runtimes: [quick({ requirements })] })]));
  assert.deepEqual(states(cards(container)[0]), ["? Not sure", "? Not sure", "\u2713 Met"]);
});

test("the best pick says why, and only there", async () => {
  const { container } = await opened(new FakeArty([listing()]));
  const why = `The engine says: "${RECORDED.best_pick.why}"`;
  assert.deepEqual(cards(container).map((card) => wordsOf(card).includes(why)), [true, false]);
});

test("one reason for both is said once", async () => {
  const byHand = "set up by hand";
  const { container } = await opened(new FakeArty([listing({ runtimes: [later({ greyed_out: true, why_not: byHand, install_note: byHand, start_note: byHand })] })]));
  assert.equal(wordsOf(cards(container)[0]).split(byHand).length, 2);
  assert.match(wordsOf(container), /Not ready yet\. The engine says: "set up by hand"/);
});

test("what the maker does not state, the size, the licence and the files are told", async () => {
  const { container } = await opened(new FakeArty([listing({ runtimes: [quick(), ODD, quick({ download_mb: 0 })] })]));
  const [first, second, third] = cards(container);
  for (const words of ["Download: 3 MB", "Licence: Apache-2.0", QUICK.licence_notice, `Project: ${QUICK.official_project}`, "Reads: .gguf files"]) assert.ok(wordsOf(first).includes(words), words);
  assert.doesNotMatch(wordsOf(first), /doesn't state/);
  assert.match(wordsOf(second), /Its maker doesn't state: video memory, disk/);
  assert.doesNotMatch(wordsOf(second), /Download:/);
  assert.match(wordsOf(third), /less than 1 MB/);
});

test("an installed runtime the engine can not start says why and can not be used", async () => {
  const { container } = await opened(new FakeArty([listing({ runtimes: [quick({ installed: true, start_note: "no way to start it" })] })]));
  await pick(container, "home:14b");
  assert.match(wordsOf(container), /The engine says: "no way to start it"/);
  assert.equal(buttons(container, "Use for this model")[0].disabled, true);
});

test("an empty list is said", async () => {
  const { container } = await opened(new FakeArty([listing({ runtimes: [], best_pick: NONE_BEST })]));
  assert.match(wordsOf(container), /lists no extra runtimes/);
});

test("both apps ask the same address, and the link of the setup pages opens the page", async () => {
  const { ArtyApi } = await import("../js/api.js");
  const calls = [];
  const api = new ArtyApi({ apiKey: "k" }, { fetchImpl: async (url, { method, body }) => {
    calls.push([method, url, body && JSON.parse(body)]);
    return new Response("{}");
  } });
  await api.extraRuntimes("");
  await api.extraRuntimes("a b&c");
  await api.changeExtraRuntimes({ action: "check" });
  assert.deepEqual(calls, [["GET", "/v1/engine/extra-runtimes", undefined], ["GET", "/v1/engine/extra-runtimes?model=a%20b%26c", undefined],
    ["POST", "/v1/engine/extra-runtimes", { action: "check" }]]);
  const app = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");
  const setup = readFileSync(new URL("../../../brain/setup_pages.py", import.meta.url), "utf8");
  assert.match(app, /"#extra-runtimes"/);
  assert.match(app, /extras: renderExtraRuntimes/);
  assert.ok(setup.includes('href="/ios/#extra-runtimes"'));
});
