import { CLIENT_NAME } from "./api.js";

const SECONDS_PER_MINUTE = 60;
const MINUTES_PER_HOUR = 60;
const HOURS_PER_DAY = 24;
const MIN_FORGET_MINUTES = 1;
const MAX_FORGET_MINUTES = 1440;
const MAX_CHAT_ID_CHARS = 100;
const PLAIN_CHAT_ID = /^[A-Za-z0-9_-]+$/;
const WHOLE_MINUTES = /^\d{1,5}$/;
const CAN_STOP_STATES = new Set(["waiting", "counting"]);
const ARTY_MODEL_IDS = new Set(["auto", "Arty"]);
const NOT_ARTY_PREFIXES = ["solo/", "remote/", "arty/remote/"];
const ARTY_PREFIX = "arty/";
const RATINGS = new Set(["up", "down"]);
const HOLD_VERBS = { send: "Sending", delete: "Deleting" };
const LEARNED_FROM = { chat: "picked out of a chat", tool: "saved by Arty with its memory tools", app: "added from an app" };
const LATER_STATUS = {
  waiting: "Waiting until Arty is free", answering: "Being answered now", done: "Answered", failed: "Couldn't be answered",
  cancelled: "Cancelled", expired: "Dropped after waiting too long",
};

const BUSY_REASONS = {
  training: "Arty is busy training its own model",
  pc_model: "Arty is busy with a model that needs the computer",
  long_job: "Arty is busy with a background task",
};
const BUSY_DEFAULT = "Arty is busy";
const TOO_LATE_TO_UNDO = "Too late: it has already gone through.";
const TOO_LATE_TO_CANCEL = "Too late: Arty is already answering it.";
const ALREADY_GONE = "That's already gone.";
const NOT_FOUND = 404;
const CONFLICT = 409;

export const WAIT_PAGE_HINT = "More > Answer later";
const ANSWER_LATER_HINT = `Arty may offer to answer later: say yes and the answer shows up under ${WAIT_PAGE_HINT}.`;

export function waitNote(wait) {
  if (!wait || wait.delayed !== true) return "";
  if (typeof wait.words === "string" && wait.words) return wait.busy === false ? wait.words : `${wait.words} ${ANSWER_LATER_HINT}`;
  const reason = BUSY_REASONS[wait.reason] ?? BUSY_DEFAULT;
  const estimate = typeof wait.estimate === "string" && wait.estimate ? ` A reply would take ${wait.estimate}.` : "";
  return `${reason}, so replies are slow.${estimate} ${ANSWER_LATER_HINT}`;
}

function plural(count, word) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

export function undoFailure(error) {
  if (error.status === NOT_FOUND) return ALREADY_GONE;
  return error.status === CONFLICT ? TOO_LATE_TO_UNDO : error.message;
}

export function cancelLaterFailure(error) {
  if (error.status === NOT_FOUND) return ALREADY_GONE;
  return error.status === CONFLICT ? TOO_LATE_TO_CANCEL : error.message;
}

export function undoneMessage(kind) {
  return kind === "delete" ? "Stopped. Nothing was deleted." : "Stopped. Nothing was sent.";
}

export function heldSummary(items) {
  const count = (kind) => items.filter((item) => item.kind === kind).length;
  const parts = [["send", count("send")], ["delete", count("delete")]].filter(([, number]) => number > 0).map(([kind, number]) => plural(number, kind));
  return parts.length ? `Arty is holding ${parts.join(" and ")}. Undo is available.` : "";
}

export function heldToShow(items) {
  return (Array.isArray(items) ? items : []).filter((item) => CAN_STOP_STATES.has(item?.state));
}

export function heldLine(item, elapsedSeconds = 0) {
  const verb = HOLD_VERBS[item.kind] ?? HOLD_VERBS.send;
  const what = item.summary || item.tool;
  if (!Number.isFinite(item.seconds_left)) return `${verb} once the reply ends: ${what}`;
  const left = Math.ceil(item.seconds_left - elapsedSeconds);
  if (left <= 0) return `${verb} now: ${what}`;
  return `${verb} in ${plural(left, "second")}: ${what}`;
}

export function laterStatus(status) {
  return LATER_STATUS[status] ?? status;
}

export function laterCanCancel(item) {
  return item?.status === "waiting";
}

export function learnedLine(item, nowSeconds) {
  const how = LEARNED_FROM[item.source] ?? "";
  return [learnedWhen(item.learned, nowSeconds), how].filter(Boolean).join(", ");
}

function learnedWhen(learned, nowSeconds) {
  if (!Number.isFinite(learned)) return "";
  const minutes = Math.max(0, Math.floor((nowSeconds - learned) / SECONDS_PER_MINUTE));
  if (minutes < 1) return "just now";
  if (minutes < MINUTES_PER_HOUR) return `${plural(minutes, "minute")} ago`;
  const hours = Math.floor(minutes / MINUTES_PER_HOUR);
  if (hours < HOURS_PER_DAY) return `${plural(hours, "hour")} ago`;
  return `${plural(Math.floor(hours / HOURS_PER_DAY), "day")} ago`;
}

export function forgetMinutes(text) {
  const trimmed = String(text ?? "").trim();
  if (!WHOLE_MINUTES.test(trimmed)) return null;
  const minutes = Number(trimmed);
  return minutes >= MIN_FORGET_MINUTES && minutes <= MAX_FORGET_MINUTES ? minutes : null;
}

export function forgetSummary(answer, minutes) {
  const removed = Number.isInteger(answer?.removed) ? answer.removed : 0;
  if (!removed) return `Arty had learned nothing in the last ${minutes} minutes.`;
  const names = answer.entities_removed ?? [];
  const wentToo = names.length ? ` The ${names.length === 1 ? "name" : "names"} ${names.join(", ")} went too.` : "";
  return `Forgot ${removed} ${removed === 1 ? "fact" : "facts"} from the last ${minutes} minutes.${wentToo}`;
}

export function withMemoryWarning(done, answer) {
  const warning = typeof answer?.warning === "string" ? answer.warning.trim() : "";
  if (!warning) return done;
  return `${/[.!?]$/.test(done) ? done : `${done}.`} ${warning}`;
}

export function chatIdFor(conversationId) {
  const id = String(conversationId ?? "");
  return id.length <= MAX_CHAT_ID_CHARS && PLAIN_CHAT_ID.test(id) ? id : "";
}

export async function deletedFromArty(api, conversationId, showError) {
  const chatId = chatIdFor(conversationId);
  if (!chatId) return { deleted: true, facts: [] };
  try {
    const { facts } = await api.deleteConversation(chatId);
    return { deleted: true, facts };
  } catch (error) {
    showError(error.message);
    return { deleted: false, facts: [] };
  }
}

export function factsOfferLine(facts) {
  return facts.map((item) => `${item.entity}: ${item.fact}`);
}

export function forgottenFactsLine(answer) {
  const count = answer.removed ?? 0;
  return count === 1 ? "Forgot 1 fact." : `Forgot ${count} facts.`;
}

export function usesArtyBrain(modelId) {
  if (!modelId) return false;
  if (NOT_ARTY_PREFIXES.some((prefix) => modelId.startsWith(prefix))) return false;
  return ARTY_MODEL_IDS.has(modelId) || modelId.startsWith(ARTY_PREFIX);
}

function isPrivateModel(models, identifier) {
  return models.some((model) => model.private === true && (model.id === identifier || model.model === identifier));
}

export function canRateReply(message, conversationModel, models, modelsLoaded) {
  if (!modelsLoaded) return false;
  if (message?.role !== "assistant" || message.failed || message.noRating || !message.content) return false;
  if (!usesArtyBrain(conversationModel)) return false;
  return !isPrivateModel(models, conversationModel) && !isPrivateModel(models, message.arty?.model);
}

export function ratingRequest(messages, index, rating, note = "") {
  const reply = messages[index];
  if (reply?.role !== "assistant" || !RATINGS.has(rating)) return null;
  const asked = messages.slice(0, index).reverse().find((message) => message.role === "user");
  return { reply: reply.rawContent ?? reply.content, rating, ...(asked?.content ? { message: asked.content } : {}), ...(note ? { note } : {}), client: CLIENT_NAME };
}
