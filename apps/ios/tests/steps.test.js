import assert from "node:assert/strict";
import { test } from "node:test";
import { ArtyApi } from "../js/api.js";
import { CONVERSATIONS_KEY, ConversationStore, historyToSend } from "../js/conversations.js";
import { MAX_STORED_CHARS, durationLabel, hasSteps, nextLine, plainLine, readTimeline, storedTimeline, thoughtLine, timelineRows } from "../js/steps.js";

const SEARCH = { id: 2, kind: "search", label: "Searched the web", detail: "tallest lighthouse", state: "done", start_ms: 40, ms: 1200, results: 2,
  pages: [{ title: "The tallest", site: "sea.example", url: "https://sea.example/tall" }, { title: "Bad", site: "x.example", url: "javascript:alert(1)" }] };
const TIMELINE = { steps: [{ id: 1, kind: "check", label: "Checked whether a search is needed", state: "done", start_ms: 0, ms: 3 }, SEARCH], ms: 12400 };
const RUNNING_THOUGHT = { id: 3, kind: "thinking", label: "Thinking", state: "running", start_ms: 1300, ms: null };

function memoryStorage() {
  const values = new Map();
  return { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
}

function apiAnswering(...bodies) {
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, ...options });
    const text = JSON.stringify(bodies.shift());
    return { status: 200, type: "basic", text: async () => text, json: async () => JSON.parse(text) };
  };
  return { calls, api: new ArtyApi({ apiKey: "app-key", accessId: "", accessSecret: "" }, { fetchImpl, base: "https://arty.example" }) };
}

test("each chat job asks for the steps", async () => {
  const { api, calls } = apiAnswering({ id: "a" });
  await api.startChat([{ role: "user", content: "hi" }], "Arty");
  assert.equal(JSON.parse(calls[0].body).arty_steps, true);
});

test("the steps of a running job are handed on, and an older brain hands on none", async () => {
  const seen = [];
  const { api } = apiAnswering({ status: "running", arty: { model: "m", timeline: TIMELINE } }, { status: "running", arty: { model: "m" } }, { status: "running" },
    { status: "done", answer: "Hi", arty: { timeline: TIMELINE } });
  const result = await api.waitForAnswer("a", { onSteps: (timeline) => seen.push(timeline), sleep: async () => {} });
  assert.deepEqual(seen, [TIMELINE]);
  assert.deepEqual(result.arty.timeline, TIMELINE);
});

test("a timeline is read as plain data and only web addresses become links", () => {
  const read = readTimeline(TIMELINE);
  assert.deepEqual(read.steps[1].pages, [{ title: "The tallest", site: "sea.example", url: "https://sea.example/tall" }, { title: "Bad", site: "x.example" }]);
  assert.equal(readTimeline({ steps: [{ label: "one\n\n two", state: "odd" }] }).steps[0].label, "one two");
  assert.equal(readTimeline({ steps: [{ label: "x", state: "odd" }] }).steps[0].state, "done");
  for (const bad of [undefined, null, 3, {}, { steps: 4 }]) assert.equal(readTimeline(bad), null);
  assert.deepEqual(readTimeline({ steps: [null, 4, {}, { label: 7 }] }), { steps: [], ms: 0 });
  assert.equal(readTimeline({ steps: Array.from({ length: 90 }, (_, id) => ({ id, label: "x" })) }).steps.length, 60);
});

test("an address that is too long is no link", () => {
  const address = (length) => "https://sea.example/".padEnd(length, "x");
  const read = readTimeline({ steps: [{ ...SEARCH, pages: [500, 501].map((length) => ({ title: "Tall", site: "sea.example", url: address(length) })) }] });
  assert.deepEqual(read.steps[0].pages.map((page) => page.url?.length ?? null), [500, null]);
});

test("a step that lost its words shows only its kind and time", () => {
  const emptied = { id: 2, kind: "search", state: "done", start_ms: 40, ms: 1200 };
  const read = readTimeline({ steps: [emptied, { ...emptied, id: 3, kind: "constructor" }], ms: 5 });
  assert.deepEqual(read.steps, [{ id: 2, kind: "search", label: "Search", state: "done", ms: 1200 }, { id: 3, kind: "constructor", label: "Step", state: "done", ms: 1200 }]);
});

const going = (id, label, more = {}) => ({ id, kind: "search", label, state: "running", start_ms: 0, ms: null, ...more });
const timelineOf = (...steps) => readTimeline({ steps, ms: 5 });
const labelsAt = (line, ...moments) => moments.map(([timeline, now]) => { line = nextLine(line, timeline, now); return line.label; });

test("the line says the newest step that is going on, and Thinking when none is", () => {
  const now = 10_000;
  const labelOf = (...steps) => nextLine(plainLine(0), timelineOf(...steps), now).label;
  assert.equal(nextLine(plainLine(0), null, now).label, "Thinking");
  assert.equal(labelOf(going(1, "Searched the web", { state: "done" })), "Thinking");
  assert.equal(labelOf(going(1, "Searching the web"), going(2, "Reading a page"), going(3, "Checked", { state: "done" })), "Reading a page");
  assert.equal(labelOf(going(1, "Searching the web", { detail: "tallest lighthouse" })), "Searching the web");
  assert.equal(labelOf(going(1, "Reading a page"), going(2, "Waiting for your OK", { state: "waiting" })), "Waiting for your OK");
  assert.equal(labelOf(going(1, "Waiting for your OK", { state: "waiting" }), going(2, "Writing the answer")), "Writing the answer");
  assert.equal(labelOf(going(1, "Waiting for your OK", { state: "waiting" }), going(2, "Wrote the answer", { state: "done" })), "Thinking");
});

test("a label stays for 0.7 seconds, and then the newest one comes, not each one between", () => {
  const search = timelineOf(going(1, "Searching the web"));
  const read = timelineOf(going(1, "Searched the web", { state: "done" }), going(2, "Reading a page"));
  const check = timelineOf(going(1, "Searched the web", { state: "done" }), going(3, "Checking the answer"));
  assert.deepEqual(labelsAt(plainLine(0), [search, 1000], [read, 1100], [check, 1699], [check, 1700]),
    ["Searching the web", "Searching the web", "Searching the web", "Checking the answer"]);
  assert.deepEqual(labelsAt(plainLine(0), [timelineOf(going(1, "Thinking")), 1000], [search, 1100]), ["Thinking", "Searching the web"]);
  assert.deepEqual(labelsAt(plainLine(1000), [timelineOf(going(1, "Thinking", { kind: "thinking" })), 1100], [timelineOf(going(1, "Thinking", { kind: "thinking" }), going(2, "Reading a page")), 1200]), ["Thinking", "Thinking"]);
  assert.deepEqual(labelsAt(plainLine(0), [search, 1000], [read, 500]), ["Searching the web", "Reading a page"]);
});

test("words that were taken back leave the line at once", () => {
  const search = timelineOf(going(1, "Searching the web"));
  const emptied = { id: 1, kind: "search", state: "running", start_ms: 0, ms: null };
  assert.deepEqual(labelsAt(plainLine(0), [search, 1000], [timelineOf(emptied), 1001]), ["Searching the web", "Search"]);
  assert.deepEqual(labelsAt(plainLine(0), [search, 1000], [timelineOf({ ...emptied, state: "done", ms: 1 }, going(2, "Reading a page")), 1001]), ["Searching the web", "Reading a page"]);
});

test("durations read as seconds, then minutes", () => {
  assert.deepEqual([0, 400, 12400, 59600, 61000].map(durationLabel), ["1s", "1s", "12s", "1m 0s", "1m 1s"]);
  assert.equal(thoughtLine(readTimeline(TIMELINE)), "Thought for 12s");
});

test("a running reply ends with one coloured Thinking row, a finished one with its last step", () => {
  const running = readTimeline({ ...TIMELINE, steps: [...TIMELINE.steps, RUNNING_THOUGHT] });
  assert.deepEqual(timelineRows(running, true).map((row) => row.label), ["Checked whether a search is needed", "Searched the web", "Thinking"]);
  assert.equal(timelineRows(running, true).at(-1).state, "live");
  assert.equal(timelineRows(readTimeline(TIMELINE), true).at(-1).state, "live");
  assert.equal(timelineRows(readTimeline(TIMELINE), false).at(-1).label, "Searched the web");
});

test("a search row has a globe, its words, the number found and its pages", () => {
  const row = timelineRows(readTimeline(TIMELINE), false)[1];
  assert.deepEqual([row.marker, row.detail, row.note, row.pages.length], ["globe", "tallest lighthouse", "2 results · 1s", 2]);
  assert.equal(timelineRows(readTimeline({ steps: [{ ...SEARCH, results: 0, pages: [] }] }), false)[0].note, "No results · 1s");
});

test("what is kept with a chat is small and is never sent back to the brain", () => {
  const big = { ms: 1, steps: Array.from({ length: 60 }, (_, id) => ({ ...SEARCH, id, pages: Array.from({ length: 8 }, () => SEARCH.pages[0]) })) };
  assert.equal(storedTimeline(big).steps.some((step) => step.pages), false);
  assert.equal(hasSteps(storedTimeline(TIMELINE)), true);
  assert.equal(storedTimeline({ steps: [], ms: 5 }), null);
  const store = new ConversationStore(memoryStorage());
  const chat = store.save({ ...store.create(), messages: [{ role: "user", content: "hi" }, { role: "assistant", content: "Hello", timeline: storedTimeline(TIMELINE) }] });
  assert.deepEqual(store.get(chat.id).messages[1].timeline, storedTimeline(TIMELINE));
  assert.doesNotMatch(JSON.stringify(historyToSend(store.get(chat.id).messages)), /timeline|lighthouse/);
});

const LONG_PAGE = { title: "t".repeat(80), site: "s".repeat(80), url: `https://sea.example/${"u".repeat(400)}` };
const listOf = (count, step) => ({ ms: 1, steps: Array.from({ length: count }, (_, id) => ({ ...SEARCH, ...step, id })) });

test("the steps kept with a reply never pass a fixed size", () => {
  const sizes = [listOf(1, {}), listOf(1, { pages: Array(8).fill(LONG_PAGE) }), listOf(12, { detail: "d".repeat(120) }), listOf(60, { label: "l".repeat(80), pages: Array(8).fill(LONG_PAGE) })];
  for (const timeline of sizes) assert.ok(JSON.stringify(storedTimeline(timeline)).length <= MAX_STORED_CHARS);
  assert.equal(storedTimeline(listOf(1, { pages: Array(8).fill({ ...SEARCH.pages[0], title: "t".repeat(80), url: `https://sea.example/${"u".repeat(60)}` }) })).steps[0].pages.length, 3);
  assert.equal(storedTimeline(listOf(4, { pages: Array(8).fill(LONG_PAGE) })).steps[0].detail, SEARCH.detail);
  const many = storedTimeline(listOf(60, {}));
  const rest = many.steps.at(-1);
  assert.equal(rest.label, `${60 - many.steps.length + 1} more steps`);
  assert.equal(timelineRows(many, false).at(-1).label, rest.label);
});

function storageWithRoomFor(chars) {
  const storage = memoryStorage();
  return { ...storage, setItem: (key, value) => {
    if (value.length > chars) throw new DOMException("full", "QuotaExceededError");
    storage.setItem(key, value);
  } };
}

const answered = (name) => [{ role: "user", content: `question ${name}` }, { role: "assistant", content: `answer ${name}`, timeline: storedTimeline(TIMELINE) }];

function chatsIn(storage) {
  let now = 0;
  const store = new ConversationStore(storage, { now: () => (now += 1) });
  const branches = [{ id: "b", messages: answered("branch"), created: 0 }];
  const saved = ["old", "middle", "new"].map((id) => store.save({ ...store.create(), id, messages: answered(id), ...(id === "old" ? { branches } : {}) }));
  return { store, saved };
}

test("when the storage is full the oldest steps go first and every reply stays", () => {
  const whole = memoryStorage();
  chatsIn(whole);
  const full = whole.getItem(CONVERSATIONS_KEY).length;
  const { store, saved } = chatsIn(storageWithRoomFor(full - 1));
  assert.deepEqual(store.list().map((chat) => chat.messages[1].content), ["answer new", "answer middle", "answer old"]);
  assert.equal(store.get("old").branches[0].messages[1].content, "answer branch");
  assert.equal("timeline" in store.get("old").messages[1], false);
  assert.deepEqual(store.get("new").messages[1].timeline, storedTimeline(TIMELINE));
  assert.equal(hasSteps(saved[2].messages[1].timeline), true);
});

test("without any steps left to drop a full storage still says so", () => {
  const store = new ConversationStore(storageWithRoomFor(40));
  assert.throws(() => store.save({ ...store.create(), messages: answered("x") }), { name: "QuotaExceededError" });
  assert.equal(store.list().length, 0);
});

test("a label nobody can see counts as no label", () => {
  for (const label of ["\u200b\u200b", "\u202e\u2066", "\u200f", "\u3164", "\u2800", "\ufe0f", "\u0007"]) {
    assert.deepEqual(timelineOf(going(1, label)).steps, [], escape(label));
  }
  assert.equal(timelineOf(going(1, "Read\u202e a\u200b page")).steps[0].label, "Read a page");
});

test("steps out of order are shown in the order of their ids, those without one last", () => {
  const read = timelineOf({ label: "No id" }, going(3, "Third"), going(1, "First"), going(2, "Second"));
  assert.deepEqual(read.steps.map(({ label }) => label), ["First", "Second", "Third", "No id"]);
});

test("a step that goes on under a new id with the same words is the one the line follows", () => {
  const done = going(1, "Searching the web", { state: "done" });
  const emptied = { id: 2, kind: "search", state: "done" };
  assert.deepEqual(labelsAt(plainLine(0), [timelineOf(going(1, "Searching the web")), 1000], [timelineOf(done, going(2, "Searching the web")), 1100],
    [timelineOf(done, emptied, going(3, "Reading a page")), 1200]), ["Searching the web", "Searching the web", "Reading a page"]);
});
