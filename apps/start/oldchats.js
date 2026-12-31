const CHATS_KEY = "arty.conversations";
const WAITING_PREFIX = "arty.waiting.";
const NOT_DELIVERED = new Set(["waiting", "unsure", "sending"]);
const SPEAKERS = new Map([["user", "You"], ["assistant", "Arty"]]);
const BYTE_ORDER_MARK = "\ufeff";
const INDENT = "    ";
const LINE_ENDS = /\r\n?|[\v\f\u0085\u2028\u2029]/g;
const HIDDEN_ORDERS = /(?![\n\t])\p{Cc}|[\u202a-\u202e\u2066-\u2069]/gu;
const DATE_AND_TIME = new Intl.DateTimeFormat("en-GB", { dateStyle: "long", timeStyle: "short" });

const ONLY_FILES = "(a message with files only)";
const DAMAGED_STORE = "The chats kept in this browser are damaged and can't be read, so they can't be saved either.";
const UNREADABLE_PART = "[This part of the chat can't be read.]";
const UNREADABLE_MESSAGE = "[This message can't be read.]";
const NOT_SENT = " (not sent, or may not have arrived)";
const ANSWER_FAILED = " (this answer failed)";

const isRecord = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const listOf = (value) => (Array.isArray(value) ? value : []);
const isReadable = (message) => isRecord(message) && typeof message.content === "string";
const isHeld = (message) => isReadable(message) && NOT_DELIVERED.has(message.delivery);

export function counted(count, name) {
  return `${count} ${name}${count === 1 ? "" : "s"}`;
}

function read(storage, key) {
  try {
    return { value: JSON.parse(storage.getItem(key)), isDamaged: false };
  } catch {
    return { value: null, isDamaged: true };
  }
}

function versionsOf(chat) {
  const isBranchListDamaged = (chat.branches ?? null) !== null && !Array.isArray(chat.branches);
  return [chat, ...listOf(chat.branches), ...(isBranchListDamaged ? [null] : [])];
}

function isChat(chat) {
  return isRecord(chat) && versionsOf(chat).some((version) => Array.isArray(version?.messages));
}

export function readOldChats(storage) {
  const { value, isDamaged } = read(storage, CHATS_KEY);
  const kept = listOf(value);
  const chats = kept.filter(isChat);
  const queued = Object.keys(storage).filter((key) => key.startsWith(WAITING_PREFIX)).map((key) => read(storage, key).value);
  const readable = queued.filter(isReadable);
  const inChats = chats.flatMap(versionsOf).flatMap((version) => listOf(version?.messages)).filter(isHeld);
  const waiting = new Map([...inChats, ...readable].map((message) => [message.id ?? message.sent ?? message, message]));
  return {
    chats, waiting: [...waiting.values()], isDamaged: isDamaged || (value !== null && !Array.isArray(value)),
    unreadableChats: kept.length - chats.length, unreadableWaiting: queued.length - readable.length,
  };
}

export function messagesNotSent(storage) {
  return readOldChats(storage).waiting.map((message) => message.content.trim() || ONLY_FILES);
}

export function losses({ isDamaged, unreadableChats, unreadableWaiting }) {
  const damaged = [[unreadableChats, "chat"], [unreadableWaiting, "waiting message"]].filter(([count]) => count > 0)
    .map(([count, name]) => `${counted(count, name)} can't be read, because what this browser kept is damaged.`);
  return [...(isDamaged ? [DAMAGED_STORE] : []), ...damaged];
}

function plain(text) {
  return text.replace(LINE_ENDS, "\n").replace(HIDDEN_ORDERS, "");
}

function oneLine(text) {
  return typeof text === "string" ? plain(text).replace(/\s+/g, " ").trim() : "";
}

function indented(text) {
  return plain(text).split("\n").map((line) => INDENT + line).join("\n");
}

function dateText(time) {
  const isDate = Number.isFinite(time) && !Number.isNaN(new Date(time).getTime());
  return isDate ? DATE_AND_TIME.format(time) : "date not known";
}

function cardNotes({ phone, arty }) {
  const who = oneLine(phone?.who) || "someone without a name";
  const words = oneLine(phone?.body);
  const cards = { call: `Card to call ${who}`, text: `Card to text ${who}${words && `: ${words}`}`, camera: "Card to take a photo" };
  const card = isRecord(phone) ? [Object.hasOwn(cards, phone.kind) ? cards[phone.kind] : "A card that can't be read"] : [];
  const about = oneLine(arty?.picture?.description);
  return [...card, ...(isRecord(arty?.picture) ? [`Picture Arty made, not in here${about && `: ${about}`}`] : [])];
}

function messageText(message, isWaiting = isHeld(message)) {
  if (!isReadable(message)) return `${UNREADABLE_MESSAGE}\n\n`;
  const files = listOf(message.attachments).map((file) => oneLine(file?.name)).filter(Boolean);
  const notes = [...listOf(message.stopNote).map(oneLine).filter(Boolean), ...cardNotes(message), ...(files.length ? [`Files, not in here: ${files.join(", ")}`] : [])];
  const body = [...(message.content.trim() ? [message.content] : []), ...notes.map((note) => `[${note}]`)];
  const state = (isWaiting ? NOT_SENT : "") + (message.failed === true ? ANSWER_FAILED : "");
  const said = body.length ? body : ["[No text]"];
  return `${SPEAKERS.get(message.role) ?? "Unknown"}, ${dateText(message.sent ?? message.written)}${state}:\n${said.map(indented).join("\n")}\n\n`;
}

function versionText(version, place) {
  const heading = place === 0 ? [] : ["Another version of this chat, from before a question was corrected:\n\n"];
  if (!Array.isArray(version?.messages)) return [...heading, `${UNREADABLE_PART}\n\n`];
  return [...heading, ...version.messages.map((message) => messageText(message))];
}

function chatText(chat, place) {
  const title = oneLine(chat.title) || "Chat without a title";
  return [`${"-".repeat(40)}\n${place + 1}. ${title}\nLast used: ${dateText(chat.updated)}\n\n`, ...versionsOf(chat).flatMap(versionText)];
}

export function chatFile(old, now) {
  const lost = losses(old).map((line) => `${line}\n`);
  const waiting = old.waiting.map((message) => messageText({ ...message, role: "user" }, true));
  return [
    `${BYTE_ORDER_MARK}Chats from Arty's old web page\nSaved on ${dateText(now.getTime())}: ${counted(old.chats.length, "chat")}.\n`, ...lost, "\n",
    ...old.chats.flatMap(chatText),
    ...(waiting.length ? [`${"-".repeat(40)}\nMessages that were still waiting to be sent\n\n`, ...waiting] : []),
  ];
}
