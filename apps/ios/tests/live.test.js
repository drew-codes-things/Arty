import assert from "node:assert/strict";
import { test } from "node:test";
import {
  cancelLaterFailure, canRateReply, chatIdFor, forgetMinutes, forgetSummary, heldLine, heldSummary, heldToShow, laterCanCancel, laterStatus,
  learnedLine, ratingRequest, undoFailure, undoneMessage, usesArtyBrain, waitNote,
} from "../js/live.js";

test("the wait note appears only when replies would be slow and speaks about Arty in the third person", () => {
  assert.equal(waitNote(null), "");
  assert.equal(waitNote({ delayed: false, reason: "training" }), "");
  const note = waitNote({ delayed: true, reason: "training", message: "the GPU is training my own model", estimate: "about 3 minutes" });
  assert.match(note, /^Arty is busy training its own model, so replies are slow\. A reply would take about 3 minutes\./);
  assert.match(note, /More > Answer later/);
  assert.doesNotMatch(note, /GPU|\bmy\b/);
  assert.doesNotMatch(waitNote({ delayed: true, reason: "training", estimate: null }), /would take/);
  assert.match(waitNote({ delayed: true }), /^Arty is busy, so replies are slow\./);
  assert.match(waitNote({ delayed: true, reason: "long_job" }), /^Arty is busy with a background task, so replies are slow\./);
  assert.doesNotMatch(waitNote({ delayed: true, reason: "gpu_lock" }), /GPU/);
});

test("only held items that can still be stopped are shown", () => {
  const items = [{ id: "a", state: "waiting" }, { id: "b", state: "counting" }, { id: "c", state: "running" }, { id: "d", state: "done" },
    { id: "e", state: "failed" }, { id: "f", state: "cancelled" }];
  assert.deepEqual(heldToShow(items).map((item) => item.id), ["a", "b"]);
  assert.deepEqual(heldToShow(undefined), []);
});

test("a held line says what will happen and when, in whole words", () => {
  assert.equal(heldLine({ kind: "send", summary: "Email to Robin: lunch Friday", state: "counting", seconds_left: 7.2 }),
    "Sending in 8 seconds: Email to Robin: lunch Friday");
  assert.equal(heldLine({ kind: "send", summary: "Email to Robin", state: "counting", seconds_left: 1 }), "Sending in 1 second: Email to Robin");
  assert.equal(heldLine({ kind: "delete", summary: "Remove Dentist from the calendar", state: "waiting", seconds_left: null }),
    "Deleting once the reply ends: Remove Dentist from the calendar");
  assert.equal(heldLine({ kind: "send", tool: "email_send", state: "counting", seconds_left: 0 }), "Sending now: email_send");
});

test("the countdown runs on the phone between checks", () => {
  const item = { kind: "send", summary: "Email", state: "counting", seconds_left: 10 };
  assert.equal(heldLine(item, 3), "Sending in 7 seconds: Email");
  assert.equal(heldLine(item, 3.4), "Sending in 7 seconds: Email");
  assert.equal(heldLine(item, 12), "Sending now: Email");
  assert.equal(heldLine({ ...item, seconds_left: null }, 12), "Sending once the reply ends: Email");
});

test("the summary changes only with the set of holds", () => {
  assert.equal(heldSummary([]), "");
  assert.equal(heldSummary([{ kind: "send" }]), "Arty is holding 1 send. Undo is available.");
  assert.equal(heldSummary([{ kind: "send" }, { kind: "send" }, { kind: "delete" }]), "Arty is holding 2 sends and 1 delete. Undo is available.");
  assert.equal(heldSummary([{ kind: "delete" }]), "Arty is holding 1 delete. Undo is available.");
});

test("failures and confirmations are in plain words", () => {
  assert.equal(undoFailure({ status: 404, message: "not found" }), "That's already gone.");
  assert.equal(undoFailure({ status: 409, message: "Too late to undo" }), "Too late: it has already gone through.");
  assert.equal(undoFailure({ status: 0, message: "Can't reach Arty (no connection). Check your connection." }), "Can't reach Arty (no connection). Check your connection.");
  assert.equal(cancelLaterFailure({ status: 404, message: "not found" }), "That's already gone.");
  assert.equal(cancelLaterFailure({ status: 409, message: "too late to cancel: it is answering" }), "Too late: Arty is already answering it.");
  assert.equal(undoneMessage("send"), "Stopped. Nothing was sent.");
  assert.equal(undoneMessage("delete"), "Stopped. Nothing was deleted.");
});

test("later items have plain statuses and only waiting ones cancel", () => {
  assert.equal(laterStatus("waiting"), "Waiting until Arty is free");
  assert.equal(laterStatus("done"), "Answered");
  assert.equal(laterStatus("expired"), "Dropped after waiting too long");
  assert.equal(laterStatus("odd"), "odd");
  assert.equal(laterCanCancel({ status: "waiting" }), true);
  assert.equal(laterCanCancel({ status: "answering" }), false);
  assert.equal(laterCanCancel(null), false);
});

test("a learned fact says when and how", () => {
  const now = 10000;
  assert.equal(learnedLine({ learned: now - 20, source: "chat" }, now), "just now, picked out of a chat");
  assert.equal(learnedLine({ learned: now - 600, source: "tool" }, now), "10 minutes ago, saved by Arty with its memory tools");
  assert.equal(learnedLine({ learned: now - 7300, source: "app" }, now), "2 hours ago, added from an app");
  assert.equal(learnedLine({ learned: now - 200000, source: null }, now), "2 days ago");
  assert.equal(learnedLine({ learned: now - 60, source: null }, now), "1 minute ago");
  assert.equal(learnedLine({ learned: now - 3700, source: null }, now), "1 hour ago");
  assert.equal(learnedLine({ learned: now - 90000, source: null }, now), "1 day ago");
  assert.equal(learnedLine({ learned: null, source: null }, now), "");
});

test("forget minutes must be a whole number from 1 to 1440", () => {
  assert.equal(forgetMinutes("10"), 10);
  assert.equal(forgetMinutes(" 1440 "), 1440);
  for (const bad of ["0", "1441", "-5", "2.5", "ten", "", null, undefined]) assert.equal(forgetMinutes(bad), null, String(bad));
});

test("the forget summary names what went", () => {
  assert.equal(forgetSummary({ removed: 0 }, 10), "Arty had learned nothing in the last 10 minutes.");
  assert.equal(forgetSummary({ removed: 1, entities_removed: [] }, 5), "Forgot 1 fact from the last 5 minutes.");
  assert.equal(forgetSummary({ removed: 3, entities_removed: ["Pond"] }, 30), "Forgot 3 facts from the last 30 minutes. The name Pond went too.");
  assert.equal(forgetSummary({ removed: 3, entities_removed: ["A", "B"] }, 30), "Forgot 3 facts from the last 30 minutes. The names A, B went too.");
});

test("a chat id is the chat's own id when it is plain", () => {
  assert.equal(chatIdFor("0b8e6c52-1c3d-4f55-9f3a-7e2a1b9d0c11"), "0b8e6c52-1c3d-4f55-9f3a-7e2a1b9d0c11");
  assert.equal(chatIdFor("abc_DEF-123"), "abc_DEF-123");
  assert.equal(chatIdFor("has space"), "");
  assert.equal(chatIdFor("x".repeat(101)), "");
  assert.equal(chatIdFor(undefined), "");
});

test("only Arty's own models get the wait note", () => {
  for (const id of ["auto", "Arty", "arty/qwen3:14b"]) assert.equal(usesArtyBrain(id), true, id);
  for (const id of ["solo/side-model:12b", "remote/big", "arty/remote/big", "", undefined]) assert.equal(usesArtyBrain(id), false, String(id));
});

test("thumbs are offered on finished Arty replies, never on private ones", () => {
  const models = [{ id: "Arty", model: "qwen3:14b", private: false }, { id: "arty/secret:8b", model: "secret:8b", private: true }];
  const reply = { role: "assistant", content: "Hello", arty: { model: "qwen3:14b" } };
  assert.equal(canRateReply(reply, "Arty", models, true), true);
  assert.equal(canRateReply(reply, "Arty", models, false), false);
  assert.equal(canRateReply(reply, "arty/secret:8b", [], false), false);
  assert.equal(canRateReply({ ...reply, failed: true }, "Arty", models, true), false);
  assert.equal(canRateReply({ ...reply, content: "" }, "Arty", models, true), false);
  assert.equal(canRateReply({ ...reply, noRating: true }, "Arty", models, true), false);
  assert.equal(canRateReply({ ...reply, arty: { model: "secret:8b" } }, "Arty", models, true), false);
  assert.equal(canRateReply({ role: "assistant", content: "Hi" }, "arty/secret:8b", models, true), false);
  assert.equal(canRateReply({ role: "assistant", content: "Hi" }, "solo/side-model:12b", models, true), false);
  assert.equal(canRateReply({ role: "assistant", content: "Hi" }, "Arty", models, true), true);
  assert.equal(canRateReply({ role: "user", content: "Hi" }, "Arty", models, true), false);
});

test("a rating names the reply, the question before it and this app", () => {
  const messages = [{ role: "user", content: "Weather?" }, { role: "assistant", content: "Dry." }];
  assert.deepEqual(ratingRequest(messages, 1, "up"), { reply: "Dry.", rating: "up", message: "Weather?", client: "ios" });
  assert.deepEqual(ratingRequest([{ role: "assistant", content: "Hi" }], 0, "down"), { reply: "Hi", rating: "down", client: "ios" });
  assert.equal(ratingRequest(messages, 0, "up"), null);
  assert.equal(ratingRequest(messages, 1, "sideways"), null);
  assert.equal("private" in ratingRequest(messages, 1, "up"), false);
  const stripped = [{ role: "user", content: "Call Sam" }, { role: "assistant", content: "Calling.", rawContent: "Calling.\n[phone: call Sam]" }];
  assert.equal(ratingRequest(stripped, 1, "up").reply, "Calling.\n[phone: call Sam]");
});
