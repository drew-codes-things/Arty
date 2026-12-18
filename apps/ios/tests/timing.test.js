import assert from "node:assert/strict";
import { test } from "node:test";
import { ArtyApi, TRACE_GONE_MESSAGE, timingFailure } from "../js/api.js";
import { timingLine, timingTurnId } from "../js/turnstatus.js";

const KEYS = { apiKey: "app-key" };

function reply(status, body) {
  const text = JSON.stringify(body);
  return { status, type: "basic", text: async () => text, json: async () => JSON.parse(text) };
}

const TRACE = {
  request_id: "abc123abc123", slowest: "model_load",
  stages_ms: { queue: 4, gpu_wait: 0, model_load: 1500, prompt_eval: 250, writing: 2400, to_first_audio: "unavailable", stopping: "unavailable" },
};

test("the turn's trace is read with the chat id so the brain finds the owner's turn", async () => {
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, ...options });
    return reply(200, TRACE);
  };
  const trace = await new ArtyApi(KEYS, { fetchImpl }).turnTrace("turn 1", "chat-1");
  assert.equal(calls[0].url, "/v1/chat/turns/turn%201/trace");
  assert.equal(calls[0].method, "GET");
  assert.equal(calls[0].headers["X-Arty-Chat-Id"], "chat-1");
  assert.equal(calls[0].headers.Authorization, "Bearer app-key");
  assert.deepEqual(trace, TRACE);
});

test("the timing line names the slowest stage and every stage, unavailable ones as unavailable", () => {
  assert.equal(timingLine(TRACE),
    "Most time went on model load (1.5 s). Queue 4 ms, GPU wait 0 ms, Model load 1.5 s, Reading the prompt 250 ms, Writing 2.4 s, First sound unavailable, Stopping unavailable.");
});

test("with nothing measured the line says so instead of showing zeros", () => {
  const line = timingLine({ slowest: "unavailable", stages_ms: {} });
  assert.match(line, /^Not enough was measured to say where the time went\./);
  assert.doesNotMatch(line, /\b0 ms/);
});

test("a reply's turn id comes from the question just before it", () => {
  const messages = [{ role: "user", content: "hi", turnId: "t-1" }, { role: "assistant", content: "hello" }, { role: "assistant", content: "x" }];
  assert.equal(timingTurnId(messages, 1), "t-1");
  assert.equal(timingTurnId(messages, 2), "");
  assert.equal(timingTurnId(messages, 0), "");
});

test("a trace the brain no longer keeps gets a plain message", () => {
  assert.equal(timingFailure({ status: 404, message: "no such turn" }), TRACE_GONE_MESSAGE);
  assert.equal(timingFailure({ status: 500, message: "Request failed (HTTP 500)." }), "Request failed (HTTP 500).");
});
