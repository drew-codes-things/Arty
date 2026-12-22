import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { ArtyApi } from "../js/api.js";
import { confirmedSave, largeDeleteQuestion, refusalText, saveOutcome, versionSummary } from "../js/memorytext.js";

function reply(status, body) {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  return { status, type: "basic", text: async () => text, json: async () => JSON.parse(text) };
}

function fakeFetch(...replies) {
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, ...options });
    return replies.shift();
  };
  return { calls, fetchImpl };
}

const KEYS = { apiKey: "app-key" };
const TEXT = "## Rowan\n- Lives in Bristol\n";

test("the memory text is opened, saved with its version, listed, shown and rolled back through the brain", async () => {
  const { calls, fetchImpl } = fakeFetch(
    reply(200, { text: TEXT, version: "v1" }),
    reply(200, { text: TEXT, version: "v2", changed: true, added: 1, removed: 0, saved_version: 2 }),
    reply(200, { versions: [{ id: 2, source: "text" }], kept: 100 }),
    reply(200, { version: { id: 1 }, text: TEXT }),
    reply(200, { text: TEXT, version: "v3", changed: true, saved_version: 3 }),
  );
  const api = new ArtyApi(KEYS, { fetchImpl });
  assert.equal((await api.memoryText()).version, "v1");
  assert.equal((await api.saveMemoryText(TEXT, "v1")).saved_version, 2);
  assert.deepEqual(await api.memoryVersions(), [{ id: 2, source: "text" }]);
  assert.equal((await api.memoryVersion(1)).text, TEXT);
  assert.equal((await api.rollbackMemory(1, "v2")).saved, true);
  assert.deepEqual(calls.map((call) => [call.method, call.url, call.body ? JSON.parse(call.body) : null]), [
    ["GET", "/v1/memory/text", null],
    ["PUT", "/v1/memory/text", { text: TEXT, version: "v1" }],
    ["GET", "/v1/memory/versions", null],
    ["GET", "/v1/memory/versions/1", null],
    ["POST", "/v1/memory/versions/1/rollback", { version: "v2" }],
  ]);
});

test("a stale save comes back with the latest text instead of an error", async () => {
  const { fetchImpl } = fakeFetch(reply(409, { error: { message: "Arty's memory changed." }, text: TEXT, version: "v9" }));
  const answer = await new ArtyApi(KEYS, { fetchImpl }).saveMemoryText("## Rowan\n", "v1");
  assert.deepEqual(answer, { stale: true, message: "Arty's memory changed.", text: TEXT, version: "v9" });
});

test("lines the brain can't read come back with their numbers", async () => {
  const lines = [{ line: 3, problem: "can't be read" }];
  const { fetchImpl } = fakeFetch(reply(400, { error: { message: "Line 3: can't be read. Nothing was saved.", lines } }));
  const answer = await new ArtyApi(KEYS, { fetchImpl }).saveMemoryText("## Rowan\nx\nnope\n", "v1");
  assert.deepEqual(answer, { refused: true, message: "Line 3: can't be read. Nothing was saved.", lines });
});

test("a save removing most facts asks first and is sent again confirmed", async () => {
  const { calls, fetchImpl } = fakeFetch(
    reply(409, { error: { message: "This removes 3 of the 4 facts." }, confirm_large_delete: 3, facts: 4 }),
    reply(200, { text: "", version: "v2", changed: true, added: 0, removed: 3, saved_version: 5 }),
  );
  const api = new ArtyApi(KEYS, { fetchImpl });
  assert.deepEqual(await api.saveMemoryText("", "v1"), { confirmLargeDelete: 3, message: "This removes 3 of the 4 facts." });
  assert.equal((await api.saveMemoryText("", "v1", true)).saved_version, 5);
  assert.deepEqual(calls.map((call) => JSON.parse(call.body)), [{ text: "", version: "v1" }, { text: "", version: "v1", confirm_large_delete: true }]);
  assert.equal(largeDeleteQuestion(3), "Remove 3 facts? You can roll this back from History.");
  assert.equal(largeDeleteQuestion(1), "Remove 1 fact? You can roll this back from History.");
  const page = readFileSync(new URL("../js/memorytextpage.js", import.meta.url), "utf8");
  assert.match(page, /saveMemoryText\(text, version, confirm\)/);
});

test("other failures are still errors", async () => {
  const { fetchImpl } = fakeFetch(reply(503, { error: { message: "Arty's memory store isn't answering." } }));
  await assert.rejects(new ArtyApi(KEYS, { fetchImpl }).saveMemoryText(TEXT, "v1"), /isn't answering/);
});

test("a version id that isn't a number is never sent", async () => {
  const { calls, fetchImpl } = fakeFetch();
  const api = new ArtyApi(KEYS, { fetchImpl });
  await assert.rejects(api.memoryVersion("../text"), /isn't a memory version/);
  await assert.rejects(api.rollbackMemory("1/x", "v1"), /isn't a memory version/);
  assert.equal(calls.length, 0);
});

test("versions read as who made them and what changed", () => {
  assert.equal(versionSummary({ id: 4, source: "text", added: 1, removed: 2, facts: 9 }), "#4 Edited as text: 1 added, 2 removed, 9 facts");
  assert.equal(versionSummary({ id: 5, source: "rollback", rolled_back_to: 2, added: 0, removed: 1, facts: 8 }),
    "#5 Rolled back to #2: 0 added, 1 removed, 8 facts");
  assert.equal(versionSummary({ id: 1, source: "found", added: 3, removed: 0, facts: 3 }), "#1 As Arty found it: 3 added, 0 removed, 3 facts");
  assert.equal(versionSummary({ id: 6, source: "someday", added: 0, removed: 0, facts: 0 }), "#6 Changed: 0 added, 0 removed, 0 facts");
});

test("a save says what changed and passes on any warning", () => {
  assert.equal(saveOutcome({ changed: false }), "No changes to save.");
  assert.equal(saveOutcome({ changed: false, warning: "Facts you asked Arty to forget were left out of the rollback." }), "No changes to save. Facts you asked Arty to forget were left out of the rollback.");
  assert.equal(saveOutcome({ changed: true, added: 2, removed: 1, saved_version: 7 }), "Saved as #7: 2 added, 1 removed.");
  assert.equal(saveOutcome({ changed: true, added: 0, removed: 1, saved_version: 8, warning: "Not fully forgotten." }),
    "Saved as #8: 0 added, 1 removed. Not fully forgotten.");
});

test("a save that only changed how sure Arty is says so", () => {
  assert.equal(saveOutcome({ changed: false, evidence_changed: 1 }), "Updated how sure Arty is about 1 fact.");
  assert.equal(saveOutcome({ changed: true, added: 1, removed: 0, saved_version: 9, evidence_changed: 2 }),
    "Saved as #9: 1 added, 0 removed. Updated how sure Arty is about 2 facts.");
});

test("refused lines are listed one a line", () => {
  assert.equal(refusalText([{ line: 3, problem: "can't be read" }, { line: 9, problem: "is too long" }]),
    "Line 3: can't be read\nLine 9: is too long");
});

test("the memory page opens the text editor with save, history and roll back", () => {
  const read = (name) => readFileSync(new URL(`../js/${name}`, import.meta.url), "utf8");
  assert.match(read("manage.js"), /"Edit as text"/);
  const page = read("memorytextpage.js");
  for (const label of ["Save", "History", "Roll back", "Your unsaved text"]) assert.ok(page.includes(`"${label}`), label);
  assert.match(readFileSync(new URL("../sw.js", import.meta.url), "utf8"), /arty-ios-v37/);
});

test("removing many facts sends the text that was counted, or asks again when it changed", () => {
  assert.deepEqual(confirmedSave("## Robin\n", "## Robin\n"), { text: "## Robin\n", confirm: true });
  assert.deepEqual(confirmedSave("## Robin\n", ""), { text: "", confirm: false });
  const page = readFileSync(new URL("../js/memorytextpage.js", import.meta.url), "utf8");
  assert.match(page, /confirmedSave\(sent, box\.value\)/);
  assert.doesNotMatch(page, /saveMemoryText\(box\.value, version, true\)/);
});
