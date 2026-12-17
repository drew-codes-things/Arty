import { confidenceFor, shownTools } from "./confidence.js";
import { ConversationStore, historyToSend, newChatModel, randomId, titleFor } from "./conversations.js";
import { h, showToast } from "./dom.js";
import { HeldWatcher } from "./heldwatch.js";
import { canRateReply, chatIdFor, heldLine, heldSummary, ratingRequest, undoFailure, undoneMessage, usesArtyBrain, waitNote } from "./live.js";
import { fileNameFromPath, mediaKind } from "./links.js";
import { renderMarkdown, speakableText } from "./markdown.js";
import { stampLabel } from "./messagestamp.js";
import { allowCard, isCameraAction, phoneLink, photoQuestion, splitPhoneAction } from "./phone.js";
import { REPLY_MODES, nextReplyMode, thinksFor } from "./replymode.js";
import { loadPreferences, savePreferences } from "./settings.js";
import { REMOTE_SECTION, chatStats, defaultModel, drawnTabs, modelLabel, persistedPick, pickerTab, pickerTabs, replyModelLabel, statusLine } from "./turnstatus.js";

const THINKING_TICK_MS = 1000;
const HELD_TICK_MS = 1000;
const MS_PER_SECOND = 1000;
const NOT_IN_HISTORY = 404;
const CANT_RATE_NOTE = "Arty can't keep a rating for this reply.";
const SPEECH_LANGUAGE = "en-GB";
const MAX_COMPOSER_HEIGHT = 160;
const RING_WARN_PERCENT = 75;
const RING_FULL_PERCENT = 90;

const sendIcon = () => h("span", { "aria-hidden": "true" }, "↑");

export class ChatView {
  constructor({ api, storage, container, titleElement, onConversationsChanged }) {
    this.api = api;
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
    this.heldRows = new Map();
    this.heldTick = null;
    this.held = new HeldWatcher({ api, onChange: (items) => this.renderHeld(items) });
    this.buildLayout(container);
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
    const composer = h("form", { class: "composer" }, this.pendingList, this.replyModeSwitch,
      h("div", { class: "composer-row" }, attachButton, this.textInput, this.sendButton), this.fileInput, this.cameraInput);
    composer.addEventListener("submit", (event) => {
      event.preventDefault();
      this.send();
    });
    this.statusBar = h("div", { class: "status-bar", "aria-label": "Chat status", hidden: true });
    this.waitNote = h("p", { class: "wait-note", role: "status", hidden: true });
    this.heldSummary = h("p", { class: "visually-hidden", role: "status", "aria-live": "polite" });
    this.heldList = h("div", { class: "held-list" });
    this.heldBar = h("div", { class: "held-bar", hidden: true }, this.heldSummary, this.heldList);
    container.replaceChildren(h("div", { class: "model-row" }, h("label", { for: "model" }, "Model"), this.modelButton, this.modelPanel), this.messageList,
      this.waitNote, this.heldBar, composer, this.statusBar);
  }

  buildReplyModeSwitch() {
    this.replyModeButtons = Object.entries(REPLY_MODES).map(([mode, { label, description }]) => [mode, h("button", {
      type: "button", class: "reply-option", role: "radio", "aria-label": description, title: description,
      onclick: () => this.chooseReplyMode(mode),
    }, h("span", {}, label))]);
    const group = h("div", { class: "reply-mode", role: "radiogroup", "aria-label": "Reply mode", onkeydown: (event) => this.moveReplyMode(event) },
      this.replyModeButtons.map(([, button]) => button));
    this.showReplyMode(loadPreferences(this.storage).replyMode);
    return group;
  }

  chooseReplyMode(mode) {
    this.showReplyMode(savePreferences(this.storage, { replyMode: mode }).replyMode);
  }

  moveReplyMode(event) {
    const next = nextReplyMode(loadPreferences(this.storage).replyMode, event.key);
    if (!next) return;
    event.preventDefault();
    this.chooseReplyMode(next);
    this.replyModeButtons.find(([mode]) => mode === next)[1].focus();
  }

  showReplyMode(chosen) {
    for (const [mode, button] of this.replyModeButtons) {
      button.setAttribute("aria-checked", String(mode === chosen));
      button.setAttribute("tabindex", mode === chosen ? "0" : "-1");
      button.className = mode === chosen ? "reply-option chosen" : "reply-option";
    }
  }

  start() {
    const { lastChat } = loadPreferences(this.storage);
    this.current = (lastChat && this.store.get(lastChat)) || this.store.create(newChatModel(loadPreferences(this.storage)));
    this.render();
    this.loadModels();
    this.resumePendingTurn();
  }

  async loadModels() {
    try {
      this.models = await this.api.models();
      this.modelsLoaded = true;
    } catch (error) {
      showToast(`Couldn't load the models: ${error.message}`);
    }
    this.render();
  }

  renderModels() {
    if (!this.current.messages.length && this.models.length && !this.models.some((model) => model.id === this.current.model)) {
      this.current = { ...this.current, model: defaultModel(this.models) };
    }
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
    const found = this.store.get(id);
    if (!found) return;
    this.current = found;
    savePreferences(this.storage, { lastChat: id });
    this.render();
    if (!this.modelsLoaded) this.loadModels();
  }

  newChat() {
    this.current = this.store.create(newChatModel(loadPreferences(this.storage)));
    this.render();
  }

  remove(id) {
    this.store.remove(id);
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

  send() {
    const text = this.textInput.value.trim();
    const attachments = this.pendingFiles.map((file) => file.attachment).filter(Boolean);
    if (this.busy || (!text && attachments.length === 0)) return;
    this.unlockSpeech();
    const title = this.current.messages.length ? this.current.title : titleFor(text, attachments);
    this.current = this.store.save({
      ...this.current, title, messages: [...this.current.messages, { role: "user", content: text, attachments, sent: Date.now() }],
    });
    savePreferences(this.storage, { lastChat: this.current.id });
    this.textInput.value = "";
    this.resizeComposer();
    this.pendingFiles = [];
    this.renderPending();
    this.onConversationsChanged();
    this.startTurn(this.current);
  }

  retry() {
    const messages = [...this.current.messages];
    if (messages.at(-1)?.failed) messages.pop();
    this.current = this.store.save({ ...this.current, messages });
    this.startTurn(this.current);
  }

  async startTurn(conversation) {
    this.beginTurn(conversation.id);
    try {
      const preferences = loadPreferences(this.storage);
      const jobId = await this.api.startChat(historyToSend(conversation.messages), conversation.model, chatIdFor(conversation.id),
        thinksFor(preferences.replyMode), confidenceFor(preferences));
      const stored = this.store.get(conversation.id);
      if (stored) this.store.save({ ...stored, pendingJobId: jobId });
      await this.awaitReply(conversation.id, jobId);
    } catch (error) {
      this.finishTurn(conversation.id, { role: "assistant", content: error.message, failed: true });
    }
  }

  beginTurn(conversationId) {
    this.turn = { conversationId, partial: "", pick: null, started: Date.now() };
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
    const note = waitNote(wait);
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
      onPartial: (partial) => {
        this.turn.partial = partial;
        if (this.current.id === conversationId) this.render();
      },
      onWait: (wait) => this.noteWait(conversationId, wait),
      onPick: (pick) => {
        if (this.turn.pick?.model === pick.model && this.turn.pick?.role === pick.role) return;
        this.turn.pick = pick;
        if (this.current.id === conversationId) this.render();
      },
    });
    const { text, action } = result.failed ? { text: result.text, action: null } : splitPhoneAction(result.text);
    this.finishTurn(conversationId, {
      role: "assistant", content: text, ...(!result.failed && result.text !== text ? { rawContent: result.text } : {}), failed: result.failed, tools: result.toolsUsed ?? [], phone: action, ...(result.arty ? { arty: result.arty } : {}),
    });
  }

  resumePendingTurn() {
    const waiting = this.store.list().find((conversation) => conversation.pendingJobId);
    if (!waiting || this.turn) return;
    this.beginTurn(waiting.id);
    this.awaitReply(waiting.id, waiting.pendingJobId);
  }

  finishTurn(conversationId, reply) {
    clearInterval(this.tick);
    this.turn = null;
    this.hideWait();
    this.held.setTurnActive(false);
    const stored = this.store.get(conversationId);
    if (!stored) return this.render();
    const switched = persistedPick(reply.arty);
    if (switched) savePreferences(this.storage, { modelChoice: switched });
    const updated = this.store.save({
      ...stored, ...(switched ? { model: switched } : {}), messages: [...stored.messages, { ...reply, sent: Date.now() }], pendingJobId: null,
    });
    if (this.current.id === conversationId) this.current = updated;
    this.onConversationsChanged();
    this.render();
    if (!reply.failed && loadPreferences(this.storage).readAloud) this.speak(reply.content);
  }

  updateElapsed() {
    const label = this.messageList.querySelector(".thinking .elapsed");
    if (label && this.turn) label.textContent = `Thinking... ${Math.round((Date.now() - this.turn.started) / 1000)}s`;
  }

  render() {
    this.titleElement.textContent = this.current.messages.length ? this.current.title : "Arty";
    this.renderModels();
    const showingTurn = this.turn?.conversationId === this.current.id;
    const items = this.current.messages.map((message, index) => this.messageElement(message, index === this.current.messages.length - 1, index));
    if (showingTurn) items.push(this.thinkingElement());
    if (items.length === 0) items.push(this.emptyState());
    this.messageList.replaceChildren(...items);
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
    const pickLabel = replyModelLabel(this.turn.pick, this.models);
    return h("div", { class: "thinking" },
      h("span", { class: "dots", "aria-hidden": "true" }, h("i"), h("i"), h("i")),
      h("span", { class: "elapsed" }, "Thinking..."),
      pickLabel ? h("span", { class: "message-model" }, pickLabel) : null,
      this.turn.partial ? partial : null);
  }

  messageElement(message, isLast, index) {
    if (message.role === "user") {
      return h("div", { class: "message user" },
        message.content ? h("div", { class: "bubble" }, message.content) : null,
        message.attachments?.length ? h("div", { class: "attachment-list" }, message.attachments.map((file) => h("span", { class: "chip" }, file.name))) : null);
    }
    const bubble = h("div", { class: "bubble" });
    bubble.innerHTML = renderMarkdown(message.content);
    this.hydrateFiles(bubble);
    const actions = [
      h("button", { type: "button", class: "link-button", onclick: () => this.speak(message.content) }, "Read aloud"),
      h("button", { type: "button", class: "link-button", onclick: () => this.copy(message.content) }, "Copy"),
    ];
    if (canRateReply(message, this.current.model, this.models, this.modelsLoaded)) actions.push(...this.ratingButtons(message, index));
    if (message.failed && isLast && !this.turn) actions.push(h("button", { type: "button", class: "link-button accent", onclick: () => this.retry() }, "Retry"));
    const modelLabel = replyModelLabel(message.arty, this.models);
    return h("div", { class: `message assistant${message.failed ? " failed" : ""}` },
      modelLabel ? h("div", { class: "message-model" }, modelLabel) : null,
      bubble,
      message.phone ? this.phoneActionElement(message.phone) : null,
      message.tools?.includes("later_queued") ? h("p", { class: "notice" }, "Saved to answer later. Find it under More > Answer later.") : null,
      shownTools(message.tools).length ? h("div", { class: "message-tools" }, shownTools(message.tools).map((tool) => h("span", { class: "chip" }, tool))) : null,
      h("div", { class: "message-actions" }, actions, h("span", { class: "message-time" }, stampLabel(message.sent))));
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
    if (!answer.refused) return this.patchMessage(conversationId, index, { rating: chosen, ratingId: answer.id ?? null });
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
    const file = new File([blob], name, { type: blob.type });
    try {
      if (navigator.canShare?.({ files: [file] })) return await navigator.share({ files: [file] });
    } catch (error) {
      if (error.name === "AbortError") return undefined;
    }
    h("a", { href: url, download: name }).click();
    return undefined;
  }

  async copy(text) {
    try {
      await navigator.clipboard.writeText(text);
      showToast("Copied");
    } catch (error) {
      showToast(`Couldn't copy: ${error.message}`);
    }
  }

  unlockSpeech() {
    if (!loadPreferences(this.storage).readAloud || !("speechSynthesis" in window)) return;
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(""));
  }

  speak(markdown) {
    if (!("speechSynthesis" in window)) return showToast("This browser can't read aloud.");
    const utterance = new SpeechSynthesisUtterance(speakableText(markdown));
    utterance.lang = SPEECH_LANGUAGE;
    utterance.voice = window.speechSynthesis.getVoices().find((voice) => voice.lang === SPEECH_LANGUAGE) ?? null;
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utterance);
    return undefined;
  }
}
