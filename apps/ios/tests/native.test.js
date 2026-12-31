import assert from "node:assert/strict";
import { test } from "node:test";
import { ArtyApi, GAVE_UP_MESSAGE } from "../js/api.js";
import { NATIVE_SETTINGS, NativeApp, nativeApp } from "../js/native.js";
import { WAITING, classifyFailure } from "../js/outbox.js";

const encode = (text) => Buffer.from(text).toString("base64");
const settle = () => new Promise((resolve) => setImmediate(resolve));

function standIn(answer = () => {}) {
  const posted = [];
  const app = new NativeApp({ postMessage: async (message) => {
    posted.push(message);
    return answer(message, (event) => app.receive(event));
  } });
  return { app, posted };
}

function answering(status, body, headers = {}) {
  return standIn((message, reply) => {
    if (message.kind !== "request") return;
    reply({ kind: "head", id: message.id, status, headers });
    if (body) reply({ kind: "chunk", id: message.id, data: encode(body) });
    reply({ kind: "end", id: message.id });
  });
}

test("only the app's own page finds the native part", () => {
  const messageHandlers = { arty: { postMessage: async () => {} } };
  assert.equal(nativeApp({ location: { protocol: "https:" }, webkit: { messageHandlers } }), null);
  assert.equal(nativeApp({ location: { protocol: "arty-app:" } }), null);
  const scope = { location: { protocol: "arty-app:" }, webkit: { messageHandlers } };
  const found = nativeApp(scope);
  assert.ok(found instanceof NativeApp);
  assert.equal(nativeApp(scope), found);
  assert.equal(scope.artyNative, found);
});

test("a call to the API goes through the native part with no key in it", async () => {
  const { app, posted } = answering(200, JSON.stringify({ tasks: [{ id: 4 }] }));
  const api = new ArtyApi(NATIVE_SETTINGS, { fetchImpl: app.fetch });
  assert.deepEqual(await api.tasks(), [{ id: 4 }]);
  assert.equal(posted.length, 1);
  assert.equal(posted[0].path, "/v1/tasks?limit=50");
  assert.equal(posted[0].method, "GET");
  assert.deepEqual(Object.keys(posted[0].headers), ["Accept"]);
  assert.doesNotMatch(JSON.stringify(posted), /Bearer|CF-Access/i);
});

test("a key typed on a page goes with that page's calls alone, named as typed and not as a header", async () => {
  const { app, posted } = answering(401, JSON.stringify({ error: { message: "invalid API key" } }));
  const heard = [];
  app.on("connection", ({ reason }) => heard.push(reason));
  const api = new ArtyApi(NATIVE_SETTINGS, { fetchImpl: app.fetch });
  await assert.rejects(api.withKey("typed-key").settingsOverview(), /invalid API key/);
  assert.equal(posted[0].typedKey, "typed-key");
  assert.deepEqual(Object.keys(posted[0].headers), ["Accept"]);
  assert.deepEqual(heard, ["ok"]);
  await assert.rejects(api.settingsOverview(), /invalid API key/);
  assert.equal(posted[1].typedKey, undefined);
  assert.deepEqual(heard, ["ok", "refused"]);
});

test("json goes along as text and an error keeps the brain's words", async () => {
  const { app, posted } = answering(409, JSON.stringify({ error: { message: "That already went through." } }));
  const api = new ArtyApi(NATIVE_SETTINGS, { fetchImpl: app.fetch });
  await assert.rejects(api.undoHeld("h1"), (error) => error.status === 409 && error.message === "That already went through.");
  assert.equal(posted[0].text, "{}");
});

test("a streamed answer arrives piece by piece", async () => {
  const { app, posted } = standIn();
  const asked = app.fetch("/v1/chat/completions", { method: "POST", body: "{}" });
  await settle();
  const { id } = posted[0];
  app.receive({ kind: "head", id, status: 200, headers: {} });
  const reader = (await asked).body.getReader();
  app.receive({ kind: "chunk", id, data: encode("one ") });
  assert.equal(Buffer.from((await reader.read()).value).toString(), "one ");
  app.receive({ kind: "chunk", id, data: encode("two") });
  assert.equal(Buffer.from((await reader.read()).value).toString(), "two");
  app.receive({ kind: "end", id });
  assert.equal((await reader.read()).done, true);
});

test("a file goes up in pieces, in order, before its request", async () => {
  const bytes = Uint8Array.from({ length: 900_000 }, (_, index) => index % 251);
  const { app, posted } = answering(201, JSON.stringify({ id: "f1" }));
  const api = new ArtyApi(NATIVE_SETTINGS, { fetchImpl: app.fetch });
  const attachment = await api.upload(new File([bytes], "caf\u00e9 plan.bin", { type: "application/x-plan" }));
  assert.equal(attachment.fileId, "f1");
  const pieces = posted.filter((message) => message.kind === "body");
  assert.ok(pieces.length > 1);
  assert.deepEqual(Buffer.concat(pieces.map((piece) => Buffer.from(piece.data, "base64"))), Buffer.from(bytes));
  const request = posted.at(-1);
  assert.equal(request.kind, "request");
  assert.equal(request.hasBody, true);
  assert.equal(request.id, pieces[0].id);
  assert.equal(request.headers["X-Filename"], "caf%C3%A9%20plan.bin");
});

test("bytes of a picture come back unchanged", async () => {
  const picture = Uint8Array.from([0, 255, 128, 10, 13]);
  const { app } = standIn((message, reply) => {
    reply({ kind: "head", id: message.id, status: 200, headers: { "Content-Type": "image/png" } });
    reply({ kind: "chunk", id: message.id, data: Buffer.from(picture).toString("base64") });
    reply({ kind: "end", id: message.id });
  });
  const blob = await new ArtyApi(NATIVE_SETTINGS, { fetchImpl: app.fetch }).pictureImage("p1");
  assert.equal(blob.type, "image/png");
  assert.deepEqual(new Uint8Array(await blob.arrayBuffer()), picture);
});

test("a message the native part never sent waits to be sent again, one that may have arrived does not", async () => {
  for (const [neverSent, kind] of [[true, WAITING], [false, "unsure"]]) {
    const { app } = standIn((message, reply) => reply({ kind: "failed", id: message.id, neverSent, reason: "unreachable", message: "no route" }));
    const failure = await new ArtyApi(NATIVE_SETTINGS, { fetchImpl: app.fetch }).startChat([], "Arty").catch((error) => error);
    assert.equal(failure.status, 0);
    assert.equal(classifyFailure(failure, 0), kind);
  }
});

test("a server that is not the paired Arty is named, not called a lost connection", async () => {
  const words = "The server at that address isn't your Arty, so the key wasn't sent.";
  const { app } = standIn((message, reply) => reply({ kind: "failed", id: message.id, neverSent: true, reason: "notArty", message: words }));
  const failure = await new ArtyApi(NATIVE_SETTINGS, { fetchImpl: app.fetch }).tasks().catch((error) => error);
  assert.equal(failure.message, words);
  assert.equal(failure.status, -1);
  assert.equal(failure.neverSent, true);
});

test("a time-out and a stop both end the native request", async () => {
  const { app, posted } = standIn();
  const api = new ArtyApi(NATIVE_SETTINGS, { fetchImpl: app.fetch });
  const failure = await api.request("GET", "/v1/tasks", undefined, 10).catch((error) => error);
  assert.equal(failure.timedOut, true);
  assert.deepEqual(posted.at(-1), { kind: "cancel", id: posted[0].id });

  const stopper = new AbortController();
  const asked = app.fetch("/v1/chat/completions", { method: "POST", body: "{}", signal: stopper.signal });
  await settle();
  const { id } = posted.at(-1);
  app.receive({ kind: "head", id, status: 200, headers: {} });
  const reader = (await asked).body.getReader();
  stopper.abort();
  await assert.rejects(reader.read(), { name: "AbortError" });
  assert.deepEqual(posted.at(-1), { kind: "cancel", id });
  app.receive({ kind: "chunk", id, data: encode("late") });
});

test("a request that was stopped before it began is never handed over", async () => {
  const { app, posted } = standIn();
  await assert.rejects(app.fetch("/v1/tasks", { signal: AbortSignal.abort() }), { name: "AbortError" });
  assert.deepEqual(posted, []);
});

test("an answer without content has no body, and a refusal by the native part fails the call", async () => {
  const { app } = answering(204);
  assert.equal(await (await app.fetch("/v1/ratings/1", { method: "DELETE" })).text(), "");
  const refusing = new NativeApp({ postMessage: async () => { throw new Error("not allowed"); } });
  await assert.rejects(refusing.fetch("/link/phone/begin"), /not allowed/);
});

test("the page hears whether Arty can be reached", async () => {
  const { app } = standIn((message, reply) => {
    if (message.path === "/v1/tasks") return reply({ kind: "failed", id: message.id, neverSent: true, reason: "unreachable", message: "off" });
    return reply({ kind: "head", id: message.id, status: message.path === "/v1/held" ? 401 : 200, headers: {} });
  });
  const heard = [];
  app.on("connection", (event) => heard.push(event.reason));
  await app.fetch("/v1/tasks").catch(() => {});
  await app.fetch("/v1/schedules");
  await app.fetch("/v1/held");
  assert.deepEqual(heard, ["unreachable", "ok", "refused"]);
});

test("events from the native part reach their listeners until they leave", () => {
  const { app } = standIn();
  const heard = [];
  const leave = app.on("listening", (event) => heard.push(event.text));
  app.receive({ kind: "listening", text: "hello" });
  leave();
  app.receive({ kind: "listening", text: "again" });
  app.receive({ kind: "unknown" });
  assert.deepEqual(heard, ["hello"]);
});

test("a saved file is handed over whole with its name", async () => {
  const { app, posted } = standIn();
  await app.shareFile(new Blob(["{}"]), "persona.json");
  assert.deepEqual(posted.map((message) => message.kind), ["body", "shareFile"]);
  assert.equal(posted[1].name, "persona.json");
  assert.equal(posted[1].id, posted[0].id);
});

test("ids of one page load never meet those of the next, and late events of an old page are dropped", async () => {
  const before = standIn();
  const after = standIn();
  before.app.fetch("/v1/tasks");
  const asked = after.app.fetch("/v1/schedules");
  await settle();
  const [{ id: oldId }] = before.posted;
  const [{ id }] = after.posted;
  assert.notEqual(oldId, id);
  for (const made of [oldId, id]) assert.match(made, /^r[0-9a-f]{16}-[0-9]{1,12}$/);
  const heard = [];
  after.app.on("connection", (event) => heard.push(event.reason));
  after.app.receive({ kind: "head", id: oldId, status: 401, headers: {} });
  after.app.receive({ kind: "failed", id: oldId, reason: "notArty" });
  assert.deepEqual(heard, []);
  after.app.receive({ kind: "head", id, status: 200, headers: {} });
  after.app.receive({ kind: "end", id });
  assert.equal((await asked).status, 200);
});

test("a stop while a file is still being handed over sends no more of it and no request", async () => {
  const stopper = new AbortController();
  const { app, posted } = standIn((message) => { if (message.kind === "body") stopper.abort(); });
  const asked = app.fetch("/v1/files", { method: "POST", body: new Blob([new Uint8Array(900_000)]), signal: stopper.signal });
  await assert.rejects(asked, { name: "AbortError" });
  for (let turn = 0; turn < 5; turn += 1) await settle();
  assert.deepEqual(posted.map((message) => message.kind), ["body", "cancel"]);
});

test("a stop after the last piece of a file, before its request, sends no request", async () => {
  const stopper = new AbortController();
  const { app, posted } = standIn((message) => { if (message.kind === "body") stopper.abort(); });
  const asked = app.fetch("/v1/files", { method: "POST", body: new Blob(["small"]), signal: stopper.signal });
  await assert.rejects(asked, { name: "AbortError" });
  for (let turn = 0; turn < 5; turn += 1) await settle();
  assert.deepEqual(posted.map((message) => message.kind), ["body", "cancel"]);
});

test("a stop after the answer has ended cancels nothing", async () => {
  const stopper = new AbortController();
  const { app, posted } = answering(200, "{}");
  const response = await app.fetch("/v1/tasks", { signal: stopper.signal });
  stopper.abort();
  await settle();
  assert.deepEqual(posted.map((message) => message.kind), ["request"]);
  assert.equal(await response.text(), "{}");
});

test("an answer waits through a server that is not Arty, too old or behind a lapsed access page", async () => {
  for (const reason of ["notArty", "tooOld", "accessLapsed"]) {
    let polls = 0;
    const { app } = standIn((message, reply) => {
      polls += 1;
      if (polls < 3) return reply({ kind: "failed", id: message.id, neverSent: true, reason, message: `why ${reason}` });
      reply({ kind: "head", id: message.id, status: 200, headers: {} });
      reply({ kind: "chunk", id: message.id, data: encode(JSON.stringify({ status: "done", answer: "Still here." })) });
      return reply({ kind: "end", id: message.id });
    });
    const told = [];
    const result = await new ArtyApi(NATIVE_SETTINGS, { fetchImpl: app.fetch }).waitForAnswer("job1", { onAway: (why) => told.push(why), sleep: async () => {} });
    assert.deepEqual(result, { failed: false, text: "Still here.", toolsUsed: [] });
    assert.deepEqual(told, [`why ${reason}`, `why ${reason}`]);
  }
});

test("time at another server does not use up the wait, until Arty itself no longer has the answer", async () => {
  const minute = 60_000;
  const waitAwayFor = async (minutesAway) => {
    let clock = 0;
    const { app } = standIn((message, reply) => {
      if (clock < minutesAway * minute) return reply({ kind: "failed", id: message.id, neverSent: true, reason: "notArty", message: "not yours" });
      reply({ kind: "head", id: message.id, status: 200, headers: {} });
      reply({ kind: "chunk", id: message.id, data: encode(JSON.stringify({ status: "done", answer: "Late." })) });
      return reply({ kind: "end", id: message.id });
    });
    return new ArtyApi(NATIVE_SETTINGS, { fetchImpl: app.fetch }).waitForAnswer("job1", { sleep: async () => { clock += minute; }, now: () => clock });
  };
  assert.equal((await waitAwayFor(40)).text, "Late.");
  assert.deepEqual(await waitAwayFor(Infinity), { failed: true, text: GAVE_UP_MESSAGE });
});
