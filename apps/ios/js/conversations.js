import { holdsDeleted, merged, questionId, whole, withDoubtAboutMissing, withoutJob } from "./jobanswers.js";
import { isHeld } from "./outbox.js";

export const TITLE_LENGTH = 40;
export const HISTORY_MESSAGES = 14;
export const HISTORY_STEP = 8;
export const MAX_CONVERSATIONS = 100;
export const DEFAULT_MODEL = "Arty";
export const RETIRED_MAIN_MODEL = "assistant-core";
export const NEW_CHAT_MODEL = DEFAULT_MODEL;

export const CONVERSATIONS_KEY = "arty.conversations";
export const DELETED_KEY = "arty.deleted";
const WAITING_PREFIX = "arty.waiting.";
const DELETION_KEPT_MS = 90 * 24 * 60 * 60 * 1000;
const ID_BYTES = 16;

export function isChatKey(key) {
  return key === null || key === CONVERSATIONS_KEY || key === DELETED_KEY || key.startsWith(WAITING_PREFIX);
}

export function waitingKeys(storage) {
  return Object.keys(storage).filter((key) => key.startsWith(WAITING_PREFIX));
}

export function randomId(source = globalThis.crypto) {
  if (typeof source.randomUUID === "function") return source.randomUUID();
  return [...source.getRandomValues(new Uint8Array(ID_BYTES))].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

export function recentWindow(messages, size, step, isUser) {
  if (size <= 0 || step <= 0) throw new RangeError("size and step must be positive");
  if (messages.length <= size) return messages;
  let start = Math.floor((messages.length - size) / step) * step;
  while (start < messages.length && !isUser(messages[start])) start += 1;
  return messages.slice(start);
}

function hasWordsForArty(message) {
  return !message.failed && !(message.stopNote && message.content === "");
}

export function historyToSend(messages) {
  const sendable = messages.filter(hasWordsForArty);
  return recentWindow(sendable, HISTORY_MESSAGES, HISTORY_STEP, (message) => message.role === "user")
    .map(({ role, content, attachments, sent }) => ({ role, content, attachments: attachments ?? [], ...(Number.isFinite(sent) ? { sent } : {}) }));
}

export function titleFor(text, attachments = []) {
  const source = text.trim() || attachments[0]?.name || "New chat";
  return source.slice(0, TITLE_LENGTH);
}

function currentModelName(model) {
  return model === RETIRED_MAIN_MODEL ? DEFAULT_MODEL : model;
}

export function newChatModel(preferences) {
  return currentModelName(preferences?.modelChoice) || NEW_CHAT_MODEL;
}

function withCurrentModelName(conversation) {
  return conversation?.model === RETIRED_MAIN_MODEL ? { ...conversation, model: DEFAULT_MODEL } : conversation;
}

function keptMessages(conversation) {
  return [conversation, ...(conversation.branches ?? [])].flatMap((branch) => branch.messages ?? []);
}

function countSteps(conversations) {
  return conversations.flatMap(keptMessages).filter((message) => message.timeline).length;
}

function withoutOldestSteps(newestFirst, count) {
  let left = count;
  const withoutSteps = (message) => {
    if (left === 0 || !message.timeline) return message;
    left -= 1;
    const { timeline, ...rest } = message;
    return rest;
  };
  const shortened = (branch) => (branch.messages ? { ...branch, messages: branch.messages.map(withoutSteps) } : branch);
  return newestFirst.toReversed().map((conversation) => {
    const branches = conversation.branches?.map(shortened);
    return { ...shortened(conversation), ...(branches ? { branches } : {}) };
  }).toReversed();
}

export function droppedNotice(count) {
  if (count === 0) return "";
  return `Arty's address changed, so the ${count === 1 ? "message that was" : "messages that were"} waiting to send ${count === 1 ? "was" : "were"} dropped.`;
}

export class ConversationStore {
  constructor(storage, { now = Date.now, newId = randomId } = {}) {
    this.storage = storage;
    this.now = now;
    this.newId = newId;
    this.known = new Map();
    this.lastStored = [];
    this.deleted = new Map();
    this.isDeleted = (id) => this.deleted.has(String(id));
    this.lastRead = { text: null, conversations: [] };
  }

  readStored() {
    try {
      const parsed = JSON.parse(this.storage.getItem(CONVERSATIONS_KEY) ?? "[]");
      return Array.isArray(parsed) ? parsed : [];
    } catch {
      return [];
    }
  }

  storedDeletions() {
    try {
      return Object.entries(JSON.parse(this.storage.getItem(DELETED_KEY)) ?? {});
    } catch {
      return [];
    }
  }

  readDeletions() {
    const isKept = (time) => Number.isFinite(time) && this.now() - time < DELETION_KEPT_MS;
    for (const [id, time] of this.deleted) if (!isKept(time)) this.deleted.delete(id);
    for (const [id, time] of this.storedDeletions()) {
      if (this.deleted.has(id) || !isKept(time)) continue;
      this.deleted.set(id, time);
      this.lastRead.text = null;
    }
  }

  markDeletedMessages(messages) {
    this.markDeleted(messages.filter(({ id, sent }) => (id ?? sent) !== undefined).map(questionId));
  }

  markDeleted(ids) {
    for (const id of ids) this.deleted.set(String(id), this.now());
    this.lastRead.text = null;
    this.writeDeletions();
  }

  writeDeletions() {
    this.readDeletions();
    const stored = this.storedDeletions();
    if (stored.length === this.deleted.size && stored.every(([id]) => this.deleted.has(id))) return;
    try {
      this.storage.setItem(DELETED_KEY, JSON.stringify(Object.fromEntries(this.deleted)));
    } catch {
      return;
    }
  }

  dropDeletions() {
    const isThere = this.storage.getItem(DELETED_KEY) !== null;
    if (isThere) this.storage.removeItem(DELETED_KEY);
    return isThere;
  }

  noticeMissing(stored) {
    const before = this.lastStored;
    this.lastStored = stored;
    for (const chat of before) {
      const known = this.known.get(chat?.id);
      if (!known || this.isDeleted(chat.id)) continue;
      const now = stored.find((conversation) => conversation?.id === chat.id);
      this.known.set(chat.id, withDoubtAboutMissing(known, chat, now));
      if (!now) this.holdWaiting(chat.id);
    }
  }

  holdWaiting(chat) {
    for (const waiting of this.waitingMessages(chat)) if (waiting.after) this.storage.setItem(WAITING_PREFIX + waiting.id, JSON.stringify({ ...waiting, after: null }));
  }

  readAll() {
    const text = this.storage.getItem(CONVERSATIONS_KEY);
    if (text === null) for (const memory of [this.known, this.deleted]) memory.clear();
    this.readDeletions();
    if (text === null || text !== this.lastRead.text) {
      const stored = this.readStored().map(withCurrentModelName).filter((conversation) => !this.isDeleted(conversation?.id));
      this.noticeMissing(stored);
      const conversations = stored.map((conversation) => this.withWhatIsKnown(conversation));
      for (const conversation of conversations) this.known.set(conversation?.id, conversation);
      this.lastRead = { text, conversations };
    }
    return [...this.lastRead.conversations];
  }

  withWhatIsKnown(stored) {
    const known = this.known.get(stored?.id);
    return known && JSON.stringify(known) === JSON.stringify(stored) && !holdsDeleted(known, this.isDeleted) ? known : whole(stored, known, this.isDeleted);
  }

  know(conversation) {
    this.known.set(conversation.id, conversation);
    this.lastRead.text = null;
  }

  putRight() {
    const conversations = this.readAll();
    if (this.readStored().length && JSON.stringify(conversations) !== this.lastRead.text) this.writeAll(conversations);
    this.writeDeletions();
  }

  writeAll(conversations) {
    const newestFirst = [...conversations].sort((a, b) => b.updated - a.updated).slice(0, MAX_CONVERSATIONS);
    this.writeDroppingStepsWhenFull(newestFirst);
  }

  writeDroppingStepsWhenFull(newestFirst) {
    try {
      this.storage.setItem(CONVERSATIONS_KEY, JSON.stringify(newestFirst));
      this.lastStored = newestFirst;
    } catch (error) {
      const stepsKept = countSteps(newestFirst);
      if (stepsKept === 0 && !this.dropDeletions()) throw error;
      this.writeDroppingStepsWhenFull(withoutOldestSteps(newestFirst, Math.ceil(stepsKept / 2)));
    }
  }

  waitingMessage(id) {
    try {
      return JSON.parse(this.storage.getItem(WAITING_PREFIX + id));
    } catch {
      return null;
    }
  }

  waitingMessages(chat = null) {
    return waitingKeys(this.storage).map((key) => this.waitingMessage(key.slice(WAITING_PREFIX.length)))
      .filter((waiting) => waiting && (chat === null || waiting.chat === chat))
      .sort((a, b) => a.written - b.written || (a.id < b.id ? -1 : 1));
  }

  keepWaiting(waiting) {
    try {
      this.storage.setItem(WAITING_PREFIX + waiting.id, JSON.stringify(waiting));
    } catch (error) {
      const chats = this.list();
      const stepsKept = countSteps(chats);
      if (stepsKept === 0 && !this.dropDeletions()) throw error;
      this.writeDroppingStepsWhenFull(withoutOldestSteps(chats, Math.ceil(stepsKept / 2)));
      this.keepWaiting(waiting);
    }
  }

  dropWaiting(id) {
    this.storage.removeItem(WAITING_PREFIX + id);
  }

  dropHeldMessages() {
    const waiting = this.waitingMessages();
    let dropped = waiting.length;
    for (const { id } of waiting) this.dropWaiting(id);
    for (const conversation of this.readAll()) {
      const kept = conversation.messages.filter((message) => !message.delivery);
      const held = conversation.messages.length - kept.length;
      if (held === 0 && !conversation.pendingJobId) continue;
      dropped += held;
      this.markDeletedMessages(conversation.messages.filter(({ delivery }) => delivery));
      this.replace({ ...conversation, messages: kept.map(withoutJob), pendingJobId: null, pendingThinking: null });
      this.known.clear();
      this.lastRead.text = null;
    }
    return dropped;
  }

  list() {
    return this.readAll().sort((a, b) => b.updated - a.updated);
  }

  get(id) {
    return this.readAll().find((conversation) => conversation.id === id) ?? null;
  }

  create(model = NEW_CHAT_MODEL) {
    return { id: this.newId(), title: "New chat", model, messages: [], updated: this.now() };
  }

  save(conversation) {
    const saved = { ...merged(conversation, this.get(conversation.id), this.isDeleted), updated: this.now() };
    this.replace(saved);
    this.know(saved);
    return saved;
  }

  remember(conversation) {
    const kept = merged(conversation, this.get(conversation.id), this.isDeleted);
    this.know(kept);
    return kept;
  }

  replace(conversation) {
    this.writeAll([conversation, ...this.readAll().filter((existing) => existing.id !== conversation.id)]);
  }

  deleteHeld(conversation) {
    this.markDeletedMessages(conversation.messages.filter((message) => message.role === "user" && isHeld(message)));
    const saved = this.save(conversation);
    this.writeDeletions();
    return saved;
  }

  remove(id) {
    for (const waiting of this.waitingMessages(id)) this.dropWaiting(waiting.id);
    this.markDeleted([id]);
    this.writeAll(this.readAll());
    this.writeDeletions();
  }
}
