import { POLL_MS, SPOKEN_POLL_MS, timingFailure } from "./api.js";
import {
  COMPARE_STATES_RUNNING, branchChoices, branchCount, canFixTurn, compareMessages, contextLines, contextSummary, defaultPair, fixNote, fixedBranch, heardLine,
  heldLines, modelLine, receiptLines, sameContext, switchedBranch,
} from "./branches.js";
import { confidenceFor, shownTools } from "./confidence.js";
import { ConversationStore, historyToSend, newChatModel, randomId, titleFor } from "./conversations.js";
import { h, showToast, withBusy } from "./dom.js";
import { HeldWatcher } from "./heldwatch.js";
import { reasonForm } from "./ratingreason.js";
import { canRateReply, chatIdFor, heldLine, heldSummary, ratingRequest, undoFailure, undoneMessage, usesArtyBrain, waitNote } from "./live.js";
import { fileNameFromPath, mediaKind } from "./links.js";
import { LiveCamera } from "./livecamera.js";
import { renderMarkdown, speakableText } from "./markdown.js";
import { RETRY_NOTE, SENDING, UNSURE, WAITING, blocksSending, classifyFailure, deliveryLabel, dueForRetry, markSending, markSent, markUnsure, queueAfterFailure, recoverAfterRestart, replyNeverCame, retryWarning, expireIfStale, mayHaveBeenTaken, placeBeforeOpenMessage, AUTO_RETRY_LIMIT_MS } from "./outbox.js";
import { stampLabel } from "./messagestamp.js";
import { callBody } from "./nativecall.js";
import { PictureCards, pictureOf } from "./pictures.js";
import { allowCard, isCameraAction, phoneLink, photoQuestion, splitPhoneAction } from "./phone.js";
import { CANT_THINK_NOTE, REPLY_MODES, THINKING_NOT_USED_NOTE, nextReplyMode, shownReplyMode, thinkingAvailable, thinkingNotUsed, thinksFor } from "./replymode.js";
import { copyText, saveFile } from "./savefile.js";
import { loadPreferences, savePreferences } from "./settings.js";
import { SpokenReply } from "./spokenreply.js";
import { hasSteps, readTimeline, storedTimeline, thoughtLine } from "./steps.js";
import { StepSheet, chevron } from "./stepsheet.js";
import { SNOOZE_CHOICES, clearIfPast, isSnoozed, snoozeLabel, snoozeUntil } from "./snooze.js";
import { REMOTE_SECTION, chatStats, defaultModel, drawnTabs, modelLabel, persistedPick, pickerTab, pickerTabs, replyModelLabel, statusLine, timingLine, timingTurnId } from "./turnstatus.js";

const THINKING_TICK_MS = 1000;
const HELD_TICK_MS = 1000;
const MS_PER_SECOND = 1000;
const RUNNING_STEPS = "running";
const NOT_IN_HISTORY = 404;
const CANT_RATE_NOTE = "Arty can't keep a rating for this reply.";
const CHECK_IN_TITLE = "Check-in";
const SPEECH_LANGUAGE = "en-GB";
const MAX_COMPOSER_HEIGHT = 160;
const RING_WARN_PERCENT = 75;
const RING_FULL_PERCENT = 90;
const OTHER_CHAT_NOTE = "Arty is busy with a message from another chat.";
const COMPARE_UNAVAILABLE = "Comparing models isn't available right now.";
const SAME_CONTEXT_NOTE = "Both models got exactly the same context.";
const COMPARE_GIVE_UP_MS = 60 * 60 * 1000;
const STILL_ANSWERING = "Arty is still busy with your last message.";
const MICROPHONE_SHAPE = "M12 4a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V7a3 3 0 0 1 3-3zM6 11v1a6 6 0 0 0 12 0v-1M12 18v3";
const CALL_SHAPE = "M6 4h4l2 5-3 2a11 11 0 0 0 4 4l2-3 5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 4 6a2 2 0 0 1 2-2z";
const COMPARE_GAVE_UP = "No comparison result after an hour.";

const THIS_MACHINE = new Set(["localhost", "127.0.0.1", "[::1]"]);

const isOnline = () => globalThis.navigator?.onLine !== false || THIS_MACHINE.has(globalThis.location?.hostname);

const sendIcon = () => h("span", { "aria-hidden": "true" }, "↑");

export class ChatView {
  constructor({ api, native = null, storage, container, titleElement, onConversationsChanged }) {
    this.api = api;
    this.native = native;
    this.listening = false;
    this.draft = "";
    this.answerAloud = false;
    this.storage = storage;
    this.store = new ConversationStore(storage);
    this.titleElement = titleElement;
    this.onConversationsChanged = onConversationsChanged;
    this.pendingFiles = [];
    this.cameraAction = null;
    this.turn = null;
    this.models = [];
    this.tick = null;
    this.modelsLoaded = false;
    this.ratingBusy = new Set();
    this.ratingReason = null;
    this.heldRows = new Map();
    this.heldTick = null;
    this.held = new HeldWatcher({ api, onChange: (items) => this.renderHeld(items) });
    this.outboxTimer = null;
    this.snoozePanelOpen = false;
    this.fixing = null;
    this.compareListing = null;
    this.comparisons = new Map();
    this.pictures = new PictureCards({ api });
    this.results = new Map();
    this.stepSheet = new StepSheet({ shell: document.getElementById("shell") });
    this.openSteps = null;
    this.live = new LiveCamera({ api, onSaid: (text, chat) => this.keepLiveLine(text, chat) });
    this.buildLayout(container);
    globalThis.addEventListener?.("online", () => this.flushOutbox(true));
    native?.on("listening", (event) => this.hear(event));
  }

  buildLayout(container) {
    this.modelName = h("span", { class: "model-name" });
    this.modelButton = h("button", { type: "button", id: "model", class: "model-pill", "aria-haspopup": "listbox", "aria-expanded": "false",
      onclick: () => this.toggleModelPanel() }, this.modelName);
    this.modelTabs = h("div", { class: "model-tabs", role: "tablist" });
    this.modelChoices = h("div", { class: "model-choices" });
    this.modelPanel = h("div", { class: "model-panel", role: "dialog", "aria-label": "Models", hidden: true }, this.modelTabs, this.modelChoices);
    this.modelTab = null;
    this.messageList = h("div", { class: "messages", "aria-live": "polite" });
    this.fileInput = h("input", { type: "file", multiple: true, hidden: true, onchange: () => this.attach([...this.fileInput.files]) });
    this.cameraInput = h("input", { type: "file", accept: "image/*", capture: "environment", hidden: true,
      onchange: () => this.attachPhoto([...this.cameraInput.files]) });
    this.textInput = h("textarea", { rows: "1", placeholder: "Message Arty", "aria-label": "Message", oninput: () => this.resizeComposer() });
    this.sendButton = h("button", { type: "submit", class: "send", "aria-label": "Send" }, sendIcon());
    this.pendingList = h("div", { class: "pending" });
    const attachButton = h("button", { type: "button", class: "icon-button", "aria-label": "Attach files", onclick: () => this.fileInput.click() },
      h("span", { "aria-hidden": "true" }, "+"));
    this.replyModeSwitch = this.buildReplyModeSwitch();
    this.liveButton = h("button", { type: "button", class: "live-open", hidden: true, onclick: () => withBusy(this.liveButton, () => this.startLive()) }, h("span", {}, "Live"));
    const talkButtons = this.native ? [this.voiceButton("Talk to Arty", MICROPHONE_SHAPE, () => this.listen()),
      this.voiceButton("Call Arty", CALL_SHAPE, () => this.startCall())] : [];
    this.composer = h("form", { class: "composer" }, this.pendingList, h("div", { class: "composer-top" }, this.replyModeSwitch, this.liveButton), this.replyModeNote,
      h("div", { class: "composer-row" }, attachButton, this.textInput, talkButtons, this.sendButton), this.fileInput, this.cameraInput);
    this.composer.addEventListener("submit", (event) => {
      event.preventDefault();
      this.send();
    });
    this.statusBar = h("div", { class: "status-bar", "aria-label": "Chat status", hidden: true });
    this.waitNote = h("p", { class: "wait-note", role: "status", hidden: true });
    this.heldSummary = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
    this.heldList = h("div", { class: "held-list" });
    this.heldBar = h("div", { class: "held-bar", hidden: true }, this.heldSummary, this.heldList);
    this.snoozeRow = h("div", { class: "snooze-row" });
    this.branchRow = h("div", { class: "branch-row", hidden: true });
    this.deliveryStatus = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
    container.replaceChildren(h("div", { class: "model-row" }, h("label", { for: "model" }, "Model"), this.modelButton, this.modelPanel), this.snoozeRow, this.branchRow, this.deliveryStatus, this.messageList,
      this.waitNote, this.heldBar, this.composer, this.statusBar);
  }

  voiceButton(label, shape, onclick) {
    const made = h("button", { type: "button", class: "icon-button", "aria-label": label, onclick });
    made.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${shape}"/></svg>`;
    return made;
  }

  async listen() {
    if (this.busy && !this.listening) return showToast(STILL_ANSWERING);
    this.listening = !this.listening;
    if (this.listening) this.draft = this.textInput.value.trim();
    return this.tellNative({ kind: this.listening ? "listen" : "stopListening" });
  }

  async tellNative(message) {
    try {
      return await this.native.post(message);
    } catch (error) {
      if (message.kind === "listen") this.listening = false;
      return showToast(error.message);
    }
  }

  hear({ state, text }) {
    const heard = state === "error" ? "" : text;
    this.textInput.value = [this.draft, heard].filter(Boolean).join(" ");
    this.resizeComposer();
    if (state === "partial") return undefined;
    this.listening = false;
    if (state === "error") return showToast(text);
    if (heard) this.send(true);
    return undefined;
  }

  addText(text) {
    this.textInput.value = [this.textInput.value.trim(), text].filter(Boolean).join("\n");
    this.resizeComposer();
  }

  async startCall() {
    if (this.busy) return showToast(STILL_ANSWERING);
    const blocked = blocksSending(this.current.messages);
    if (blocked) return showToast(blocked);
    this.live.stop();
    this.current = this.store.save(this.current);
    const body = callBody(this.api, historyToSend(this.current.messages), this.current.model, chatIdFor(this.current.id),
      confidenceFor(loadPreferences(this.storage)));
    return this.tellNative({ kind: "startCall", chat: this.current.id, body });
  }

  keepCallTurn({ chat, said, answer, failed = false, time }) {
    const stored = this.store.get(chat);
    if (!stored) return;
    const { text, action } = splitPhoneAction(answer);
    const turn = [{ role: "user", content: said, sent: time }, { role: "assistant", content: text, failed, phone: action, sent: time }];
    const saved = this.store.save({ ...stored, title: stored.messages.length ? stored.title : titleFor(said),
      messages: stored.messages.toSpliced(placeBeforeOpenMessage(stored), 0, ...turn) });
    if (this.current.id === chat) this.current = saved;
    this.onConversationsChanged();
    this.render();
  }

  waitingJob() {
    const waiting = this.store.list().find((conversation) => conversation.pendingJobId);
    if (!waiting || isSnoozed(waiting, Date.now())) return null;
    return { id: waiting.pendingJobId, title: waiting.title };
  }

  buildReplyModeSwitch() {
    this.replyModeButtons = Object.entries(REPLY_MODES).map(([mode, { label, description }]) => [mode, h("button", {
      type: "button", class: "reply-option", role: "radio", "aria-label": description, title: description,
      onclick: () => this.chooseReplyMode(mode),
    }, h("span", {}, label))]);
    const group = h("div", { class: "reply-mode", role: "radiogroup", "aria-label": "Reply mode", onkeydown: (event) => this.moveReplyMode(event) },
      this.replyModeButtons.map(([, button]) => button));
    this.replyModeNote = h("p", { class: "reply-mode-note", role: "status", "aria-live": "polite", hidden: true }, CANT_THINK_NOTE);
    this.showReplyMode(loadPreferences(this.storage).replyMode);
    return group;
  }

  canThink() {
    return thinkingAvailable(this.models, this.current?.model);
  }

  chooseReplyMode(mode) {
    if (!this.canThink()) return;
    this.showReplyMode(savePreferences(this.storage, { replyMode: mode }).replyMode);
  }

  moveReplyMode(event) {
    if (!this.canThink()) return;
    const next = nextReplyMode(loadPreferences(this.storage).replyMode, event.key);
    if (!next) return;
    event.preventDefault();
    this.chooseReplyMode(next);
    this.replyModeButtons.find(([mode]) => mode === next)[1].focus();
  }

  showReplyMode(stored) {
    const available = this.canThink();
    const chosen = shownReplyMode(stored, available);
    for (const [mode, button] of this.replyModeButtons) {
      const blocked = !available && REPLY_MODES[mode].thinking;
      button.setAttribute("aria-checked", String(mode === chosen));
      button.setAttribute("tabindex", mode === chosen ? "0" : "-1");
      button.setAttribute("aria-disabled", String(blocked));
      button.className = `reply-option${mode === chosen ? " chosen" : ""}${blocked ? " unavailable" : ""}`;
    }
    this.replyModeNote.hidden = available;
  }

  start() {
    const { lastChat } = loadPreferences(this.storage);
    this.recoverInterruptedSends();
    const last = lastChat && this.store.get(lastChat);
    this.current = (last && this.awake(last)) || this.store.create(newChatModel(loadPreferences(this.storage)));
    this.render();
    this.loadModels();
    this.resumePendingTurn();
    this.flushOutbox(true);
  }

  recoverInterruptedSends() {
    for (const conversation of this.store.list()) {
      const last = conversation.messages.at(-1);
      if (!last || recoverAfterRestart(last) === last) continue;
      this.store.save({ ...conversation, messages: [...conversation.messages.slice(0, -1), recoverAfterRestart(last)], pendingJobId: null, pendingThinking: null });
    }
  }

  awake(conversation) {
    const cleared = clearIfPast(conversation, Date.now());
    return cleared === conversation ? conversation : this.store.save(cleared);
  }

  async loadModels() {
    try {
      this.models = await this.api.models();
      this.modelsLoaded = true;
    } catch (error) {
      showToast(`Couldn't load the models: ${error.message}`);
    }
    this.loadCompareListing();
    this.offerLive();
    this.render();
  }

  async offerLive() {
    const view = this.live.devices ? await this.live.view().catch(() => null) : null;
    this.liveButton.hidden = view?.enabled !== true;
  }

  async startLive() {
    this.current = this.store.save(this.current);
    await this.live.ask(chatIdFor(this.current.id));
  }

  keepLiveLine(text, chat) {
    const stored = this.store.get(chat);
    if (!stored) return;
    const kept = this.store.save({ ...stored, messages: [...stored.messages, { role: "assistant", content: text, sent: Date.now(), noRating: true }] });
    if (this.current.id !== chat) return;
    this.current = kept;
    this.render();
  }

  async loadCompareListing() {
    try {
      this.compareListing = await this.api.compareModels();
    } catch (error) {
      this.compareListing = { available: false, reason: error.message, models: [] };
    }
  }

  renderModels() {
    this.showReplyMode(loadPreferences(this.storage).replyMode);
    if (!this.current.messages.length && this.models.length && !this.models.some((model) => model.id === this.current.model)) {
      this.current = { ...this.current, model: defaultModel(this.models) };
    }
    this.showReplyMode(loadPreferences(this.storage).replyMode);
    this.modelName.textContent = this.currentModelName();
    const { tabs, remote } = pickerTabs(this.models);
    const shown = this.modelTab ?? pickerTab(this.models, this.current.model);
    this.modelTabs.replaceChildren(...drawnTabs(this.models).map((tab) => h("button", {
      type: "button", role: "tab", class: "model-tab", "aria-selected": String(tab.index === shown),
      onclick: () => this.showModelTab(tab.index),
    }, tab.name)));
    const choices = tabs[shown].models.map((model) => this.modelChoice(model));
    if (!choices.length) choices.push(h("p", { class: "model-empty" }, this.models.length ? "No models here for this key." : "Arty's models can't be listed right now."));
    const remoteSection = remote.length ? [h("p", { class: "model-section" }, REMOTE_SECTION), ...remote.map((model) => this.modelChoice(model))] : [];
    this.modelChoices.replaceChildren(h("div", { role: "listbox", "aria-label": tabs[shown].name }, ...choices, ...remoteSection));
  }

  currentModelName() {
    const known = this.models.some((model) => model.id === this.current.model);
    const label = modelLabel(this.models, this.current.model);
    return `${label}${known || !this.models.length ? "" : " (not available)"}`;
  }

  modelChoice(model) {
    const chosen = model.id === this.current.model;
    return h("button", { type: "button", role: "option", class: "model-choice", "aria-selected": String(chosen), title: model.description || null,
      onclick: () => { this.chooseModel(model.id); this.toggleModelPanel(false); } },
    h("span", { class: "model-choice-name" }, model.name),
    model.description ? h("span", { class: "model-choice-detail" }, model.description) : null);
  }

  showModelTab(index) {
    this.modelTab = index;
    this.renderModels();
  }

  toggleModelPanel(open = this.modelPanel.hidden) {
    this.modelPanel.hidden = !open;
    this.modelButton.setAttribute("aria-expanded", String(open));
    this.modelTab = null;
    if (open) this.renderModels();
  }

  chooseModel(model) {
    savePreferences(this.storage, { modelChoice: model });
    this.current = { ...this.current, model };
    if (this.current.messages.length) this.current = this.store.save(this.current);
    this.renderModels();
  }

  conversations() {
    return this.store.list();
  }

  open(id) {
    const stored = this.store.get(id);
    if (!stored) return;
    this.current = this.awake(stored);
    this.snoozePanelOpen = false;
    savePreferences(this.storage, { lastChat: id });
    this.render();
    if (!this.modelsLoaded) this.loadModels();
  }

  newChat() {
    this.current = this.store.create(newChatModel(loadPreferences(this.storage)));
    this.render();
  }

  openStarted({ chat_id: id, opening }) {
    const made = this.store.create(newChatModel(loadPreferences(this.storage)));
    this.current = this.store.save({ ...made, id, title: CHECK_IN_TITLE, messages: [{ role: "assistant", content: opening, sent: Date.now(), noRating: true }] });
    savePreferences(this.storage, { lastChat: id });
    this.onConversationsChanged();
    this.render();
  }

  remove(id) {
    this.store.remove(id);
    this.pictures.forget();
    for (const key of this.results.keys()) if (key.startsWith(`${id}:`)) this.results.delete(key);
    if (this.current.id === id) this.newChat();
    this.onConversationsChanged();
  }

  get busy() {
    return this.turn !== null || this.pendingFiles.some((file) => file.uploading);
  }

  attach(files) {
    this.fileInput.value = "";
    for (const file of files) {
      const pending = { key: randomId(), name: file.name, uploading: true };
      this.pendingFiles.push(pending);
      this.api.upload(file)
        .then((attachment) => Object.assign(pending, { attachment, uploading: false }))
        .catch((error) => Object.assign(pending, { error: error.message, uploading: false }))
        .finally(() => this.renderPending());
    }
    this.renderPending();
  }

  attachPhoto(files) {
    const action = this.cameraAction;
    this.cameraInput.value = "";
    this.cameraAction = null;
    if (files.length === 0) return;
    this.attach(files);
    this.textInput.value = photoQuestion(action, this.textInput.value);
    this.resizeComposer();
  }

  renderPending() {
    this.pendingList.replaceChildren(...this.pendingFiles.map((file) => h("span", { class: `chip${file.error ? " error" : ""}` },
      file.uploading ? `Uploading ${file.name}...` : file.error ? `${file.name}: ${file.error}` : file.name,
      h("button", { type: "button", "aria-label": `Remove ${file.name}`, onclick: () => this.dropPending(file.key) }, "×"))));
    this.sendButton.disabled = this.busy;
  }

  dropPending(key) {
    this.pendingFiles = this.pendingFiles.filter((file) => file.key !== key);
    this.renderPending();
  }

  resizeComposer() {
    this.textInput.style.height = "auto";
    this.textInput.style.height = `${Math.min(this.textInput.scrollHeight, MAX_COMPOSER_HEIGHT)}px`;
  }

  send(spoken = false) {
    const text = this.textInput.value.trim();
    const attachments = this.pendingFiles.map((file) => file.attachment).filter(Boolean);
    if (this.busy || (!text && attachments.length === 0)) return;
    const blocked = blocksSending(this.current.messages);
    if (blocked) return showToast(blocked);
    this.answerAloud = spoken;
    this.unlockSpeech();
    const title = this.current.messages.length ? this.current.title : titleFor(text, attachments);
    this.current = this.store.save({
      ...this.current, title,
      messages: [...this.current.messages, markSending({ role: "user", content: text, attachments, sent: Date.now(), turnId: randomId() })],
    });
    savePreferences(this.storage, { lastChat: this.current.id });
    this.textInput.value = "";
    this.resizeComposer();
    this.pendingFiles = [];
    this.renderPending();
    this.onConversationsChanged();
    this.startTurn(this.current);
    return undefined;
  }

  retry() {
    const messages = [...this.current.messages];
    if (messages.at(-1)?.failed) messages.pop();
    if (messages.at(-1)?.role === "user") messages[messages.length - 1] = { ...messages.at(-1), turnId: randomId() };
    this.current = this.store.save({ ...this.current, messages });
    this.startTurn(this.current);
  }

  async startTurn(conversation) {
    this.beginTurn(conversation.id);
    const asked = conversation.messages.at(-1);
    let jobId;
    try {
      if (!isOnline()) throw Object.assign(new Error("You're offline."), { status: 0, neverSent: true });
      const preferences = loadPreferences(this.storage);
      const thinks = thinksFor(shownReplyMode(preferences.replyMode, thinkingAvailable(this.models, conversation.model)));
      if (this.turn) this.turn.askedThinking = thinks;
      jobId = await this.api.startChat(historyToSend(conversation.messages), conversation.model, chatIdFor(conversation.id),
        thinks, confidenceFor(preferences), asked?.turnId, asked?.fix ?? null, this.isAloud());
    } catch (error) {
      this.failStart(conversation.id, error);
      return;
    }
    this.acknowledge(conversation.id, jobId, this.turn?.askedThinking);
    try {
      await this.awaitReply(conversation.id, jobId);
    } catch (error) {
      this.finishTurn(conversation.id, { role: "assistant", content: error.message, failed: true });
    }
  }

  acknowledge(conversationId, jobId, thinks) {
    const stored = this.store.get(conversationId);
    if (!stored) return;
    const messages = stored.messages.map((message, index) => (index === stored.messages.length - 1 && message.role === "user" ? markSent(message) : message));
    const saved = this.store.save({ ...stored, messages, pendingJobId: jobId, pendingThinking: thinks });
    if (this.current.id === conversationId) this.current = saved;
  }

  failStart(conversationId, error) {
    const kind = classifyFailure(error, Date.now() - (this.store.get(conversationId)?.messages.at(-1)?.sent ?? Date.now()));
    const asked = this.store.get(conversationId)?.messages.at(-1);
    if (!kind || asked?.role !== "user") {
      this.finishTurn(conversationId, { role: "assistant", content: error.message, failed: true });
      return;
    }
    this.holdLastMessage(conversationId, (message) => (kind === WAITING ? queueAfterFailure(message, Date.now(), mayHaveBeenTaken(error)) : markUnsure(message)));
  }

  holdLastMessage(conversationId, change) {
    this.endTurn();
    const stored = this.store.get(conversationId);
    if (stored) {
      const last = stored.messages.length - 1;
      const saved = this.store.save({ ...stored, pendingJobId: null, pendingThinking: null, messages: stored.messages.map((message, index) => (index === last ? change(message) : message)) });
      if (this.current.id === conversationId) this.current = saved;
    }
    this.onConversationsChanged();
    this.render();
    this.scheduleOutbox();
  }

  endTurn() {
    clearInterval(this.tick);
    this.turn = null;
    this.hideWait();
    this.held.setTurnActive(false);
  }

  scheduleOutbox() {
    clearTimeout(this.outboxTimer);
    this.outboxTimer = null;
    const waiting = this.store.list().map((conversation) => conversation.messages.at(-1)).filter((message) => message?.delivery === WAITING);
    if (waiting.length === 0) return;
    const next = (message) => Math.min(message.retryAt ?? 0, message.risky === true ? message.sent + AUTO_RETRY_LIMIT_MS : Infinity);
    const soonest = Math.min(...waiting.map(next));
    this.outboxTimer = setTimeout(() => this.flushOutbox(false), Math.max(soonest - Date.now(), 0));
  }

  expireStale() {
    const now = Date.now();
    for (const conversation of this.store.list()) {
      const last = conversation.messages.at(-1);
      const expired = last && expireIfStale(last, now);
      if (!expired || expired === last) continue;
      const saved = this.store.save({ ...conversation, messages: [...conversation.messages.slice(0, -1), expired] });
      if (this.current.id === saved.id) {
        this.current = saved;
        this.render();
      }
    }
  }

  flushOutbox(ignoreWait) {
    this.expireStale();
    if (this.turn || !isOnline()) return;
    const now = Date.now();
    const due = this.store.list().find((conversation) => {
      const last = conversation.messages.at(-1);
      return last && (ignoreWait ? last.delivery === WAITING : dueForRetry(last, now, true));
    });
    if (!due) return this.scheduleOutbox();
    this.sendHeld(due.id);
    return undefined;
  }

  sendHeld(conversationId) {
    const stored = this.store.get(conversationId);
    if (!stored || this.turn) return;
    const messages = stored.messages.map((message, index) => (index === stored.messages.length - 1 ? markSending(message) : message));
    const saved = this.store.save({ ...stored, messages });
    if (this.current.id === conversationId) this.current = saved;
    this.startTurn(saved);
  }

  retryHeld() {
    const held = this.current.messages.at(-1);
    const warning = held?.delivery === UNSURE ? retryWarning(held.sent, Date.now()) : "";
    if (warning) showToast(warning);
    this.sendHeld(this.current.id);
  }

  deleteHeld() {
    const messages = this.current.messages.filter((message) => message.delivery !== WAITING && message.delivery !== UNSURE);
    this.current = this.store.save({ ...this.current, messages });
    this.onConversationsChanged();
    this.render();
    this.scheduleOutbox();
  }

  beginTurn(conversationId) {
    let isFirst = true;
    const spoken = new SpokenReply((words) => {
      this.speak(words, !isFirst);
      isFirst = false;
    });
    this.turn = { conversationId, partial: "", pick: null, timeline: null, spoken, started: Date.now() };
    clearInterval(this.tick);
    this.tick = setInterval(() => this.updateElapsed(), THINKING_TICK_MS);
    this.render();
    this.held.setTurnActive(true);
  }

  noteWait(conversationId, wait) {
    if (!this.turn) return;
    this.showWait(usesArtyBrain(this.store.get(conversationId)?.model) ? wait : null);
  }

  showWait(wait) {
    this.showWaitNote(waitNote(wait));
  }

  showWaitNote(note) {
    this.waitNote.textContent = note;
    this.waitNote.hidden = note === "";
  }

  hideWait() {
    this.showWait(null);
  }

  renderHeld(items) {
    this.heldBar.hidden = items.length === 0;
    const current = new Set(items.map((item) => item.id));
    for (const [id, row] of this.heldRows) {
      if (current.has(id)) continue;
      row.element.remove();
      this.heldRows.delete(id);
    }
    for (const item of items) {
      if (!this.heldRows.has(item.id)) this.addHeldRow(item);
      this.heldRows.get(item.id).item = item;
    }
    const summary = heldSummary(items);
    if (this.heldSummary.textContent !== summary) this.heldSummary.textContent = summary;
    this.updateHeldText();
    if (items.length && !this.heldTick) this.heldTick = setInterval(() => this.updateHeldText(), HELD_TICK_MS);
    if (!items.length) {
      clearInterval(this.heldTick);
      this.heldTick = null;
    }
  }

  addHeldRow(item) {
    const text = h("span", { class: "held-text" });
    const button = h("button", { type: "button", class: "button small", "aria-label": `Undo: ${item.summary || item.tool}`,
      onclick: () => this.undoHeld(this.heldRows.get(item.id).item, button) }, "Undo");
    const element = h("div", { class: "held-item" }, text, button);
    this.heldList.append(element);
    this.heldRows.set(item.id, { element, text, item });
  }

  updateHeldText() {
    const now = performance.now();
    for (const row of this.heldRows.values()) {
      const line = heldLine(row.item, (now - (row.item.receivedAt ?? now)) / MS_PER_SECOND);
      if (row.text.textContent !== line) row.text.textContent = line;
    }
  }

  async undoHeld(item, button) {
    button.disabled = true;
    try {
      await this.api.undoHeld(item.id);
      showToast(undoneMessage(item.kind));
    } catch (error) {
      showToast(undoFailure(error));
    }
    button.disabled = false;
    this.held.refresh();
  }

  async awaitReply(conversationId, jobId) {
    const result = await this.api.waitForAnswer(jobId, {
      pollMs: this.isAloud() ? SPOKEN_POLL_MS : POLL_MS,
      onSpoken: (job) => { if (this.isAloud() && this.store.get(conversationId)) this.turn.spoken.follow(job); },
      onPartial: (partial) => {
        this.turn.partial = partial;
        if (this.current.id === conversationId) this.render();
      },
      onWait: (wait) => this.noteWait(conversationId, wait),
      onAway: (reason) => { if (this.turn) this.showWaitNote(reason); },
      onSteps: (timeline) => this.noteSteps(conversationId, timeline),
      onPick: (pick) => {
        if (this.turn.pick?.model === pick.model && this.turn.pick?.role === pick.role) return;
        this.turn.pick = pick;
        if (this.current.id === conversationId) this.render();
      },
    });
    if (replyNeverCame(result)) {
      this.holdLastMessage(conversationId, markUnsure);
      return;
    }
    const { timeline, ...arty } = result.arty ?? {};
    const steps = storedTimeline(timeline);
    const { text, action } = result.failed ? { text: result.text, action: null } : splitPhoneAction(result.text);
    this.finishTurn(conversationId, {
      role: "assistant", content: text, ...(!result.failed && result.text !== text ? { rawContent: result.text } : {}), failed: result.failed, tools: result.toolsUsed ?? [], phone: action, ...(result.arty ? { arty } : {}), ...(steps ? { timeline: steps } : {}),
      ...(thinkingNotUsed(result.arty, this.turn?.askedThinking) ? { thinkingNotUsed: true } : {}),
    }, result);
  }

  noteSteps(conversationId, timeline) {
    const read = readTimeline(timeline);
    if (!read || !this.turn) return;
    const isFirst = hasSteps(read) && !hasSteps(this.turn.timeline);
    this.turn.timeline = read;
    this.turn.started = Math.min(this.turn.started, Date.now() - read.ms);
    if (isFirst && this.current.id === conversationId) this.render();
    if (this.openSteps === RUNNING_STEPS) this.stepSheet.update(read, true);
  }

  stepsLine(steps, words) {
    return h("button", { type: "button", class: "steps-line", "aria-haspopup": "dialog", dataset: { steps }, onclick: () => this.showSteps(steps) },
      words, h("span", { class: "visually-hidden" }, ". Show the steps"), chevron());
  }

  stepsButton(steps) {
    return this.messageList.querySelector(`.steps-line[data-steps="${steps}"]`);
  }

  showSteps(steps) {
    const isRunning = steps === RUNNING_STEPS;
    const timeline = isRunning ? this.turn?.timeline : this.current.messages[steps]?.timeline;
    if (!timeline) return;
    this.openSteps = steps;
    this.stepSheet.open(timeline, isRunning, () => this.stepsButton(this.openSteps));
  }

  settleOpenSteps(conversation) {
    if (this.openSteps !== RUNNING_STEPS || !this.stepSheet.isOpen) return;
    const index = conversation.messages.length - 1;
    const { timeline } = conversation.messages[index];
    if (!timeline) return this.stepSheet.close();
    this.openSteps = index;
    this.stepSheet.update(timeline, false);
  }

  resumePendingTurn() {
    const waiting = this.store.list().find((conversation) => conversation.pendingJobId);
    if (!waiting || this.turn) return;
    this.beginTurn(waiting.id);
    if (this.turn) this.turn.askedThinking = waiting.pendingThinking === true;
    this.awaitReply(waiting.id, waiting.pendingJobId);
  }

  isAloud() {
    return this.answerAloud || loadPreferences(this.storage).readAloud;
  }

  finishTurn(conversationId, reply, { speech = "", results = [] } = {}) {
    const spoken = this.turn?.spoken;
    this.endTurn();
    const stored = this.store.get(conversationId);
    if (!stored) return this.render();
    const switched = persistedPick(reply.arty);
    if (switched) savePreferences(this.storage, { modelChoice: switched });
    const asked = stored.messages.map((message, index) => (index === stored.messages.length - 1 && message.delivery === SENDING ? markSent(message) : message));
    const kept = { ...reply, sent: Date.now() };
    if (results.length) this.results.set(this.resultsKey(conversationId, kept), results);
    const updated = this.store.save({
      ...stored, ...(switched ? { model: switched } : {}), messages: [...asked, kept], pendingJobId: null, pendingThinking: null,
    });
    if (this.current.id === conversationId) this.current = updated;
    this.onConversationsChanged();
    this.render();
    if (this.current.id === conversationId) this.settleOpenSteps(updated);
    this.flushOutbox(false);
    const isAloud = this.isAloud();
    this.answerAloud = false;
    if (!reply.failed && isAloud) spoken?.finish(speech, reply.content);
  }

  resultsKey(conversationId, message) {
    return `${conversationId}:${message.sent}`;
  }

  resultsElement(message) {
    const results = this.results.get(this.resultsKey(this.current.id, message)) ?? [];
    return results.map(({ title, text }) => h("details", { class: "message-results" }, h("summary", {}, title), h("pre", {}, text)));
  }

  updateElapsed() {
    const label = this.messageList.querySelector(".thinking .elapsed");
    if (label && this.turn) label.textContent = `Thinking... ${Math.round((Date.now() - this.turn.started) / 1000)}s`;
  }

  render() {
    this.live.keepTo(chatIdFor(this.current.id));
    this.titleElement.textContent = this.current.messages.length ? this.current.title : "Arty";
    this.renderModels();
    this.renderSnooze();
    this.renderBranches();
    this.renderDeliveryStatus();
    const showingTurn = this.turn?.conversationId === this.current.id;
    const items = this.current.messages.map((message, index) => this.messageElement(message, index === this.current.messages.length - 1, index));
    if (showingTurn) items.push(this.thinkingElement());
    if (items.length === 0) items.push(this.emptyState());
    const focusedSteps = document.activeElement?.dataset?.steps;
    const typing = this.ratingReason?.form.contains(document.activeElement) ? document.activeElement : null;
    this.messageList.replaceChildren(...items);
    typing?.focus();
    if (focusedSteps !== undefined) this.stepsButton(focusedSteps)?.focus();
    this.sendButton.disabled = this.busy;
    this.renderStatus();
    this.updateElapsed();
    requestAnimationFrame(() => { this.messageList.scrollTop = this.messageList.scrollHeight; });
  }

  renderStatus() {
    const stats = chatStats(this.current.messages);
    if (stats.turns === 0) {
      this.statusBar.hidden = true;
      return;
    }
    const parts = statusLine(stats).map((line, index) => h("span", { class: index ? "status-part secondary" : "status-part" }, line));
    if (Number.isInteger(stats.contextUsed)) parts.push(this.contextRing(stats.contextUsed));
    this.statusBar.replaceChildren(...parts);
    this.statusBar.hidden = false;
  }

  contextRing(percent) {
    const level = percent >= RING_FULL_PERCENT ? " full" : percent >= RING_WARN_PERCENT ? " warn" : "";
    const ring = h("span", { class: `ring${level}`, "aria-hidden": "true" });
    ring.style.setProperty("--used", String(percent));
    return h("span", { class: "context-ring", title: `Context window ${percent}% full`, "aria-label": `Context window ${percent}% full` },
      ring, h("span", {}, `${percent}%`));
  }

  emptyState() {
    return h("div", { class: "empty" }, h("img", { src: "icons/icon-180.png", alt: "" }),
      h("p", {}, "Ask Arty anything. Tap the microphone on the keyboard to talk instead of typing."));
  }

  thinkingElement() {
    const partial = h("div", { class: "bubble" });
    partial.innerHTML = renderMarkdown(splitPhoneAction(this.turn.partial).text);
    const elapsed = h("span", { class: "elapsed" }, "Thinking...");
    const pickLabel = replyModelLabel(this.turn.pick, this.models);
    return h("div", { class: "thinking" },
      h("span", { class: "dots", "aria-hidden": "true" }, h("i"), h("i"), h("i")),
      hasSteps(this.turn.timeline) ? this.stepsLine(RUNNING_STEPS, elapsed) : elapsed,
      pickLabel ? h("span", { class: "message-model" }, pickLabel) : null,
      this.turn.partial ? partial : null);
  }

  messageElement(message, isLast, index) {
    if (message.role === "user") return this.userMessageElement(message, index);
    const bubble = h("div", { class: "bubble" });
    bubble.innerHTML = renderMarkdown(message.content);
    this.hydrateFiles(bubble);
    const actions = [
      h("button", { type: "button", class: "link-button", onclick: () => this.speak(message.content) }, "Read aloud"),
      h("button", { type: "button", class: "link-button", onclick: () => this.copy(message.content) }, "Copy"),
    ];
    if (canRateReply(message, this.current.model, this.models, this.modelsLoaded)) actions.push(...this.ratingButtons(message, index));
    const turnId = message.failed ? "" : timingTurnId(this.current.messages, index);
    if (turnId) actions.push(h("button", { type: "button", class: "link-button", onclick: () => this.showTiming(index, turnId) }, "Timing"));
    if (message.failed && isLast && !this.turn) actions.push(h("button", { type: "button", class: "link-button accent", onclick: () => this.retry() }, "Retry"));
    const modelLabel = replyModelLabel(message.arty, this.models);
    return h("div", { class: `message assistant${message.failed ? " failed" : ""}` },
      modelLabel ? h("div", { class: "message-model" }, modelLabel) : null,
      hasSteps(message.timeline) ? this.stepsLine(index, thoughtLine(message.timeline)) : null,
      bubble,
      message.thinkingNotUsed ? h("p", { class: "notice" }, THINKING_NOT_USED_NOTE) : null,
      fixNote(message.arty) ? h("p", { class: "notice" }, fixNote(message.arty)) : null,
      receiptLines(message.arty).length ? h("div", { class: "receipts" }, h("p", { class: "notice" }, "Kept from the original branch:"),
        receiptLines(message.arty).map((line) => h("span", { class: "chip" }, line))) : null,
      this.resultsElement(message),
      message.phone ? this.phoneActionElement(message.phone) : null,
      pictureOf(message.arty) ? this.pictures.card(pictureOf(message.arty)) : null,
      message.tools?.includes("later_queued") ? h("p", { class: "notice" }, "Saved to answer later. Find it under More > Answer later.") : null,
      shownTools(message.tools).length ? h("div", { class: "message-tools" }, shownTools(message.tools).map((tool) => h("span", { class: "chip" }, tool))) : null,
      message.timing ? h("p", { class: "notice" }, message.timing) : null,
      h("div", { class: "message-actions" }, actions, h("span", { class: "message-time" }, stampLabel(message.sent))),
      this.ratingReason?.key === this.ratingKey(index) ? this.ratingReason.form : null);
  }

  userMessageElement(message, index) {
    const heard = heardLine(message);
    return h("div", { class: "message user" },
      this.fixing === index ? this.fixEditor(message, index) : (message.content ? h("div", { class: "bubble" }, message.content) : null),
      heard ? h("p", { class: "heard-as" }, heard) : null,
      message.attachments?.length ? h("div", { class: "attachment-list" }, message.attachments.map((file) => h("span", { class: "chip" }, file.name))) : null,
      this.deliveryElement(message),
      this.fixing === index ? null : this.turnActions(message, index),
      message.fix ? this.compareElement(index) : null);
  }

  turnActions(message, index) {
    const actions = [];
    if (canFixTurn(this.current, index)) {
      actions.push(h("button", { type: "button", class: "link-button", disabled: this.turn !== null, onclick: () => this.startFix(index) }, "Fix and retry"));
    }
    if (message.fix) actions.push(h("button", { type: "button", class: "link-button", onclick: () => this.openCompare(index) }, "Compare from here"));
    return actions.length ? h("div", { class: "message-actions" }, actions) : null;
  }

  fixEditor(message, index) {
    const words = h("textarea", { class: "fix-text", rows: "2", "aria-label": "Corrected message" });
    words.value = message.content;
    return h("div", { class: "fix-editor" }, words, h("div", { class: "message-actions" },
      h("button", { type: "button", class: "link-button accent", onclick: () => this.fixTurn(index, words.value) }, "Send fix"),
      h("button", { type: "button", class: "link-button", onclick: () => this.cancelFix() }, "Cancel")));
  }

  startFix(index) {
    if (this.turn) return;
    this.fixing = index;
    this.render();
  }

  cancelFix() {
    this.fixing = null;
    this.render();
  }

  fixTurn(index, corrected) {
    if (this.busy) return undefined;
    try {
      this.current = this.store.save(fixedBranch(this.current, index, corrected, { newId: randomId }));
    } catch (error) {
      return showToast(error.message);
    }
    this.fixing = null;
    savePreferences(this.storage, { lastChat: this.current.id });
    this.onConversationsChanged();
    this.startTurn(this.current);
    return undefined;
  }

  renderBranches() {
    if (branchCount(this.current) < 2) {
      this.branchRow.hidden = true;
      this.branchRow.replaceChildren();
      return;
    }
    const locked = this.turn?.conversationId === this.current.id;
    const choices = branchChoices(this.current).map((branch) => h("button", {
      type: "button", class: `link-button${branch.active ? " accent" : ""}`, "aria-pressed": String(branch.active), disabled: locked || branch.active,
      "aria-label": `Branch ${branch.label}`, onclick: () => this.switchBranch(branch.id),
    }, branch.label));
    this.branchRow.replaceChildren(h("span", { class: "branch-label" }, "Branches"), ...choices);
    this.branchRow.hidden = false;
  }

  switchBranch(branchId) {
    if (this.turn?.conversationId === this.current.id) return;
    this.fixing = null;
    this.current = this.store.save(switchedBranch(this.current, branchId));
    this.render();
  }

  compareKey(index) {
    return `${this.current.id}:${this.current.branchId}:${index}`;
  }

  openCompare(index) {
    const listing = this.compareListing;
    if (!listing?.available) return showToast(listing?.reason || COMPARE_UNAVAILABLE);
    const key = this.compareKey(index);
    if (!this.comparisons.has(key)) this.comparisons.set(key, { open: true, models: defaultPair(listing), report: null, error: "" });
    else this.comparisons.get(key).open = !this.comparisons.get(key).open;
    this.render();
    return undefined;
  }

  compareElement(index) {
    const state = this.comparisons.get(this.compareKey(index));
    if (!state?.open) return null;
    const pickers = [0, 1].map((slot) => {
      const select = h("select", { "aria-label": `Model ${slot + 1}`, onchange: () => { state.models[slot] = select.value; } },
        (this.compareListing?.models ?? []).map((model) => h("option", { value: model.model }, modelLine(model))));
      select.value = state.models[slot] ?? "";
      return select;
    });
    const running = state.starting || COMPARE_STATES_RUNNING.has(state.report?.state);
    return h("div", { class: "compare-panel" }, h("div", { class: "compare-pickers" }, pickers,
      h("button", { type: "button", class: "link-button accent", disabled: running, onclick: () => this.compareFrom(index) }, running ? "Comparing..." : "Compare")),
    state.error ? h("p", { class: "error-text" }, state.error) : null,
    state.report ? this.compareReportElement(state.report) : null);
  }

  compareReportElement(report) {
    if (report.state === "waiting") return h("p", { class: "notice" }, `Waiting for the GPU: ${report.waiting_for ?? "it is busy"}.`);
    if (report.state === "failed") return h("p", { class: "error-text" }, report.error || "The comparison didn't finish.");
    const results = (report.results ?? []).map((result) => {
      const answer = h("div", { class: "bubble" });
      answer.innerHTML = renderMarkdown(result.answer || result.error || "");
      return h("div", { class: "compare-result" }, h("p", { class: "message-model" }, modelLine(result)), answer,
        heldLines(result).map((line) => h("span", { class: "chip" }, line)));
    });
    const context = h("details", { class: "compare-context" }, h("summary", {}, contextSummary(report.context)),
      contextLines(report.context).map((line) => h("p", { class: "context-line" }, line)));
    return h("div", { class: "compare-results" }, results, sameContext(report) ? h("p", { class: "notice" }, SAME_CONTEXT_NOTE) : null, context);
  }

  async compareFrom(index, sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))) {
    const state = this.comparisons.get(this.compareKey(index));
    if (!state || state.starting || COMPARE_STATES_RUNNING.has(state.report?.state)) return;
    state.starting = true;
    state.error = "";
    try {
      const started = await this.api.startCompare(compareMessages(this.current.messages, index), state.models, chatIdFor(this.current.id));
      state.report = { state: started.state ?? "running" };
      this.render();
      await this.followComparison(state, started.id, sleep);
    } catch (error) {
      state.report = null;
      state.error = error.message;
    } finally {
      state.starting = false;
    }
    this.render();
  }

  async followComparison(state, id, sleep) {
    const started = Date.now();
    for (;;) {
      state.report = await this.api.compareReport(id);
      if (!COMPARE_STATES_RUNNING.has(state.report.state)) return;
      if (Date.now() - started > COMPARE_GIVE_UP_MS) throw new Error(COMPARE_GAVE_UP);
      this.render();
      await sleep(POLL_MS);
    }
  }

  deliveryElement(message) {
    const label = deliveryLabel(message);
    if (!label) return null;
    const waiting = message.delivery === WAITING;
    const retry = h("button", { type: "button", class: "link-button accent", disabled: this.turn !== null, onclick: () => this.retryHeld() }, waiting ? "Send now" : "Retry");
    const remove = h("button", { type: "button", class: "link-button", onclick: () => this.deleteHeld() }, "Delete");
    return h("div", { class: `delivery ${message.delivery}` },
      h("span", { class: "delivery-label" }, label), retry, remove,
      waiting ? null : h("p", { class: "delivery-note" }, RETRY_NOTE));
  }

  renderDeliveryStatus() {
    const held = this.current.messages.at(-1);
    const otherChat = this.turn !== null && this.turn.conversationId !== this.current.id;
    const status = deliveryLabel(held ?? {}) || (otherChat ? OTHER_CHAT_NOTE : "");
    if (this.deliveryStatus.textContent !== status) this.deliveryStatus.textContent = status;
    if (otherChat) this.sendButton.title = OTHER_CHAT_NOTE;
  }

  renderSnooze() {
    const now = Date.now();
    if (isSnoozed(this.current, now)) {
      this.snoozeRow.replaceChildren(h("span", { class: "snooze-label" }, snoozeLabel(this.current.snoozedUntil, now)),
        h("button", { type: "button", class: "link-button", onclick: () => this.setSnooze(undefined) }, "Clear snooze"));
      return;
    }
    if (!this.current.messages.length) {
      this.snoozeRow.replaceChildren();
      return;
    }
    const toggle = h("button", { type: "button", class: "link-button", "aria-expanded": String(this.snoozePanelOpen),
      onclick: () => { this.snoozePanelOpen = !this.snoozePanelOpen; this.renderSnooze(); } }, "Snooze");
    this.snoozeRow.replaceChildren(toggle, ...(this.snoozePanelOpen ? this.snoozeChoices() : []));
  }

  snoozeChoices() {
    const picker = h("input", { type: "datetime-local", "aria-label": "Snooze until", hidden: true });
    const confirm = h("button", { type: "button", class: "link-button accent", hidden: true,
      onclick: () => this.setSnooze("custom", picker.value ? new Date(picker.value).getTime() : Number.NaN) }, "Snooze");
    const custom = h("button", { type: "button", class: "link-button", onclick: () => {
      picker.hidden = false;
      confirm.hidden = false;
    } }, "Pick a time");
    const fixed = SNOOZE_CHOICES.filter((choice) => choice.key !== "custom").map((choice) => h("button", {
      type: "button", class: "link-button", onclick: () => this.setSnooze(choice.key),
    }, choice.label));
    return [...fixed, custom, picker, confirm];
  }

  setSnooze(choice, custom) {
    try {
      const { snoozedUntil, ...awake } = this.current;
      this.current = this.store.save(choice ? { ...awake, snoozedUntil: snoozeUntil(choice, Date.now(), custom) } : awake);
      this.snoozePanelOpen = false;
      this.render();
    } catch (error) {
      showToast(error.message);
    }
  }

  ratingButtons(message, index) {
    const busy = this.ratingBusy.has(this.ratingKey(index));
    const button = (value, label, symbol) => h("button", { type: "button", class: `link-button thumb${message.rating === value ? " chosen" : ""}`,
      "aria-label": label, "aria-pressed": String(message.rating === value), disabled: busy, onclick: () => this.rateReply(index, value) }, symbol);
    return [button("up", "Good reply", "\u{1F44D}"), button("down", "Bad reply", "\u{1F44E}")];
  }

  patchMessage(conversationId, index, changes) {
    const stored = this.store.get(conversationId);
    if (!stored?.messages[index]) return;
    const messages = stored.messages.map((message, position) => (position === index ? { ...message, ...changes } : message));
    const saved = this.store.save({ ...stored, messages });
    if (this.current.id === conversationId) {
      this.current = saved;
      this.render();
    }
  }

  async showTiming(index, turnId) {
    const conversationId = this.current.id;
    try {
      const trace = await this.api.turnTrace(turnId, chatIdFor(conversationId));
      this.patchMessage(conversationId, index, { timing: timingLine(trace) });
    } catch (error) {
      showToast(timingFailure(error));
    }
  }

  askForReason(conversationId, index, rating) {
    const close = () => {
      this.ratingReason = null;
      this.render();
    };
    const send = async (reason) => {
      const messages = this.store.get(conversationId)?.messages ?? [];
      const answer = await this.api.rate(ratingRequest(messages, index, rating, reason));
      showToast(answer.refused ? CANT_RATE_NOTE : "Thanks, Arty kept your reason");
      close();
    };
    this.ratingReason = { key: `${conversationId}:${index}`, form: reasonForm(rating, { send, skip: close }) };
  }

  ratingKey(index) {
    return `${this.current.id}:${index}`;
  }

  async rateReply(index, value) {
    const key = this.ratingKey(index);
    if (this.ratingBusy.has(key)) return;
    this.ratingBusy.add(key);
    const conversationId = this.current.id;
    const reply = this.current.messages[index];
    const previous = { rating: reply.rating ?? null, ratingId: reply.ratingId ?? null };
    const chosen = previous.rating === value ? null : value;
    if (this.ratingReason?.key === key) this.ratingReason = null;
    this.patchMessage(conversationId, index, { rating: chosen });
    try {
      await this.sendRating(conversationId, index, chosen, previous);
    } catch (error) {
      this.patchMessage(conversationId, index, previous);
      showToast(`Arty didn't keep that rating: ${error.message}`);
    } finally {
      this.ratingBusy.delete(key);
      this.render();
    }
  }

  async sendRating(conversationId, index, chosen, previous) {
    if (chosen === null) {
      if (previous.ratingId !== null) await this.api.removeRating(previous.ratingId);
      this.patchMessage(conversationId, index, { rating: null, ratingId: null });
      return;
    }
    const answer = await this.api.rate(ratingRequest(this.store.get(conversationId)?.messages ?? [], index, chosen));
    if (!answer.refused) {
      this.askForReason(conversationId, index, chosen);
      return this.patchMessage(conversationId, index, { rating: chosen, ratingId: answer.id ?? null });
    }
    this.patchMessage(conversationId, index, { rating: null, ratingId: null, noRating: true });
    if (answer.status === NOT_IN_HISTORY) showToast(CANT_RATE_NOTE);
    return undefined;
  }

  phoneActionElement(action) {
    if (isCameraAction(action)) {
      return h("div", { class: "message-actions" }, h("button", {
        type: "button", class: "link-button accent", onclick: () => { this.cameraAction = action; this.cameraInput.click(); },
      }, "Take a photo"));
    }
    const link = phoneLink(action);
    if (!link) return h("p", { class: "notice" }, `This app can't look up contacts: open Phone to call ${action.who}.`);
    const card = allowCard(action);
    if (!card) return h("div", { class: "message-actions" }, h("a", { class: "link-button accent", href: link }, `Call ${action.who}`));
    return h("div", { class: "card" }, h("p", {}, h("strong", {}, card.title)), card.lines.map((line) => h("p", {}, line)),
      h("div", { class: "message-actions" }, h("a", { class: "link-button accent", href: link }, card.button)));
  }

  hydrateFiles(element) {
    for (const link of element.querySelectorAll("a.arty-file")) {
      link.addEventListener("click", (event) => {
        event.preventDefault();
        this.openFile(link.dataset.path, link);
      });
    }
    for (const image of element.querySelectorAll("img.arty-file-image")) {
      this.api.download(image.dataset.path)
        .then((blob) => { image.src = URL.createObjectURL(blob); })
        .catch((error) => image.replaceWith(h("span", { class: "error-text" }, error.message)));
    }
  }

  async openFile(path, link) {
    const name = fileNameFromPath(path);
    let blob;
    try {
      blob = await this.api.download(path);
    } catch (error) {
      return showToast(error.message);
    }
    const url = URL.createObjectURL(blob);
    const kind = mediaKind(path, blob.type.startsWith("image/"));
    if (kind === "picture") return link.replaceWith(h("img", { src: url, alt: name }));
    if (kind === "video") return link.replaceWith(h("video", { src: url, controls: true, playsinline: true }));
    return saveFile(blob, name, url);
  }

  async copy(text) {
    try {
      await copyText(text);
      showToast("Copied");
    } catch (error) {
      showToast(`Couldn't copy: ${error.message}`);
    }
  }

  unlockSpeech() {
    if (this.native || !loadPreferences(this.storage).readAloud || !("speechSynthesis" in window)) return;
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(""));
  }

  speak(markdown, continues = false) {
    if (this.native) return this.tellNative({ kind: "speak", text: speakableText(markdown), ...(continues ? { continues } : {}) });
    if (!("speechSynthesis" in window)) return showToast("This browser can't read aloud.");
    const utterance = new SpeechSynthesisUtterance(speakableText(markdown));
    utterance.lang = SPEECH_LANGUAGE;
    utterance.voice = window.speechSynthesis.getVoices().find((voice) => voice.lang === SPEECH_LANGUAGE) ?? null;
    if (!continues) window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    return undefined;
  }
}
