import assert from "node:assert/strict";
import { test } from "node:test";
import { all, button, installPage, settle } from "./fake-page.js";

const { container } = installPage();
globalThis.requestAnimationFrame = () => {};
const { ArtyApi } = await import("../js/api.js");
const { ChatView } = await import("../js/chat.js");
const { NATIVE_SETTINGS, NativeApp } = await import("../js/native.js");
const { savePreferences } = await import("../js/settings.js");

const ASKED = "What's in the log?";
const CARD = { id: "c1", call_id: "call1", tool: "read_file", kind: "output", title: "Result", text: "line one\nline two <b>", cut: false };
const ANSWERED = { status: "done", answer: "**Two** lines.", speech: "It has two lines.", tools_used: ["read_file"], result_cards: [CARD] };

function storage() {
  const values = new Map();
  return { values, getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
}

function chat({ job = ANSWERED, readAloud = false } = {}) {
  const bodies = [];
  const spoken = [];
  const native = new NativeApp({ postMessage: async (message) => { if (message.kind === "speak") spoken.push(message); } });
  const fetchImpl = async (path, options) => {
    if (options.method === "POST") bodies.push(JSON.parse(options.body));
    return new Response(JSON.stringify(options.method === "POST" ? { id: "job1" } : path.includes("/v1/chat/jobs/") ? job : {}));
  };
  const store = storage();
  savePreferences(store, { readAloud });
  const view = new ChatView({ api: new ArtyApi(NATIVE_SETTINGS, { fetchImpl }), native, storage: store, container, titleElement: container, onConversationsChanged() {} });
  view.held = { setTurnActive() {}, refresh() {} };
  view.current = view.store.save(view.store.create("Arty"));
  return { view, bodies, spoken, store };
}

async function ask(view, isSaid = false) {
  view.textInput.value = ASKED;
  view.send(isSaid);
  for (let turn = 0; turn < 5; turn += 1) await settle();
}

test("a reply that will be read aloud is asked for as a spoken one", async () => {
  const said = chat();
  await ask(said.view, true);
  assert.equal(said.bodies[0].arty_spoken, true);
  const always = chat({ readAloud: true });
  await ask(always.view);
  assert.equal(always.bodies[0].arty_spoken, true);
});

test("a reply that is only read on screen is asked for as before", async () => {
  const { view, bodies, spoken } = chat();
  await ask(view);
  assert.equal("arty_spoken" in bodies[0], false);
  assert.deepEqual(spoken, []);
});

test("the words Arty wrote for the voice are read out and not kept", async () => {
  const { view, spoken, store } = chat();
  await ask(view, true);
  assert.deepEqual(spoken, [{ kind: "speak", text: "It has two lines." }]);
  assert.equal(view.current.messages.at(-1).content, "**Two** lines.");
  assert.doesNotMatch([...store.values.values()].join(), /It has two lines|line one/);
});

test("what a spoken reply calls on screen is on screen", async () => {
  const { view } = chat();
  await ask(view, true);
  const [results] = all(view.messageList).filter((element) => element.className === "message-results");
  assert.equal(results.children[0].textContent, "Result");
  assert.equal(results.children[1].textContent, CARD.text);
  assert.ok(button(view.messageList, "Read aloud"));
  view.remove(view.current.id);
  assert.equal(view.results.size, 0);
});

const RUNNING = { status: "running" };
const running = (more) => ({ ...RUNNING, ...more });
const busy = (id, text = "I'm reading the results now.") => running({ busy_line: { id, text } });
const NOW = { isCancelled: () => false, sleep: async () => {} };

function following(jobs, options) {
  const made = chat({ readAloud: true, ...options });
  const wait = made.view.api.waitForAnswer.bind(made.view.api);
  const left = [...jobs];
  made.view.api.chatJob = async (id) => {
    const { status, answer, speech = "", partial = null, busy_line: busyLine = null, error = null } = left.shift();
    return { id, status, answer, speech, partial, busyLine, error, toolsUsed: [], results: [], arty: null, wait: null };
  };
  made.view.api.waitForAnswer = (id, hooks) => { made.pollMs = hooks.pollMs; return wait(id, { ...hooks, ...NOW }); };
  return made;
}

test("a reply read aloud and a call ask for quick first words and busy lines", async () => {
  const { callBody } = await import("../js/nativecall.js");
  const { view, bodies } = chat({ readAloud: true });
  await ask(view);
  for (const body of [bodies[0], callBody(view.api, [{ role: "user", content: "Hi" }], "Arty", "c1", null)]) {
    assert.deepEqual([body.arty_spoken, body.arty_quick_first, body.arty_busy_voice], [true, true, true]);
  }
});

test("each part is spoken as soon as it is there, and only once", async () => {
  const made = following([running({ speech: "Let me check." }), running({ speech: "Let me check." }), running({ speech: "Let me check. Two things." }),
    { status: "done", answer: "Let me check.\n\n**Two** things. Bye.", speech: "Let me check. Two things. Bye." }]);
  await ask(made.view);
  assert.deepEqual(made.spoken, [{ kind: "speak", text: "Let me check." }, { kind: "speak", text: "Two things.", continues: true }, { kind: "speak", text: "Bye.", continues: true }]);
  assert.ok(made.pollMs <= 1000);
});

test("a busy line breaks the silence once and is never kept", async () => {
  const made = following([RUNNING, busy(1), busy(1), busy(2, "Still at it."), { status: "done", answer: "Done.", speech: "Done." }]);
  await ask(made.view);
  assert.deepEqual(made.spoken.map((message) => message.text), ["I'm reading the results now.", "Still at it.", "Done."]);
  assert.doesNotMatch(JSON.stringify(made.view.current) + [...made.store.values.values()].join(), /reading the results|Still at it/);
});

test("no busy line is said together with the first words or after the answer has begun", async () => {
  const made = following([running({ ...busy(1), speech: "Let me check." }), busy(2), running({ ...busy(3), partial: "Half a sent" }),
    { status: "done", answer: "Let me check. Fine.", speech: "Let me check. Fine." }]);
  await ask(made.view);
  assert.deepEqual(made.spoken.map((message) => message.text), ["Let me check.", "Fine."]);
  const begun = following([running({ ...busy(1), partial: "Half a sent" }), { status: "done", answer: "Half a sentence.", speech: "Half a sentence." }]);
  await ask(begun.view);
  assert.deepEqual(begun.spoken.map((message) => message.text), ["Half a sentence."]);
});

test("words taken back are replaced, and a reply without words for the voice is read as written", async () => {
  const changed = following([running({ speech: "Let me check." }), { status: "done", answer: "Sorry.", speech: "Sorry." }]);
  await ask(changed.view);
  assert.deepEqual(changed.spoken.map((message) => message.text), ["Let me check.", "Sorry."]);
  const older = following([busy(1), { status: "done", answer: "**Hello**." }]);
  await ask(older.view);
  assert.deepEqual(older.spoken.map((message) => message.text), ["I'm reading the results now.", "Hello."]);
});

test("nothing is spoken while a reply that is only read on screen is written", async () => {
  const made = following([running({ speech: "Let me check." }), busy(1), ANSWERED], { readAloud: false });
  await ask(made.view);
  assert.deepEqual(made.spoken, []);
  assert.equal(made.pollMs, 1500);
});

test("in a browser the next words wait for the ones being said", async () => {
  const said = [];
  globalThis.window = { speechSynthesis: { getVoices: () => [], cancel: () => said.push("cancel"), speak: ({ words }) => said.push(words) } };
  globalThis.SpeechSynthesisUtterance = class { constructor(words) { this.words = words; } };
  const made = following([running({ speech: "One." }), { status: "done", answer: "One. Two.", speech: "One. Two." }]);
  made.view.native = null;
  await ask(made.view);
  assert.deepEqual(said, ["", "cancel", "One.", "Two."]);
  delete globalThis.window;
  delete globalThis.SpeechSynthesisUtterance;
});

test("the brain's busy line is read from the job", async () => {
  const { view } = chat({ job: busy(3, "Nearly there.") });
  assert.deepEqual((await view.api.chatJob("job1")).busyLine, { id: 3, text: "Nearly there." });
});
