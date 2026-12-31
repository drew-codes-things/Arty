export const TITLE_LENGTH = 40;
export const HISTORY_MESSAGES = 14;
export const HISTORY_STEP = 8;
export const MAX_CONVERSATIONS = 100;
export const DEFAULT_MODEL = "Arty";
export const RETIRED_MAIN_MODEL = "assistant-core";
export const NEW_CHAT_MODEL = DEFAULT_MODEL;

export const CONVERSATIONS_KEY = "arty.conversations";
const ID_BYTES = 16;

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

export function historyToSend(messages) {
  const sendable = messages.filter((message) => !message.failed);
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
  }

  readAll() {
    try {
      const parsed = JSON.parse(this.storage.getItem(CONVERSATIONS_KEY) ?? "[]");
      return Array.isArray(parsed) ? parsed.map(withCurrentModelName) : [];
    } catch {
      return [];
    }
  }

  writeAll(conversations) {
    const newestFirst = [...conversations].sort((a, b) => b.updated - a.updated).slice(0, MAX_CONVERSATIONS);
    this.writeDroppingStepsWhenFull(newestFirst);
  }

  writeDroppingStepsWhenFull(newestFirst) {
    try {
      this.storage.setItem(CONVERSATIONS_KEY, JSON.stringify(newestFirst));
    } catch (error) {
      const stepsKept = countSteps(newestFirst);
      if (stepsKept === 0) throw error;
      this.writeDroppingStepsWhenFull(withoutOldestSteps(newestFirst, Math.ceil(stepsKept / 2)));
    }
  }

  dropHeldMessages() {
    let dropped = 0;
    for (const conversation of this.readAll()) {
      const kept = conversation.messages.filter((message) => !message.delivery);
      const held = conversation.messages.length - kept.length;
      if (held === 0 && !conversation.pendingJobId) continue;
      dropped += held;
      this.save({ ...conversation, messages: kept, pendingJobId: null, pendingThinking: null });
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
    const saved = { ...conversation, updated: this.now() };
    this.writeAll([saved, ...this.readAll().filter((existing) => existing.id !== saved.id)]);
    return saved;
  }

  remove(id) {
    this.writeAll(this.readAll().filter((conversation) => conversation.id !== id));
  }
}
