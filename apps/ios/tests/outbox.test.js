import assert from "node:assert/strict";
import { test } from "node:test";
import {
  UNSURE, UNSURE_LABEL, WAITING, WAITING_LABEL, backoffMs, blocksSending, classifyFailure, deliveryLabel, dueForRetry, markSent, markUnsure,
  outboxIndex, queueAfterFailure, retryWarning, expireIfStale, mayHaveBeenTaken, RETRY_NOTE, STALE_NOTE, recoverAfterRestart,
} from "../js/outbox.js";

const failure = (status, extra = {}) => Object.assign(new Error("failed"), { status, ...extra });
const user = (extra = {}) => ({ role: "user", content: "hello", sent: 1, turnId: "t1", ...extra });

test("the wait before each retry grows and then stops growing", () => {
  assert.deepEqual([1, 2, 3, 4, 5, 6, 40].map(backoffMs), [2000, 5000, 15000, 30000, 60000, 60000, 60000]);
  assert.equal(backoffMs(0), 0);
});

test("a request that never left the phone, or that the proxy refused, waits to send", () => {
  assert.equal(classifyFailure(failure(0, { neverSent: true })), WAITING);
  for (const status of [429, 503, 521, 522, 523, 525, 526, 530]) assert.equal(classifyFailure(failure(status), 9 * 3_600_000), WAITING, String(status));
});

test("a refusal that can come after the brain took the request retries only while the key is surely still held", () => {
  const fifty = 50 * 60 * 1000;
  for (const status of [502, 504, 520, 527]) {
    assert.equal(classifyFailure(failure(status), 0), WAITING, String(status));
    assert.equal(classifyFailure(failure(status), fifty - 1), WAITING, String(status));
    assert.equal(classifyFailure(failure(status), fifty), UNSURE, String(status));
    assert.equal(mayHaveBeenTaken(failure(status)), true);
  }
  assert.equal(mayHaveBeenTaken(failure(503)), false);
});

test("a message that waited on such a refusal stops auto-retrying at 50 minutes and becomes one that may not have sent", () => {
  const fifty = 50 * 60 * 1000;
  const risky = queueAfterFailure(user({ sent: 1000 }), 2000, true);
  assert.equal(expireIfStale(risky, 1000 + fifty - 1), risky);
  assert.equal(expireIfStale(risky, 1000 + fifty).delivery, UNSURE);
  const safe = queueAfterFailure(user({ sent: 1000 }), 2000, false);
  assert.equal(expireIfStale(safe, 1000 + 5 * fifty), safe);
});

test("a fetch that failed once the request had started may not have sent, online or not", () => {
  assert.equal(classifyFailure(failure(0)), UNSURE);
  assert.equal(classifyFailure(failure(0, { timedOut: true })), UNSURE);
  assert.equal(classifyFailure(failure(524)), UNSURE);
});

test("a refusal from the brain is a real error, not an outbox case", () => {
  assert.equal(classifyFailure(failure(400)), null);
  assert.equal(classifyFailure(failure(401)), null);
  assert.equal(classifyFailure(failure(500)), null);
  assert.equal(classifyFailure(new Error("odd")), null);
});

test("a failed send is queued with its next try time and counts its tries", () => {
  const first = queueAfterFailure(user(), 1000);
  assert.deepEqual([first.delivery, first.attempts, first.retryAt], [WAITING, 1, 3000]);
  const second = queueAfterFailure(first, 5000);
  assert.deepEqual([second.attempts, second.retryAt], [2, 10000]);
  assert.equal(second.turnId, "t1");
});

test("a waiting message is due once its time has come and the connection is back", () => {
  const waiting = queueAfterFailure(user(), 1000);
  assert.equal(dueForRetry(waiting, 2999, true), false);
  assert.equal(dueForRetry(waiting, 3000, true), true);
  assert.equal(dueForRetry(waiting, 9999, false), false);
});

test("a message that may not have sent is never due, however long it waits", () => {
  const unsure = markUnsure(queueAfterFailure(user(), 0));
  assert.equal(unsure.delivery, UNSURE);
  assert.equal(unsure.retryAt, null);
  assert.equal(dueForRetry(unsure, Number.MAX_SAFE_INTEGER, true), false);
});

test("a delivered message loses its outbox marks but keeps its turn id", () => {
  const sent = markSent(queueAfterFailure(user(), 0));
  assert.equal("delivery" in sent, false);
  assert.equal("attempts" in sent, false);
  assert.equal("retryAt" in sent, false);
  assert.equal(sent.turnId, "t1");
});

test("the outbox message is the one in the queue, and it blocks a new send", () => {
  const messages = [user({ content: "old" }), { role: "assistant", content: "hi" }, queueAfterFailure(user(), 0)];
  assert.equal(outboxIndex(messages), 2);
  assert.match(blocksSending(messages), /waiting/i);
  assert.match(blocksSending([markUnsure(user())]), /may not have sent/i);
  assert.equal(blocksSending([user()]), null);
  assert.equal(outboxIndex([user()]), -1);
});

test("the labels are short and plain", () => {
  assert.equal(deliveryLabel(queueAfterFailure(user(), 0)), WAITING_LABEL);
  assert.equal(deliveryLabel(markUnsure(user())), UNSURE_LABEL);
  assert.equal(deliveryLabel(user()), "");
  assert.equal(WAITING_LABEL, "Waiting to send");
  assert.equal(UNSURE_LABEL, "May not have sent");
});

test("only the three lost-answer notices count as a reply that never came", async () => {
  const { EXPIRED_MESSAGE, GAVE_UP_MESSAGE, RESTARTED_MESSAGE } = await import("../js/api.js");
  const { replyNeverCame } = await import("../js/outbox.js");
  for (const text of [RESTARTED_MESSAGE, EXPIRED_MESSAGE, GAVE_UP_MESSAGE]) assert.equal(replyNeverCame({ failed: true, text }), true);
  assert.equal(replyNeverCame({ failed: true, text: "Arty hit an error: the engine is down" }), false);
  assert.equal(replyNeverCame({ failed: false, text: RESTARTED_MESSAGE }), false);
});

test("a message caught mid-send by a restart becomes one that may not have sent, never one that resends itself", async () => {
  const { SENDING, markSending, recoverAfterRestart } = await import("../js/outbox.js");
  const sending = markSending(queueAfterFailure(user(), 0));
  assert.equal(sending.delivery, SENDING);
  assert.equal("retryAt" in sending, false);
  assert.equal(recoverAfterRestart(sending).delivery, UNSURE);
  const waiting = queueAfterFailure(user(), 0);
  assert.equal(recoverAfterRestart(waiting), waiting);
  assert.equal(dueForRetry(sending, Number.MAX_SAFE_INTEGER, true), false);
  assert.equal(deliveryLabel(sending), "");
});

test("a retry after the brain's one hour memory shows a short warning, and an earlier one does not", () => {
  assert.equal(retryWarning(0, 3_600_000), "");
  assert.equal(retryWarning(0, 3_600_001), STALE_NOTE);
  assert.match(RETRY_NOTE, /twice/);
});

test("a waiting message saved under the older rules may have been sent, so it comes back as one that may not have sent", () => {
  const older = { role: "user", content: "x", delivery: WAITING, attempts: 1, retryAt: 5 };
  assert.equal(recoverAfterRestart(older).delivery, UNSURE);
  const current = queueAfterFailure(user(), 0);
  assert.equal(recoverAfterRestart(current), current);
});
