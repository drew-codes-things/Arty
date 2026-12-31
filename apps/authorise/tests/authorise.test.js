import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { approveElsewhereLink, askedSince, codesMatch, isComplete, loadSettings, marked, readCode, start, withoutCode } from "../authorise.js";
import { FakeElement, fakeStorage, openPage, reply, settle } from "./fake_page.js";

const ADDRESS = "https://arty.example/authorise?code=ABCD-EFGH";
const OWN = { apiKey: "app-key", accessId: "", accessSecret: "" };
const DEVICE = { apiKey: "arty_dev_phone", accessId: "", accessSecret: "" };
const WAITING = { name: "Arty CLI on laptop", address: "192.0.2.5", user_code: "ABCD-EFGH", expires_in: 470, waited_seconds: 130, may_approve: true };
const ended = (reason) => reply(404, { error: { message: "that code has run out", reason } });

async function opened(options, address = ADDRESS) {
  const shown = openPage(address, { ...options, answers: { queue: options.queue ?? [], approver: options.approver } });
  start(shown.page);
  await settle();
  return shown;
}

test("the code is read from the link in either case and with or without the dash", () => {
  assert.equal(readCode("?code=abcd-efgh"), "ABCD-EFGH");
  assert.equal(readCode("?code=ABCDEFGH"), "ABCD-EFGH");
  assert.equal(readCode("?code=ABCD-EFG1"), null);
  assert.equal(readCode("?code=<script>"), null);
  assert.equal(readCode(""), null);
});

test("the code is taken out of the address once read", async () => {
  assert.equal(withoutCode("https://arty.example/authorise?code=ABCD-EFGH#x"), "/authorise#x");
  assert.equal(withoutCode("https://arty.example/authorise?a=1&code=ABCD-EFGH"), "/authorise?a=1");
  assert.deepEqual((await opened({ saved: OWN, queue: [reply(200, WAITING)] })).replaced, ["/authorise"]);
});

test("allowing needs the code typed from the terminal, not just the link", () => {
  assert.equal(codesMatch("ABCD-EFGH", "abcd efgh"), true);
  assert.equal(codesMatch("ABCD-EFGH", "abcdefgh"), true);
  assert.equal(codesMatch("ABCD-EFGH", "ABCD-EFGJ"), false);
  assert.equal(codesMatch("ABCD-EFGH", ""), false);
});

test("saved keys follow the phone page's rules", () => {
  assert.equal(isComplete({ apiKey: "k", accessId: "id" }), false);
  assert.equal(isComplete({ apiKey: " " }), false);
  assert.deepEqual(loadSettings(fakeStorage({ "arty.connection": '{"apiKey":" k "}' })), { apiKey: "k", accessId: "", accessSecret: "" });
  assert.equal(loadSettings(fakeStorage({ "arty.connection": "{broken" })), null);
  assert.equal(loadSettings(null), null);
});

test("a key with letters no key has is refused in the form, and nothing is sent", async () => {
  const shown = await opened({ queue: [] });
  shown.inputs()[0].value = "\u043a\u043b\u044e\u0447";
  await shown.submit();
  assert.equal(shown.calls.length, 0);
  assert.match(shown.status.textContent, /plain letters, digits and signs/);
  assert.equal(shown.inputs().length, 3);
});

test("every key is typed in a field that hides it and that the browser doesn't fill in", async () => {
  const fields = (await opened({})).inputs();
  assert.deepEqual(fields.map(({ attributes }) => attributes.name), ["apiKey", "accessId", "accessSecret"]);
  for (const { attributes } of fields) assert.deepEqual([attributes.type, attributes.autocomplete], ["password", "off"]);
});

test("a key never follows a redirect to another address", async () => {
  const page = await opened({ saved: OWN, queue: [reply(0, {}, "opaqueredirect")] });
  assert.equal(page.calls[0].redirect, "manual");
  assert.match(page.status.textContent, /way to Arty is closed/);
});

test("the help names the command that shows the key of an easy install on every system", async () => {
  const told = (await opened({ queue: [] })).content.textContent;
  assert.match(told, /sudo arty-install key/);
  for (const command of ["sudo /Library/Arty/arty-install key", 'cmd /c "C:\\Program Files\\Arty\\arty-install.cmd" key']) {
    assert.ok(told.includes(command), command);
  }
});

test("starfire's page is only linked when it is a web address", () => {
  assert.equal(approveElsewhereLink("https://starfire.example/arty-devices.html", "ABCD-EFGH"),
    "https://starfire.example/arty-devices.html?code=ABCD-EFGH");
  assert.equal(approveElsewhereLink("", "ABCD-EFGH"), null);
  assert.equal(approveElsewhereLink("javascript:alert(1)", "ABCD-EFGH"), null);
});

test("the wait is told as a clock time and in minutes", () => {
  const now = new Date(2026, 0, 5, 14, 30, 0);
  assert.equal(askedSince(130, now), "14:27, 2 minutes ago");
  assert.equal(askedSince(60, now), "14:29, 1 minute ago");
  assert.equal(askedSince(5, now), "14:29, less than a minute ago");
});

test("the page shows who asks, from where, since when and the code, and has answered nothing", async () => {
  const shown = await opened({ saved: OWN, queue: [reply(200, { ...WAITING, name: "<img src=x onerror=alert(1)>" })] });
  const told = shown.content.textContent;
  for (const part of ["<img src=x onerror=alert(1)>", "192.0.2.5", "2 minutes ago", "ABCD-EFGH"]) assert.ok(told.includes(part), part);
  assert.equal(shown.content.all("img").length, 0);
  assert.equal(shown.calls.length, 1);
  assert.equal(shown.calls[0].method, "GET");
  assert.equal(shown.calls[0].headers.Authorization, "Bearer app-key");
  assert.ok(!shown.calls[0].path.includes("app-key"));
  assert.equal(FakeElement.focused, shown.title);
});

test("hidden characters in the name and the address are marked by the phone page's rules, and a line says so", async () => {
  const cases = JSON.parse(readFileSync(new URL("../../ios/tests/fixtures/hidden-text.json", import.meta.url), "utf8"));
  for (const one of cases) assert.equal(marked(one.text), one.marked, one.name);
  for (const field of ["name", "address"]) {
    const shown = await opened({ saved: OWN, queue: [reply(200, { ...WAITING, [field]: "Arty\u202e CLI\u001b[8m, evil" })] });
    const told = shown.content.textContent;
    assert.ok(told.includes("Arty[U+202E] CLI^[[8m, evil"), told);
    assert.match(told, /This holds hidden characters/);
  }
  assert.doesNotMatch((await opened({ saved: OWN, queue: [reply(200, WAITING)] })).content.textContent, /hidden characters/);
});

test("Allow answers only once the right code is typed", async () => {
  const shown = await opened({ saved: OWN, queue: [reply(200, WAITING), reply(200, { ok: true })] });
  const [typed] = shown.inputs();
  for (const wrong of ["", "ABCD-EFGJ"]) {
    typed.value = wrong;
    await shown.submit();
    assert.equal(shown.calls.length, 1);
    assert.equal(typed.attributes["aria-invalid"], "true");
    assert.match(shown.content.textContent, /isn't the code/);
  }
  typed.value = "abcd efgh";
  await shown.submit();
  assert.deepEqual(JSON.parse(shown.calls[1].body), { user_code: "ABCD-EFGH", approve: true });
  assert.equal(shown.title.textContent, "Allowed");
});

test("Refuse needs no typing and says nothing was handed over", async () => {
  const shown = await opened({ saved: OWN, queue: [reply(200, WAITING), reply(200, { ok: true })] });
  await shown.press("Refuse");
  assert.deepEqual(JSON.parse(shown.calls[1].body), { user_code: "ABCD-EFGH", approve: false });
  assert.equal(shown.title.textContent, "Refused");
  assert.match(shown.status.textContent, /got no key/);
});

test("allowing again after a failed try works without starting over", async () => {
  const shown = await opened({ saved: OWN, queue: [reply(200, WAITING), new Error("offline"), reply(200, { ok: true })] });
  shown.inputs()[0].value = "ABCDEFGH";
  await shown.submit();
  assert.match(shown.status.textContent, /offline.*try again/);
  await shown.submit();
  assert.equal(shown.title.textContent, "Allowed");
});

test("each way a code ends has its own words, when looked up and when answered", async () => {
  const headings = new Set();
  for (const reason of ["expired", "used", "refused", "unknown"]) {
    const lookedUp = await opened({ saved: OWN, queue: [ended(reason)] });
    const answered = await opened({ saved: OWN, queue: [reply(200, WAITING), ended(reason)] });
    await answered.press("Refuse");
    assert.equal(answered.title.textContent, lookedUp.title.textContent);
    assert.equal(lookedUp.button("Allow"), undefined);
    headings.add(lookedUp.title.textContent);
  }
  assert.equal(headings.size, 4);
  const without = await opened({ saved: OWN }, "https://arty.example/authorise");
  assert.equal(without.calls.length, 0);
  assert.ok(!headings.has(without.title.textContent));
});

test("a typed key is kept only once Arty took it and it may approve", async () => {
  const shown = await opened({ queue: [reply(401, { error: { message: "invalid API key" } }), reply(200, { ...WAITING, may_approve: false }), reply(200, WAITING)] });
  assert.equal(shown.calls.length, 0);
  for (const [key, isKept] of [["wrong", false], ["arty_dev_x", false], ["app-key", true]]) {
    shown.inputs()[0].value = key;
    await shown.submit();
    assert.equal(shown.storage.kept.size === 1, isKept, key);
  }
  assert.deepEqual(JSON.parse(shown.storage.kept.get("arty.connection")), OWN);
  assert.ok(shown.button("Allow"));
});

test("a device key can't approve, and the key typed instead leaves the saved one alone", async () => {
  const shown = await opened({ saved: DEVICE, queue: [reply(200, { ...WAITING, may_approve: false }), reply(200, WAITING)] });
  assert.equal(shown.button("Allow"), undefined);
  assert.match(shown.status.textContent, /can't approve/);
  shown.inputs()[0].value = "app-key";
  await shown.submit();
  assert.ok(shown.button("Allow"));
  assert.deepEqual(JSON.parse(shown.storage.kept.get("arty.connection")), DEVICE);
});

test("a saved key that was turned off is replaced by the next one that works", async () => {
  const shown = await opened({ saved: DEVICE, queue: [reply(401, { error: { message: "invalid API key" } }), reply(200, WAITING)] });
  assert.match(shown.status.textContent, /no longer works/);
  shown.inputs()[0].value = "app-key";
  await shown.submit();
  assert.deepEqual(JSON.parse(shown.storage.kept.get("arty.connection")), OWN);
});

test("a door shut before Arty asks for the Access id and secret, which go together", async () => {
  for (const shut of [reply(403, "<html>"), reply(0, "", "opaqueredirect")]) {
    const shown = await opened({ saved: OWN, queue: [shut, reply(200, WAITING)] });
    assert.match(shown.status.textContent, /Cloudflare Access/);
    const [key, id, secret] = shown.inputs();
    [key.value, id.value] = ["app-key", "an-id"];
    await shown.submit();
    assert.equal(shown.calls.length, 1);
    secret.value = "a-secret";
    await shown.submit();
    assert.equal(shown.calls[1].headers["CF-Access-Client-Id"], "an-id");
    assert.equal(shown.calls[1].headers["CF-Access-Client-Secret"], "a-secret");
  }
});

test("the Access id and secret that let the saved key through are kept, and another key leaves the saved one alone", async () => {
  const typed = { apiKey: "app-key", accessId: "an-id", accessSecret: "a-secret" };
  for (const [saved, kept] of [[OWN, typed], [DEVICE, DEVICE]]) {
    const shown = await opened({ saved, queue: [reply(403, "<html>"), reply(200, WAITING)] });
    shown.inputs().forEach((input) => { input.value = typed[input.attributes.name]; });
    await shown.submit();
    assert.ok(shown.button("Allow"));
    assert.deepEqual(JSON.parse(shown.storage.kept.get("arty.connection")), kept);
  }
});

const PAIR = { accessId: "an-id", accessSecret: "a-secret" };
const kept = (shown) => JSON.parse(shown.storage.kept.get("arty.connection"));
const saveInAnotherTab = (shown, settings) => shown.storage.kept.set("arty.connection", JSON.stringify(settings));

async function typesKeys(shown, typed) {
  for (const input of shown.inputs()) input.value = typed[input.attributes.name] ?? "";
  await shown.submit();
}

test("an Access field left empty takes nothing away from what is saved", async () => {
  const shut = reply(403, "<html>");
  const off = reply(401, { error: { message: "invalid API key" } });
  for (const [turnedAway, typed] of [[shut, OWN], [off, OWN], [off, { ...OWN, apiKey: "new-key" }]]) {
    const shown = await opened({ saved: { ...OWN, ...PAIR }, queue: [turnedAway, reply(200, WAITING)] });
    await typesKeys(shown, typed);
    assert.ok(shown.button("Allow"));
    assert.deepEqual(kept(shown), { ...typed, ...PAIR });
  }
});

test("a new Access id and secret take the place of the saved ones only after they got through", async () => {
  const shown = await opened({ saved: { ...OWN, ...PAIR }, queue: [reply(403, "<html>"), reply(403, "<html>"), reply(200, WAITING)] });
  const typed = { apiKey: "app-key", accessId: "new-id", accessSecret: "new-secret" };
  await typesKeys(shown, typed);
  assert.deepEqual(kept(shown), { ...OWN, ...PAIR });
  await typesKeys(shown, typed);
  assert.deepEqual(kept(shown), typed);
});

test("a key another tab saved meanwhile is left alone, and gets the pair only when it is the same key", async () => {
  const [shut, off] = [reply(403, "<html>"), reply(401, { error: { message: "invalid API key" } })];
  for (const [saved, queue] of [[OWN, [shut]], [OWN, [off]], [undefined, []]]) {
    const shown = await opened({ saved, queue: [...queue, reply(200, WAITING)] });
    saveInAnotherTab(shown, DEVICE);
    await typesKeys(shown, { ...OWN, ...PAIR });
    assert.ok(shown.button("Allow"));
    assert.deepEqual(kept(shown), DEVICE);
  }
  const same = await opened({ saved: DEVICE, queue: [shut, reply(200, WAITING)] });
  saveInAnotherTab(same, OWN);
  await typesKeys(same, { ...OWN, ...PAIR });
  assert.deepEqual(kept(same), { ...OWN, ...PAIR });
});

test("a look with the saved key never puts back the pair another tab has renewed", async () => {
  const shown = openPage(ADDRESS, { saved: { ...OWN, ...PAIR }, answers: { queue: [reply(200, WAITING)] } });
  const renewed = { ...OWN, accessId: "new-id", accessSecret: "new-secret" };
  start(shown.page);
  saveInAnotherTab(shown, renewed);
  await settle();
  assert.ok(shown.button("Allow"));
  assert.deepEqual(kept(shown), renewed);
});

test("a key typed after another tab forgot the saved one is used for this once", async () => {
  const shown = await opened({ saved: DEVICE, queue: [reply(200, { ...WAITING, may_approve: false }), reply(200, WAITING)] });
  shown.storage.kept.clear();
  await typesKeys(shown, OWN);
  assert.ok(shown.button("Allow"));
  assert.equal(shown.storage.kept.size, 0);
});

test("a saved key turned off before the answer is named as such and replaced by the next one that works", async () => {
  const shown = await opened({ saved: DEVICE, queue: [reply(200, WAITING), reply(401, { error: { message: "invalid API key" } }), reply(200, WAITING)] });
  await shown.press("Refuse");
  assert.match(shown.status.textContent, /saved no longer works/);
  await typesKeys(shown, OWN);
  assert.ok(shown.button("Allow"));
  assert.deepEqual(kept(shown), OWN);
});

test("a key that was typed and kept counts as the saved one from then on", async () => {
  const shown = await opened({ queue: [reply(200, WAITING), reply(401, { error: { message: "invalid API key" } }), reply(200, WAITING)] });
  await typesKeys(shown, DEVICE);
  await shown.press("Refuse");
  assert.match(shown.status.textContent, /saved no longer works/);
  await typesKeys(shown, OWN);
  assert.deepEqual(kept(shown), OWN);
});

test("a typed key turned off before the answer says nothing about the saved one, which stays", async () => {
  const shown = await opened({ saved: DEVICE, queue: [reply(200, { ...WAITING, may_approve: false }), reply(200, WAITING),
    reply(401, { error: { message: "invalid API key" } }), reply(200, WAITING)] });
  await typesKeys(shown, OWN);
  await shown.press("Refuse");
  assert.match(shown.status.textContent, /didn't accept that key/);
  await typesKeys(shown, { ...OWN, apiKey: "new-key" });
  assert.ok(shown.button("Allow"));
  assert.deepEqual(kept(shown), DEVICE);
});

test("a key taken out of the browser while the page asks with it isn't put back", async () => {
  const shown = openPage(ADDRESS, { saved: OWN, answers: { queue: [reply(200, WAITING)] } });
  start(shown.page);
  shown.storage.kept.clear();
  await settle();
  assert.ok(shown.button("Allow"));
  assert.equal(shown.storage.kept.size, 0);
});

test("a door that shuts between the look and the answer asks for the keys too", async () => {
  for (const press of ["Allow", "Refuse"]) {
    const shown = await opened({ saved: OWN, queue: [reply(200, WAITING), reply(0, "", "opaqueredirect")] });
    shown.inputs()[0].value = "ABCD-EFGH";
    await (press === "Allow" ? shown.submit() : shown.press(press));
    assert.match(shown.status.textContent, /Cloudflare Access id and secret/);
    assert.deepEqual(shown.inputs().map(({ attributes }) => attributes.name), ["apiKey", "accessId", "accessSecret"]);
  }
});

test("without a key the page also links starfire when the brain names it", async () => {
  const shown = await opened({ approver: "https://starfire.example/arty-devices.html" });
  assert.equal(shown.content.all("a")[0].attributes.href, "https://starfire.example/arty-devices.html?code=ABCD-EFGH");
  assert.equal((await opened({})).content.all("a").length, 0);
});
