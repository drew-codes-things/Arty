import { EXPIRED_MESSAGE, GAVE_UP_MESSAGE, RESTARTED_MESSAGE } from "./api.js";

export const SENDING = "sending";
export const WAITING = "waiting";
export const UNSURE = "unsure";
export const WAITING_LABEL = "Waiting to send";
export const UNSURE_LABEL = "May not have sent";

const NETWORK_FAILURE = 0;
const CLOUDFLARE_GATEWAY_TIMEOUT = 524;
const SAFE_TO_RETRY_STATUSES = new Set([429, 503, 521, 522, 523, 525, 526, 530]);
const MAY_HAVE_BEEN_TAKEN_STATUSES = new Set([502, 504, 520, 527, 528, 529]);
export const AUTO_RETRY_LIMIT_MS = 50 * 60 * 1000;
const KEY_WINDOW_MS = 60 * 60 * 1000;
export const RETRY_NOTE = "If it did arrive, Arty may answer twice.";
export const STALE_NOTE = "This was sent over an hour ago, so Arty can't tell if it already has it. It may answer twice.";
const BACKOFF_STEPS_MS = [2000, 5000, 15000, 30000, 60000];
const WAITING_BLOCK = "A message is still waiting to send. It goes first.";
const UNSURE_BLOCK = "A message may not have sent. Retry it or delete it first.";

const REPLY_NEVER_CAME = new Set([RESTARTED_MESSAGE, EXPIRED_MESSAGE, GAVE_UP_MESSAGE]);

export function replyNeverCame(result) {
  return result?.failed === true && REPLY_NEVER_CAME.has(result.text);
}

export function markSending(message) {
  const { retryAt, ...rest } = message;
  return { ...rest, delivery: SENDING };
}

export function recoverAfterRestart(message) {
  const waitedUnderOlderRules = message.delivery === WAITING && typeof message.risky !== "boolean";
  return message.delivery === SENDING || waitedUnderOlderRules ? markUnsure(message) : message;
}

export function backoffMs(attempts) {
  if (!(attempts >= 1)) return 0;
  return BACKOFF_STEPS_MS[Math.min(attempts, BACKOFF_STEPS_MS.length) - 1];
}

export function mayHaveBeenTaken(error) {
  return MAY_HAVE_BEEN_TAKEN_STATUSES.has(error?.status);
}

export function classifyFailure(error, ageMs) {
  if (error?.status === NETWORK_FAILURE) return error.neverSent === true ? WAITING : UNSURE;
  if (error?.status === CLOUDFLARE_GATEWAY_TIMEOUT) return UNSURE;
  if (SAFE_TO_RETRY_STATUSES.has(error?.status)) return WAITING;
  if (mayHaveBeenTaken(error)) return ageMs < AUTO_RETRY_LIMIT_MS ? WAITING : UNSURE;
  return null;
}

export function expireIfStale(message, now) {
  const stale = message.delivery === WAITING && message.risky === true && now - (message.sent ?? now) >= AUTO_RETRY_LIMIT_MS;
  return stale ? markUnsure(message) : message;
}

export function retryWarning(sent, now) {
  return now - sent > KEY_WINDOW_MS ? STALE_NOTE : "";
}

export function queueAfterFailure(message, now, taken = false) {
  const attempts = (message.attempts ?? 0) + 1;
  return { ...message, delivery: WAITING, attempts, retryAt: now + backoffMs(attempts), risky: taken };
}

export function markUnsure(message) {
  const { risky, ...rest } = message;
  return { ...rest, delivery: UNSURE, retryAt: null };
}

export function markSent(message) {
  const { delivery, attempts, retryAt, risky, ...delivered } = message;
  return delivered;
}

export function dueForRetry(message, now, online) {
  return message.delivery === WAITING && online && now >= (message.retryAt ?? 0);
}

const HELD_STATES = new Set([WAITING, UNSURE, SENDING]);

export function outboxIndex(messages) {
  return messages.findLastIndex((message) => HELD_STATES.has(message.delivery));
}

export function placeBeforeOpenMessage({ messages, pendingJobId }) {
  const held = outboxIndex(messages);
  if (held >= 0) return held;
  return pendingJobId ? messages.length - 1 : messages.length;
}

export function blocksSending(messages) {
  const held = messages[outboxIndex(messages)];
  if (!held) return null;
  return held.delivery === UNSURE ? UNSURE_BLOCK : WAITING_BLOCK;
}

export function deliveryLabel(message) {
  if (message.delivery === WAITING) return WAITING_LABEL;
  return message.delivery === UNSURE ? UNSURE_LABEL : "";
}
