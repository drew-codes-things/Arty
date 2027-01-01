import { POLL_MS, SPOKEN_POLL_MS, timingFailure } from "./api.js";
import {
  COMPARE_STATES_RUNNING, branchChoices, branchCount, canFixTurn, compareMessages, contextLines, contextSummary, defaultPair, fixNote, fixedBranch, heardLine,
  heldLines, modelLine, receiptLines, sameContext, switchedBranch,
} from "./branches.js";
import { confidenceFor, shownTools } from "./confidence.js";
import { ConversationStore, historyToSend, isChatKey, newChatModel, randomId, titleFor } from "./conversations.js";
import { fill, h, showToast, withBusy } from "./dom.js";
import { HeldWatcher } from "./heldwatch.js";
import { hiddenNote, marked } from "./hiddentext.js";
import { reasonForm } from "./ratingreason.js";
import { canRateReply, chatIdFor, heldLine, heldSummary, ratingRequest, undoFailure, undoneMessage, usesArtyBrain, waitNote } from "./live.js";
import { fileNameFromPath, mediaKind } from "./links.js";
import { askedLast, questionId, questionsUnderWay, recovered, turnOf, withAcknowledged, withReply, withoutReply } from "./jobanswers.js";
import { LiveCamera, MODEL_CANT_SEE } from "./livecamera.js";
import { renderMarkdown, speakableText } from "./markdown.js";
import { RETRY_NOTE, UNSURE, WAITING, blocksSending, classifyFailure, deliveryLabel, dueForRetry, isBeingAnswered, isDue, isInLine, markSending, markUnsure, queueAfterFailure, replyNeverCame, retryWarning, expireIfStale, mayHaveBeenTaken, placeBeforeOpenMessage, markWaiting, AUTO_RETRY_LIMIT_MS } from "./outbox.js";
import { stampLabel } from "./messagestamp.js";
import { callBody } from "./nativecall.js";
import { PictureCards, pictureOf } from "./pictures.js";
import { allowCard, isCameraAction, phoneLink, photoQuestion, splitPhoneAction } from "./phone.js";
import { CANT_THINK_NOTE, REPLY_MODES, THINKING_NOT_USED_NOTE, nextReplyMode, shownReplyMode, thinkingAvailable, thinkingNotUsed, thinksFor } from "./replymode.js";
import { copyText, saveFile } from "./savefile.js";
import { withoutChatOnlyLine } from "./modeltier.js";
import { loadPreferences, savePreferences } from "./settings.js";
import { ServerVoice } from "./servervoice.js";
import { SpokenReply } from "./spokenreply.js";
import { LABEL_STAYS_MS, hasSteps, nextLine, plainLine, readTimeline, storedTimeline, thoughtLine } from "./steps.js";
import { StepSheet, chevron } from "./stepsheet.js";
import { STOPPED_BEFORE_SENDING, TOO_LATE_TO_STOP, stopFailure, stopNote } from "./stopping.js";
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
const SEND_LABEL = "Send";
const SEND_LATER_LABEL = "Send after this answer";
const TABLE_FRAME = ".table-frame";
const STOP_LABEL = "Stop the answer";
const STOPPING_LABEL = "Stopping the answer";
const DOUBLE_TAP_MS = 500;
const STOPPING_NOTE = "Stopping. A step that has already begun is finished first.";
const SEND_LATER_NOTE = "Arty is still answering. Send puts this in line for after the answer.";
const SEND_ELSEWHERE_NOTE = "Arty is busy with a message from another chat. What you send here goes out after it.";
const QUEUED_NOTE = "Goes out after this answer";
const QUEUED_NEXT_NOTE = "Goes out as soon as this answer has stopped";
const STOPPED_QUEUE_NOTE = "Stays here unsent, because you pressed Stop";
const ELSEWHERE_NOTE = "Waiting in another window";
const WAITING_BEAT_MS = 20 * MS_PER_SECOND;
const ABANDONED_MS = 150 * MS_PER_SECOND;
const STORAGE_FULL_NOTE = "There is no room left to save chats on this device. Delete an old chat to make some.";
const NOT_SENT_NOTE = "Not sent, because the answer before it didn't finish";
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

const joined = (first, second) => [first, second].filter(Boolean).join("\n");

export class ChatView {
  constructor({ api, native = null, storage, container, titleElement, onConversationsChanged }) {
    this.api = api;
    this.native = native;
    this.serverVoice = new ServerVoice({ api, speakOnDevice: (text, continues) => this.speakOnDevice(text, continues) });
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
    this.shownChat = "";
    this.tab = randomId();
    this.waitTimer = null;
    this.shownQueued = "";
    this.stopReadyAt = 0;
    this.unsaved = null;
    this.fetching = new Set();
    this.firstSeen = new Map();
    this.live = new LiveCamera({ api, onSaid: (text, chat) => this.keepLiveLine(text, chat) });
    this.buildLayout(container);
    globalThis.addEventListener?.("online", () => this.flushOutbox(true));
    globalThis.addEventListener?.("storage", (event) => this.hearOtherTab(event));
    globalThis.addEventListener?.("pagehide", () => this.leave());
    globalThis.addEventListener?.("pageshow", (event) => { if (event.persisted) this.catchUp(); });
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
    this.sendButton = h("button", { type: "submit", class: "send", "aria-label": SEND_LABEL }, sendIcon());
    this.stopButton = h("button", { type: "button", class: "send stop", "aria-label": STOP_LABEL, onclick: () => this.pressStop() }, h("span", { "aria-hidden": "true" }));
    this.stopButton.hidden = true;
    this.pendingList = h("div", { class: "pending" });
    const attachButton = h("button", { type: "button", class: "icon-button", "aria-label": "Attach files", onclick: () => this.fileInput.click() },
      h("span", { "aria-hidden": "true" }, "+"));
    this.replyModeSwitch = this.buildReplyModeSwitch();
    this.liveButton = h("button", { type: "button", class: "live-open", hidden: true, onclick: () => withBusy(this.liveButton, () => this.startLive()).then(() => this.showLiveOffer()) }, h("span", {}, "Live"));
    this.liveNote = h("p", { class: "reply-mode-note", role: "status", "aria-live": "polite", hidden: true }, MODEL_CANT_SEE);
    this.talkButtons = this.native ? [this.voiceButton("Talk to Arty", MICROPHONE_SHAPE, () => this.listen()),
      this.voiceButton("Call Arty", CALL_SHAPE, () => this.startCall())] : [];
    this.statusBar = h("div", { class: "status-bar", "aria-label": "Chat status" });
    this.composerNote = h("p", { class: "composer-note", role: "status", hidden: true });
    this.composer = h("form", { class: "composer" }, this.pendingList, h("div", { class: "composer-top" }, this.replyModeSwitch, this.liveButton, this.statusBar), this.replyModeNote, this.liveNote, this.composerNote,
      h("div", { class: "composer-row" }, attachButton, this.textInput, this.talkButtons, this.stopButton, this.sendButton), this.fileInput, this.cameraInput);
    this.composer.addEventListener("submit", (event) => {
      event.preventDefault();
      this.send();
    });
    this.waitNote = h("p", { class: "wait-note", role: "status", hidden: true });
    this.heldSummary = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
    this.heldList = h("div", { class: "held-list" });
    this.heldBar = h("div", { class: "held-bar", hidden: true }, this.heldSummary, this.heldList);
    this.queuedBar = h("div", { class: "queued-bar", role: "group", "aria-label": "Waiting message", hidden: true });
    this.snoozeRow = h("div", { class: "snooze-row" });
    this.branchRow = h("div", { class: "branch-row", hidden: true });
    this.deliveryStatus = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
    container.replaceChildren(h("div", { class: "model-row" }, h("label", { for: "model" }, "Model"), this.modelButton, this.modelPanel), this.snoozeRow, this.branchRow, this.deliveryStatus, this.messageList,
      this.waitNote, this.heldBar, this.queuedBar, this.composer);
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
    this.refresh();
    if (this.busy || isBeingAnswered(this.current)) return showToast(STILL_ANSWERING);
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
    this.putRight();
    const last = lastChat && this.store.get(lastChat);
    this.current = (last && this.awake(last)) || this.store.create(newChatModel(loadPreferences(this.storage)));
    this.resumePendingTurn();
    this.fetchBesides(this.store.list());
    this.tendWaiting();
    this.render();
    this.loadModels();
    this.flushOutbox(true);
  }

  saveIfRoom(save) {
    try {
      save();
      return true;
    } catch {
      showToast(STORAGE_FULL_NOTE);
      return false;
    }
  }

  putRight() {
    this.unsaved = this.saveIfRoom(() => this.store.putRight()) ? null : this.current?.id ?? "";
  }

  keep(conversation) {
    const kept = this.store.remember(conversation);
    this.unsaved = this.saveIfRoom(() => this.store.save(kept)) ? null : kept.id;
    const known = this.store.get(kept.id) ?? kept;
    if (this.current.id === known.id) this.current = known;
    return known;
  }

  refresh() {
    if (this.unsaved !== null) this.putRight();
    const stored = this.store.get(this.current.id);
    if (stored?.messages.length) this.current = stored;
    else if (this.current.messages.length) this.current = stored ?? this.store.create(newChatModel(loadPreferences(this.storage)));
  }

  hearOtherTab({ key }) {
    if (!this.current || !isChatKey(key) || this.fixing !== null) return;
    this.putRight();
    const shown = JSON.stringify(this.current);
    this.refresh();
    if (JSON.stringify(this.current) !== shown) return this.catchUp();
    this.tendWaiting();
    this.onConversationsChanged();
    this.renderQueued();
  }

  catchUp() {
    if (this.fixing !== null) return;
    this.putRight();
    this.refresh();
    this.tendWaiting();
    this.onConversationsChanged();
    this.render();
    this.followOtherTab();
  }

  followOtherTab() {
    if (this.current.pendingJobId) this.follow(this.current, true);
    this.fetchBesides([this.current]);
  }

  recoverInterruptedSends() {
    for (const conversation of this.store.list()) {
      const after = recovered(conversation);
      if (after !== conversation) this.saveIfRoom(() => this.store.save(after));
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
    this.showLiveOffer();
  }

  showLiveOffer() {
    const canWatch = this.models.find((model) => model.id === this.current.model)?.canWatch !== false;
    this.liveButton.disabled = !canWatch;
    this.liveNote.hidden = canWatch || this.liveButton.hidden;
    this.live.keepToModel(canWatch);
  }

  async startLive() {
    this.refresh();
    this.current = this.store.save(this.current);
    await this.live.ask(chatIdFor(this.current.id));
  }

  keepLiveLine(text, chat) {
    const stored = this.store.get(chat);
    if (!stored) return;
    const kept = this.store.save({ ...stored, messages: stored.messages.toSpliced(placeBeforeOpenMessage(stored), 0, { role: "assistant", content: text, sent: Date.now(), noRating: true }) });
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
    this.showLiveOffer();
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
    model.tierLabel ? h("span", { class: "model-choice-detail" }, model.tierLabel) : null,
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
    this.refresh();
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
    this.followOtherTab();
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
    if (this.unsaved !== null) this.catchUp();
    this.onConversationsChanged();
  }

  get busy() {
    return this.turn !== null || this.isUploading;
  }

  get isUploading() {
    return this.pendingFiles.some((file) => file.uploading);
  }

  get isAnsweringHere() {
    return this.turn !== null && this.turn.conversationId === this.current?.id;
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
    this.renderComposer();
  }

  dropPending(key) {
    this.pendingFiles = this.pendingFiles.filter((file) => file.key !== key);
    this.renderPending();
  }

  resizeComposer() {
    this.textInput.style.height = "auto";
    this.textInput.style.height = `${Math.min(this.textInput.scrollHeight, MAX_COMPOSER_HEIGHT)}px`;
    this.renderComposer();
  }

  renderComposer() {
    const canStop = this.isAnsweringHere && Boolean(this.turn.turnId);
    const isStopping = canStop && this.turn.isStopping;
    const hasDraft = Boolean(this.textInput.value.trim()) || this.pendingFiles.length > 0;
    const focused = document.activeElement;
    if (canStop && !hasDraft && !this.sendButton.hidden) this.stopReadyAt = Date.now() + DOUBLE_TAP_MS;
    this.stopButton.hidden = !canStop;
    this.stopButton.setAttribute("aria-label", isStopping ? STOPPING_LABEL : STOP_LABEL);
    this.stopButton.setAttribute("aria-disabled", String(isStopping));
    this.sendButton.hidden = canStop && !hasDraft;
    this.sendButton.disabled = this.isUploading;
    this.sendButton.setAttribute("aria-label", this.isAnsweringHere ? SEND_LATER_LABEL : SEND_LABEL);
    for (const button of this.talkButtons) button.hidden = canStop && hasDraft;
    if (focused === this.sendButton && this.sendButton.hidden) this.stopButton.focus();
    if (focused === this.stopButton && this.stopButton.hidden) this.sendButton.focus();
    const note = this.composerNoteText(isStopping, hasDraft);
    if (this.composerNote.textContent !== note) this.composerNote.textContent = note;
    this.composerNote.hidden = note === "";
  }

  composerNoteText(isStopping, hasDraft) {
    if (isStopping) return STOPPING_NOTE;
    if (!this.turn || !hasDraft) return "";
    return this.isAnsweringHere ? SEND_LATER_NOTE : SEND_ELSEWHERE_NOTE;
  }

  pressStop() {
    if (Date.now() < this.stopReadyAt) return;
    this.stopAnswer();
  }

  stopAnswer() {
    const { turn } = this;
    if (!turn || turn.isStopping) return;
    turn.isStopping = true;
    this.hush();
    this.renderComposer();
    this.renderQueued();
    this.updateElapsed();
    if (turn.isTaken) this.tellBrainToStop(turn);
  }

  tellBrainToStop(turn) {
    turn.stopSent = this.api.stopTurn(turn.turnId, chatIdFor(turn.conversationId)).then(({ stopped, withdrawn }) => {
      Object.assign(turn, { isStopped: stopped === true, withdrawn });
      if (stopped || this.turn !== turn) return;
      showToast(TOO_LATE_TO_STOP);
      this.renderQueued();
    }).catch((error) => {
      if (this.turn !== turn) return;
      Object.assign(turn, { isStopping: false, sendsNext: null });
      showToast(stopFailure(error));
      this.render();
    });
  }

  async noteOfTheStop(turn) {
    const about = { withdrawn: turn.withdrawn };
    try {
      return stopNote({ ...about, turn: await this.api.turn(turn.turnId, chatIdFor(turn.conversationId)) });
    } catch (error) {
      return stopNote({ ...about, turn: null, problem: error.message });
    }
  }

  hush() {
    if (!this.isAloud()) return;
    if (this.native) this.tellNative({ kind: "speak", text: "" });
    else {
      this.serverVoice.stop();
      globalThis.speechSynthesis?.cancel();
    }
  }

  renderQueued() {
    const all = this.store.waitingMessages(this.current.id).map((waiting) => ({ waiting, note: this.queuedNote(waiting) }));
    this.queuedBar.hidden = all.length === 0;
    const shown = all.length ? JSON.stringify([this.isAnsweringHere, all.map(({ waiting: { id, content, attachments }, note }) => [note, id, content, attachments])]) : "";
    if (this.shownQueued === shown) return;
    this.shownQueued = shown;
    const hadFocus = this.queuedBar.contains(document.activeElement);
    fill(this.queuedBar, all.map(({ waiting, note }) => this.queuedParts(waiting, note)));
    if (hadFocus) (this.stopButton.hidden ? this.sendButton : this.stopButton).focus();
  }

  queuedNote(waiting) {
    if (waiting.tab !== this.tab) return ELSEWHERE_NOTE;
    if (this.isAnsweringHere && this.turn.sendsNext === waiting.id) return QUEUED_NEXT_NOTE;
    if (!isInLine(waiting, this.current)) return NOT_SENT_NOTE;
    return this.isAnsweringHere && this.turn.isStopping && this.turn.isStopped !== false ? STOPPED_QUEUE_NOTE : QUEUED_NOTE;
  }

  queuedParts({ id, content, attachments }, note) {
    const send = h("button", { type: "button", class: "link-button accent", onclick: () => this.sendQueuedNow(id) }, this.isAnsweringHere ? "Stop and send now" : "Send now");
    send.hidden = note === QUEUED_NEXT_NOTE;
    return [h("p", { class: "queued-note", role: "status" }, note),
      content ? h("p", { class: "queued-text", tabindex: "0" }, content) : null,
      attachments.length ? h("div", { class: "attachment-list" }, attachments.map((file) => h("span", { class: "chip" }, file.name))) : null,
      note === ELSEWHERE_NOTE ? null : h("div", { class: "message-actions" }, send, h("button", { type: "button", class: "link-button", onclick: () => this.editQueued(id) }, "Edit"))];
  }

  queue(content, attachments) {
    const now = Date.now();
    const earlier = this.store.waitingMessages(this.current.id).find(({ tab }) => tab === this.tab);
    this.store.keepWaiting({
      id: earlier?.id ?? randomId(), tab: this.tab, chat: this.current.id, after: this.current.messages.findLast(({ role }) => role === "user")?.sent,
      content: joined(earlier?.content, content), attachments: [...(earlier?.attachments ?? []), ...attachments], written: earlier?.written ?? now, seen: now,
    });
    this.tendWaiting();
    this.render();
  }

  waitingMessage({ content, attachments, id = randomId() }) {
    return markWaiting({ role: "user", content, attachments, sent: Date.now(), turnId: id, id }, Date.now());
  }

  tendWaiting() {
    clearTimeout(this.waitTimer);
    const now = Date.now();
    for (const waiting of this.store.waitingMessages()) {
      const isAbandoned = waiting.tab !== this.tab && (this.native !== null || now - waiting.seen > ABANDONED_MS);
      const isBeatDue = waiting.tab === this.tab && now - waiting.seen >= WAITING_BEAT_MS;
      if (isAbandoned || isBeatDue) this.saveIfRoom(() => this.store.keepWaiting({ ...waiting, tab: this.tab, seen: now }));
    }
    if (this.fixing === null && this.sendDue()) {
      this.render();
      this.flushOutbox(false);
    }
    if (!this.fetchLeftBehind(now) && this.store.waitingMessages().length === 0) return;
    this.waitTimer = setTimeout(() => {
      this.tendWaiting();
      this.renderQueued();
    }, WAITING_BEAT_MS);
  }

  leave() {
    for (const waiting of this.store.waitingMessages()) if (waiting.tab === this.tab) this.store.keepWaiting({ ...waiting, seen: 0 });
  }

  sendDue() {
    const nextIn = new Map();
    for (const waiting of this.store.waitingMessages()) {
      if (!nextIn.has(waiting.chat) && isDue(waiting, this.store.get(waiting.chat))) nextIn.set(waiting.chat, waiting.id);
    }
    return [...nextIn.values()].filter((id) => this.putInChat(id)).length > 0;
  }

  putInChat(id) {
    const waiting = this.store.waitingMessage(id);
    const chat = waiting?.tab === this.tab ? this.store.get(waiting.chat) : null;
    if (!chat) return false;
    const isThere = turnOf(chat, { id }) !== null;
    if (!isThere && (isBeingAnswered(chat) || blocksSending(chat.messages))) return false;
    const saved = isThere ? chat : { ...chat, messages: [...chat.messages, this.waitingMessage(waiting)] };
    if (!isThere && !this.saveIfRoom(() => this.store.save(saved))) return false;
    this.store.dropWaiting(id);
    if (this.current.id === saved.id) this.current = this.store.get(saved.id);
    return !isThere;
  }

  sendQueuedNow(id) {
    if (this.isAnsweringHere) {
      this.turn.sendsNext = id;
      this.stopAnswer();
      return this.renderQueued();
    }
    this.refresh();
    const blocked = isBeingAnswered(this.current) ? "" : blocksSending(this.current.messages);
    if (blocked) return showToast(blocked);
    this.putInChat(id);
    this.render();
    this.followOtherTab();
    return this.flushOutbox(false);
  }

  editQueued(id) {
    const waiting = this.store.waitingMessage(id);
    if (waiting?.tab !== this.tab) return this.render();
    this.pendingFiles = [...waiting.attachments.map((attachment) => ({ key: randomId(), name: attachment.name, uploading: false, attachment })), ...this.pendingFiles];
    this.textInput.value = joined(waiting.content, this.textInput.value);
    this.store.dropWaiting(id);
    this.renderPending();
    this.resizeComposer();
    this.render();
    return this.textInput.focus();
  }

  send(spoken = false) {
    const text = this.textInput.value.trim();
    const attachments = this.pendingFiles.map((file) => file.attachment).filter(Boolean);
    if (this.isUploading || (!text && attachments.length === 0)) return;
    this.refresh();
    if (this.isAnsweringHere || isBeingAnswered(this.current)) {
      this.queue(text, attachments);
      this.clearComposer();
      return this.followOtherTab();
    }
    const blocked = blocksSending(this.current.messages);
    if (blocked) return showToast(blocked);
    if (this.turn) return this.sendAfterTheOtherChat(text, attachments);
    this.answerAloud = spoken;
    this.unlockSpeech();
    const title = this.current.messages.length ? this.current.title : titleFor(text, attachments);
    const id = randomId();
    this.current = this.store.save({
      ...this.current, title,
      messages: [...this.current.messages, markSending({ role: "user", content: text, attachments, sent: Date.now(), turnId: id, id, tries: 0 })],
    });
    savePreferences(this.storage, { lastChat: this.current.id });
    this.clearComposer();
    this.onConversationsChanged();
    this.startTurn(this.current);
    return undefined;
  }

  clearComposer() {
    this.textInput.value = "";
    this.pendingFiles = [];
    this.resizeComposer();
    this.renderPending();
  }

  sendAfterTheOtherChat(content, attachments) {
    const title = this.current.messages.length ? this.current.title : titleFor(content, attachments);
    this.current = this.store.save({ ...this.current, title, messages: [...this.current.messages, this.waitingMessage({ content, attachments })] });
    savePreferences(this.storage, { lastChat: this.current.id });
    this.clearComposer();
    this.onConversationsChanged();
    this.render();
  }

  retry() {
    this.refresh();
    if (this.turn || isBeingAnswered(this.current) || !this.current.messages.at(-1)?.failed) return this.catchUp();
    const messages = [...this.current.messages];
    messages.pop();
    if (messages.at(-1)?.role === "user") messages[messages.length - 1] = { ...markSending(messages.at(-1)), turnId: randomId() };
    this.current = this.store.save({ ...this.current, messages });
    this.startTurn(this.current);
  }

  async startTurn(conversation) {
    const asked = askedLast(conversation);
    this.beginTurn(conversation.id, asked);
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
    if (this.turn) this.turn.isTaken = true;
    if (this.turn?.isStopping) this.tellBrainToStop(this.turn);
    try {
      await this.awaitReply(conversation.id, jobId);
    } catch (error) {
      this.finishTurn(conversation.id, { role: "assistant", content: error.message, failed: true });
    }
  }

  acknowledge(conversationId, jobId, thinks) {
    const stored = this.store.get(conversationId);
    if (!this.turn) return;
    this.turn.jobId = jobId;
    if (stored) this.keep({ ...withAcknowledged(stored, this.turn, jobId), pendingThinking: thinks });
  }

  failStart(conversationId, error) {
    const { turn } = this;
    const kind = classifyFailure(error, Date.now() - (turn?.asked?.sent ?? Date.now()));
    if (!kind) {
      this.finishTurn(conversationId, { role: "assistant", content: error.message, failed: true });
      return;
    }
    const isStopping = turn?.isStopping === true;
    if (isStopping && kind === WAITING && !mayHaveBeenTaken(error)) {
      this.finishTurn(conversationId, { role: "assistant", content: "", stopNote: [STOPPED_BEFORE_SENDING] });
      return;
    }
    if (isStopping) this.tellBrainToStop(turn);
    this.holdQuestion(conversationId, (message) => (kind === WAITING && !isStopping ? queueAfterFailure(message, Date.now(), mayHaveBeenTaken(error)) : markUnsure(message)));
  }

  holdQuestion(conversationId, change) {
    const { turn } = this;
    this.endTurn();
    const stored = this.store.get(conversationId);
    const held = stored && turn && withoutReply(stored, turn, change);
    if (!held) return this.catchUp();
    this.keep(held);
    this.onConversationsChanged();
    this.render();
    this.scheduleOutbox();
    this.followOtherTab();
  }

  endTurn() {
    clearInterval(this.tick);
    clearTimeout(this.nextLabel);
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
      const saved = { ...conversation, messages: [...conversation.messages.slice(0, -1), expired] };
      if (!this.saveIfRoom(() => this.store.save(saved))) continue;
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
    if (this.turn) return;
    if (![WAITING, UNSURE].includes(stored?.messages.at(-1)?.delivery)) return this.catchUp();
    const messages = stored.messages.map((message, index) => (index === stored.messages.length - 1 ? markSending(message) : message));
    const saved = { ...stored, messages };
    if (!this.saveIfRoom(() => this.store.save(saved))) return;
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
    this.refresh();
    this.current = this.store.deleteHeld(this.current);
    this.onConversationsChanged();
    this.render();
    this.scheduleOutbox();
  }

  beginTurn(conversationId, asked, jobId = null) {
    let isFirst = true;
    const spoken = new SpokenReply((words) => {
      this.speak(words, !isFirst);
      isFirst = false;
    });
    this.turn = { conversationId, jobId, asked, turnId: asked?.turnId, isTaken: false, isStopping: false, partial: "", pick: null, timeline: null, line: plainLine(Date.now()), spoken, started: Date.now() };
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
    const { turn } = this;
    const result = await this.api.waitForAnswer(jobId, {
      pollMs: this.isAloud() ? SPOKEN_POLL_MS : POLL_MS,
      onSpoken: (job) => { if (this.isAloud() && !turn.isStopping && !turn.isFollowed && this.store.get(conversationId)) this.turn.spoken.follow(job); },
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
    await turn.stopSent;
    const reply = await this.replyFrom(turn, result);
    if (reply) this.finishTurn(conversationId, reply, result);
    else this.holdQuestion(conversationId, markUnsure);
  }

  async replyFrom(turn, result) {
    const isCutShort = replyNeverCame(result) && turn.isStopped === true;
    if (isCutShort) Object.assign(result, { failed: false, text: turn.partial });
    if (replyNeverCame(result)) return null;
    const wasStopped = isCutShort || result.arty?.stopped === true;
    const note = wasStopped ? await this.noteOfTheStop(turn) : null;
    const { timeline, ...arty } = result.arty ?? {};
    const steps = storedTimeline(timeline);
    const { text, action } = result.failed ? { text: result.text, action: null } : splitPhoneAction(result.text);
    return {
      role: "assistant", content: text, ...(!result.failed && result.text !== text ? { rawContent: result.text } : {}), failed: result.failed, tools: result.toolsUsed ?? [], phone: action, ...(result.arty ? { arty } : {}), ...(steps ? { timeline: steps } : {}), ...(note ? { stopNote: note } : {}),
      ...(thinkingNotUsed(result.arty, turn.askedThinking) ? { thinkingNotUsed: true } : {}),
    };
  }

  noteSteps(conversationId, timeline) {
    const read = readTimeline(timeline);
    if (!read || !this.turn) return;
    const changesTheLine = hasSteps(read) !== hasSteps(this.turn.timeline);
    this.turn.timeline = read;
    this.turn.started = Math.min(this.turn.started, Date.now() - read.ms);
    if (changesTheLine && this.current.id === conversationId) this.render();
    this.updateElapsed();
    clearTimeout(this.nextLabel);
    this.nextLabel = setTimeout(() => this.updateElapsed(), LABEL_STAYS_MS);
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

  settleOpenSteps(conversation, index) {
    if (this.openSteps !== RUNNING_STEPS || !this.stepSheet.isOpen) return;
    const { timeline } = conversation.messages[index];
    if (!timeline) return this.stepSheet.close();
    this.openSteps = index;
    this.stepSheet.update(timeline, false);
  }

  resumePendingTurn() {
    const waiting = this.store.list().find((conversation) => conversation.pendingJobId);
    if (waiting) this.follow(waiting);
  }

  follow(conversation, isFollowed = false) {
    if (this.turn) return;
    const { id, pendingJobId, pendingThinking } = conversation;
    this.beginTurn(id, askedLast(conversation), pendingJobId);
    if (this.turn) Object.assign(this.turn, { askedThinking: pendingThinking === true, isTaken: true, isFollowed });
    this.awaitReply(id, pendingJobId);
  }

  isFetched(job) {
    return this.turn?.jobId === job || this.fetching.has(job);
  }

  fetchBesides(conversations) {
    for (const { id } of conversations) {
      const stored = this.store.get(id);
      for (const asked of stored ? questionsUnderWay(stored) : []) if (!this.isFetched(asked.job)) this.fetchBeside(id, asked);
    }
  }

  fetchLeftBehind(now) {
    const underWay = this.store.list().flatMap((conversation) => questionsUnderWay(conversation).map((asked) => ({ conversation, asked }))).filter(({ asked }) => !this.isFetched(asked.job));
    this.firstSeen = new Map(underWay.map(({ asked: { job } }) => [job, this.firstSeen.get(job) ?? now]));
    this.fetchBesides(underWay.filter(({ asked: { job } }) => now - this.firstSeen.get(job) >= WAITING_BEAT_MS).map(({ conversation }) => conversation));
    return underWay.length > 0;
  }

  async fetchBeside(conversationId, asked) {
    const turn = { conversationId, asked, jobId: asked.job, turnId: asked.turnId, partial: "" };
    this.fetching.add(asked.job);
    const result = await this.api.waitForAnswer(asked.job, {}).catch((error) => ({ failed: true, text: error.message }));
    const reply = await this.replyFrom(turn, result);
    this.fetching.delete(asked.job);
    const stored = this.store.get(conversationId);
    if (stored && reply) this.keepAnswer(stored, turn, reply, result.results);
    const held = stored && !reply && withoutReply(stored, turn, markUnsure);
    if (held) this.keep(held);
    this.catchUp();
  }

  isAloud() {
    return this.answerAloud || loadPreferences(this.storage).readAloud;
  }

  finishTurn(conversationId, reply, { speech = "", results = [] } = {}) {
    const { turn } = this;
    const { spoken, isStopping, isFollowed, sendsNext } = turn ?? {};
    this.endTurn();
    const stored = this.store.get(conversationId);
    if (!stored) return this.render();
    const kept = this.keepAnswer(stored, turn, reply, results);
    if (sendsNext) this.putInChat(sendsNext);
    this.refresh();
    this.sendDue();
    this.onConversationsChanged();
    this.render();
    if (kept && this.current.id === conversationId) this.settleOpenSteps(this.current, this.current.messages.findIndex(({ role, job, sent }) => role === "assistant" && job === kept.job && sent === kept.sent));
    const isAloud = this.isAloud() && !isFollowed;
    this.answerAloud = false;
    if (!reply.failed && !reply.stopNote && isAloud && !isStopping) spoken?.finish(speech, reply.content);
    if (this.unsaved !== null) return;
    this.flushOutbox(false);
    this.followOtherTab();
  }

  keepAnswer(stored, turn, reply, results = []) {
    if (turn?.asked && this.store.isDeleted(questionId(turn.asked))) return null;
    const kept = { ...reply, job: turn?.jobId ?? null, sent: Date.now() };
    const answered = turn && withReply(stored, turn, kept);
    if (!answered) return null;
    const switched = persistedPick(reply.arty);
    if (results.length) this.results.set(this.resultsKey(stored.id, kept), results);
    this.keep({ ...answered, ...(switched ? { model: switched } : {}) });
    this.saveIfRoom(() => {
      if (switched) savePreferences(this.storage, { modelChoice: switched });
    });
    return kept;
  }

  resultsKey(conversationId, message) {
    return `${conversationId}:${message.sent}`;
  }

  resultsElement(message) {
    const results = this.results.get(this.resultsKey(this.current.id, message)) ?? [];
    return results.map(({ title, text }) => h("details", { class: "message-results" }, h("summary", {}, title), h("pre", {}, text)));
  }

  updateElapsed() {
    const elapsed = this.messageList.querySelector(".thinking .elapsed");
    if (!elapsed || !this.turn) return;
    this.turn.line = nextLine(this.turn.line, this.turn.timeline, Date.now());
    const [words, seconds] = elapsed.children;
    const shown = this.workingWords();
    if (words.textContent !== shown) words.textContent = shown;
    seconds.textContent = this.turn.isStopping ? "" : ` ${Math.floor((Date.now() - this.turn.started) / 1000)}s`;
  }

  workingWords() {
    return this.turn.isStopping ? "Stopping..." : `${this.turn.line.label}...`;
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
    const tables = this.shownChat === this.current.id ? this.tablePlaces() : [];
    this.shownChat = this.current.id;
    this.messageList.replaceChildren(...items);
    this.putTablesBack(tables);
    typing?.focus();
    if (focusedSteps !== undefined) this.stepsButton(focusedSteps)?.focus();
    this.renderComposer();
    this.renderQueued();
    this.renderStatus();
    this.updateElapsed();
    requestAnimationFrame(() => { this.messageList.scrollTop = this.messageList.scrollHeight; });
  }

  tablePlaces() {
    return [...this.messageList.querySelectorAll(TABLE_FRAME)].map((table) => ({ scrollLeft: table.scrollLeft, hasFocus: table === document.activeElement }));
  }

  putTablesBack(places) {
    [...this.messageList.querySelectorAll(TABLE_FRAME)].slice(0, places.length).forEach((table, index) => {
      table.scrollLeft = places[index].scrollLeft;
      if (places[index].hasFocus) table.focus({ preventScroll: true });
    });
  }

  renderStatus() {
    const stats = chatStats(this.current.messages);
    const words = stats.turns === 0 ? [] : statusLine(stats).flatMap((line) => line.split(" · "));
    const parts = words.map((word) => h("span", { class: "status-part" }, word));
    if (Number.isInteger(stats.contextUsed)) parts.push(this.contextRing(stats.contextUsed));
    this.statusBar.replaceChildren(...parts);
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
    partial.innerHTML = renderMarkdown(splitPhoneAction(this.turn.partial).text, { isGrowing: true });
    const elapsed = h("span", { class: "elapsed" }, h("span", { class: "elapsed-words" }, this.workingWords()), h("span", { class: "elapsed-seconds", "aria-hidden": "true" }));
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
    const actions = message.stopNote && !message.content ? [] : [
      h("button", { type: "button", class: "link-button", onclick: () => this.speak(message.content) }, "Read aloud"),
      h("button", { type: "button", class: "link-button", onclick: () => this.copy(withoutChatOnlyLine(message.content)) }, "Copy"),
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
      (message.stopNote ?? []).map((line) => h("p", { class: "notice stop-note" }, line)),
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
    this.catchUp();
  }

  fixTurn(index, corrected) {
    if (this.busy) return undefined;
    this.refresh();
    if (isBeingAnswered(this.current)) return showToast(STILL_ANSWERING);
    try {
      const fixed = fixedBranch(this.current, index, corrected, { newId: randomId });
      this.current = this.store.save({ ...fixed, messages: [...fixed.messages.slice(0, -1), markSending({ ...fixed.messages.at(-1), tries: 0 })] });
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
    this.refresh();
    if (this.isAnsweringHere || isBeingAnswered(this.current)) return this.catchUp();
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
      this.refresh();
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
    if (!link) return h("p", { class: "notice" }, `This app can't look up contacts: open Phone to call ${marked(action.who)}.`);
    const card = allowCard(action);
    if (!card) return h("div", { class: "message-actions" }, h("a", { class: "link-button accent", href: link }, `Call ${marked(action.who)}`), hiddenNote(action.who));
    return h("div", { class: "card" }, h("p", {}, h("strong", {}, card.title)), hiddenNote(action.body, action.who), card.lines.map((line) => h("p", {}, line)),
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
    if (this.native || !loadPreferences(this.storage).readAloud) return;
    if ("Audio" in window) this.serverVoice.unlock();
    if ("speechSynthesis" in window) window.speechSynthesis.speak(new SpeechSynthesisUtterance(""));
  }

  speak(markdown, continues = false) {
    if (this.native) return this.tellNative({ kind: "speak", text: speakableText(markdown), ...(continues ? { continues } : {}) });
    return this.serverVoice.say(speakableText(markdown), continues);
  }

  speakOnDevice(text, continues) {
    if (!("speechSynthesis" in window)) return showToast("This browser can't read aloud.");
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = SPEECH_LANGUAGE;
    utterance.voice = window.speechSynthesis.getVoices().find((voice) => voice.lang === SPEECH_LANGUAGE) ?? null;
    if (!continues) window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    return undefined;
  }
}
