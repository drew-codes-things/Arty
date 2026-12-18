import assert from "node:assert/strict";
import { test } from "node:test";
import {
  MAX_BRANCHES, MAX_HEARD_CHARS, NOTHING_CHANGED, QUANT_UNKNOWN, TOO_MANY_BRANCHES, branchChoices, branchCount, canFixTurn, compareMessages, contextLines,
  contextSummary, defaultPair, fixNote, fixedBranch, heardLine, heldLines, modelLine, receiptLines, sameContext, switchedBranch,
} from "../js/branches.js";

function ids() {
  let next = 0;
  return () => `id-${(next += 1)}`;
}

const answered = () => ({
  id: "chat-1", title: "Book", model: "Arty", updated: 1,
  messages: [
    { role: "user", content: "book a table for two", sent: 10, turnId: "t-1" },
    { role: "assistant", content: "Booked for two.", tools: ["write_file"], sent: 11 },
    { role: "user", content: "and a taxi", sent: 12, turnId: "t-2" },
    { role: "assistant", content: "Taxi booked.", tools: ["book_taxi", "write_file"], sent: 13 },
  ],
});

test("a fix branches from just before the turn with the corrected words and keeps the original branch whole", () => {
  const conversation = answered();
  const fixed = fixedBranch(conversation, 0, "  book a table for ten ", { now: () => 50, newId: ids() });
  assert.equal(fixed.messages.length, 1);
  assert.deepEqual(fixed.messages[0], {
    role: "user", content: "book a table for ten", attachments: [], sent: 50, turnId: "id-2", heardAs: "book a table for two", voice: false,
    fix: { heard: "book a table for two", voice: false, turn_ids: ["t-1", "t-2"], tools: ["write_file", "book_taxi"] },
  });
  assert.equal(fixed.branches.length, 1);
  assert.deepEqual(fixed.branches[0].messages, conversation.messages);
  assert.equal(fixed.branches[0].id, "id-1");
  assert.equal(fixed.branchId, "id-3");
  assert.equal(branchCount(fixed), 2);
});

test("a voice turn keeps its first transcript as heard as, even when fixed twice", () => {
  const conversation = answered();
  conversation.messages[2] = { ...conversation.messages[2], voice: true };
  const newId = ids();
  const once = fixedBranch(conversation, 2, "and a taxi at nine", { now: () => 50, newId });
  assert.equal(heardLine(once.messages[2]), "Heard as: and a taxi");
  const answeredOnce = { ...once, messages: [...once.messages, { role: "assistant", content: "Taxi at nine." }] };
  const twice = fixedBranch(answeredOnce, 2, "and a taxi at ten", { now: () => 60, newId });
  assert.equal(heardLine(twice.messages[2]), "Heard as: and a taxi");
  assert.equal(twice.messages[2].fix.heard, "and a taxi at nine");
  assert.equal(heardLine({ role: "user", content: "x" }), "");
  assert.equal(heardLine({ role: "user", content: "y", heardAs: "x" }), "First sent as: x");
});

test("only an answered message of the user's can be fixed, with new words, and branches are capped", () => {
  const conversation = answered();
  assert.equal(canFixTurn(conversation, 0), true);
  assert.equal(canFixTurn(conversation, 1), false);
  assert.equal(canFixTurn({ messages: [{ role: "user", content: "hi" }] }, 0), false);
  assert.equal(canFixTurn({ messages: [{ role: "user", content: " ", attachments: [{ name: "a.png" }] }, { role: "assistant", content: "x" }] }, 0), false);
  const long = { messages: [{ role: "user", content: "x".repeat(MAX_HEARD_CHARS + 5) }, { role: "assistant", content: "ok" }] };
  assert.equal(fixedBranch(long, 0, "y", { newId: ids() }).messages[0].fix.heard.length, MAX_HEARD_CHARS);
  assert.equal(canFixTurn({ messages: [{ role: "user", content: "hi", delivery: "waiting" }, { role: "assistant", content: "x" }] }, 0), false);
  assert.throws(() => fixedBranch(conversation, 0, " book a table for two ", { newId: ids() }), { message: NOTHING_CHANGED });
  assert.throws(() => fixedBranch(conversation, 0, "", { newId: ids() }), { message: NOTHING_CHANGED });
  const full = { ...conversation, branches: Array.from({ length: MAX_BRANCHES - 1 }, (_, index) => ({ id: `b${index}`, messages: [], created: index })) };
  assert.throws(() => fixedBranch(full, 0, "ten", { newId: ids() }), { message: TOO_MANY_BRANCHES });
});

test("switching branches swaps them and loses nothing", () => {
  const original = answered();
  const fixed = fixedBranch(original, 0, "book a table for ten", { now: () => 50, newId: ids() });
  assert.deepEqual(branchChoices(fixed).map(({ id, label, active }) => [id, label, active]), [["id-1", "1", false], ["id-3", "2", true]]);
  const back = switchedBranch(fixed, "id-1");
  assert.deepEqual(back.messages, original.messages);
  assert.equal(back.branchId, "id-1");
  assert.deepEqual(back.branches.map((branch) => branch.id), ["id-3"]);
  assert.deepEqual(back.branches[0].messages, fixed.messages);
  assert.deepEqual(branchChoices(back).map(({ id, label, active }) => [id, label, active]), [["id-1", "1", true], ["id-3", "2", false]]);
  assert.equal(switchedBranch(fixed, "no-such").messages, fixed.messages);
});

test("receipts kept from the original branch read as done, not to run again", () => {
  const arty = { fix: { receipts: [{ tool: "write_file", summary: "Saved notes.txt", state: "ran" }, { tool: "weather", summary: "", state: "failed" }] } };
  assert.deepEqual(receiptLines(arty), ["write_file: Saved notes.txt (ran, not run again)", "weather (failed, not run again)"]);
  assert.deepEqual(receiptLines({ fix: { receipts: [{ tool: "email_send", summary: "email to Robin", state: "cancelled" }] } }),
    ["email_send: email to Robin (stopped by the fix, never happened)"]);
  assert.equal(fixNote({ fix: { note: "This message was corrected." } }), "This message was corrected.");
  assert.equal(fixNote({ fix: { note: 5 } }), "");
  assert.equal(fixNote(null), "");
  assert.deepEqual(receiptLines(null), []);
  assert.deepEqual(receiptLines({ fix: { receipts: "x" } }), []);
});

test("a comparison sends the branch up to the fixed message with its fix, and shows exact names, quantisation and the shared context", () => {
  const fixed = fixedBranch(answered(), 2, "and a taxi at nine", { now: () => 50, newId: ids() });
  const sent = compareMessages([...fixed.messages, { role: "assistant", content: "later" }], 2);
  assert.deepEqual(sent.map((message) => message.role), ["user", "assistant", "user"]);
  assert.deepEqual(sent[2].fix, fixed.messages[2].fix);
  assert.equal("fix" in sent[0], false);
  assert.deepEqual(defaultPair({ models: [{ model: "a:8b" }, { model: "b:4b" }, { model: "c" }] }), ["a:8b", "b:4b"]);
  assert.equal(modelLine({ model: "bonsai:8b", quantization: "Q1_0" }), "bonsai:8b · Q1_0");
  assert.equal(modelLine({ model: "qwen3:4b", quantization: null }), `qwen3:4b · ${QUANT_UNKNOWN}`);
  assert.deepEqual(heldLines({ held: [{ name: "write_file" }] }), ["Held, not run: write_file"]);
  const context = { messages: [{ role: "system", content: "You are Arty." }, { role: "user", content: "long", cut: true }], left_out: 3, sha256: "abc" };
  assert.equal(contextSummary(context), "Shared context: 2 messages, 3 older left out, personal details hidden");
  assert.deepEqual(contextLines(context), ["system: You are Arty.", "user: long..."]);
  assert.equal(sameContext({ context, results: [{ context_sha256: "abc" }, { context_sha256: "abc" }] }), true);
  assert.equal(sameContext({ context, results: [{ context_sha256: "abc" }, { context_sha256: "xyz" }] }), false);
});
