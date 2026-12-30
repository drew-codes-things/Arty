import { fill, h, sectionHead, showToast, twoStepButton, withBusy } from "./dom.js";
import { FREE, HELD, MOST_TEXT, PcSession, handBack, holderLine, readState } from "./ownpc.js";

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

export function placeOn(box, event) {
  return { x: share((event.clientX - box.left) / box.width), y: share((event.clientY - box.top) / box.height) };
}

export function keyEvent(event) {
  const held = [["ctrl", event.ctrlKey || event.metaKey], ["alt", event.altKey]].filter(([, isDown]) => isDown).map(([name]) => name);
  const named = KEYBOARD_NAMES[event.key];
  if (named) return { type: "key", keys: [...held, ...(event.shiftKey ? ["shift"] : []), named] };
  if (held.length) {
    const key = event.key.toLowerCase();
    return PLAIN_KEY.test(key) ? { type: "key", keys: [...held, ...(event.shiftKey ? ["shift"] : []), key] } : null;
  }
  return [...event.key].length === 1 ? { type: "text", text: event.key } : null;
}

export class OwnPcPage {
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

export function renderOwnPc(container, api) {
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
