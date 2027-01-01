'use strict';

const { HolderFeed, handBack, holderLine, renderOwnPc, renderSettingsHome, LiveCamera, MODEL_CANT_SEE, h, showToast, twoStepButton, withBusy, formatMoment, fromUnixSeconds } = (() => {
const api = { ANSWERED_VIA: 'desktop' };
const dom = (() => {
const TOAST_MS = 4000;
let toastTimer = null;

function h(tag, props = {}, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(props ?? {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === "class") element.className = value;
    else if (key === "dataset") Object.assign(element.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") element.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === "value") element.value = value;
    else element.setAttribute(key, value === true ? "" : String(value));
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    element.append(child instanceof Node ? child : String(child));
  }
  return element;
}

function fill(container, ...children) {
  container.replaceChildren(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
}

function showToast(message) {
  const toast = document.getElementById("toast");
  toast.textContent = message;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { toast.hidden = true; }, TOAST_MS);
}

const dayFormat = new Intl.DateTimeFormat("en-GB", { weekday: "short", day: "numeric", month: "short" });
const timeFormat = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });

function formatMoment(date) {
  if (!(date instanceof Date) || Number.isNaN(date.getTime())) return "";
  return `${dayFormat.format(date)}, ${timeFormat.format(date)}`;
}

function fromUnixSeconds(seconds) {
  return seconds ? new Date(seconds * 1000) : null;
}

function formatDay(date) {
  return dayFormat.format(date);
}

function formatClock(date) {
  return timeFormat.format(date);
}

function twoStepButton(label, confirmLabel, onConfirm, className = "link-button") {
  const button = h("button", { type: "button", class: className }, label);
  let armed = false;
  button.addEventListener("click", async () => {
    if (!armed) {
      armed = true;
      button.textContent = confirmLabel;
      button.classList.add("confirm");
      setTimeout(() => {
        armed = false;
        button.textContent = label;
        button.classList.remove("confirm");
      }, TOAST_MS);
      return;
    }
    button.disabled = true;
    await onConfirm();
  });
  return button;
}

async function withBusy(button, work) {
  button.disabled = true;
  try {
    return await work();
  } catch (error) {
    showToast(error.message);
    return undefined;
  } finally {
    button.disabled = false;
  }
}

function sectionHead(title, ...actions) {
  return h("div", { class: "section-head" }, h("h2", {}, title), h("div", { class: "row" }, actions));
}
return { h, fill, showToast, formatMoment, fromUnixSeconds, formatDay, formatClock, twoStepButton, withBusy, sectionHead };
})();
const ownpc = (() => {
const { ANSWERED_VIA } = api;

const ROOT = "/v1/own-pc";
const SESSION_HEADER = "X-Arty-Pc-Session";
const MARK_HEADER = "X-Arty-Pc-Picture";
const NOT_CHANGED = 204;
const SESSION_IS_OVER = [401, 403, 410];
const NO_CONNECTION = 0;
const FRAME_TIMEOUT_MS = 15000;
const TAKE_TIMEOUT_MS = 60000;
const INPUT_TIMEOUT_MS = 12000;
const STATE_WAIT_SECONDS = 20;
const RETRY_MS = 1000;
const STATE_RETRY_MS = 10000;
const MOST_FAILURES = 5;
const MOST_EVENTS = 40;
const MOST_REPEATS = 3;
const MOST_TEXT = 500;
const TAKING = "taking";
const HELD = "held";
const PAUSED = "paused";
const FREE = "free";

const sleepFor = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));

function holderLine(view) {
  const name = String(view?.holder ?? "").trim() || "One of your devices";
  if (view?.state === TAKING) return `${name} is taking over Arty's PC. Arty is finishing one step first.`;
  if (view?.state === HELD) return view.here ? "You have Arty's PC. Arty does nothing there until you hand it back." : `${name} has Arty's PC. Arty does nothing there until it is handed back.`;
  if (view?.state === PAUSED) return "Arty's PC is paused after a takeover. Arty waits until you hand it back.";
  return "";
}

function readState(api, seen = "", wait = 0) {
  const query = new URLSearchParams({ via: ANSWERED_VIA, seen: String(seen), wait: String(wait) });
  return api.request("GET", `${ROOT}?${query}`);
}

function handBack(api) {
  return api.request("POST", `${ROOT}/hand-back`, { via: ANSWERED_VIA });
}

class PcSession {
  constructor(api, { sleep = sleepFor } = {}) {
    this.api = api;
    this.sleep = sleep;
    this.id = "";
    this.mark = "";
    this.number = 0;
    this.waiting = [];
    this.repeats = new WeakSet();
    this.sending = null;
  }

  async send(method, path, json, timeoutMs) {
    return this.api.exchange(method, ROOT + path, { json, timeoutMs, headers: { [SESSION_HEADER]: this.id } });
  }

  async open() {
    const { ticket } = await this.api.request("POST", `${ROOT}/tickets`, { via: ANSWERED_VIA });
    const opened = await this.api.request("POST", `${ROOT}/sessions`, { ticket, via: ANSWERED_VIA });
    this.id = opened.session;
  }

  isOpen() {
    return this.id !== "";
  }

  async nextPicture() {
    const response = await this.send("GET", `/frame?after=${encodeURIComponent(this.mark)}`, undefined, FRAME_TIMEOUT_MS);
    if (response.status === NOT_CHANGED) return null;
    const picture = await response.blob();
    this.mark = response.headers.get(MARK_HEADER) ?? "";
    return picture;
  }

  async watch(show, isShown = () => true) {
    let failures = 0;
    while (this.isOpen()) {
      if (!isShown()) return this.leave();
      try {
        const picture = await this.nextPicture();
        failures = 0;
        if (picture && this.isOpen()) show(picture);
      } catch (error) {
        if (!this.isOpen()) return undefined;
        failures += 1;
        if (SESSION_IS_OVER.includes(error.status) || failures >= MOST_FAILURES) {
          this.id = "";
          throw error;
        }
        await this.sleep(RETRY_MS);
      }
    }
    return undefined;
  }

  async take(tell) {
    while (this.isOpen()) {
      const view = await (await this.send("POST", "/take", {}, TAKE_TIMEOUT_MS)).json();
      tell(view);
      if (view.state !== TAKING) return view;
      await this.sleep(RETRY_MS);
    }
    return null;
  }

  hasEnoughRepeats() {
    return this.waiting.filter((event) => this.repeats.has(event)).length >= MOST_REPEATS;
  }

  dropRepeats() {
    this.waiting = this.waiting.filter((event) => !this.repeats.has(event));
  }

  dropOldMoves() {
    this.waiting = this.waiting.filter((event, place) => event.type !== "move" || this.waiting[place + 1]?.type === "up");
  }

  queue(event, isRepeat) {
    if (isRepeat && this.hasEnoughRepeats()) return;
    if (isRepeat) this.repeats.add(event);
    if (event.type === "move") this.dropOldMoves();
    this.waiting.push(event);
  }

  add(event, isRepeat = false) {
    this.queue(event, isRepeat);
    this.sending ??= this.sendWaiting().finally(() => { this.sending = null; });
    return this.sending;
  }

  async sendWaiting() {
    while (this.isOpen() && this.waiting.length) {
      const events = this.waiting.splice(0, MOST_EVENTS);
      this.number += 1;
      try {
        await this.sendBatch({ n: this.number, events });
      } catch (error) {
        this.waiting = [];
        throw error;
      }
    }
  }

  async sendBatch(batch, isAgain = false) {
    try {
      await this.send("POST", "/input", batch, INPUT_TIMEOUT_MS);
    } catch (error) {
      if (isAgain || error.status !== NO_CONNECTION) throw error;
      await this.sendBatch(batch, true);
    }
  }

  async letGo() {
    this.waiting = [];
    if (this.isOpen()) await this.send("POST", "/release", {}, INPUT_TIMEOUT_MS);
  }

  async leave() {
    if (!this.isOpen()) return;
    const leaving = this.send("POST", "/leave", {}, INPUT_TIMEOUT_MS);
    this.id = "";
    this.waiting = [];
    await leaving;
  }
}

class HolderFeed {
  constructor(api, tell, { sleep = sleepFor } = {}) {
    this.api = api;
    this.tell = tell;
    this.sleep = sleep;
    this.turn = 0;
  }

  stop() {
    this.turn += 1;
  }

  async start() {
    this.turn += 1;
    const turn = this.turn;
    let seen = "";
    while (turn === this.turn) {
      try {
        const view = await readState(this.api, seen, seen === "" ? 0 : STATE_WAIT_SECONDS);
        if (turn !== this.turn) return;
        const isAnswer = view.seen !== undefined;
        this.tell(isAnswer ? view : {});
        seen = isAnswer ? String(view.seen) : "";
        if (!isAnswer || (!view.enabled && view.state === FREE)) await this.sleep(STATE_RETRY_MS);
      } catch (error) {
        console.warn("couldn't ask who has Arty's PC:", error?.message);
        await this.sleep(STATE_RETRY_MS);
      }
    }
  }
}
return { MOST_TEXT, TAKING, HELD, PAUSED, FREE, holderLine, readState, handBack, PcSession, HolderFeed };
})();
const ownpcpage = (() => {
const { fill, h, sectionHead, showToast, twoStepButton, withBusy } = dom;
const { FREE, HELD, MOST_TEXT, PcSession, handBack, holderLine, readState } = ownpc;

const TITLE = "Arty's PC";
const EXPLAINED = "See Arty's own PC as it is now. Take over when you want to do a step yourself, such as signing in. Arty stops before its next step there and waits.";
const HANDED_BACK = "Arty has its PC back. It looks at the screen first and then carries on.";
const LEFT = "You left this page, so watching stopped. If you had the PC, Arty is still waiting for you to hand it back.";
const WHAT_ARTY_SEES = "What you type is not kept and not shown to Arty. What is still on the screen when you hand the PC back is what Arty will see, so close anything private first.";
const SPECIAL_KEYS = [["Enter", ["enter"]], ["Tab", ["tab"]], ["Esc", ["escape"]], ["\u232b", ["backspace"]], ["\u2190", ["left"]], ["\u2191", ["up"]],
  ["\u2193", ["down"]], ["\u2192", ["right"]], ["Ctrl+A", ["ctrl", "a"]], ["Ctrl+C", ["ctrl", "c"]], ["Ctrl+V", ["ctrl", "v"]], ["Ctrl+W", ["ctrl", "w"]]];
const KEYBOARD_NAMES = { Enter: "enter", Tab: "tab", Escape: "escape", Backspace: "backspace", Delete: "delete", Home: "home", End: "end",
  PageUp: "page_up", PageDown: "page_down", ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right" };
const PLAIN_KEY = /^[a-z0-9]$/;
const MOVE_GAP_MS = 60;
const SCROLL_STEP = 60;
const MOST_SCROLL = 10;
const RIGHT_BUTTON = 2;

const share = (value) => Math.min(1, Math.max(0, value));

function placeOn(box, event) {
  return { x: share((event.clientX - box.left) / box.width), y: share((event.clientY - box.top) / box.height) };
}

function keyEvent(event) {
  const held = [["ctrl", event.ctrlKey || event.metaKey], ["alt", event.altKey]].filter(([, isDown]) => isDown).map(([name]) => name);
  const named = KEYBOARD_NAMES[event.key];
  if (named) return { type: "key", keys: [...held, ...(event.shiftKey ? ["shift"] : []), named] };
  if (held.length) {
    const key = event.key.toLowerCase();
    return PLAIN_KEY.test(key) ? { type: "key", keys: [...held, ...(event.shiftKey ? ["shift"] : []), key] } : null;
  }
  return [...event.key].length === 1 ? { type: "text", text: event.key } : null;
}

class OwnPcPage {
  constructor(container, api, { session = new PcSession(api), now = () => Date.now() } = {}) {
    this.container = container;
    this.api = api;
    this.session = session;
    this.now = now;
    this.view = {};
    this.picture = "";
    this.movedAt = 0;
  }

  hasIt() {
    return this.view.state === HELD && this.view.here === true && this.session.isOpen();
  }

  act(event, isRepeat = false) {
    if (!this.hasIt()) return;
    this.session.add(event, isRepeat).catch((error) => this.say(error.message));
  }

  isShown() {
    return this.container.isConnected && !this.container.closest("[hidden]");
  }

  say(message) {
    if (this.container.isConnected) showToast(message);
  }

  build() {
    this.status = h("p", { class: "notice", role: "status" });
    this.screen = h("img", { class: "own-pc-screen", alt: "Arty's screen", draggable: "false", tabindex: "0" });
    this.rightClick = h("input", { type: "checkbox", "aria-label": "Tap is a right click" });
    this.typed = h("textarea", { rows: "2", maxlength: String(MOST_TEXT), "aria-label": "Text to type on Arty's PC", autocapitalize: "none", autocomplete: "off",
      autocorrect: "off", spellcheck: "false", placeholder: "Text to type there" });
    const type = h("button", { type: "button", class: "button", onclick: () => this.typeText() }, "Type it");
    const keys = SPECIAL_KEYS.map(([label, names]) => h("button", { type: "button", class: "button", onclick: () => this.act({ type: "key", keys: names }) }, label));
    this.hands = h("div", { class: "form" }, h("p", { class: "notice" }, WHAT_ARTY_SEES),
      h("label", { class: "toggle" }, h("span", {}, "Tap is a right click"), this.rightClick), this.typed, h("div", { class: "row" }, type),
      h("div", { class: "own-pc-keys" }, ...keys));
    this.watchButton = h("button", { type: "button", class: "button primary", onclick: () => withBusy(this.watchButton, () => this.startWatching()) }, "Watch");
    this.takeButton = twoStepButton("Take over", "Tap again to take over", () => this.takeOver(), "button primary");
    this.backButton = h("button", { type: "button", class: "button primary", onclick: () => withBusy(this.backButton, () => this.giveBack()) }, "Hand back");
    this.listen();
    fill(this.container, sectionHead(TITLE), h("p", { class: "notice" }, EXPLAINED), this.status,
      h("div", { class: "row" }, this.watchButton, this.takeButton, this.backButton), this.screen, this.hands);
  }

  listen() {
    const at = (event) => placeOn(this.screen.getBoundingClientRect(), event);
    const button = (event) => (this.rightClick.checked || event.button === RIGHT_BUTTON ? "right" : "left");
    this.screen.addEventListener("pointerdown", (event) => {
      if (!this.hasIt()) return;
      event.preventDefault();
      this.screen.focus({ preventScroll: true });
      this.screen.setPointerCapture(event.pointerId);
      this.pressed = button(event);
      this.act({ type: "down", button: this.pressed, ...at(event) });
    });
    this.screen.addEventListener("pointermove", (event) => {
      if (!this.hasIt() || this.now() - this.movedAt < MOVE_GAP_MS) return;
      this.movedAt = this.now();
      this.act({ type: "move", ...at(event) });
    });
    for (const ending of ["pointerup", "pointercancel"]) {
      this.screen.addEventListener(ending, (event) => {
        if (!this.pressed) return;
        this.act({ type: "up", button: this.pressed, ...at(event) });
        this.pressed = null;
      });
    }
    this.screen.addEventListener("contextmenu", (event) => { if (this.hasIt()) event.preventDefault(); });
    this.screen.addEventListener("wheel", (event) => {
      if (!this.hasIt() || !event.deltaY) return;
      event.preventDefault();
      const amount = Math.min(MOST_SCROLL, Math.max(1, Math.round(Math.abs(event.deltaY) / SCROLL_STEP)));
      this.act({ type: "scroll", direction: event.deltaY > 0 ? "down" : "up", amount, ...at(event) });
    }, { passive: false });
    this.screen.addEventListener("keydown", (event) => {
      const step = this.hasIt() ? keyEvent(event) : null;
      if (!step) return;
      event.preventDefault();
      this.act(step, event.repeat === true);
    });
    for (const ending of ["keyup", "blur"]) this.screen.addEventListener(ending, () => this.session.dropRepeats());
  }

  typeText() {
    const text = this.typed.value;
    if (!text || !this.hasIt()) return;
    this.typed.value = "";
    this.act({ type: "text", text });
  }

  show(view) {
    this.view = view;
    const isWatching = this.session.isOpen();
    const isSwitchedOff = view.enabled === false && view.state === FREE;
    this.status.textContent = isSwitchedOff ? "This is switched off in Arty's settings (pc_takeover)." : holderLine(view);
    this.watchButton.hidden = isWatching || view.enabled === false;
    this.takeButton.hidden = !isWatching || (view.state === HELD);
    this.takeButton.disabled = false;
    this.backButton.hidden = view.state === FREE || view.state === undefined || (view.state === HELD && !view.here);
    this.screen.hidden = !isWatching;
    this.hands.hidden = !this.hasIt();
  }

  async refresh() {
    try {
      this.show(await readState(this.api));
    } catch (error) {
      this.status.textContent = error.message;
    }
  }

  async startWatching() {
    await this.session.open();
    this.session.watch((picture) => this.showPicture(picture), () => this.isShown()).catch((error) => {
      this.say(error.message);
      return this.refresh();
    });
    await this.refresh();
  }

  showPicture(picture) {
    const before = this.picture;
    this.picture = URL.createObjectURL(picture);
    this.screen.setAttribute("src", this.picture);
    if (before) URL.revokeObjectURL(before);
  }

  async takeOver() {
    try {
      await this.session.take((view) => this.show(view));
    } catch (error) {
      this.say(error.message);
      await this.refresh();
    }
  }

  async giveBack() {
    await this.session.letGo().catch((error) => console.warn("couldn't let go first:", error?.message));
    this.show(await handBack(this.api));
    showToast(HANDED_BACK);
  }

  async leave() {
    const wasOpen = this.session.isOpen();
    if (this.picture) URL.revokeObjectURL(this.picture);
    this.picture = "";
    this.pressed = null;
    await this.session.leave().catch((error) => console.warn("couldn't say that watching stopped:", error?.message));
    if (wasOpen && this.container.isConnected) {
      showToast(LEFT);
      await this.refresh();
    }
  }
}

function renderOwnPc(container, api) {
  const page = new OwnPcPage(container, api);
  page.build();
  page.show({});
  const whenHidden = () => {
    if (!container.isConnected) document.removeEventListener("visibilitychange", whenHidden);
    if (document.hidden || !container.isConnected) page.leave();
  };
  document.addEventListener("visibilitychange", whenHidden);
  return page.refresh();
}
return { placeOn, keyEvent, OwnPcPage, renderOwnPc };
})();
const settingsfields = (() => {
const { h } = dom;

const NOT_PICKED = "Nothing picked";
const USUAL = "usual";
const ONLINE_PREFIX = "remote/online/";
const FIELD_WORDS = { temperature: "Variety (temperature)", top_k: "Words to pick from (top_k)", top_p: "Likely words only (top_p)",
  min_p: "Least likely word (min_p)", presence_penalty: "New subjects (presence_penalty)" };
let made = 0;

function newId(what) {
  made += 1;
  return `settings-${what}-${made}`;
}

function linesOf(text) {
  return String(text ?? "").split("\n").map((line) => line.trim()).filter(Boolean);
}

function numberOf(text) {
  const typed = String(text ?? "").trim();
  if (!typed) return null;
  const found = Number(typed.replace(",", "."));
  return Number.isFinite(found) ? found : typed;
}

function inNameOrder(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return value;
  return Object.fromEntries(Object.keys(value).sort().map((name) => [name, inNameOrder(value[name])]));
}

function isSame(first, second) {
  return JSON.stringify(inNameOrder(first)) === JSON.stringify(inNameOrder(second));
}

function problemLine() {
  return h("p", { id: newId("problem"), class: "error-text", role: "alert", hidden: true });
}

function tellProblem(line, controls, message) {
  line.textContent = message;
  line.hidden = !message;
  for (const control of controls) control.setAttribute("aria-invalid", message ? "true" : "false");
}

function described(props, ...lines) {
  return { ...props, "aria-describedby": lines.filter(Boolean).map((line) => line.id).join(" ") };
}

function inputLine(label, value, props = {}, line = problemLine()) {
  const input = h("input", described({ type: "text", autocapitalize: "none", autocomplete: "off", spellcheck: "false", ...props }, line));
  input.value = String(value ?? "");
  const labelled = h("label", {}, label, input);
  return { input, line, labelled, element: h("div", {}, labelled, line), tell: (message) => tellProblem(line, [input], message) };
}

function pickLine(label, options, value, ...lines) {
  const select = h("select", lines.length ? described({}, ...lines) : {},
    options.map(([key, words]) => h("option", { value: key, selected: key === value }, words)));
  select.value = value;
  return { select, element: h("label", {}, label, select) };
}

function tick(label, isOn, props = {}, ...lines) {
  const box = h("input", described({ type: "checkbox", checked: isOn, ...props }, ...lines));
  box.checked = isOn;
  return { box, element: h("label", { class: "toggle" }, h("span", {}, label), box) };
}

function helpLine(setting) {
  return setting.help ? h("p", { id: newId("help"), class: "notice" }, setting.help) : null;
}

function namesOf(models, extra) {
  const known = models.map(({ name, label, tier_label: tier }) => [name, `${label && label !== name ? `${label} (${name})` : name}${tier ? `. ${tier}` : ""}`]);
  return [...known, ...extra.filter((name) => name && !models.some((model) => model.name === name)).map((name) => [name, name])];
}

function switchField(setting) {
  const line = problemLine();
  const help = helpLine(setting);
  const { box, element } = tick(setting.label, setting.value === true, { disabled: setting.fixed.length > 0 }, help, line);
  return { element: h("div", {}, element, help, line), controls: [box], line, read: () => box.checked };
}

function numberField(setting) {
  const help = helpLine(setting);
  const { low, high, unit } = setting.limits;
  const { input, element, line } = inputLine(`${setting.label} (${low} to ${high}${unit ? ` ${unit}` : ""})`, setting.value, { inputmode: "numeric" });
  return { element: h("div", {}, element, help), controls: [input], line, read: () => numberOf(input.value) };
}

function pickField(setting, options) {
  const line = problemLine();
  const help = helpLine(setting);
  const { select, element } = pickLine(setting.label, options, setting.value ?? "", help, line);
  return { element: h("div", {}, element, help, line), controls: [select], line, read: () => select.value };
}

function modelField(setting, view) {
  const none = setting.limits.required ? [] : [["", NOT_PICKED]];
  return pickField(setting, [...none, ...namesOf(view.models, [setting.value])]);
}

function onlineModelField(setting, view) {
  const providers = view.settings.find((found) => found.name === "providers")?.value ?? {};
  const options = Object.entries(providers).flatMap(([id, provider]) =>
    provider.models.map((model) => [`${ONLINE_PREFIX}${id}/${model.model}`, `${model.label || model.model} (${provider.name})`]));
  const isGone = setting.value && !options.some(([name]) => name === setting.value);
  return pickField(setting, [["", NOT_PICKED], ...options, ...(isGone ? [[setting.value, setting.value]] : [])]);
}

function ticksField(setting, options) {
  const line = problemLine();
  const help = helpLine(setting);
  const value = setting.value ?? [];
  const ticks = options.map(([name, words]) => ({ name, ...tick(words, value.includes(name), {}, line) }));
  return { element: h("fieldset", { class: "form" }, h("legend", {}, setting.label), help, ticks.map(({ element }) => element), line),
    controls: ticks.map(({ box }) => box), line,
    read: () => {
      const ticked = ticks.filter(({ box }) => box.checked).map(({ name }) => name);
      return [...value.filter((name) => ticked.includes(name)), ...ticked.filter((name) => !value.includes(name))];
    } };
}

function linesField(setting) {
  const value = setting.value ?? [];
  const fixed = value.filter((entry) => setting.fixed.includes(entry));
  const line = problemLine();
  const help = helpLine(setting);
  const area = h("textarea", described({ rows: "5", autocapitalize: "none", spellcheck: "false" }, help, line));
  area.value = value.filter((entry) => !fixed.includes(entry)).join("\n");
  return { element: h("div", {}, h("label", {}, `${setting.label} (one a line)`, area), help,
    fixed.length ? h("p", { class: "notice" }, `Always on this list: ${fixed.join(", ")}.`) : null,
    setting.readings?.length ? h("p", { class: "notice" }, `Arty reads these as: ${setting.readings.join("; ")}.`) : null, line),
  controls: [area], line, read: () => [...fixed, ...linesOf(area.value).filter((entry) => !fixed.includes(entry))] };
}

function tableField(setting, view, itemOf) {
  const value = setting.value ?? {};
  const line = problemLine();
  const help = helpLine(setting);
  const items = namesOf(view.models, Object.keys(value)).map(([name, words]) => ({ name, ...itemOf(words, value[name]) }));
  return { element: h("fieldset", { class: "form" }, h("legend", {}, setting.label), help, items.map((item) => item.element), line),
    controls: items.flatMap((item) => item.controls), line, items,
    read: () => Object.fromEntries(items.map((item) => [item.name, item.read()]).filter(([, found]) => found !== null)) };
}

function labelItem(words, value) {
  const { input, element, tell } = inputLine(words, value);
  return { element, controls: [input], tell, read: () => input.value.trim() || null };
}

function numberItem(words, value) {
  const { input, element, tell } = inputLine(words, value, { inputmode: "numeric", placeholder: USUAL });
  return { element, controls: [input], tell, read: () => numberOf(input.value) };
}

function samplingItem(fields) {
  return (words, value) => {
    const line = problemLine();
    const inputs = Object.entries(fields).map(([name, [low, high]]) => ({ name,
      ...inputLine(`${FIELD_WORDS[name] ?? name}, ${low} to ${high}`, value?.[name], { inputmode: "decimal", placeholder: USUAL }, line) }));
    const controls = inputs.map(({ input }) => input);
    const element = h("details", {}, h("summary", {}, words), h("div", { class: "form" }, inputs.map(({ labelled }) => labelled), line));
    const others = Object.fromEntries(Object.entries(value ?? {}).filter(([name]) => !(name in fields)));
    return { element, controls,
      tell: (message) => {
        if (message) element.open = true;
        tellProblem(line, controls, message);
      },
      read: () => {
        const typed = Object.fromEntries(inputs.map(({ name, input }) => [name, numberOf(input.value)]).filter(([, found]) => found !== null));
        return Object.keys({ ...typed, ...others }).length ? { ...typed, ...others } : null;
      } };
  };
}

const KINDS = {
  switch: switchField,
  number: numberField,
  model: modelField,
  online_model: onlineModelField,
  models: (setting, view) => ticksField(setting, namesOf(view.models, setting.value ?? [])),
  choices: (setting) => ticksField(setting, setting.limits.choices.map((name) => [name, name])),
  names: linesField,
  rules: linesField,
  model_labels: (setting, view) => tableField(setting, view, labelItem),
  model_numbers: (setting, view) => tableField(setting, view, numberItem),
  model_sampling: (setting, view) => tableField(setting, view, samplingItem(setting.limits.fields)),
};

function settingField(setting, view, kinds = {}) {
  const build = kinds[setting.kind] ?? KINDS[setting.kind];
  if (!build) return null;
  const field = build(setting, view);
  const start = field.read();
  return Object.assign(field, { name: setting.name, hasChanged: () => !isSame(field.read(), start) });
}

function clearProblems(fields) {
  for (const field of fields) {
    tellProblem(field.line, field.items ? [] : field.controls, "");
    for (const item of field.items ?? []) item.tell("");
  }
}

function placedProblem(fields, key, message) {
  const field = fields.find((found) => key === found.name || key.startsWith(`${found.name}/`));
  if (!field) return null;
  const about = key.slice(field.name.length + 1);
  const item = field.items?.find((found) => found.name === about);
  if (item) item.tell(message);
  else tellProblem(field.line, field.items ? [] : field.controls, about ? `${about}: ${message}` : message);
  return (item ?? field).controls[0] ?? field.line;
}

function placeProblems(fields, problems) {
  const places = Object.entries(problems).map(([key, message]) => ({ message, control: placedProblem(fields, key, message) }));
  places.find(({ control }) => control)?.control.focus?.();
  return places.filter(({ control }) => !control).map(({ message }) => message);
}
return { newId, linesOf, numberOf, isSame, problemLine, tellProblem, described, inputLine, pickLine, tick, settingField, clearProblems, placeProblems };
})();
const connectionfields = (() => {
const { fill, h, withBusy } = dom;
const { inputLine, isSame, linesOf, numberOf, pickLine, problemLine, tellProblem } = settingsfields;

const STYLE_WORDS = { chat: "Chat completions (most services)", messages: "Messages" };
const DEFAULT_TIMEOUT_SECONDS = 60;
const KEY_KEPT = "saved, leave empty to keep it";
const KEY_NEEDED = "the key this service gave you";
const NEEDS_SHORT_NAME = "Give this connection a short name first.";
const SAME_SHORT_NAME = "Another connection already has this short name.";
const TESTING = "Asking the service one short question...";
const EMPTY_MODEL = { model: "", label: "", input_price: null, output_price: null };

function headersOf(text) {
  return Object.fromEntries(linesOf(text).map((line) => {
    const colon = line.indexOf(":");
    return colon < 0 ? [line, ""] : [line.slice(0, colon).trim(), line.slice(colon + 1).trim()];
  }));
}

function modelRow(model, onRemove) {
  const name = inputLine("Model name at the service", model.model);
  const label = inputLine("Name you see", model.label);
  const input = inputLine("Price of a million tokens it reads", model.input_price, { inputmode: "decimal" });
  const output = inputLine("Price of a million tokens it writes", model.output_price, { inputmode: "decimal" });
  const row = { read: () => ({ model: name.input.value.trim(), label: label.input.value.trim() || null,
    input_price: numberOf(input.input.value), output_price: numberOf(output.input.value) }) };
  row.element = h("fieldset", { class: "form" }, h("legend", {}, "Model"), name.element, label.element, input.element, output.element,
    h("button", { type: "button", class: "button", onclick: () => onRemove(row) }, "Remove this model"));
  return row;
}

function modelRows(models) {
  const list = h("div", { class: "form" });
  let rows = [];
  const showRows = () => list.replaceChildren(...rows.map((row) => row.element));
  const remove = (gone) => {
    rows = rows.filter((row) => row !== gone);
    showRows();
  };
  const add = (model) => {
    rows = [...rows, modelRow(model, remove)];
    showRows();
  };
  models.forEach(add);
  const more = h("button", { type: "button", class: "button", onclick: () => add(EMPTY_MODEL) }, "Add a model");
  return { element: h("div", {}, list, more), read: () => rows.map((row) => row.read()) };
}

function connectionInputs(saved, view, line) {
  const keptHeaders = saved?.header_names?.length ? ` Saved: ${saved.header_names.join(", ")}. Leave empty to keep them.` : "";
  const headers = h("textarea", { rows: "2", autocapitalize: "none", spellcheck: "false" });
  headers.value = "";
  return {
    name: inputLine("Name", saved?.name, { autocapitalize: "words" }),
    address: inputLine("Address", saved?.address, { inputmode: "url", placeholder: "https://api.example.com/v1" }, line),
    style: pickLine("How it talks", view.styles.map((found) => [found, STYLE_WORDS[found] ?? found]), saved?.style ?? view.styles[0]),
    key: inputLine("Key", "", { type: "password", placeholder: saved?.has_key ? KEY_KEPT : KEY_NEEDED }),
    headers: { input: headers, element: h("label", {}, `Extra headers, one a line, such as X-Team: home.${keptHeaders}`, headers) },
    models: modelRows(saved?.models ?? [EMPTY_MODEL]),
    cap: inputLine("Most it may cost in a month (empty means no limit)", saved?.monthly_cap, { inputmode: "decimal" }),
    timeout: inputLine("Seconds to wait for an answer", saved?.timeout_seconds ?? DEFAULT_TIMEOUT_SECONDS, { inputmode: "decimal" }),
    limit: pickLine("Name of its reply limit", view.reply_limit_fields.map((found) => [found, found]), saved?.reply_limit_field ?? view.reply_limit_fields[0]),
  };
}

function typedIn(inputs) {
  return { name: inputs.name.input.value.trim(), address: inputs.address.input.value.trim(), style: inputs.style.select.value,
    models: inputs.models.read(), monthly_cap: numberOf(inputs.cap.input.value), timeout_seconds: numberOf(inputs.timeout.input.value),
    reply_limit_field: inputs.limit.select.value };
}

function secretsIn(inputs) {
  const key = inputs.key.input.value.trim();
  const headers = headersOf(inputs.headers.input.value);
  return { ...(key ? { key } : {}), ...(Object.keys(headers).length ? { headers } : {}) };
}

function questionFor(sentences, test) {
  const yes = h("button", { type: "button", class: "button" }, "Yes, test it");
  yes.addEventListener("click", () => withBusy(yes, () => test(sentences)));
  return [`${sentences.join(" ")} `, yes];
}

function testButton(api, card, draft) {
  const outcome = h("p", { class: "notice", role: "status" });
  const button = h("button", { type: "button", class: "button" }, "Test this connection");
  const test = async (agreed) => {
    card.tell(card.name ? "" : NEEDS_SHORT_NAME);
    if (!card.name) return;
    fill(outcome, TESTING);
    try {
      fill(outcome, (await api.testConnection(card.name, draft(), agreed)).message);
    } catch (error) {
      const asks = error.answer?.type === "needs_yes" ? error.answer.asks : null;
      fill(outcome, ...(asks ? questionFor(asks.map((ask) => ask.sentence), test) : [error.message]));
    }
  };
  button.addEventListener("click", () => withBusy(button, () => test()));
  return { button, outcome };
}

function connectionCard(id, saved, view, api, onRemove) {
  const line = problemLine();
  const shortName = saved ? null : inputLine("Short name (small letters, digits and -)", "");
  const inputs = connectionInputs(saved, view, line);
  const start = typedIn(inputs);
  const draft = () => ({ ...typedIn(inputs), ...secretsIn(inputs) });
  const card = {
    controls: [shortName?.input, inputs.name.input, inputs.address.input].filter(Boolean),
    get name() { return shortName ? shortName.input.value.trim() : id; },
    read: () => (saved && isSame(draft(), start) ? saved : draft()),
    tell: (message) => {
      if (message) card.element.open = true;
      tellProblem(line, [], message);
    },
  };
  const { button, outcome } = testButton(api, card, draft);
  const { name, address, style, key, headers, models, cap, timeout, limit } = inputs;
  card.element = h("details", { class: "card", open: !saved }, h("summary", {}, saved ? `${saved.name} (${id})` : "New connection"),
    h("div", { class: "form" }, shortName?.element, [name, address, style, key, headers, models, cap, timeout, limit].map(({ element }) => element),
      h("div", { class: "row" }, button, h("button", { type: "button", class: "button", onclick: () => onRemove(card) }, "Remove this connection")), outcome));
  return card;
}

function connectionsField(setting, view, api) {
  const line = problemLine();
  const list = h("div", { class: "form" });
  const field = { controls: [], line, items: [], read: () => Object.fromEntries(field.items.map((card) => [card.name, card.read()])) };
  const showCards = (cards) => {
    field.items = cards;
    list.replaceChildren(...cards.map((card) => card.element));
  };
  const remove = (gone) => showCards(field.items.filter((card) => card !== gone));
  const add = (id, saved) => {
    const card = connectionCard(id, saved, view, api, remove);
    showCards([...field.items, card]);
    return card;
  };
  Object.entries(setting.value ?? {}).forEach(([id, saved]) => add(id, saved));
  const more = h("button", { type: "button", class: "button", onclick: () => add("", null).controls[0].focus?.() }, "Add a connection");
  field.hasOwnProblem = () => {
    const names = field.items.map((card) => card.name);
    const wrong = field.items.find((card, place) => !card.name || names.indexOf(card.name) !== place);
    wrong?.tell(wrong.name ? SAME_SHORT_NAME : NEEDS_SHORT_NAME);
    wrong?.controls[0].focus?.();
    return Boolean(wrong);
  };
  field.element = h("fieldset", { class: "form" }, h("legend", {}, setting.label), h("p", { class: "notice" }, setting.help), list, more, line);
  return field;
}
return { headersOf, connectionsField };
})();
const extraruntimes = (() => {
const { fill, formatMoment, fromUnixSeconds, h, showToast, withBusy } = dom;

const ABOUT = "Programs of other projects that can run a model in place of the engine's normal runtime. Every model stays on the normal one until you choose otherwise. Names, requirements and reasons on this page come from the engine, not from Arty.";
const NONE_LISTED = "The engine lists no extra runtimes.";
const NO_BEST = "The engine marks none as the best pick for this machine, so the normal runtime stays the best choice.";
const SWITCHED_OFF = "Installing and using extra runtimes is switched off. To turn it on, put \"extra_runtimes\": true in the engine's own engine.json and restart the engine.";
const NOT_READY = "Not ready yet";
const NOT_ALL_MET = "Not every requirement is met for certain.";
const NO_MODEL = "Pick a model";
const PICK_FIRST = "Pick a model above to use a runtime for it or to go back.";
const NEEDS_APPROVAL = "needs_approval";
const STATES = {
  met: { mark: "\u2713", words: "Met", look: "met" },
  "not met": { mark: "\u2715", words: "Not met", look: "not-met" },
  "not sure": { mark: "?", words: "Not sure", look: "not-sure" },
};

function alertLine(message) {
  return h("p", { class: "error-text", role: "alert" }, message);
}

function pressed(label, props, work) {
  const button = h("button", { type: "button", class: "button", ...props }, label);
  button.addEventListener("click", () => withBusy(button, work));
  return button;
}

function inItsWords(text) {
  return text ? `The engine says: "${text}"` : "";
}

function requirementLine({ needs, has, status }) {
  const { mark, words, look } = STATES[status] ?? STATES["not sure"];
  return h("li", {}, h("strong", { class: `requirement-state ${look}` }, `${mark} ${words}`), ` Needs ${needs || "something the engine doesn't name"}. This machine: ${has || "not told"}`);
}

function isNotReady({ installed, greyed_out: isGreyedOut, can_be_installed: canBeInstalled, install_note: note }) {
  return !installed && !canBeInstalled && (!isGreyedOut || Boolean(note));
}

function sizeWords(megabytes) {
  if (megabytes === null) return "";
  return `Download: ${megabytes ? `${megabytes} MB` : "less than 1 MB"}`;
}

function factsOf(runtime) {
  return [runtime.version && `Version ${runtime.version}`, sizeWords(runtime.download_mb), runtime.licence && `Licence: ${runtime.licence}`, runtime.licence_notice,
    runtime.official_project && `Project: ${runtime.official_project}`, runtime.reads.length ? `Reads: ${runtime.reads.map((ending) => `.${ending}`).join(", ")} files` : "",
    runtime.not_stated.length ? `Its maker doesn't state: ${runtime.not_stated.join(", ")}` : ""].filter(Boolean);
}

function modelLines(runtime, models) {
  const labelOf = (name) => models.find((model) => model.name === name)?.label ?? name;
  return [runtime.models.length ? h("p", {}, `Used by: ${runtime.models.map(labelOf).join(", ")}`) : null,
    ...Object.entries(runtime.went_back).map(([name, why]) => h("p", { class: "notice" }, `${labelOf(name)} went back to the normal runtime. ${inItsWords(why)}`))];
}

function noteLines({ installed, greyed_out: isGreyedOut, why_not: why, install_note: installNote, start_note: startNote, ...rest }) {
  const notReady = isNotReady({ installed, greyed_out: isGreyedOut, install_note: installNote, ...rest });
  const shown = notReady ? [installNote] : [];
  const others = [...new Set([installed ? "" : installNote, startNote])].filter((note) => note && !shown.includes(note));
  return [isGreyedOut && !(why && shown.includes(why)) ? h("p", {}, "Can't be picked. ", inItsWords(why) || NOT_ALL_MET) : null,
    notReady ? h("p", {}, `${NOT_READY}. ${inItsWords(installNote)}`) : null, others.map((note) => h("p", {}, inItsWords(note)))];
}

function installLines({ installing, last_install: last }) {
  if (installing) return h("p", { class: "notice", role: "status" }, `${installing.name} is being installed. That can take long. Press Check again to see whether it is done.`);
  if (!last) return null;
  return last.ok ? h("p", { class: "notice", role: "status" }, `${last.name} was installed.`) : alertLine(`Installing ${last.name} failed or broke off. ${last.message}`);
}

function askFirst(outcome, message, onYes) {
  const question = h("div", { class: "card", role: "group", "aria-label": "Are you sure?", tabindex: "-1" }, h("p", {}, message),
    h("div", { class: "row" }, pressed("Yes, install it", { class: "button primary" }, onYes),
      h("button", { type: "button", class: "button", onclick: () => fill(outcome) }, "No, leave it")));
  fill(outcome, question);
  question.focus?.({ preventScroll: true });
  question.scrollIntoView?.({ block: "nearest" });
}

async function change(api, sent, outcome, done) {
  fill(outcome);
  try {
    await api.changeExtraRuntimes(sent);
  } catch (error) {
    const asked = error.answer?.error;
    if (asked?.type === NEEDS_APPROVAL) askFirst(outcome, asked.message, () => change(api, { ...sent, agreed: asked.agree }, outcome, done));
    else fill(outcome, alertLine(error.message));
    return;
  }
  done();
}

function runtimeCard({ api, listing, model, again }, runtime) {
  const outcome = h("div", {});
  const { id, name, installed } = runtime;
  const isBest = listing.best_pick.id === id;
  const canInstall = listing.switched_on && runtime.can_be_installed && !runtime.greyed_out && !listing.installing;
  const canUse = listing.switched_on && !runtime.greyed_out && !runtime.start_note && Boolean(model);
  const used = () => {
    showToast(`${model.label} runs on ${name} from its next start.`);
    again();
  };
  const use = () => change(api, { action: "use", id, model: model.name }, outcome, used);
  const install = () => change(api, { action: "install", id }, outcome, again);
  const button = installed ? pressed("Use for this model", { disabled: !canUse, "aria-label": `Use ${name} for this model` }, use)
    : pressed("Install", { disabled: !canInstall, "aria-label": `Install ${name}` }, install);
  const notReady = isNotReady(runtime);
  const marks = [isBest ? "Best pick" : "", installed ? "Installed" : "", notReady ? NOT_READY : ""].filter(Boolean);
  return h("section", { class: `card runtime${runtime.greyed_out || notReady ? " unavailable" : ""}` }, h("h3", {}, name),
    marks.length ? h("p", { class: "runtime-marks" }, marks.map((mark) => h("strong", {}, mark))) : null,
    runtime.summary ? h("p", {}, runtime.summary) : null,
    isBest && listing.best_pick.why ? h("p", {}, inItsWords(listing.best_pick.why)) : null,
    modelLines(runtime, listing.models), noteLines(runtime),
    h("ul", { class: "requirements" }, runtime.requirements.map(requirementLine)),
    factsOf(runtime).map((fact) => h("p", { class: "runtime-fact" }, fact)),
    h("div", { class: "row" }, button), outcome);
}

function modelPicker(models, model, onPick) {
  const select = h("select", { onchange: () => onPick(select.value) },
    [{ name: "", label: NO_MODEL }, ...models].map(({ name, label }) => h("option", { value: name, selected: name === (model?.name ?? "") }, label)));
  select.value = model?.name ?? "";
  return h("label", {}, "For which model", select);
}

function extraRuntimesParts({ api, listing, picked, open }) {
  const model = listing.models.find(({ name }) => name === picked) ?? null;
  const outcome = h("div", {});
  const again = () => open(picked);
  const check = () => open(picked, () => api.changeExtraRuntimes({ action: "check", ...(picked ? { model: picked } : {}) }));
  const isNormal = () => {
    showToast(`${model.label} runs on the normal runtime from its next start.`);
    again();
  };
  const normal = () => change(api, { action: "normal", model: model.name }, outcome, isNormal);
  const readAt = formatMoment(fromUnixSeconds(listing.read_at));
  const isEmpty = !listing.runtimes.length;
  return [h("p", { class: "notice" }, ABOUT), installLines(listing),
    listing.switched_on ? null : h("p", { class: "notice" }, `${SWITCHED_OFF} ${inItsWords(listing.switch_note)}`),
    h("div", { class: "form" }, modelPicker(listing.models, model, (name) => open(name)), model ? null : h("p", { class: "notice" }, PICK_FIRST),
      h("div", { class: "row" }, pressed("Check again", {}, check), pressed("Back to the normal runtime", { disabled: !model }, normal)),
      readAt ? h("p", { class: "notice" }, `The engine last read this machine: ${readAt}`) : null, outcome),
    isEmpty ? h("p", { class: "notice" }, NONE_LISTED) : null,
    isEmpty || listing.best_pick.id ? null : h("p", { class: "notice" }, `${NO_BEST} ${inItsWords(listing.best_pick.why)}`),
    ...listing.runtimes.map((runtime) => runtimeCard({ api, listing, model, again }, runtime))].filter(Boolean);
}
return { extraRuntimesParts };
})();
const homedevices = (() => {
const { h } = dom;
const { inputLine, newId, problemLine, tellProblem, tick } = settingsfields;

const USE = "allowed";
const CHANGE = "may change";
const SEARCH_FROM = 20;
const NO_DEVICES = "Home Assistant has no devices Arty could show.";
const NO_MATCH = "No device matches.";

const wordsIn = (text) => text.toLowerCase().split(/\s+/).filter(Boolean);

function deviceItem(device, value) {
  const line = problemLine();
  const name = h("h3", { id: newId("device"), class: "card-title" }, device.name);
  const facts = h("p", { class: "device-facts" }, [device.room, device.kind, device.id].filter(Boolean).join(", "));
  const may = h("p", { id: newId("may") }, device.may);
  const use = tick(`Arty may use ${device.name}`, Boolean(value), {}, may, line);
  const change = device.change ? tick(device.change, value === CHANGE, {}, name, line) : null;
  const showSecondTick = () => {
    if (!change) return;
    change.element.hidden = !use.box.checked;
    if (!use.box.checked) change.box.checked = false;
  };
  use.box.addEventListener("change", showSecondTick);
  showSecondTick();
  const element = h("div", { class: "card home-device", role: "group", "aria-labelledby": name.id }, name, facts, may, use.element, change?.element, line);
  const controls = [use, change].filter(Boolean).map(({ box }) => box);
  const found = `${device.name} ${device.room} ${device.kind} ${device.id}`.toLowerCase();
  return { name: device.id, element, controls, matches: (words) => words.every((word) => found.includes(word)),
    tell: (message) => {
      if (message) element.hidden = false;
      tellProblem(line, controls, message);
    },
    read: () => {
      if (!use.box.checked) return null;
      return change?.box.checked ? CHANGE : USE;
    } };
}

function deviceSearch(items) {
  const typed = inputLine("Search by name, room or kind", "", { type: "search" });
  const count = h("p", { class: "notice", role: "status" });
  const search = () => {
    const words = wordsIn(typed.input.value);
    for (const item of items) item.element.hidden = !item.matches(words);
    const seen = items.filter((item) => !item.element.hidden).length;
    count.textContent = seen ? `${words.length ? `${seen} of ` : ""}${items.length} devices` : NO_MATCH;
  };
  search();
  typed.input.addEventListener("input", search);
  typed.input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") event.preventDefault();
  });
  return [typed.element, count];
}

function homeDevicesField(setting, view) {
  const { devices = [], notes = [] } = view;
  const value = setting.value ?? {};
  const line = problemLine();
  const items = devices.map((device) => deviceItem(device, value[device.id]));
  return { element: h("div", { class: "form" }, h("p", { class: "notice" }, setting.help),
    view.home_answers === false ? h("p", { class: "error-text", role: "alert" }, view.why_no_list) : null, notes.map((note) => h("p", { class: "notice" }, note)),
    view.home_answers !== false && !items.length ? h("p", { class: "notice" }, NO_DEVICES) : null,
    items.length > SEARCH_FROM ? deviceSearch(items) : null, line, items.map((item) => item.element)),
  controls: items.flatMap((item) => item.controls), line, items,
  read: () => Object.fromEntries(items.map((item) => [item.name, item.read()]).filter(([, found]) => found !== null)) };
}
return { homeDevicesField };
})();
const modelshelf = (() => {
const { ANSWERED_VIA } = api;
const { fill, h, showToast, withBusy } = dom;

const ABOUT = "The models on your engine's disk. A model in use can't be removed.";
const DISK_NOT_SEEN = "Arty can't see how much room the engine's disk has. Check that before you download.";
const BEST_FIRST = "Best for this machine first.";
const OFFER_FITS = { fits: "Fits this machine", partly: "Fits partly: the rest runs from ordinary memory", unknown: "Not known whether it fits" };
const NONE_HERE = "The engine has no model yet.";
const NEEDS_APPROVAL = "needs_approval";
const LOOK_AGAIN_MS = 2000;
const GB = 1e9;
const MB = 1e6;
const WHOLE = 100;
const REMOVED = "Removed.";
const CARD_FITS = { true: "Fits there when nothing else is loaded", false: "Doesn't fit there", null: "Not known whether it fits there" };
const CARD_WAITS = "It is loaded on another card now and moves the next time it is loaded.";
const PICK_A_CARD = "Set the graphics card to:";
const CARD_CHANGED = "Changed. You can undo it under Earlier changes.";
const MAY_HAVE_WORKED = "Arty's answer got lost, so it may have worked or still be going on: check the list on this page.";
const NOT_SENT = "That wasn't sent, so nothing changed.";
const GATEWAY_GAVE_UP = new Set([502, 504, 520, 524, 527, 528, 529]);
const BARE_SERVER_ERROR = 500;
const FIRST_REFUSAL = 300;
const LOST = "Arty can't be reached right now. The download may still go on. Trying again.";

function alertLine(message) {
  return h("p", { class: "error-text", role: "alert" }, message);
}

function noticeLine(message) {
  return h("p", { class: "notice", role: "status" }, message);
}

function pressed(label, props, work) {
  const button = h("button", { type: "button", class: "button", ...props }, label);
  button.addEventListener("click", () => withBusy(button, work));
  return button;
}

function sizeWords(bytes) {
  if (!bytes) return "size not known";
  if (bytes >= GB) return `${(bytes / GB).toFixed(1)} GB`;
  return bytes >= MB ? `${Math.round(bytes / MB)} MB` : "less than 1 MB";
}

function fitWords(fits, cardBytes) {
  if (fits === null) return "";
  const memory = `the ${sizeWords(cardBytes)} of graphics memory set for models`;
  return fits ? `Fits ${memory}` : `Doesn't fit ${memory}, so it runs partly on the processor and is slow`;
}

function progressWords({ name, total, completed }) {
  if (!total) return `${name} is being downloaded. The engine hasn't told a size yet.`;
  return `${name} is being downloaded: ${completed ? sizeWords(completed) : "0 MB"} of ${sizeWords(total)}, ${Math.floor((completed / total) * WHOLE)}%.`;
}

function lastLine({ name, ok, cancelled, message }) {
  if (ok) return noticeLine(`${name} was downloaded. You can pick it under Models.`);
  return cancelled ? noticeLine(`${name} was not downloaded. ${message}`) : alertLine(`${name} was not downloaded. ${message}`);
}

function askFirst(outcome, message, yes, onYes) {
  const question = h("div", { class: "card", role: "group", "aria-label": "Are you sure?", tabindex: "-1" }, h("p", {}, message),
    h("div", { class: "row" }, pressed(yes, { class: "button primary" }, onYes),
      h("button", { type: "button", class: "button", onclick: () => fill(outcome) }, "No, leave it")));
  fill(outcome, question);
  question.focus?.({ preventScroll: true });
  question.scrollIntoView?.({ block: "nearest" });
}

function isAnswerLost({ status, isAway, answer }) {
  if (isAway || answer?.refused) return false;
  if (status === BARE_SERVER_ERROR) return !answer?.error?.message;
  return !(status >= FIRST_REFUSAL) || GATEWAY_GAVE_UP.has(status);
}

async function change(api, sent, yes, outcome, done, reread) {
  let answer;
  fill(outcome);
  try {
    answer = await api.changeEngineModels(sent);
  } catch (error) {
    const asked = error.answer?.error;
    const isMeantToChange = Boolean(sent.agreed) || sent.action === "cancel";
    if (asked?.type === NEEDS_APPROVAL) askFirst(outcome, asked.message, yes, () => change(api, { ...sent, agreed: asked.agree }, yes, outcome, done, reread));
    else if (isMeantToChange && error.neverSent) fill(outcome, alertLine(`${NOT_SENT} ${error.message}`));
    else if (isMeantToChange && isAnswerLost(error)) {
      showToast(MAY_HAVE_WORKED);
      if (outcome.isConnected) reread();
    } else fill(outcome, alertLine(error.message));
    return;
  }
  done(answer);
}

function watch(api, line, open) {
  const look = async () => {
    if (!line.isConnected) return;
    try {
      const { downloading } = await api.modelDownload();
      if (!line.isConnected) return;
      if (!downloading) {
        open();
        return;
      }
      line.textContent = progressWords(downloading);
    } catch {
      line.textContent = LOST;
    }
    setTimeout(look, LOOK_AGAIN_MS);
  };
  setTimeout(look, LOOK_AGAIN_MS);
}

function runningCard(api, downloading, open) {
  const outcome = h("div", {});
  const line = h("p", {}, progressWords(downloading));
  const cancel = () => change(api, { action: "cancel", model: downloading.name }, "", outcome, open, open);
  watch(api, line, open);
  return h("section", { class: "card" }, h("h3", {}, "Download"), line, h("div", { class: "row" }, pressed("Cancel the download", {}, cancel)), outcome);
}

function offerSize({ bytes, is_estimated: isEstimated }) {
  return `Download: ${bytes && isEstimated ? "about " : ""}${sizeWords(bytes)}`;
}

function offerCard(api, listing, offer, open) {
  const { name, why, fits, why_not: whyNot } = offer;
  const outcome = h("div", {});
  const download = () => change(api, { action: "download", model: name }, "Yes, download it", outcome, open, open);
  const button = () => h("div", { class: "row" }, pressed("Download", { disabled: !listing.can_change, "aria-label": `Download ${name}` }, download));
  return h("section", { class: "card" }, h("h3", {}, name), h("p", {}, offerSize(offer)), h("p", {}, OFFER_FITS[fits]),
    why ? h("p", {}, `The engine says: "${why}"`) : null, whyNot ? h("p", { class: "notice" }, whyNot) : button(), outcome);
}

function offerParts(api, listing, open) {
  const { offers, left_out: leftOut, offer_note: note, free_bytes: free } = listing;
  return [h("h2", {}, "Models to download"), note ? h("p", { class: "notice" }, note) : null,
    offers.length ? h("p", {}, free === null ? DISK_NOT_SEEN : `Free on the engine's disk: ${sizeWords(free)}`) : null,
    offers.length ? h("p", {}, BEST_FIRST) : null, ...offers.map((offer) => offerCard(api, listing, offer, open)),
    leftOut.length ? h("details", {}, h("summary", {}, "Left out by the engine"),
      h("ul", {}, leftOut.map(({ name, why }) => h("li", {}, `${name}: ${why || "the engine gave no reason"}`)))) : null];
}

function cardMemory({ bytes, free_bytes: free }) {
  if (!bytes) return "memory not known";
  return `${sizeWords(bytes)}, ${free === null ? "free memory not known" : `${free ? sizeWords(free) : "0 MB"} free`}`;
}

function cardParts({ cards, cards_note: note, cards_how: how, no_card_choice: noChoice }) {
  const nothingToChoose = noChoice ? h("p", { class: "notice" }, noChoice) : null;
  if (cards.length < 2) return [cards.length ? null : nothingToChoose];
  const lines = cards.map((card, place) => h("li", {}, `Card ${place + 1}: ${card.name}, ${cardMemory(card)}. ${card.id ? `Id: ${card.id}` : "It has no id, so it can't be chosen."}`));
  return [h("section", { class: "card" }, h("h3", {}, "Graphics cards"), h("ul", {}, lines), note ? h("p", { class: "notice" }, note) : null,
    how ? h("p", {}, how) : null, nothingToChoose)];
}

function cardUse(cards, use) {
  if (!use || (cards.length < 2 && !use.choices?.length)) return [];
  const { now, suggested, why, note } = use;
  return [h("p", {}, `Graphics card: ${now}`), ...cardState(use), now === suggested ? null : h("p", {}, `The engine suggests: ${suggested}`),
    why ? h("p", {}, `The engine says: "${why}"`) : null, note ? h("p", { class: "notice" }, `The engine says: "${note}"`) : null];
}

function cardState({ set_by: setBy, fits, fits_why: fitsWhy, waits }) {
  if (!setBy) return [];
  return [h("p", {}, `Set by: ${setBy}`), h("p", {}, fitsWhy ? `${CARD_FITS[fits]}: ${fitsWhy}` : CARD_FITS[fits]), waits ? h("p", {}, CARD_WAITS) : null];
}

function cardChoices(api, listing, { name, card }, outcome, open) {
  if (!card?.choices?.length) return null;
  const changed = ({ warning }) => {
    showToast(warning || CARD_CHANGED);
    open();
  };
  const choose = (choice) => change(api, { action: "choose_card", model: name, card: choice, via: ANSWERED_VIA }, "Yes, change it", outcome, changed, open);
  const buttons = card.choices.map(({ card: choice, words, is_now: isNow }) => pressed(words,
    { disabled: isNow || !listing.can_change, "aria-pressed": String(isNow), "aria-label": `${words}, for ${name}` }, () => choose(choice)));
  return h("div", { role: "group", "aria-label": `Graphics card of ${name}` }, h("p", {}, PICK_A_CARD), h("div", { class: "row" }, buttons));
}

function modelCard(api, listing, model, open) {
  const outcome = h("div", {});
  const { name, label, bytes, fits, in_use: use, card } = model;
  const canRemove = listing.can_change && !use && !listing.only_lists;
  const removed = () => {
    showToast(REMOVED);
    open();
  };
  const remove = () => change(api, { action: "remove", model: name }, "Yes, remove it", outcome, removed, open);
  return h("section", { class: "card" }, h("h3", {}, label), label === name ? null : h("p", {}, name),
    h("p", {}, `On disk: ${sizeWords(bytes)}`), h("p", {}, fitWords(fits, listing.card_bytes)), use ? h("p", {}, `In use: ${use}`) : null, ...cardUse(listing.cards, card),
    cardChoices(api, listing, model, outcome, open),
    h("div", { class: "row" }, pressed("Remove", { disabled: !canRemove, "aria-label": `Remove ${name}` }, remove)), outcome);
}

function modelShelfParts({ api, listing, open }) {
  const { downloading, last_download: last, models, limits } = listing;
  return [h("p", { class: "notice" }, ABOUT), listing.can_change ? null : h("p", { class: "notice" }, listing.why_not),
    last ? lastLine(last) : null, ...cardParts(listing), h("h2", {}, "On the engine's disk"),
    models.length ? null : h("p", { class: "notice" }, NONE_HERE), ...models.map((model) => modelCard(api, listing, model, open)),
    ...(downloading ? [runningCard(api, downloading, open)] : offerParts(api, listing, open)),
    limits.length ? h("details", { open: true }, h("summary", {}, "What isn't possible here yet"), h("ul", {}, limits.map((limit) => h("li", {}, limit)))) : null].filter(Boolean);
}
return { sizeWords, modelShelfParts };
})();
const settingspages = (() => {
const { connectionsField } = connectionfields;
const { fill, formatMoment, fromUnixSeconds, h, showToast, withBusy } = dom;
const { extraRuntimesParts } = extraruntimes;
const { homeDevicesField } = homedevices;
const { modelShelfParts } = modelshelf;
const { clearProblems, inputLine, placeProblems, settingField } = settingsfields;

const TITLE = "Arty's settings";
const EARLIER = "Earlier changes";
const FORBIDDEN = 403;
const LOADING = "Loading...";
const KEY_HELP = "This needs Arty's own key, the one set on its server. It is used while this page is open and not kept on this computer.";
const SAVED = "Saved. You can undo it under Earlier changes.";
const UNDONE = "Undone.";
const NOTHING_CHANGED = "Nothing was changed.";
const NO_ENGINE = "Arty's engine isn't answering, so only the models already picked are shown.";
const NO_CHANGES_YET = "Nothing was changed yet.";
const TRUST = "Trusted online models";
const TRUST_EXPLAINED = "A trusted model works with the same tools, memory and Allow cards as the home model. Before you switch one on, this page shows what it may then see. Switching off is one tap and works at once.";
const EXTRAS = "Extra runtimes";
const SHELF = "Download and remove models";
const NO_ONLINE_MODELS = "No online model was added yet. Add one under Connections.";
const TRUSTED = "Trusted.";
const NOT_TRUSTED = "Not trusted any more.";
const CHECK_UP = "Run the model check-up";
const CHECK_UP_STARTED = "The check-up has started. It takes up to three minutes, or just over six when a result is close, and the result comes to Updates.";
const EMPTY = "nothing";
const NOT_SET = "not set";
const LONGEST_VALUE = 160;

function show(container, text, ...parts) {
  const title = h("h2", { tabindex: "-1" }, text);
  fill(container, h("div", { class: "section-head" }, title), ...parts);
  title.focus?.();
}

function backTo(label, open) {
  return h("button", { type: "button", class: "link-button accent", onclick: open }, `\u2039 ${label}`);
}

function alertLine(message) {
  return h("p", { class: "error-text", role: "alert" }, message);
}

function keyForm(label, help, button, onKey) {
  const typed = inputLine(label, "", { type: "password" });
  const send = h("button", { type: "submit", class: "button primary" }, button);
  const form = h("form", { class: "form" }, help ? h("p", { class: "notice" }, help) : null, typed.element, send);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const key = typed.input.value.trim();
    typed.input.value = "";
    withBusy(send, () => onKey(key, typed.tell));
  });
  return { form, input: typed.input };
}

async function renderSettingsHome(container, api, open = showHome) {
  show(container, TITLE, h("p", { class: "notice" }, LOADING));
  try {
    open(container, api, await api.settingsOverview());
  } catch (error) {
    if (error.status === FORBIDDEN && !error.cloudflare) askForKey(container, api, open);
    else showFailure(container, TITLE, error, () => renderSettingsHome(container, api, open));
  }
}

function renderExtraRuntimes(container, api) {
  return renderSettingsHome(container, api, (page, keyed, overview) => openExtras(page, keyed, () => showHome(page, keyed, overview)));
}

function askForKey(container, api, open) {
  const { form } = keyForm("Arty's own key", KEY_HELP, "Open settings", async (key, tell) => {
    const keyed = api.withKey(key);
    try {
      open(container, keyed, await keyed.settingsOverview());
    } catch (error) {
      tell(error.message);
    }
  });
  show(container, TITLE, form);
}

function showFailure(container, title, error, retry, back = null) {
  show(container, title, back, alertLine(error.message), h("button", { type: "button", class: "button", onclick: retry }, "Try again"));
}

function foldedList(title, lines) {
  return h("details", {}, h("summary", {}, title), h("ul", {}, lines.map((line) => h("li", {}, line))));
}

function showHome(container, api, overview) {
  const home = () => showHome(container, api, overview);
  const item = (label, open) => h("li", {}, h("button", { type: "button", onclick: open }, label));
  show(container, TITLE,
    overview.can_change ? null : h("p", { class: "notice" }, overview.why_not),
    h("ul", { class: "menu" }, overview.groups.map((group) => item(group.label, () => openGroup(container, api, group, home))),
      item(TRUST, () => openTrust(container, api, home)),
      item(SHELF, () => openShelf(container, api, home)),
      item(EXTRAS, () => openExtras(container, api, home)),
      item(EARLIER, () => openVersions(container, api, home, overview.can_change))),
    foldedList("What no page can switch off", overview.safety_floors),
    foldedList("Settings only Arty's server can change",
      overview.file_only.map((setting) => `${setting.label} (${setting.name})${setting.needs_restart ? ", needs a restart" : ""}`)),
    foldedList("Services set on Arty's server", overview.services.map((service) => `${service.label}: ${service.is_set ? "set" : "not set"}`)));
}

async function openGroup(container, api, group, home) {
  const back = backTo(TITLE, home);
  show(container, group.label, back, h("p", { class: "notice" }, LOADING));
  try {
    showGroup(container, api, await api.settingsGroup(group.id), group, home);
  } catch (error) {
    showFailure(container, group.label, error, () => openGroup(container, api, group, home), back);
  }
}

function fieldsOf(view, api) {
  const kinds = { connections: (setting, all) => connectionsField(setting, all, api), home_devices: homeDevicesField };
  return view.settings.map((setting) => settingField(setting, { models: [], ...view }, kinds)).filter(Boolean);
}

function changedValues(fields) {
  return Object.fromEntries(fields.filter((field) => field.hasChanged()).map((field) => [field.name, field.read()]));
}

function checkUpCard(api, { model, label, tier_words: words }) {
  const outcome = h("div", {});
  const start = h("button", { type: "button", class: "button" }, CHECK_UP);
  start.addEventListener("click", () => withBusy(start, async () => {
    try {
      await api.startCheckUp(model);
      fill(outcome, h("p", { class: "notice", role: "status" }, CHECK_UP_STARTED));
    } catch (error) {
      fill(outcome, alertLine(error.message));
    }
  }));
  return h("div", { class: "card" }, h("p", {}, `${label || model}: ${words}`), start, outcome);
}

function showGroup(container, api, view, group, home) {
  const fields = fieldsOf(view, api);
  const outcome = h("div", {});
  const save = h("button", { type: "submit", class: "button primary", disabled: !view.can_change }, "Save");
  const form = h("form", { class: "form settings-form" }, fields.map((field) => field.element), save);
  const saved = (answer) => {
    showToast(answer.warning || SAVED);
    showGroup(container, api, answer, group, home);
  };
  const on = {
    problems: (problems) => fill(outcome, placeProblems(fields, problems).map(alertLine)),
    latest: () => openGroup(container, api, group, home),
  };
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    if (!view.can_change) return;
    fill(outcome);
    clearProblems(fields);
    if (fields.some((field) => field.hasOwnProblem?.())) return;
    const values = changedValues(fields);
    if (!Object.keys(values).length) {
      showToast(NOTHING_CHANGED);
      return;
    }
    withBusy(save, () => carryOut(outcome, (yes) => api.saveSettings(group.id, { revision: view.revision, values, ...yes }), saved, on));
  });
  show(container, group.label, backTo(TITLE, home), view.can_change ? null : h("p", { class: "notice" }, view.why_not),
    view.engine_answers === false ? h("p", { class: "notice" }, NO_ENGINE) : null,
    view.main_model?.model ? checkUpCard(api, view.main_model) : null, form, outcome);
}

async function carryOut(outcome, send, done, on, yes = {}, tellKey = null) {
  let answer;
  try {
    answer = await send(yes);
  } catch (error) {
    const { problems, type, asks, error: asked } = error.answer ?? {};
    if (problems) on.problems(problems);
    else if (type === "needs_yes") askAboutAll(outcome, asks, send, done, on);
    else if (asked?.type === "needs_approval") askFirst(outcome, [asked.message], asked.agree, send, done, on);
    else if (type === "needs_key" && tellKey) tellKey(error.message);
    else if (type === "changed_elsewhere") {
      fill(outcome, alertLine(error.message), h("button", { type: "button", class: "button", onclick: on.latest }, "Show the latest"));
    } else fill(outcome, alertLine(error.message));
    return;
  }
  done(answer);
}

function askAboutAll(outcome, asks, send, done, on) {
  const sentences = asks.map((ask) => ask.sentence);
  askFirst(outcome, sentences, sentences, send, done, on);
}

function askFirst(outcome, sentences, agreed, send, done, on) {
  const { form, input } = keyForm("Type Arty's own key to say yes", "", "Yes, do this", (key, tell) =>
    carryOut(outcome, send, done, on, { agreed, owner_key: key }, tell));
  const question = h("div", { class: "card", role: "group", "aria-label": "Are you sure?" }, h("h3", {}, "Are you sure?"), sentences.map(alertLine), form,
    h("button", { type: "button", class: "button", onclick: () => fill(outcome) }, "No, leave it"));
  fill(outcome, question);
  input.focus?.({ preventScroll: true });
  question.scrollIntoView?.();
}

function valueWords(value) {
  if (value === null || value === undefined) return NOT_SET;
  if (value === "" || (Array.isArray(value) && !value.length)) return EMPTY;
  if (typeof value === "boolean") return value ? "on" : "off";
  if (typeof value !== "object") return String(value);
  const words = Array.isArray(value) ? value.join(", ") : value.name ?? JSON.stringify(value);
  return words.length > LONGEST_VALUE ? `${words.slice(0, LONGEST_VALUE)}...` : words;
}

function changeWords(change) {
  const about = change.item ? `${change.label}, ${change.item}` : change.label;
  if (change.new_key) return `${about}: new key`;
  if (change.added) {
    const parts = [change.added.length ? `added ${change.added.join(", ")}` : "", change.removed.length ? `took out ${change.removed.join(", ")}` : ""];
    return `${about}: ${parts.filter(Boolean).join("; ")}`;
  }
  if (change.item && change.after === null) return `${about}: took out ${valueWords(change.before)}`;
  if (change.item && change.before === null) return `${about}: added ${valueWords(change.after)}`;
  const [before, after] = [valueWords(change.before), valueWords(change.after)];
  return `${about}: ${before === after ? "changed" : `${before} \u2192 ${after}`}`;
}

async function openTrust(container, api, home) {
  const back = backTo(TITLE, home);
  show(container, TRUST, back, h("p", { class: "notice" }, LOADING));
  try {
    showTrust(container, api, home, await api.onlineModels());
  } catch (error) {
    showFailure(container, TRUST, error, () => openTrust(container, api, home), back);
  }
}

function showTrust(container, api, home, { providers }) {
  const showNow = (listing) => showTrust(container, api, home, listing);
  const cards = providers.flatMap((provider) => provider.models.map((model) => trustCard(api, provider, model, showNow)));
  show(container, TRUST, backTo(TITLE, home), h("p", { class: "notice" }, TRUST_EXPLAINED), ...(cards.length ? cards : [h("p", { class: "notice" }, NO_ONLINE_MODELS)]));
}

function trustCard(api, provider, model, showNow) {
  const outcome = h("div", {});
  const trusted = !model.trusted;
  const send = (yes) => api.trustOnlineModel(provider.id, { model: model.model, trusted, ...yes });
  const done = (listing) => {
    showToast(trusted ? TRUSTED : NOT_TRUSTED);
    showNow(listing);
  };
  const isTrusted = h("input", { type: "checkbox", checked: model.trusted, onchange: () => {
    isTrusted.checked = model.trusted;
    return withBusy(isTrusted, () => carryOut(outcome, send, done, {}));
  } });
  return h("div", {}, h("div", { class: "card" }, h("label", { class: "toggle" }, h("span", { class: "toggle-text" }, h("span", {}, model.label || model.model), h("small", {}, provider.name)), isTrusted)), outcome);
}

async function openShelf(container, api, home) {
  const back = backTo(TITLE, home);
  const open = () => openShelf(container, api, home);
  show(container, SHELF, back, h("p", { class: "notice" }, LOADING));
  try {
    show(container, SHELF, back, ...modelShelfParts({ api, listing: await api.engineModels(), open }));
  } catch (error) {
    showFailure(container, SHELF, error, open, back);
  }
}

async function openExtras(container, api, home, picked = "", load = () => api.extraRuntimes(picked)) {
  const back = backTo(TITLE, home);
  const open = (model, look) => openExtras(container, api, home, model, look);
  show(container, EXTRAS, back, h("p", { class: "notice" }, LOADING));
  try {
    const listing = await load();
    show(container, EXTRAS, back, ...extraRuntimesParts({ api, listing, picked, open }));
  } catch (error) {
    showFailure(container, EXTRAS, error, () => open(picked), back);
  }
}

async function openVersions(container, api, home, canChange) {
  const back = backTo(TITLE, home);
  const again = () => openVersions(container, api, home, canChange);
  show(container, EARLIER, back, h("p", { class: "notice" }, LOADING));
  try {
    const versions = await api.settingsVersions();
    show(container, EARLIER, back, ...(versions.length ? versions.map((version) => versionCard(api, version, canChange, again))
      : [h("p", { class: "notice" }, NO_CHANGES_YET)]));
  } catch (error) {
    showFailure(container, EARLIER, error, again, back);
  }
}

function versionCard(api, version, canChange, again) {
  const outcome = h("div", {});
  const when = formatMoment(fromUnixSeconds(version.time));
  const undo = h("button", { type: "button", class: "button", disabled: !canChange, "aria-label": `Undo the change of ${when}` }, "Undo");
  undo.addEventListener("click", () => withBusy(undo, () => undoVersion(api, version, outcome, again, {})));
  return h("div", { class: "card" }, h("div", { class: "card-meta" }, h("span", {}, `${version.group_label}, ${version.who}`), h("span", {}, when)),
    h("ul", {}, version.changes.map((change) => h("li", {}, changeWords(change)))), h("div", { class: "row" }, undo), outcome);
}

async function undoVersion(api, version, outcome, again, keys) {
  const send = async (yes) => {
    const { revision } = await api.checkSettingsUndo(version.id, keys);
    return api.undoSettings(version.id, { revision, keys, ...yes });
  };
  const done = (answer) => {
    showToast(answer.warning || UNDONE);
    again();
  };
  await carryOut(outcome, send, done, { latest: again, problems: (problems) => askForLostKey(api, version, outcome, again, keys, problems) });
}

function askForLostKey(api, version, outcome, again, keys, problems) {
  const lines = Object.values(problems).map(alertLine);
  const lost = version.changes.find((change) => change.before?.has_key && `providers/${change.item}` in problems);
  if (!lost) return fill(outcome, lines);
  const { form, input } = keyForm(`Key of ${lost.before.name}`, "", "Undo with this key", (key) =>
    undoVersion(api, version, outcome, again, { ...keys, [lost.item]: key }));
  fill(outcome, lines, form);
  return input.focus?.();
}
return { renderSettingsHome, renderExtraRuntimes, valueWords, changeWords };
})();
const livecamera = (() => {
const { ANSWERED_VIA } = api;
const { h, showToast } = dom;

const ROOT = "/v1/live-camera";
const HAS_TWO_SIDES = ANSWERED_VIA === "iphone";
const FRONT = "user";
const BACK = "environment";
const TICK_MS = 1000;
const ALIVE_EVERY_MS = 5000;
const FRAME_EVERY_MS = 4500;
const SILENT_MS = 15000;
const ANSWER_TIMEOUT_MS = 10000;
const MOST_SIDE = 768;
const JPEG_QUALITY = 0.7;
const JPEG_TYPE = "image/jpeg";
const SMALL_WIDTH = 32;
const SMALL_HEIGHT = 24;
const PIXEL_PARTS = 4;
const PIXEL_CHANGE = 20;
const CHANGED_SHARE = 0.06;
const MS_PER_SECOND = 1000;
const SECONDS_PER_MINUTE = 60;
const ON_CLASS = "live-on";
const SIGN_HEIGHT = "--live-sign";
const TITLE = "Let Arty watch through this computer's camera?";
const STARTED_NO = "Not now";
const STARTED_YES = "Yes, start watching";
const NO_CAMERA = "Arty can't use the camera here. Allow camera access for Arty in Settings.";
const OVER_BY_ITSELF = "The live camera ended by itself. Press Live to start it again.";
const LOST = "The live camera ended because Arty couldn't be reached.";
const TAKEN_AWAY = "The live camera ended because something else took the camera.";
const MODEL_CANT_SEE = "This model can't see, so the live camera doesn't work with it.";
const CANT_LOOK = "The AI model on Arty's server can't look at pictures, so the live camera can't start.";

function questionLines(view) {
  return [
    "Arty gets a small picture every few seconds when something changes, and answers with it in mind. It hears nothing through this.",
    view.goes_online
      ? "Only the AI model on your own server sees the pictures. An online model you allowed for the camera gets a short description, never a picture."
      : "Only the AI model on your own server sees the pictures.",
    "The pictures are not saved. Arty notes only that you used this, when and for how long.",
    `A red sign with a Stop button stays at the top the whole time. It ends when you press Stop, ${HAS_TWO_SIDES ? "start" : "end"} a call, leave this chat or leave Arty, and by itself after ${view.minutes} minutes.`,
    "If other people are in view, ask them first.",
  ];
}

function timeLeft(seconds) {
  const whole = Math.max(0, Math.ceil(seconds));
  return `${Math.floor(whole / SECONDS_PER_MINUTE)}:${String(whole % SECONDS_PER_MINUTE).padStart(2, "0")}`;
}

function hasChangedEnough(before, now) {
  if (!before || before.length !== now.length) return true;
  const changed = now.reduce((count, value, index) => count + (Math.abs(value - before[index]) > PIXEL_CHANGE), 0);
  return changed / now.length >= CHANGED_SHARE;
}

function greysOf({ data }) {
  return Array.from({ length: data.length / PIXEL_PARTS }, (_, index) => {
    const at = index * PIXEL_PARTS;
    return Math.round((data[at] + data[at + 1] + data[at + 2]) / 3);
  });
}

function smallSize(width, height) {
  const scale = Math.min(1, MOST_SIDE / Math.max(width, height));
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

class LiveCamera {
  constructor({ api, onSaid, now = () => Date.now(), devices = globalThis.navigator?.mediaDevices }) {
    Object.assign(this, { api, onSaid, now, devices });
    this.run = null;
    this.asking = null;
    this.wanted = null;
    this.whenHidden = () => { if (document.visibilityState === "hidden") this.stop(); };
    this.whenGone = () => this.stop();
    this.whenResized = () => this.makeRoom();
  }

  isOn() {
    return this.run !== null;
  }

  async view() {
    return this.api.request("GET", ROOT);
  }

  async ask(chat) {
    if (this.isOn() || this.asking) return;
    const wanted = { chat };
    this.wanted = wanted;
    const view = await this.view();
    if (this.wanted !== wanted || this.isOn() || this.asking) return;
    if (!view.can_look) throw new Error(CANT_LOOK);
    if (await this.isAgreed(view)) await this.start(chat);
  }

  isAgreed(view) {
    return new Promise((resolve) => {
      const answered = (isYes) => {
        document.removeEventListener("keydown", byKey);
        this.asking?.remove();
        this.asking = null;
        resolve(isYes);
      };
      const byKey = (event) => { if (event.key === "Escape") answered(false); };
      const no = h("button", { type: "button", class: "button", onclick: () => answered(false) }, STARTED_NO);
      const yes = h("button", { type: "button", class: "button primary", onclick: () => answered(true) }, STARTED_YES);
      const box = h("div", { class: "live-question-box" }, h("h2", { id: "live-question-title" }, TITLE),
        questionLines(view).map((line) => h("p", {}, line)), h("div", { class: "live-question-buttons" }, no, yes));
      box.addEventListener("keydown", (event) => {
        if (event.key !== "Tab") return;
        event.preventDefault();
        (document.activeElement === no ? yes : no).focus();
      });
      this.asking = h("div", { class: "live-question", role: "dialog", "aria-modal": "true", "aria-labelledby": "live-question-title" }, box);
      this.dismiss = () => answered(false);
      document.addEventListener("keydown", byKey);
      document.body.append(this.asking);
      no.focus();
    });
  }

  async start(chat) {
    const run = { chat, session: "", side: HAS_TWO_SIDES ? BACK : "", stream: null, seen: null, sentAt: 0, heardAt: this.now(), endsAt: 0, isSending: false };
    this.run = run;
    this.listen();
    this.showSign(run);
    try {
      if (!await this.openCamera(run)) return;
      const begun = await this.api.request("POST", ROOT, { agreed: true, chat_id: chat, via: ANSWERED_VIA }, ANSWER_TIMEOUT_MS);
      run.session = begun.session;
      if (this.run !== run) {
        this.tellStopped(run);
        return;
      }
      run.endsAt = this.now() + begun.seconds_left * MS_PER_SECOND;
      run.heardAt = this.now();
      this.api.live = { chat, session: run.session };
      run.timer = setInterval(() => this.tick(run), TICK_MS);
      this.showTime(run);
    } catch (error) {
      if (this.run === run) this.stop(error.message);
    }
  }

  async openCamera(run) {
    const wanted = run.side ? { facingMode: run.side } : run.device ? { deviceId: { exact: run.device } } : {};
    let stream;
    try {
      stream = await this.devices.getUserMedia({ video: { ...wanted, width: { ideal: MOST_SIDE } }, audio: false });
    } catch (error) {
      throw new Error(`${NO_CAMERA} (${error.name})`);
    }
    if (this.run !== run) {
      stream.getTracks().forEach((track) => track.stop());
      return false;
    }
    run.stream = stream;
    for (const track of stream.getTracks()) {
      for (const change of ["ended", "mute"]) track.addEventListener(change, () => { if (run.stream === stream && this.run === run) this.stop(TAKEN_AWAY); });
    }
    this.video.srcObject = stream;
    this.video.play()?.catch?.(() => {});
    await this.showSwitch(run);
    return this.run === run;
  }

  closeCamera(run) {
    const { stream } = run;
    run.stream = null;
    stream?.getTracks().forEach((track) => track.stop());
    if (this.video) this.video.srcObject = null;
  }

  async cameras() {
    return (await this.devices.enumerateDevices()).filter((device) => device.kind === "videoinput");
  }

  async showSwitch(run) {
    const count = (await this.cameras().catch(() => [])).length;
    if (this.run === run) this.switchButton.hidden = count < 2;
  }

  async switchCamera() {
    const { run } = this;
    if (!run?.stream || run.isSwitching) return;
    run.isSwitching = true;
    try {
      const used = run.stream.getVideoTracks()[0]?.getSettings?.().deviceId;
      this.closeCamera(run);
      run.seen = null;
      if (run.side) run.side = run.side === BACK ? FRONT : BACK;
      else {
        const all = await this.cameras();
        if (this.run !== run) return;
        run.device = all[(all.findIndex((device) => device.deviceId === used) + 1) % all.length]?.deviceId;
      }
      await this.openCamera(run);
    } catch (error) {
      if (this.run === run) this.stop(error.message);
    } finally {
      run.isSwitching = false;
    }
  }

  listen() {
    document.addEventListener("visibilitychange", this.whenHidden);
    globalThis.addEventListener?.("pagehide", this.whenGone);
    globalThis.addEventListener?.("resize", this.whenResized);
  }

  stopListening() {
    document.removeEventListener("visibilitychange", this.whenHidden);
    globalThis.removeEventListener?.("pagehide", this.whenGone);
    globalThis.removeEventListener?.("resize", this.whenResized);
  }

  showSign(run) {
    this.time = h("span", { class: "live-time" }, "Starting");
    this.video = h("video", { class: "live-preview", playsinline: true, muted: true, autoplay: true, "aria-label": "What the camera sees" });
    this.video.muted = true;
    this.switchButton = h("button", { type: "button", class: "live-switch", "aria-label": "Use the other camera", hidden: true, onclick: () => this.switchCamera() });
    this.switchButton.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9a8 8 0 0 1 14-3l2 2M20 4v4h-4M20 15a8 8 0 0 1-14 3l-2-2M4 20v-4h4"/></svg>';
    const stop = h("button", { type: "button", class: "live-stop", onclick: () => this.stop() }, "Stop");
    this.sign = h("div", { class: "live-sign", role: "region", "aria-label": "Live camera" }, this.video,
      h("p", { class: "live-words" }, h("strong", { role: "status" }, "Arty is watching"), this.time), this.switchButton, stop);
    document.body.append(this.sign);
    document.body.classList.add(ON_CLASS);
    this.makeRoom();
    run.canvas = document.createElement("canvas");
  }

  makeRoom() {
    if (this.sign) document.body.style.setProperty(SIGN_HEIGHT, `${this.sign.offsetHeight}px`);
  }

  showTime(run) {
    this.time.textContent = `${timeLeft((run.endsAt - this.now()) / MS_PER_SECOND)} left`;
  }

  tick(run) {
    if (this.run !== run) return;
    const now = this.now();
    if (now >= run.endsAt) {
      this.stop(OVER_BY_ITSELF);
      return;
    }
    if (now - run.heardAt >= SILENT_MS) {
      this.stop(LOST);
      return;
    }
    this.showTime(run);
    if (run.isSending) return;
    const greys = now - run.sentAt >= FRAME_EVERY_MS ? this.greys(run) : null;
    if (greys && hasChangedEnough(run.seen, greys)) this.sendFrame(run, greys);
    else if (now - run.sentAt >= ALIVE_EVERY_MS) this.send(run, "/alive", {});
  }

  drawn(run, width, height) {
    Object.assign(run.canvas, { width, height });
    const context = run.canvas.getContext("2d", { willReadFrequently: true });
    context.drawImage(this.video, 0, 0, width, height);
    return context;
  }

  greys(run) {
    if (!run.stream || !this.video.videoWidth) return null;
    return greysOf(this.drawn(run, SMALL_WIDTH, SMALL_HEIGHT).getImageData(0, 0, SMALL_WIDTH, SMALL_HEIGHT));
  }

  async sendFrame(run, greys) {
    const { width, height } = smallSize(this.video.videoWidth, this.video.videoHeight);
    this.drawn(run, width, height);
    const picture = run.canvas.toDataURL(JPEG_TYPE, JPEG_QUALITY).split(",")[1];
    const answer = await this.send(run, "/frame", { picture });
    if (answer?.taken) run.seen = greys;
  }

  async send(run, step, more) {
    run.isSending = true;
    run.sentAt = this.now();
    try {
      const answer = await this.api.request("POST", ROOT + step, { session: run.session, chat_id: run.chat, via: ANSWERED_VIA, ...more }, ANSWER_TIMEOUT_MS);
      if (this.run !== run) return null;
      run.heardAt = this.now();
      run.endsAt = Math.min(run.endsAt, this.now() + answer.seconds_left * MS_PER_SECOND);
      if (answer.send_again) run.seen = null;
      if (answer.said) this.onSaid(answer.said, run.chat);
      return answer;
    } catch (error) {
      if (this.run === run && error.status > 0) this.stop(error.message);
      return null;
    } finally {
      run.isSending = false;
    }
  }

  keepTo(chat) {
    if (this.wanted?.chat !== chat) this.wanted = null;
    if (this.isOn() && this.run.chat !== chat) this.stop();
    if (this.asking) this.dismiss();
  }

  keepToModel(canWatch) {
    if (!canWatch) this.stop(MODEL_CANT_SEE);
  }

  async tellStopped(run) {
    if (run.session) await this.api.request("POST", `${ROOT}/stop`, { session: run.session, chat_id: run.chat, via: ANSWERED_VIA }, ANSWER_TIMEOUT_MS).catch(() => {});
  }

  async stop(why = "") {
    const { run } = this;
    this.wanted = null;
    if (this.asking) this.dismiss();
    if (!run) return;
    this.run = null;
    this.closeCamera(run);
    clearInterval(run.timer);
    this.api.live = null;
    this.stopListening();
    this.sign.remove();
    this.sign = null;
    document.body.classList.remove(ON_CLASS);
    if (why) showToast(why);
    await this.tellStopped(run);
  }
}
return { TITLE, MODEL_CANT_SEE, questionLines, timeLeft, hasChangedEnough, greysOf, smallSize, LiveCamera };
})();
return { ...dom, ...ownpc, ...ownpcpage, ...settingspages, ...livecamera };
})();
