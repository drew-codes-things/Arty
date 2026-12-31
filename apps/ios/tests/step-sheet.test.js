import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { beforeEach, test } from "node:test";

class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, children: [], attributes: {}, listeners: {}, hidden: false, parent: null, className: "", dataset: {}, value: "", scrollTop: 0, scrollHeight: 0 });
    this.style = { setProperty() {} };
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  getAttribute(name) { return this.attributes[name] ?? null; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) {
    for (const child of children) if (typeof child !== "string") child.parent = this;
    this.children.push(...children);
  }
  replaceChildren(...children) { this.children = []; this.append(...children); }
  remove() { this.parent.children = this.parent.children.filter((child) => child !== this); }
  contains(other) { return other === this || descendants(this).includes(other); }
  closest(selector) { return selector === "li[data-key]" && this.tag !== "li" ? this.parent?.closest(selector) ?? null : selector === "[hidden]" ? (this.hidden ? this : this.parent?.closest(selector) ?? null) : this; }
  querySelector(selector) {
    if (selector === ".thinking .elapsed") return descendants(this).find((element) => element.className === "elapsed") ?? null;
    const steps = /data-steps="(\w+)"/.exec(selector)?.[1];
    return descendants(this).find((element) => element.className === "steps-line" && String(element.dataset.steps) === steps) ?? null;
  }
  querySelectorAll() { return descendants(this).filter((element) => element.tag === "button" || element.tag === "a" || element.attributes.tabindex === "0"); }
  focus() { document.activeElement = this; }
  get textContent() { return this.children.map((child) => (typeof child === "string" ? child : child.textContent)).join(""); }
  set textContent(value) { this.children = value === "" ? [] : [String(value)]; }
  get text() { return this.textContent; }
}

function descendants(element) {
  return element.children.filter((child) => typeof child !== "string").flatMap((child) => [child, ...descendants(child)]);
}

const shell = new FakeElement("div");
const body = new FakeElement("body");
globalThis.Node = FakeElement;
globalThis.requestAnimationFrame = (work) => work();
globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: (id) => (id === "shell" ? shell : new FakeElement("div")), body, activeElement: null };
const { StepSheet } = await import("../js/stepsheet.js");
const { ChatView } = await import("../js/chat.js");

const PAGES = [{ title: "The tallest <b>", site: "sea.example", url: "https://sea.example/tall" }];
const SEARCH = { id: 2, kind: "search", label: "Searched the web", detail: "tallest lighthouse", state: "done", start_ms: 0, ms: 900, results: 1, pages: PAGES };
const running = { steps: [{ ...SEARCH, state: "running", label: "Searching the web", ms: null, pages: undefined, results: undefined }], ms: 9000 };
const finished = { steps: [SEARCH], ms: 12000 };

let listeners;
let pushed;
let sheet;
let opener;
const history = { pushState: () => { pushed += 1; }, back: () => { pushed -= 1; listeners.popstate(); } };
const events = { addEventListener: (name, listener) => { listeners[name] = listener; } };
const find = (className) => descendants(body).find((element) => element.className.split(" ").includes(className));
const labels = () => descendants(body).filter((element) => element.className === "steps-label").map((element) => element.text);

beforeEach(() => {
  listeners = {};
  pushed = 0;
  body.children = [];
  opener = new FakeElement("button");
  sheet = new StepSheet({ shell, body, history, events });
  sheet.open(running, true, () => opener);
});

const touch = (y, target) => ({ target, touches: [{ clientY: y }] });

test("the sheet is a dialog named Summary with focus on its close button and the page behind it out of reach", () => {
  const panel = find("steps-panel");
  assert.deepEqual([panel.getAttribute("role"), panel.getAttribute("aria-modal"), panel.getAttribute("aria-labelledby")], ["dialog", "true", "steps-title"]);
  assert.equal(descendants(panel).find((element) => element.attributes.id === "steps-title").text, "Summary");
  assert.equal(document.activeElement.getAttribute("aria-label"), "Close");
  assert.equal(shell.getAttribute("inert"), "");
});

test("X, the scrim, Escape, a swipe down and going back all close it and give the focus back", () => {
  const ways = {
    x: () => document.activeElement.listeners.click(),
    scrim: () => find("steps-scrim").listeners.click(),
    escape: () => find("steps-sheet").listeners.keydown({ key: "Escape", preventDefault() {} }),
    back: () => { pushed -= 1; listeners.popstate(); },
    swipe: () => {
      const { touchstart, touchmove, touchend } = find("steps-panel").listeners;
      touchstart(touch(100, find("steps-head")));
      touchmove(touch(260));
      touchend({ type: "touchend" });
    },
  };
  for (const [name, close] of Object.entries(ways)) {
    sheet.open(running, true, () => opener);
    close();
    assert.equal(sheet.isOpen, false, name);
    assert.equal(pushed, 0, name);
    assert.equal(document.activeElement, opener, name);
    assert.equal(shell.getAttribute("inert"), null, name);
  }
});

test("a short swipe, and a swipe in a list that is scrolled, leave it open", () => {
  const { touchstart, touchmove, touchend } = find("steps-panel").listeners;
  touchstart(touch(100, find("steps-head")));
  touchmove(touch(130));
  touchend({ type: "touchend" });
  find("steps-scroll").scrollTop = 40;
  touchstart(touch(100, find("steps-list")));
  touchmove(touch(400));
  touchend({ type: "touchend" });
  assert.equal(sheet.isOpen, true);
});

test("the rows follow the running reply and keep an opened search open", () => {
  assert.deepEqual(labels(), ["Searching the web", "Thinking"]);
  sheet.update(finished, true);
  const toggle = find("steps-toggle");
  assert.equal(toggle.getAttribute("aria-expanded"), "false");
  toggle.listeners.click();
  toggle.focus();
  sheet.update({ ...finished, steps: [SEARCH, { id: 3, kind: "writing", label: "Wrote the answer", state: "done", ms: 5 }] }, false);
  assert.deepEqual(labels(), ["Searched the web", "Wrote the answer"]);
  assert.equal(find("steps-toggle").getAttribute("aria-expanded"), "true");
  assert.equal(find("steps-pages").hidden, false);
  assert.equal(document.activeElement, find("steps-toggle"));
});

test("a later list without words empties the row already shown", async () => {
  sheet.close();
  const { view, finish } = await viewWith([running]);
  view.stepsButton("running").listeners.click();
  assert.match(find("steps-list").text, /tallest lighthouse/);
  const emptied = { ms: 9500, steps: [{ id: 2, kind: "search", state: "done", start_ms: 0, ms: 900 }] };
  view.noteSteps(view.current.id, emptied);
  assert.deepEqual(labels(), ["Search", "Thinking"]);
  assert.doesNotMatch(find("steps-list").text, /lighthouse|Searched/);
  await finish({ failed: false, text: "No.", toolsUsed: [], arty: { model: "m", timeline: emptied } });
  assert.doesNotMatch(JSON.stringify(view.store.get(view.current.id)), /lighthouse/);
  view.stepSheet.close();
});

test("closing goes back once, and the back button still closes the sheet opened after it", () => {
  let backs = 0;
  const late = new StepSheet({ shell, body, history: { pushState() {}, back: () => { backs += 1; } }, events });
  late.open(running, true, () => opener);
  late.close();
  late.open(running, true, () => opener);
  listeners.popstate();
  assert.deepEqual([backs, late.isOpen], [1, true]);
  listeners.popstate();
  assert.equal(late.isOpen, false);
});

test("a search opened once is folded again the next time", () => {
  sheet.update(finished, false);
  find("steps-toggle").listeners.click();
  assert.equal(find("steps-toggle").getAttribute("aria-expanded"), "true");
  sheet.close();
  sheet.open(finished, false, () => opener);
  assert.equal(find("steps-toggle").getAttribute("aria-expanded"), "false");
});

test("the rows are drawn again only when something changed", () => {
  const before = sheet.list.children[0];
  sheet.update({ ...running, ms: running.ms + 1000 }, true);
  assert.equal(sheet.list.children[0], before);
  sheet.update(finished, true);
  assert.notEqual(sheet.list.children[0], before);
});

test("a page is a plain link with its title as text", () => {
  sheet.update(finished, false);
  const link = descendants(body).find((element) => element.tag === "a");
  assert.deepEqual([link.getAttribute("href"), link.getAttribute("rel"), link.getAttribute("target")], [PAGES[0].url, "noopener noreferrer", "_blank"]);
  assert.match(link.text, /The tallest <b>/);
});

test("Tab stays inside the sheet", () => {
  const reachable = find("steps-panel").querySelectorAll();
  let stopped = 0;
  const press = (target, shiftKey) => find("steps-sheet").listeners.keydown({ key: "Tab", target, shiftKey, preventDefault: () => { stopped += 1; } });
  press(reachable.at(-1), false);
  assert.equal(document.activeElement, reachable[0]);
  press(reachable[0], true);
  assert.equal(document.activeElement, reachable.at(-1));
  assert.equal(stopped, 2);
});

function memoryStorage() {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
}

async function viewWith(timelines) {
  let hooks;
  let finish;
  const answered = new Promise((resolve) => { finish = resolve; });
  const api = { held: async () => [], models: async () => [], startChat: async () => "job-1", waitForAnswer: (id, given) => { hooks = given; return answered; } };
  const view = new ChatView({ api, storage: memoryStorage(), container: new FakeElement("section"), titleElement: new FakeElement("h1"), onConversationsChanged: () => {} });
  view.current = view.store.save({ ...view.store.create("Arty"), messages: [{ role: "user", content: "hi", sent: 1 }] });
  const turn = view.startTurn(view.current);
  await new Promise((resolve) => { setImmediate(resolve); });
  for (const timeline of timelines) hooks.onSteps(timeline);
  return { view, tell: (timeline) => hooks.onSteps(timeline), finish: async (result) => { finish(result); await turn; } };
}

test("an older brain only gets the plain Thinking line and no line on the finished reply", async () => {
  const { view, finish } = await viewWith([]);
  assert.match(view.messageList.querySelector(".thinking .elapsed").textContent, /^Thinking\.\.\. \d+s$/);
  assert.equal(view.stepsButton("running"), null);
  await finish({ failed: false, text: "Hello", toolsUsed: [], arty: { model: "m", steps: 0 } });
  assert.equal(descendants(view.messageList).some((element) => element.className === "steps-line"), false);
});

test("the line opens the sheet, which stays open as the reply ends and is kept with the chat", async () => {
  const { view, finish } = await viewWith([running]);
  view.stepsButton("running").listeners.click();
  assert.equal(view.stepSheet.isOpen, true);
  await finish({ failed: false, text: "In Jeddah.", toolsUsed: [], arty: { model: "m", steps: 1, timeline: finished } });
  assert.equal(view.stepSheet.isOpen, true);
  assert.deepEqual(labels().slice(-1), ["Searched the web"]);
  assert.match(view.stepsButton("1").text, /^Thought for 12s/);
  view.stepSheet.close();
  assert.equal(document.activeElement, view.stepsButton("1"));
  const kept = view.store.get(view.current.id).messages[1];
  assert.equal(kept.timeline.steps.length, 1);
  assert.equal("timeline" in kept.arty, false);
});

test("an open sheet follows each poll, and closes when the finished reply has no steps", async () => {
  const { view, finish, tell } = await viewWith([running]);
  view.stepsButton("running").listeners.click();
  tell(finished);
  assert.deepEqual(labels().slice(-2), ["Searched the web", "Thinking"]);
  await finish({ failed: false, text: "Hello", toolsUsed: [], arty: { model: "m" } });
  assert.equal(view.stepSheet.isOpen, false);
});

test("the focus stays on the line of steps when the chat is drawn again", async () => {
  const { view, finish } = await viewWith([running]);
  const before = view.stepsButton("running");
  before.focus();
  view.render();
  assert.notEqual(view.stepsButton("running"), before);
  assert.equal(document.activeElement, view.stepsButton("running"));
  await finish({ failed: true, text: "gone" });
});

test("steps of a reply in one chat do not redraw or settle in another", async () => {
  const { view, finish, tell } = await viewWith([]);
  const asked = view.current;
  view.current = view.store.save({ ...view.store.create("Arty"), id: "other", messages: [{ role: "user", content: "other", sent: 2 }, { role: "assistant", content: "Fine", timeline: finished }] });
  view.render();
  const drawn = view.messageList.children[0];
  tell(running);
  assert.equal(view.messageList.children[0], drawn);
  view.showSteps(1);
  await finish({ failed: false, text: "Hello", toolsUsed: [], arty: { model: "m", timeline: finished } });
  assert.deepEqual([view.stepSheet.isOpen, view.openSteps], [true, 1]);
  assert.equal(view.store.get(asked.id).messages[1].timeline.steps.length, 1);
  view.stepSheet.close();
});

test("a running sheet left open is not settled with the reply of another chat", async () => {
  const { view, finish } = await viewWith([running]);
  view.stepsButton("running").listeners.click();
  view.current = view.store.save({ ...view.store.create("Arty"), id: "other", messages: [{ role: "user", content: "other", sent: 2 }] });
  const settled = [];
  view.settleOpenSteps = (conversation) => settled.push(conversation.id);
  await finish({ failed: false, text: "Hello", toolsUsed: [], arty: { model: "m", timeline: finished } });
  assert.deepEqual(settled, []);
  view.stepSheet.close();
});

test("the seconds go on from the brain's own count when the app comes back", async () => {
  const { view, tell, finish } = await viewWith([]);
  view.turn.line.since -= 1000;
  tell({ ...running, ms: 40000 });
  assert.equal(view.messageList.querySelector(".thinking .elapsed").textContent, "Searching the web... 40s");
  await finish({ failed: true, text: "gone" });
});

const workingLine = (view) => view.messageList.querySelector(".thinking .elapsed");
const later = (label) => ({ steps: [SEARCH, { id: 3, kind: "read", label, state: "running", start_ms: 0, ms: null }], ms: 9000 });

test("the line says the step, follows it after a moment without a new poll, and ends at once", async () => {
  const { view, tell, finish } = await viewWith([]);
  view.turn.line.since -= 1000;
  tell({ ...running, ms: 9000 });
  assert.equal(workingLine(view).textContent, "Searching the web... 9s");
  assert.doesNotMatch(workingLine(view).textContent, /lighthouse/);
  tell(later("Reading a page"));
  view.render();
  assert.equal(workingLine(view).textContent, "Searching the web... 9s");
  await new Promise((resolve) => { setTimeout(resolve, 760); });
  assert.match(workingLine(view).textContent, /^Reading a page\.\.\. \d+s$/);
  tell(later("Reading another page"));
  await finish({ failed: false, text: "In Jeddah.", toolsUsed: [], arty: { model: "m", timeline: finished } });
  assert.equal(workingLine(view), null);
  assert.match(view.stepsButton("1").text, /^Thought for 12s/);
});

test("the seconds are counted whole, as in the other apps", async () => {
  const { view, finish } = await viewWith([]);
  view.turn.started = Date.now() - 9600;
  view.updateElapsed();
  assert.match(workingLine(view).textContent, /\.\.\. 9s$/);
  await finish({ failed: true, text: "gone" });
});

test("the wait for the next label is called off by newer steps and by the end of the reply", async () => {
  const { view, tell, finish } = await viewWith([running]);
  const calledOff = [];
  const clear = globalThis.clearTimeout;
  globalThis.clearTimeout = (timer) => { calledOff.push(timer); clear(timer); };
  try {
    const first = view.nextLabel;
    tell(later("Reading a page"));
    assert.ok(calledOff.includes(first));
    const second = view.nextLabel;
    await finish({ failed: true, text: "gone" });
    assert.ok(calledOff.includes(second));
  } finally {
    globalThis.clearTimeout = clear;
  }
});

test("a screen reader never gets the seconds, and the words are written again only when they change", async () => {
  for (const timelines of [[], [running]]) {
    const { view, finish } = await viewWith(timelines);
    const [words, seconds] = workingLine(view).children;
    const [written] = words.children;
    let writes = 0;
    Object.defineProperty(words, "textContent", { get: () => written, set: () => { writes += 1; } });
    view.updateElapsed();
    assert.equal(writes, 0);
    assert.equal(seconds.getAttribute("aria-hidden"), "true");
    assert.match(seconds.textContent, /^ \d+s$/);
    await finish({ failed: true, text: "gone" });
  }
});

test("a list that comes back empty leaves the plain line, and stopping says so without seconds", async () => {
  const { view, tell, finish } = await viewWith([running]);
  tell({ steps: [], ms: 9000 });
  assert.equal(view.stepsButton("running"), null);
  view.turn.isStopping = true;
  view.updateElapsed();
  assert.equal(workingLine(view).textContent, "Stopping...");
  await finish({ failed: true, text: "gone" });
});

test("a long label is cut while the seconds and the arrow stay", () => {
  const css = readFileSync(new URL("../app.css", import.meta.url), "utf8");
  assert.match(css, /\.elapsed-words \{[^}]*min-width: 0;[^}]*text-overflow: ellipsis;[^}]*white-space: nowrap;/);
  assert.match(css, /\.elapsed-seconds \{[^}]*flex: none;/);
  assert.match(css, /\.steps-line \{[^}]*max-width: 100%;/);
});

test("the lines of the sheet grow with the text", () => {
  const rules = readFileSync(new URL("../app.css", import.meta.url), "utf8").split("\n").filter((line) => line.startsWith(".steps-"));
  const heights = rules.flatMap((rule) => [...rule.matchAll(/line-height: ([^;]+);/g)].map(([, height]) => height));
  assert.ok(heights.length);
  for (const height of heights) assert.match(height, /^[\d.]+$/);
  assert.match(rules.find((rule) => rule.startsWith(".steps-globe {")), / height: var\(--steps-line\);/);
  assert.match(rules.find((rule) => rule.startsWith(".steps-row {")), /--steps-line: [\d.]+em;/);
});

test("the offline cache holds the new scripts", () => {
  const worker = readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  for (const script of ["js/steps.js", "js/stepsheet.js"]) assert.ok(worker.includes(`"${script}"`));
});
