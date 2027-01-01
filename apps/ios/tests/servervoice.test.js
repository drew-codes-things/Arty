import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { installPage, settle } from "./fake-page.js";

installPage();
const { ArtyApi } = await import("../js/api.js");
const { ServerVoice, piecesOf } = await import("../js/servervoice.js");
const { renderVoiceChoice } = await import("../js/voicechoice.js");

const BOTH = { voice: "american", default: "british", choices: ["british", "american"] };
const ANSWER = "The bank opens at nine. It closes at five. Bring your card.";
const [FIRST, SECOND, THIRD] = ["The bank opens at nine.", "It closes at five.", "Bring your card."];

class Player {
  constructor(log) { Object.assign(this, { log, paused: false }); }
  play() { this.log.push("play"); this.paused = false; queueMicrotask(() => { if (!this.paused && !this.isHeld) this.onended?.(); }); return Promise.resolve(); }
  pause() { this.paused = true; this.log.push("pause"); }
}

function made({ state = BOTH, speech } = {}) {
  const asked = [], device = [], log = [];
  const api = {
    speakingVoice: async () => { if (!state) throw new Error("away"); return state; },
    speech: async (text, answer, stopped) => { asked.push([text, answer, stopped]); return speech ? speech(text, asked.length - 1) : new Blob(["x"]); },
  };
  const player = new Player(log);
  const voice = new ServerVoice({ api, speakOnDevice: (text, continues) => device.push([text, continues]), makePlayer: () => player });
  return { voice, asked, device, log, player, texts: () => asked.map(([text]) => text) };
}

test("an answer is said sentence by sentence with one name for all of it", async () => {
  const { voice, asked, device, texts } = made();
  await voice.say(ANSWER, false);
  assert.deepEqual(texts(), [FIRST, SECOND, THIRD]);
  assert.equal(new Set(asked.map(([, name]) => name)).size, 1);
  assert.deepEqual(device, []);
  await voice.say(FIRST, false);
  assert.notEqual(asked[3][1], asked[0][1]);
});

test("without a choice on the server this device speaks as before", async () => {
  for (const state of [{ ...BOTH, choices: [] }, null]) {
    const { voice, asked, device } = made({ state });
    await voice.say(FIRST, false);
    await voice.say(SECOND, true);
    assert.deepEqual([asked, device], [[], [[FIRST, false], [SECOND, true]]]);
  }
});

test("a server that fails in the middle leaves only the rest to this device", async () => {
  const { voice, device } = made({ speech: (text) => { if (text === SECOND) throw new Error("away"); return new Blob(["x"]); } });
  await voice.say(ANSWER, false);
  await voice.say("And smile.", true);
  assert.deepEqual(device, [[`${SECOND} ${THIRD}`, false], ["And smile.", true]]);
});

test("a sound that can't be played is said by this device, one that broke off is not said again", async () => {
  for (const [currentTime, rest] of [[0, ANSWER], [1, `${SECOND} ${THIRD}`]]) {
    const { voice, device, player, asked } = made({ speech: (text, place) => { if (place) throw new Error("away"); return new Blob(["x"]); } });
    Object.assign(player, { currentTime, play() { queueMicrotask(() => player.onerror()); return Promise.resolve(); } });
    await voice.say(ANSWER, false);
    assert.deepEqual(device, [[rest, false]]);
    assert.equal(asked[0][2].aborted, true);
  }
});

test("stop ends the sound at once and nothing more is said", async () => {
  const { voice, asked, device, log, player } = made();
  player.isHeld = true;
  const saying = voice.say(ANSWER, false);
  for (let turn = 0; turn < 5; turn += 1) await settle();
  voice.stop();
  await saying;
  assert.deepEqual([log.filter((entry) => entry === "play").length, log.at(-1), device], [1, "pause", []]);
  assert.deepEqual(asked.map(([text, , stopped]) => [text, stopped.aborted]), [[FIRST, true], [SECOND, true]]);
});

test("a long first sentence is cut at a comma and every piece is short enough", () => {
  const long = "After the rain has gone in the afternoon, you can hang the washing outside, because it stays dry until about 7,500 people leave the match.";
  assert.deepEqual(piecesOf(long, true), ["After the rain has gone in the afternoon,", "you can hang the washing outside,", long.slice(76)]);
  assert.deepEqual(piecesOf(long, false).join(" "), long);
  const pieces = piecesOf("word ".repeat(300), true);
  assert.ok(pieces.every((piece) => piece.length <= 80) && pieces[0].length <= 60);
  assert.equal(pieces.join(" "), "word ".repeat(300).trim());
  assert.deepEqual(piecesOf("... !", true), []);
});

test("the sound comes from the brain and a stop ends the request", async () => {
  const sent = [], signals = [];
  const fetchImpl = async (path, options) => { sent.push([path, JSON.parse(options.body)]); signals.push(options.signal); return new Response("RIFF"); };
  const stopping = new AbortController();
  const sound = await new ArtyApi({ apiKey: "k" }, { fetchImpl }).speech(FIRST, "a1", stopping.signal);
  assert.deepEqual(sent, [["/v1/speech", { text: FIRST, answer: "a1" }]]);
  assert.equal(await sound.text(), "RIFF");
  stopping.abort();
  assert.equal(signals[0].aborted, true);
});

test("the choice is shown only where the server has one, and saved", async () => {
  const saved = [];
  const api = { speakingVoice: async () => BOTH, saveSpeakingVoice: async (voice) => { saved.push(voice); return { ...BOTH, voice }; } };
  const part = renderVoiceChoice(api);
  assert.equal(part.hidden, true);
  await settle();
  assert.equal(part.hidden, false);
  const picker = part.children[1];
  assert.deepEqual([picker.value, [...picker.children].map((option) => option.textContent)], ["american", ["British", "American"]]);
  picker.value = "british";
  await picker.listeners.change();
  assert.deepEqual([saved, part.children[1].value], [["british"], "british"]);
  for (const missing of [async () => ({ ...BOTH, choices: [] }), async () => { throw new Error("404"); }]) {
    const none = renderVoiceChoice({ speakingVoice: missing });
    await settle();
    assert.equal(none.hidden, true);
  }
});

test("the menu shows the choice and the files are kept for use without a connection", () => {
  const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");
  assert.match(read("../js/app.js"), /renderVoiceChoice\(state\.api\)/);
  for (const name of ["servervoice", "voicechoice"]) assert.match(read("../sw.js"), new RegExp(`"js/${name}\\.js"`));
});
