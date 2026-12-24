import assert from "node:assert/strict";
import { test } from "node:test";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.textContent = "";
    this.hidden = false;
    this.disabled = false;
    this.isConnected = true;
    this.classList = { add() {}, remove() {} };
    this.dataset = {};
    this.className = "";
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  closest(selector) { return selector === "[hidden]" && this.hiddenAncestor ? this : null; }
  get innerHTML() { return this.html ?? ""; }
  set innerHTML(value) { this.html = value; }
}

const toast = new FakeElement("div");

function installPage() {
  globalThis.Node = FakeElement;
  globalThis.document = {
    createElement: (tag) => new FakeElement(tag),
    getElementById: () => toast,
    visibilityState: "visible",
    addEventListener() {},
  };
}

function htmlOf(element) {
  return [element.html ?? "", ...element.children.filter((child) => typeof child !== "string").map(htmlOf)].join("");
}

function allText(element) {
  return element.children.flatMap((child) => (typeof child === "string" ? [child] : [element.textContent, ...allText(child)])).filter(Boolean);
}

function findAll(element, test) {
  return element.children.flatMap((child) => (typeof child === "string" ? [] : [...(test(child) ? [child] : []), ...findAll(child, test)]));
}

function waiting(items, jobs = []) {
  return { items, jobs };
}

const HOSTILE = "<img src=x onerror=alert(1)> Hi";

test("later items show brain text as text, answers as safe markdown, and only waiting ones can be cancelled", async () => {
  installPage();
  const { renderLater } = await import("../js/laterpage.js");
  const container = new FakeElement("div");
  const api = { later: async () => waiting([
    { id: 1, message: HOSTILE, status: "waiting", answer: null, created: 1000 },
    { id: 2, message: "Done one", status: "done", answer: `**Weather:** dry\n\n- bins\n\n${HOSTILE}`, created: 900 },
  ]) };
  const scheduled = [];
  await renderLater(container, api, { schedule: (work, delay) => scheduled.push(delay), cancel: () => {} });
  assert.equal(scheduled.length, 1);
  const texts = allText(container);
  assert.ok(texts.includes(HOSTILE));
  assert.ok(texts.includes("Waiting until Arty is free"));
  assert.ok(texts.includes("Answered"));
  const html = htmlOf(container);
  assert.match(html, /<strong>Weather:<\/strong>/);
  assert.match(html, /<li>bins<\/li>/);
  assert.match(html, /&lt;img src=x onerror=alert\(1\)&gt;/);
  assert.doesNotMatch(html, /<img/);
  const cancels = findAll(container, (element) => element.tag === "button" && allText(element).includes("Cancel"));
  assert.equal(cancels.length, 1);
});

test("only one refresh timer is ever pending, however often the page is refreshed", async () => {
  installPage();
  const { renderLater } = await import("../js/laterpage.js");
  const container = new FakeElement("div");
  const pending = new Set();
  let next = 0;
  const options = {
    schedule: () => { next += 1; pending.add(next); return next; },
    cancel: (timer) => pending.delete(timer),
  };
  const api = { later: async () => waiting([{ id: 1, message: "q", status: "waiting", answer: null, created: 1 }]) };
  await renderLater(container, api, options);
  const refresh = () => findAll(container, (element) => element.tag === "button" && allText(element).includes("Refresh"))[0];
  await refresh().listeners.click();
  await refresh().listeners.click();
  await refresh().listeners.click();
  assert.equal(pending.size, 1);
});

function pageWithTimers() {
  const pending = [];
  let visibleListener = null;
  return {
    pending,
    options: {
      schedule: (work) => { const timer = { work, live: true }; pending.push(timer); return timer; },
      cancel: (timer) => { if (timer) timer.live = false; },
      onVisibility: (listener) => { visibleListener = listener; },
    },
    fire: async () => { const timer = pending.filter((entry) => entry.live).at(-1); timer.live = false; return timer.work(); },
    live: () => pending.filter((entry) => entry.live).length,
    becomeVisible: async () => { globalThis.document.visibilityState = "visible"; await visibleListener(); },
  };
}

test("a tick while the page is off screen keeps the refresh going without loading", async () => {
  installPage();
  const { renderLater } = await import("../js/laterpage.js");
  const container = new FakeElement("div");
  let asked = 0;
  const api = { later: async () => { asked += 1; return waiting([{ id: 1, message: "q", status: "waiting", answer: null, created: 1 }]); } };
  const page = pageWithTimers();
  await renderLater(container, api, page.options);
  globalThis.document.visibilityState = "hidden";
  await page.fire();
  assert.equal(asked, 1);
  assert.equal(page.live(), 1);
  container.hiddenAncestor = true;
  await page.fire();
  assert.equal(asked, 1);
  assert.equal(page.live(), 1);
  container.hiddenAncestor = false;
  globalThis.document.visibilityState = "visible";
  await page.fire();
  assert.equal(asked, 2);
});

test("coming back to the page reloads it at once", async () => {
  installPage();
  const { renderLater } = await import("../js/laterpage.js");
  const container = new FakeElement("div");
  let asked = 0;
  const api = { later: async () => { asked += 1; return waiting([{ id: 1, message: "q", status: "waiting", answer: null, created: 1 }]); } };
  const page = pageWithTimers();
  await renderLater(container, api, page.options);
  globalThis.document.visibilityState = "hidden";
  await page.fire();
  assert.equal(asked, 1);
  await page.becomeVisible();
  assert.equal(asked, 2);
  assert.equal(page.live(), 1);
});

test("a page that has been left stops refreshing for good", async () => {
  installPage();
  const { renderLater } = await import("../js/laterpage.js");
  const container = new FakeElement("div");
  const api = { later: async () => waiting([{ id: 1, message: "q", status: "waiting", answer: null, created: 1 }]) };
  const page = pageWithTimers();
  await renderLater(container, api, page.options);
  container.isConnected = false;
  await page.fire();
  assert.equal(page.live(), 0);
});

test("cancelling says plainly when it is too late", async () => {
  installPage();
  const { renderLater } = await import("../js/laterpage.js");
  const container = new FakeElement("div");
  const api = {
    later: async () => waiting([{ id: 1, message: "q", status: "waiting", answer: null, created: 1 }]),
    cancelLater: async () => { throw Object.assign(new Error("too late to cancel: it is answering"), { status: 409 }); },
  };
  await renderLater(container, api, { schedule: () => 1, cancel: () => {} });
  const cancel = findAll(container, (element) => element.tag === "button" && allText(element).includes("Cancel"))[0];
  await cancel.listeners.click();
  await cancel.listeners.click();
  assert.equal(toast.textContent, "Too late: Arty is already answering it.");
});

test("an empty later list says so and a failure offers to try again", async () => {
  installPage();
  const { renderLater } = await import("../js/laterpage.js");
  const empty = new FakeElement("div");
  await renderLater(empty, { later: async () => waiting([]) });
  assert.ok(allText(empty).some((text) => text.includes("Nothing is waiting")));
  const broken = new FakeElement("div");
  await renderLater(broken, { later: async () => { throw new Error("Arty is off"); } });
  assert.ok(allText(broken).includes("Arty is off"));
  assert.ok(allText(broken).includes("Try again"));
});

function learnedPage(facts, next) {
  return { facts, next_offset: next };
}

function showMoreOf(container) {
  return findAll(container, (element) => element.tag === "button" && allText(element).includes("Show more"))[0];
}

test("recently learned facts show as text with when and how, and page on while timed facts last", async () => {
  installPage();
  const { renderRecentlyLearned } = await import("../js/memorylive.js");
  const container = new FakeElement("div");
  const timed = (entity, fact, learned) => ({ entity, fact, learned, source: "chat" });
  const pages = [learnedPage([timed("Robin", HOSTILE, 9400)], 1), learnedPage([timed("Sam", "Likes tea", 3000)], 2)];
  const asked = [];
  const api = { memoryFacts: async (query) => { asked.push(query.offset); return pages.shift(); } };
  await renderRecentlyLearned(container, api, () => {}, { now: () => 10000 });
  assert.ok(allText(container).includes(HOSTILE));
  assert.ok(allText(container).includes("Robin · 10 minutes ago, picked out of a chat"));
  assert.equal(htmlOf(container), "");
  assert.equal(showMoreOf(container).hidden, false);
  await showMoreOf(container).listeners.click();
  assert.deepEqual(asked, [0, 1]);
  assert.ok(allText(container).includes("Likes tea"));
  assert.equal(showMoreOf(container).hidden, false);
});

test("Show more goes away as soon as a page reaches the untimed facts", async () => {
  installPage();
  const { renderRecentlyLearned } = await import("../js/memorylive.js");
  const container = new FakeElement("div");
  const api = { memoryFacts: async () => learnedPage([
    { entity: "Robin", fact: "Timed", learned: 9400, source: "chat" },
    { entity: "Pond", fact: "Old fact", learned: null, source: null },
    { entity: "Shed", fact: null, learned: null, source: null },
  ], 20) };
  await renderRecentlyLearned(container, api, () => {}, { now: () => 10000 });
  assert.ok(allText(container).includes("Timed"));
  assert.equal(allText(container).includes("Old fact"), false);
  assert.equal(showMoreOf(container).hidden, true);
});

test("a page with nothing timed shows the empty note and no Show more", async () => {
  installPage();
  const { renderRecentlyLearned } = await import("../js/memorylive.js");
  const container = new FakeElement("div");
  await renderRecentlyLearned(container, { memoryFacts: async () => learnedPage([{ entity: "Pond", fact: "Old", learned: null, source: null }], 20) }, () => {});
  assert.equal(showMoreOf(container).hidden, true);
  const notes = findAll(container, (element) => element.tag === "p" && element.textContent.includes("Nothing has been learned lately"));
  assert.equal(notes.length, 1);
  assert.equal(notes[0].hidden, false);
});

test("forgetting recent memory asks first, refuses a bad number and sends the chosen minutes", async () => {
  installPage();
  const { forgetRecentForm } = await import("../js/memorylive.js");
  const sent = [];
  let reloaded = 0;
  const api = { forgetRecent: async (minutes) => { sent.push(minutes); return { removed: 2, entities_removed: [] }; } };
  const form = forgetRecentForm(api, () => { reloaded += 1; });
  const input = findAll(form, (element) => element.tag === "input")[0];
  const prevented = [];
  input.value = "0";
  form.listeners.submit({ preventDefault: () => prevented.push(1) });
  assert.equal(findAll(form, (element) => element.tag === "button" && allText(element).includes("Forget them")).length, 0);
  input.value = "15";
  form.listeners.submit({ preventDefault: () => prevented.push(1) });
  assert.deepEqual(sent, []);
  const confirm = findAll(form, (element) => element.tag === "button" && allText(element).includes("Forget them"))[0];
  await confirm.listeners.click();
  assert.deepEqual(sent, [15]);
  assert.equal(reloaded, 1);
});
