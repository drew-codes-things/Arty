import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";
import { FakeElement, reply, settle } from "../../authorise/tests/fake_page.js";
import { readScannedCode } from "../../ios/js/setupcode.js";
import { accessToHandOver, isOnlyThisMachine, linkText, qrPicture, start } from "../start.js";

const AT_HOME = "http://192.0.2.13:8081/start";
const KEY = { apiKey: "app-key", accessId: "", accessSecret: "" };
const OFFER = { offer: "A".repeat(16), code: "0123456789abcdef0123456789abcdef", expires_in: 120 };
const GENERATOR = readFileSync(new URL("../qrcode-generator.js", import.meta.url), "utf8");
const IDS = ["status", "ask", "code-status", "code", "address", "api-address", "starfire-address"];

function qrMaker() {
  const page = vm.createContext({});
  vm.runInContext(GENERATOR, page);
  return page.qrcode;
}

async function opened({ saved, answers = {}, address = AT_HOME } = {}) {
  const elements = Object.fromEntries(IDS.map((id) => [id, new FakeElement(id)]));
  globalThis.document = {
    getElementById: (id) => elements[id], createElement: (tag) => new FakeElement(tag), createElementNS: (space, tag) => new FakeElement(tag),
  };
  globalThis.FormData = class {
    constructor(form) { this.fields = form.all("input").map((input) => [input.attributes.name, input.value]); }
    [Symbol.iterator]() { return this.fields[Symbol.iterator](); }
  };
  globalThis.qrcode = qrMaker();
  const calls = [];
  globalThis.fetch = async (path, options) => {
    calls.push({ path, ...options });
    const next = answers[`${options.method} ${path}`];
    const answer = await (Array.isArray(next) ? next.shift() : next ?? reply(200, {}));
    if (answer instanceof Error) throw answer;
    return answer;
  };
  const kept = new Map(saved ? [["arty.connection", JSON.stringify(saved)]] : []);
  const storage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, value), removeItem: (key) => kept.delete(key) };
  start({ storage, location: new URL(address), wait: settle });
  await settle();
  const everywhere = () => [elements.ask, elements.code];
  const press = async (label) => {
    everywhere().flatMap((place) => place.all("button")).find((button) => button.textContent === label).listeners.click();
    for (let turn = 0; turn < 20; turn += 1) await settle();
  };
  const submit = async () => {
    await elements.ask.all("form")[0].listeners.submit({ preventDefault() {} });
    await settle();
  };
  const labels = () => everywhere().flatMap((place) => place.all("button")).map((button) => button.textContent);
  return { elements, calls, kept, press, submit, labels };
}

async function asked(answers, question = "What is 2 and 2?") {
  const page = await opened({ saved: KEY, answers });
  page.elements.ask.all("textarea")[0].value = question;
  await page.submit();
  return page;
}

test("without a key there is no question to ask, no code to show and nothing is sent", async () => {
  const { elements, calls, labels } = await opened();
  assert.equal(calls.length, 0);
  assert.equal(elements.ask.all("textarea").length, 0);
  assert.deepEqual(labels(), ["Continue"]);
  assert.match(elements["code-status"].textContent, /app key above first/);
  assert.equal(elements.address.textContent, "http://192.0.2.13:8081");
  assert.equal(elements["api-address"].textContent, "http://192.0.2.13:8081/v1");
  assert.equal(elements["starfire-address"].textContent, "http://192.0.2.13:8081/v1");
});

test("a key is kept only once Arty took it", async () => {
  const page = await opened({ answers: { "GET /v1/models": [reply(401, { error: { message: "invalid API key" } }), reply(200, { data: [] })] } });
  page.elements.ask.all("input")[0].value = "typed";
  await page.submit();
  assert.match(page.elements.status.textContent, /didn't accept/);
  assert.equal(page.kept.size, 0);
  page.elements.ask.all("input")[0].value = "typed";
  await page.submit();
  assert.equal(JSON.parse(page.kept.get("arty.connection")).apiKey, "typed");
  assert.equal(page.elements.ask.all("textarea").length, 1);
  assert.equal(page.calls[1].headers.Authorization, "Bearer typed");
});

test("a key typed without the access pair leaves the saved pair, and a typed pair replaces it", async () => {
  const saved = { apiKey: "old", accessId: "id", accessSecret: "secret" };
  for (const [typed, pair] of [[["new", "", ""], ["id", "secret"]], [["new", "id-2", "secret-2"], ["id-2", "secret-2"]]]) {
    const page = await opened({ saved, answers: { "GET /v1/models": [reply(401, { error: { message: "invalid API key" } }), reply(200, { data: [] })] } });
    page.elements.ask.all("input").forEach((input, place) => { input.value = typed[place]; });
    await page.submit();
    assert.deepEqual(JSON.parse(page.kept.get("arty.connection")), { apiKey: "new", accessId: pair[0], accessSecret: pair[1] });
  }
});

test("the key an earlier page saved signs in, and can be forgotten", async () => {
  const page = await opened({ saved: KEY });
  assert.equal(page.calls[0].headers.Authorization, "Bearer app-key");
  await page.press("Forget the key in this browser");
  assert.equal(page.kept.size, 0);
  assert.deepEqual(page.labels(), ["Continue"]);
});

const FORGET = "Forget the key in this browser";
const UNREACHABLE = new TypeError("no connection");
const REFUSED = reply(401, { error: { message: "invalid API key" } });

function held() {
  const gate = {};
  gate.answer = new Promise((resolve) => { gate.open = resolve; });
  return gate;
}

test("a saved key can be forgotten when Arty can't be reached or refuses it", async () => {
  for (const answer of [UNREACHABLE, REFUSED, reply(500, {})]) {
    const page = await opened({ saved: KEY, answers: { "GET /v1/models": answer } });
    assert.deepEqual(page.labels(), ["Continue", FORGET]);
    assert.ok(page.elements.status.textContent);
    assert.equal(page.kept.size, 1);
    await page.press(FORGET);
    assert.equal(page.kept.size, 0);
    assert.deepEqual(page.labels(), ["Continue"]);
  }
});

test("a saved entry that is damaged can be forgotten too", async () => {
  const page = await opened({ saved: { apiKey: "" } });
  assert.deepEqual(page.labels(), ["Continue", FORGET]);
  await page.press(FORGET);
  assert.equal(page.kept.size, 0);
});

test("a key forgotten while it is checked stays forgotten", async () => {
  const check = held();
  const page = await opened({ saved: KEY, answers: { "GET /v1/models": check.answer } });
  assert.deepEqual(page.labels(), [FORGET]);
  await page.press(FORGET);
  check.open(reply(200, { data: [] }));
  await settle();
  await settle();
  assert.equal(page.kept.size, 0);
  assert.deepEqual(page.labels(), ["Continue"]);
});

test("a key another tab saved while the saved one is checked stays", async () => {
  const check = held();
  const page = await opened({ saved: KEY, answers: { "GET /v1/models": check.answer } });
  const other = JSON.stringify({ ...KEY, apiKey: "the key of the other tab" });
  page.kept.set("arty.connection", other);
  check.open(reply(200, { data: [] }));
  await settle();
  await settle();
  assert.equal(page.kept.get("arty.connection"), other);
});

test("a key can be forgotten while Arty answers, and nothing more is asked with it", async () => {
  const running = Array.from({ length: 100 }, () => reply(200, { status: "running" }));
  const page = await opened({ saved: KEY, answers: { "POST /v1/chat/jobs": reply(202, { id: "j1" }), "GET /v1/chat/jobs/j1": running } });
  page.elements.ask.all("textarea")[0].value = "What is 2 and 2?";
  page.elements.ask.all("form")[0].listeners.submit({ preventDefault() {} });
  for (let turn = 0; turn < 5; turn += 1) await settle();
  assert.equal(page.elements.ask.all("button").find((button) => button.textContent === FORGET).disabled, false);
  await page.press(FORGET);
  const before = page.calls.length;
  for (let turn = 0; turn < 10; turn += 1) await settle();
  assert.equal(page.calls.length, before);
  assert.deepEqual(page.labels(), ["Continue"]);
  assert.match(page.elements.status.textContent, /^Enter Arty's app key/);
});

test("after signing out the page stops asking about the link code, and shows none that comes late", async () => {
  const offers = `GET /v1/phone-link/offers/${OFFER.offer}`;
  const waiting = Array.from({ length: 200 }, () => reply(200, { state: "waiting" }));
  const page = await opened({ saved: KEY, answers: { "POST /v1/phone-link/offers": reply(201, OFFER), [offers]: waiting } });
  await page.press("Show the QR code");
  assert.equal(page.elements.code.all("svg").length, 1);
  await page.press(FORGET);
  const before = page.calls.length;
  for (let turn = 0; turn < 10; turn += 1) await settle();
  assert.equal(page.calls.length, before);
  for (const answer of [reply(201, OFFER), UNREACHABLE]) {
    const late = held();
    const slow = await opened({ saved: KEY, answers: { "POST /v1/phone-link/offers": late.answer, [offers]: waiting } });
    await slow.press("Show the QR code");
    await slow.press(FORGET);
    late.open(answer);
    for (let turn = 0; turn < 5; turn += 1) await settle();
    assert.equal(slow.elements.code.children.length, 0);
    assert.match(slow.elements["code-status"].textContent, /app key above first/);
  }
});

test("Continue moves the focus to the question, or back to the key; opening the page moves nothing", async () => {
  FakeElement.focused = null;
  await opened();
  await opened({ saved: KEY });
  await opened({ saved: KEY, answers: { "GET /v1/models": REFUSED } });
  assert.equal(FakeElement.focused, null);
  const again = await opened({ answers: { "GET /v1/models": [REFUSED, reply(200, { data: [] })] } });
  again.elements.ask.all("input")[0].value = "typed";
  await again.submit();
  assert.equal(FakeElement.focused, again.elements.ask.all("input")[0]);
  again.elements.ask.all("input")[0].value = "typed";
  await again.submit();
  assert.equal(FakeElement.focused, again.elements.ask.all("textarea")[0]);
  await again.press(FORGET);
  assert.equal(FakeElement.focused, again.elements.ask.all("input")[0]);
});

test("without scripts every place for the address holds words", () => {
  const page = readFileSync(new URL("../index.html", import.meta.url), "utf8");
  for (const id of ["address", "api-address", "starfire-address"]) assert.match(page, new RegExp(`id="${id}">[^<]+/`), id);
});

test("the answer is shown as plain text once it is there", async () => {
  const page = await asked({
    "POST /v1/chat/jobs": reply(202, { id: "j1" }),
    "GET /v1/chat/jobs/j1": [reply(200, { status: "running" }), reply(200, { status: "done", answer: "<b>4</b>" })],
  });
  const sent = page.calls.find(({ method }) => method === "POST");
  assert.deepEqual(JSON.parse(sent.body), { client: "web", messages: [{ role: "user", content: "What is 2 and 2?" }] });
  assert.equal(sent.headers.Authorization, "Bearer app-key");
  assert.ok(page.elements.ask.textContent.includes("<b>4</b>"));
  assert.equal(page.elements.ask.all("b").length, 0);
});

test("no model ready is said clearly, another failure in the brain's words", async () => {
  const failed = { "POST /v1/chat/jobs": reply(202, { id: "j1" }), "GET /v1/chat/jobs/j1": reply(200, { status: "failed", error: "Something else" }) };
  for (const models of [reply(503, { error: { message: "down" } }), reply(200, { data: [] }), reply(200, { data: [{ available: false }] })]) {
    const page = await asked({ ...failed, "GET /v1/models?all=1": models });
    assert.match(page.elements.status.textContent, /^No model is ready to answer\./);
  }
  const page = await asked({ ...failed, "GET /v1/models?all=1": reply(200, { data: [{ available: true }] }) });
  assert.equal(page.elements.status.textContent, "Something else");
  assert.equal(page.elements.ask.all("button")[0].disabled, false);
});

test("an empty question isn't sent, and a key turned off meanwhile asks for a new one", async () => {
  assert.equal((await asked({}, "  ")).calls.length, 1);
  const page = await asked({ "POST /v1/chat/jobs": reply(401, { error: { message: "invalid API key" } }) });
  assert.deepEqual(page.labels(), ["Continue", FORGET]);
});

test("the QR code holds what the phones read, and the page says when a phone is linked", async () => {
  const offers = `GET /v1/phone-link/offers/${OFFER.offer}`;
  const page = await opened({ saved: KEY, answers: {
    "POST /v1/phone-link/offers": reply(201, OFFER), [offers]: [reply(200, { state: "waiting" }), reply(200, { state: "linked", name: "My phone" })],
  } });
  assert.equal(page.calls.some(({ path }) => path.includes("phone-link")), false);
  await page.press("Show the QR code");
  assert.equal(page.elements["code-status"].textContent, "Linked: My phone.");
  const text = linkText("http://192.0.2.13:8081", OFFER);
  assert.deepEqual(readScannedCode(text), { link: { offer: OFFER.offer, code: OFFER.code } });
  assert.deepEqual(JSON.parse(text), { arty: 2, url: "http://192.0.2.13:8081", offer: OFFER.offer, code: OFFER.code });
  const { size, path } = qrPicture(qrMaker(), text);
  assert.ok(size > 40 && path.startsWith("M4 4h1v1h-1z"));
});

test("a code that ran out or is refused leaves the button for a new one", async () => {
  for (const [answers, words] of [
    [{ "POST /v1/phone-link/offers": reply(201, OFFER), [`GET /v1/phone-link/offers/${OFFER.offer}`]: reply(200, { state: "gone" }) }, /run out/],
    [{ "POST /v1/phone-link/offers": reply(403, { error: { message: "only Arty's own key can make a phone link code" } }) }, /own key/],
  ]) {
    const page = await opened({ saved: KEY, answers });
    await page.press("Show the QR code");
    assert.match(page.elements["code-status"].textContent, words);
    assert.ok(page.labels().includes("Show the QR code"));
  }
});

test("an address only this computer reaches gives no code", async () => {
  for (const host of ["127.0.0.1", "localhost", "[::1]"]) {
    const page = await opened({ saved: KEY, address: `http://${host}:8081/start` });
    assert.match(page.elements["code-status"].textContent, /can't reach the address/);
    assert.ok(!page.labels().includes("Show the QR code"));
  }
  assert.equal(isOnlyThisMachine("127.example.com"), false);
});

test("the access pair goes along only over https", () => {
  const settings = { ...KEY, accessId: "id", accessSecret: "secret" };
  assert.deepEqual(accessToHandOver(settings, "https://arty.example"), { access: { id: "id", secret: "secret" } });
  assert.deepEqual(accessToHandOver(settings, "http://192.0.2.13:8081"), {});
  assert.deepEqual(accessToHandOver(KEY, "https://arty.example"), {});
});

test("the QR code maker is the one of the iPhone app, letter for letter", () => {
  assert.equal(GENERATOR, readFileSync(new URL("../../ios/js/vendor/qrcode-generator.js", import.meta.url), "utf8"));
});
