import assert from "node:assert/strict";
import { test } from "node:test";
import { approveElsewhereLink, askedSince, codesMatch, isComplete, loadSettings, readCode, start, withoutCode } from "../authorise.js";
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

test("without a key the page also links starfire when the brain names it", async () => {
  const shown = await opened({ approver: "https://starfire.example/arty-devices.html" });
  assert.equal(shown.content.all("a")[0].attributes.href, "https://starfire.example/arty-devices.html?code=ABCD-EFGH");
  assert.equal((await opened({})).content.all("a").length, 0);
});
