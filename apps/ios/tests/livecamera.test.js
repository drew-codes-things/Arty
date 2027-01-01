import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { ArtyApi } from "../js/api.js";
import { LiveCamera, MODEL_CANT_SEE, TITLE, greysOf, hasChangedEnough, questionLines, smallSize, timeLeft } from "../js/livecamera.js";
import { FakeElement, button, installPage, settle } from "./fake-page.js";

const VIEW = { enabled: true, minutes: 10, can_look: true, goes_online: false };

class FakeTrack {
  constructor() { Object.assign(this, { listeners: {}, isLit: true }); }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  getSettings() { return { deviceId: "one" }; }
  stop() { this.isLit = false; }
}

class FakeStream {
  constructor() { this.track = new FakeTrack(); }
  getTracks() { return [this.track]; }
  getVideoTracks() { return [this.track]; }
}

function world({ answer = () => ({ taken: true, seconds_left: 500, said: null }), view = VIEW, cameras = 2, open = null, started = null } = {}) {
  const { toast } = installPage();
  const listeners = {};
  const body = new FakeElement("body");
  const pixels = { shade: 10 };
  Object.assign(document, { body, addEventListener: (type, listener) => { listeners[type] = listener; }, removeEventListener: (type) => { delete listeners[type]; },
    createElement: (tag) => {
      const made = new FakeElement(tag);
      const removed = made.remove;
      made.remove = () => { removed.call(made); body.children = body.children.filter((child) => child !== made); };
      if (tag === "video") Object.assign(made, { videoWidth: 1280, videoHeight: 720, play: async () => {} });
      if (tag === "canvas") {
        Object.assign(made, { toDataURL: () => `data:image/jpeg;base64,${made.width}x${made.height}`, getContext: () => ({ drawImage() {},
          getImageData: (_x, _y, width, height) => ({ data: new Array(width * height * 4).fill(pixels.shade) }) }) });
      }
      return made;
    } });
  const asked = [];
  const streams = [];
  const clock = { now: 1_000_000 };
  const devices = {
    getUserMedia: async (wanted) => {
      if (open) await open(wanted);
      streams.push(Object.assign(new FakeStream(), { wanted }));
      return streams.at(-1);
    },
    enumerateDevices: async () => Array.from({ length: cameras }, (_, index) => ({ kind: "videoinput", deviceId: ["one", "two"][index] })),
  };
  const api = new ArtyApi({ apiKey: "made-up" }, { fetchImpl: async (path, options) => {
    const call = { path, method: options.method, body: options.body ? JSON.parse(options.body) : null };
    asked.push(call);
    const wanted = call.method === "GET" ? view : path === "/v1/live-camera" ? await (started ?? (() => ({ session: "s1", seconds_left: 600 })))() : answer(call);
    return wanted instanceof Response ? wanted : new Response(JSON.stringify(wanted), { status: 200 });
  } });
  const said = [];
  const live = new LiveCamera({ api, devices, onSaid: (text, chat) => said.push([text, chat]), now: () => clock.now });
  const press = (name) => button(body, name).click();
  const pass = async (seconds) => {
    for (let second = 0; second < seconds && live.run; second += 1) {
      clock.now += 1000;
      live.tick(live.run);
      await settle();
    }
  };
  return { api, asked, body, clock, devices, listeners, live, pass, pixels, press, said, streams, toast };
}

async function watching(options) {
  const made = world(options);
  const asking = made.live.ask("chat-1");
  await settle();
  made.press("Yes, start watching");
  await asking;
  clearInterval(made.live.run?.timer);
  return made;
}

const steps = (asked, name) => asked.filter((call) => call.path === `/v1/live-camera/${name}`);

test("nothing starts before a yes, and the question says exactly what happens", async () => {
  const made = world();
  const asking = made.live.ask("chat-1");
  await settle();
  assert.equal(made.streams.length, 0);
  const shown = made.body.textContent;
  assert.ok(shown.includes(TITLE));
  for (const words of ["small picture every few seconds", "hears nothing", "Only the AI model on your own server sees the pictures", "not saved", "red sign",
    "after 10 minutes", "If other people are in view"]) assert.ok(shown.includes(words), words);
  made.press("Not now");
  await asking;
  assert.equal(made.streams.length, 0);
  assert.deepEqual(made.asked.map((call) => call.method), ["GET"]);
  assert.equal(made.body.children.length, 0);
});

test("a model online that was allowed for the camera is named in the question", () => {
  assert.ok(questionLines({ ...VIEW, goes_online: true }).some((line) => line.includes("short description, never a picture")));
  assert.ok(!questionLines(VIEW).some((line) => line.includes("online")));
});

test("Escape and another chat count as no", async () => {
  for (const say of [(made) => made.listeners.keydown({ key: "Escape" }), (made) => made.live.keepTo("chat-2")]) {
    const made = world();
    const asking = made.live.ask("chat-1");
    await settle();
    say(made);
    await asking;
    assert.equal(made.streams.length, 0);
  }
});

test("another chat opened while Live loads gets no question, and the first chat's camera stays off", async () => {
  const made = world();
  let show;
  made.live.view = () => new Promise((resolve) => { show = resolve; });
  const asking = made.live.ask("chat-1");
  made.live.keepTo("chat-2");
  made.live.keepTo("chat-1");
  show(VIEW);
  await settle();
  const question = button(made.body, "Yes, start watching");
  question?.click();
  await asking;
  assert.equal(question, undefined);
  assert.equal(made.streams.length, 0);
});

test("stop() while Live loads or asks shows no question and opens no camera", async () => {
  const loading = world();
  let show;
  loading.live.view = () => new Promise((resolve) => { show = resolve; });
  const asking = loading.live.ask("chat-1");
  await loading.live.stop();
  show(VIEW);
  await settle();
  const question = button(loading.body, "Yes, start watching");
  question?.click();
  await asking;
  clearInterval(loading.live.run?.timer);
  assert.equal(question, undefined);
  assert.equal(loading.streams.length, 0);
  const shown = world();
  const answered = shown.live.ask("chat-1");
  await settle();
  await shown.live.stop();
  const left = button(shown.body, "Yes, start watching");
  left?.click();
  await answered;
  assert.equal(left, undefined);
  assert.equal(shown.streams.length, 0);
});

test("stop() is done only when the server has heard of it, with the camera off before", async () => {
  const made = await watching();
  let heard;
  const request = made.api.request.bind(made.api);
  made.api.request = async (...sent) => { await new Promise((resolve) => { heard = resolve; }); return request(...sent); };
  let isDone = false;
  const stopping = made.live.stop().then(() => { isDone = true; });
  await settle();
  assert.equal(made.streams[0].track.isLit, false);
  assert.equal(isDone, false);
  heard();
  await stopping;
  assert.equal(steps(made.asked, "stop").length, 1);
});

test("the chat it was asked in may be drawn again while Live loads", async () => {
  const made = world();
  const asking = made.live.ask("chat-1");
  made.live.keepTo("chat-1");
  await settle();
  made.press("Not now");
  await asking;
});

test("pressing Live twice asks one question", async () => {
  const made = world();
  const asking = [made.live.ask("chat-1"), made.live.ask("chat-1")];
  await settle();
  asking.push(made.live.ask("chat-1"));
  await settle();
  assert.equal(made.body.children.length, 1);
  made.press("Not now");
  await Promise.all(asking);
  assert.equal(made.body.children.length, 0);
  assert.equal(made.streams.length, 0);
});

test("the question starts on Not now", async () => {
  const made = world();
  const asking = made.live.ask("chat-1");
  await settle();
  assert.equal(document.activeElement, button(made.body, "Not now"));
  made.press("Not now");
  await asking;
});

test("a left page is heard while it is on, and no longer after", async () => {
  const heard = {};
  const before = [globalThis.addEventListener, globalThis.removeEventListener];
  Object.assign(globalThis, { addEventListener: (type, listener) => { heard[type] = listener; }, removeEventListener: (type) => { delete heard[type]; } });
  try {
    const made = await watching();
    heard.pagehide();
    assert.equal(made.streams[0].track.isLit, false);
    assert.equal(made.live.isOn(), false);
    assert.deepEqual(heard, {});
  } finally {
    [globalThis.addEventListener, globalThis.removeEventListener] = before;
  }
});

test("Stop ends the timer", async () => {
  const before = [globalThis.setInterval, globalThis.clearInterval];
  const running = new Set();
  globalThis.setInterval = () => { running.add("timer"); return "timer"; };
  globalThis.clearInterval = (timer) => running.delete(timer);
  try {
    const made = world();
    const asking = made.live.ask("chat-1");
    await settle();
    made.press("Yes, start watching");
    await asking;
    assert.equal(running.size, 1);
    made.press("Stop");
    assert.equal(running.size, 0);
  } finally {
    [globalThis.setInterval, globalThis.clearInterval] = before;
  }
});

test("a yes opens the camera without sound, tells the server and shows the sign with the time left", async () => {
  const made = await watching();
  assert.equal(made.streams[0].wanted.audio, false);
  assert.equal(made.streams[0].wanted.video.facingMode, "environment");
  assert.deepEqual(made.asked[1].body, { agreed: true, chat_id: "chat-1", via: "iphone" });
  assert.ok(made.body.classList.contains("live-on"));
  assert.ok(made.body.textContent.includes("Arty is watching"));
  assert.ok(made.body.textContent.includes("10:00 left"));
  made.clock.now += 61_000;
  made.live.run.heardAt = made.clock.now;
  made.live.tick(made.live.run);
  assert.ok(made.body.textContent.includes("8:59 left"));
});

test("Stop, a hidden page and a left page turn the camera off before anything is sent", async () => {
  for (const leave of [(made) => made.press("Stop"), (made) => { document.visibilityState = "hidden"; made.listeners.visibilitychange(); },
    (made) => made.live.whenGone(), (made) => made.live.keepTo("chat-2")]) {
    const made = await watching();
    const lit = [];
    made.api.fetchImpl = null;
    const request = made.api.request.bind(made.api);
    made.api.request = async (...sent) => { lit.push(made.streams[0].track.isLit); return request(...sent); };
    leave(made);
    assert.equal(made.streams[0].track.isLit, false);
    assert.deepEqual(lit, [false]);
    assert.equal(made.body.children.length, 0);
    assert.equal(made.body.classList.contains("live-on"), false);
    assert.equal(made.api.live, null);
    assert.equal(made.live.isOn(), false);
  }
});

test("the same chat keeps it on", async () => {
  const made = await watching();
  made.live.keepTo("chat-1");
  assert.ok(made.live.isOn());
});

test("a call or another app that takes the camera ends it", async () => {
  for (const change of ["mute", "ended"]) {
    const made = await watching();
    made.streams[0].track.listeners[change]();
    assert.equal(made.live.isOn(), false);
    assert.equal(made.streams[0].track.isLit, false);
    assert.match(made.toast.textContent, /took the camera/);
  }
});

test("a camera that opens after Stop goes off again and no session is asked for", async () => {
  let let_in;
  const made = world({ open: () => new Promise((resolve) => { let_in = resolve; }) });
  const asking = made.live.ask("chat-1");
  await settle();
  made.press("Yes, start watching");
  await settle();
  made.press("Stop");
  let_in();
  await asking;
  assert.equal(made.streams[0].track.isLit, false);
  assert.deepEqual(made.asked.map((call) => call.method), ["GET"]);
});

test("a session that starts after Stop is ended on the server too", async () => {
  let begin;
  const made = world({ started: () => new Promise((resolve) => { begin = resolve; }) });
  const asking = made.live.ask("chat-1");
  await settle();
  made.press("Yes, start watching");
  await settle();
  made.press("Stop");
  begin({ session: "late", seconds_left: 600 });
  await asking;
  await settle();
  assert.deepEqual(steps(made.asked, "stop").map((call) => call.body.session), ["late"]);
  assert.equal(made.streams[0].track.isLit, false);
});

test("a refused start turns the camera off and says why", async () => {
  const made = await watching({ started: () => new Response(JSON.stringify({ error: { message: "switched off" } }), { status: 403 }) });
  assert.equal(made.live.isOn(), false);
  assert.equal(made.streams[0].track.isLit, false);
  assert.match(made.toast.textContent, /switched off/);
});

test("a small picture goes only when it changed enough, else a sign of life", async () => {
  const made = await watching();
  await made.pass(5);
  assert.deepEqual(steps(made.asked, "frame").map((call) => call.body), [{ session: "s1", chat_id: "chat-1", via: "iphone", picture: "768x432" }]);
  await made.pass(15);
  assert.equal(steps(made.asked, "frame").length, 1);
  assert.equal(steps(made.asked, "alive").length, 3);
  made.pixels.shade = 200;
  await made.pass(5);
  assert.equal(steps(made.asked, "frame").length, 2);
});

test("a picture the server was too busy for is offered again", async () => {
  let isBusy = true;
  const made = await watching({ answer: () => ({ taken: !isBusy, seconds_left: 500, said: null }) });
  await made.pass(10);
  assert.equal(steps(made.asked, "frame").length, 2);
  isBusy = false;
  await made.pass(15);
  assert.equal(steps(made.asked, "frame").length, 3);
});

test("it ends at its time, when Arty can't be reached for 15 seconds and when the server says it is over", async () => {
  const timed = await watching();
  timed.live.run.endsAt = timed.clock.now + 2000;
  await timed.pass(3);
  assert.match(timed.toast.textContent, /ended by itself/);
  assert.equal(timed.streams[0].track.isLit, false);
  const lost = await watching({ answer: () => { throw new TypeError("offline"); } });
  await lost.pass(14);
  assert.ok(lost.live.isOn());
  await lost.pass(2);
  assert.equal(lost.live.isOn(), false);
  const over = await watching({ answer: () => new Response(JSON.stringify({ error: { message: "has ended" } }), { status: 410 }) });
  await over.pass(6);
  assert.equal(over.live.isOn(), false);
  assert.equal(over.streams[0].track.isLit, false);
});

test("the server's time can shorten what is left, never lengthen it", async () => {
  const made = await watching({ answer: () => ({ taken: true, seconds_left: 99999, said: null }) });
  const { endsAt } = made.live.run;
  await made.pass(6);
  assert.equal(made.live.run.endsAt, endsAt);
});

test("the other camera replaces the first, whose light goes out", async () => {
  const made = await watching();
  await made.press("Use the other camera");
  assert.equal(made.streams[0].track.isLit, false);
  assert.equal(made.streams[1].track.isLit, true);
  assert.equal(made.streams[1].wanted.video.facingMode, "user");
  assert.equal(button((await watching({ cameras: 1 })).body, "Use the other camera"), undefined);
});

test("Stop during a change of camera opens no camera again", async () => {
  const made = await watching();
  made.live.run.side = "";
  let list;
  made.devices.enumerateDevices = () => new Promise((resolve) => { list = resolve; });
  const changing = made.press("Use the other camera");
  made.press("Stop");
  list([{ kind: "videoinput", deviceId: "one" }, { kind: "videoinput", deviceId: "two" }]);
  await changing;
  assert.equal(made.streams.length, 1);
  assert.equal(made.streams[0].track.isLit, false);
});

test("what was asked to be told arrives as one line in its chat", async () => {
  const lines = ["The kettle.", null, null];
  const made = await watching({ answer: () => ({ taken: true, seconds_left: 500, said: lines.shift() ?? null }) });
  await made.pass(15);
  assert.deepEqual(made.said, [["The kettle.", "chat-1"]]);
});

test("a message carries the session only in its own chat and only while it is on", async () => {
  const made = await watching();
  const body = (chat) => made.api.chatBody([{ role: "user", content: "hi" }], "arty", chat);
  assert.equal(body("chat-1").live_camera, "s1");
  assert.equal("live_camera" in body("chat-2"), false);
  assert.equal("live_camera" in body(""), false);
  made.press("Stop");
  assert.equal("live_camera" in body("chat-1"), false);
});

test("a server whose model can't look says so before the camera opens", async () => {
  const made = world({ view: { ...VIEW, can_look: false } });
  await assert.rejects(made.live.ask("chat-1"), /can't look at pictures/);
  assert.equal(made.streams.length, 0);
});

test("sizes, change and time are worked out on the device", () => {
  assert.deepEqual(smallSize(1920, 1080), { width: 768, height: 432 });
  assert.deepEqual(smallSize(1080, 1920), { width: 432, height: 768 });
  assert.deepEqual(smallSize(320, 240), { width: 320, height: 240 });
  assert.deepEqual(greysOf({ data: [10, 20, 30, 255, 0, 0, 0, 255] }), [20, 0]);
  const still = new Array(100).fill(100);
  assert.equal(hasChangedEnough(null, still), true);
  assert.equal(hasChangedEnough(still, still.map((value, index) => (index < 5 ? 200 : value))), false);
  assert.equal(hasChangedEnough(still, still.map((value, index) => (index < 6 ? 200 : value))), true);
  assert.equal(hasChangedEnough(still, still.map((value) => value + 15)), false);
  assert.equal(timeLeft(599.2), "10:00");
  assert.equal(timeLeft(-3), "0:00");
});

test("the sign lies above everything, stays in place and makes room for itself", () => {
  const styles = readFileSync(new URL("../app.css", import.meta.url), "utf8");
  const rules = (selector) => styles.split(`\n${selector} {`)[1].split("}")[0];
  assert.match(rules(".live-sign"), /position: fixed; top: 0;/);
  const highest = Math.max(...[...styles.matchAll(/z-index: (\d+)/g)].map(([, height]) => Number(height)));
  assert.match(rules(".live-sign"), new RegExp(`z-index: ${highest};`));
  assert.equal(styles.split(`z-index: ${highest};`).length, 2);
  assert.match(rules("body.live-on"), /--safe-top: var\(--live-sign\)/);
  assert.match(rules(".composer-top"), /flex-wrap: wrap;/);
  assert.match(rules(".live-switch, .live-stop"), /height: var\(--touch\)/);
});

test("nothing of it stays on the device", () => {
  const source = readFileSync(new URL("../js/livecamera.js", import.meta.url), "utf8");
  for (const never of ["localStorage", "sessionStorage", "indexedDB", "caches", "console.", "saveFile"]) assert.ok(!source.includes(never), never);
});

async function chatWith(view) {
  globalThis.requestAnimationFrame ??= (work) => work();
  const made = world({ view });
  const { ChatView } = await import("../js/chat.js");
  const values = new Map();
  const storage = { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
  Object.defineProperty(globalThis, "navigator", { value: { mediaDevices: made.devices }, configurable: true });
  made.api.models = async () => [];
  made.api.held = async () => [];
  const chat = new ChatView({ api: made.api, storage, container: new FakeElement("section"), titleElement: new FakeElement("h1"), onConversationsChanged() {} });
  chat.newChat();
  await chat.offerLive();
  return { ...made, chat };
}

test("the chat shows Live only when the server has it switched on", async () => {
  assert.equal((await chatWith(VIEW)).chat.liveButton.hidden, false);
  assert.equal((await chatWith({ ...VIEW, enabled: false })).chat.liveButton.hidden, true);
  assert.equal((await chatWith(new Response("{}", { status: 404 }))).chat.liveButton.hidden, true);
});

test("a new chat and a call end it, and a line lands in the chat it was asked in", async () => {
  for (const leave of [(chat) => chat.newChat(), (chat) => chat.remove(chat.current.id), (chat) => { chat.native = { post: async () => {} }; return chat.startCall(); }]) {
    const { chat, body, streams } = await chatWith(VIEW);
    const asking = chat.startLive();
    await settle();
    button(body, "Yes, start watching").click();
    await asking;
    clearInterval(chat.live.run.timer);
    assert.equal(chat.live.run.chat, chat.current.id);
    chat.live.onSaid("It boils.", chat.current.id);
    assert.equal(chat.current.messages.at(-1).content, "It boils.");
    assert.ok(chat.live.isOn());
    await leave(chat);
    assert.equal(streams[0].track.isLit, false);
    assert.equal(chat.live.isOn(), false);
  }
});

test("a picture the server asks for again is sent although the view stayed the same", async () => {
  let wants = false;
  const made = await watching({ answer: (call) => ({ seconds_left: 500, said: null, ...(call.path.endsWith("/frame") ? { taken: true } : wants ? { send_again: true } : {}) }) });
  await made.pass(12);
  assert.equal(steps(made.asked, "frame").length, 1);
  wants = true;
  await made.pass(12);
  assert.ok(steps(made.asked, "frame").length >= 2);
});

const SEPARATE = [{ id: "Arty", canWatch: true }, { id: "solo/side", canWatch: false }];

test("the models list carries can_watch through, and true when the brain doesn't say", async () => {
  const api = new ArtyApi({ apiKey: "made-up" }, { fetchImpl: async () => new Response(JSON.stringify({ data: [{ id: "solo/side", can_watch: false }, { id: "Arty" }] })) });
  assert.deepEqual((await api.models()).map((model) => model.canWatch), [false, true]);
});

test("with a model that can't see Live is greyed out and one sentence says why", async () => {
  const { chat } = await chatWith(VIEW);
  chat.models = SEPARATE;
  chat.chooseModel("solo/side");
  assert.equal(chat.liveButton.disabled, true);
  assert.equal(chat.liveNote.hidden, false);
  assert.equal(chat.liveNote.textContent, MODEL_CANT_SEE);
  chat.chooseModel("Arty");
  assert.equal(chat.liveButton.disabled, false);
  assert.equal(chat.liveNote.hidden, true);
  const off = (await chatWith({ ...VIEW, enabled: false })).chat;
  off.models = SEPARATE;
  off.chooseModel("solo/side");
  assert.equal(off.liveNote.hidden, true);
});

test("a server that answers after such a model was chosen shows the sentence at once, for a screen reader too", async () => {
  const { chat } = await chatWith(VIEW);
  chat.liveButton.hidden = true;
  chat.models = SEPARATE;
  chat.chooseModel("solo/side");
  assert.equal(chat.liveNote.hidden, true);
  await chat.offerLive();
  assert.equal(chat.liveNote.hidden, false);
  assert.equal(chat.liveNote.attributes.role, "status");
  assert.equal(chat.liveNote.attributes["aria-live"], "polite");
});

test("choosing a model that can't see ends a running camera with the sentence, by hand and by a message", async () => {
  for (const choose of [(chat) => chat.chooseModel("solo/side"), (chat) => { chat.current = { ...chat.current, model: "solo/side" }; chat.render(); }]) {
    const { asked, chat, body, streams, toast } = await chatWith(VIEW);
    chat.models = SEPARATE;
    const asking = chat.startLive();
    await settle();
    button(body, "Yes, start watching").click();
    await asking;
    clearInterval(chat.live.run.timer);
    choose(chat);
    await settle();
    assert.equal(chat.live.isOn(), false);
    assert.equal(streams[0].track.isLit, false);
    assert.equal(toast.textContent, MODEL_CANT_SEE);
    assert.equal(steps(asked, "stop").length, 1);
  }
});

test("a press on Live that ends after such a model was chosen leaves the button grey", async () => {
  const { chat } = await chatWith(VIEW);
  chat.models = SEPARATE;
  const pressed = chat.liveButton.click();
  await settle();
  chat.chooseModel("solo/side");
  await pressed;
  await settle();
  assert.equal(chat.live.isOn(), false);
  assert.equal(chat.liveButton.disabled, true);
});

test("the worker keeps the new file", () => {
  assert.match(readFileSync(new URL("../sw.js", import.meta.url), "utf8"), /"js\/livecamera\.js"/);
});
