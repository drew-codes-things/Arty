import { h } from "./dom.js";
import { timelineRows } from "./steps.js";

const SWIPE_CLOSE_PX = 90;
const FOCUSABLE = "button, a[href], [tabindex='0']";
const GLOBE = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c3 3 3 15 0 18M12 3c-3 3-3 15 0 18"/></svg>';
const CROSS = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
const CHEVRON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>';

export function drawn(svg, className) {
  const icon = h("span", { class: className, "aria-hidden": "true" });
  icon.innerHTML = svg;
  return icon;
}

export function chevron() {
  return drawn(CHEVRON, "steps-chevron");
}

function pageElement(page) {
  const words = [h("span", { class: "steps-page-title" }, page.title), page.site && page.site !== page.title ? h("span", { class: "steps-page-site" }, page.site) : null];
  return h("li", {}, page.url ? h("a", { href: page.url, target: "_blank", rel: "noopener noreferrer" }, words) : h("span", {}, words));
}

export class StepSheet {
  constructor({ shell, body = document.body, history = globalThis.history, events = globalThis }) {
    this.shell = shell;
    this.body = body;
    this.history = history;
    this.events = events;
    this.element = null;
    this.unfolded = new Set();
    this.isLeaving = false;
    this.onKeydown = (event) => this.handleKey(event);
    events.addEventListener?.("popstate", () => this.handleBack());
  }

  get isOpen() {
    return this.element !== null;
  }

  open(timeline, isRunning, findOpener) {
    if (this.isOpen) return;
    this.findOpener = findOpener;
    this.unfolded.clear();
    this.drawnRows = "";
    this.closeButton = h("button", { type: "button", class: "icon-button", "aria-label": "Close", onclick: () => this.close() });
    this.closeButton.innerHTML = CROSS;
    this.list = h("ol", { class: "steps-list" });
    this.scroller = h("div", { class: "steps-scroll", tabindex: "0", role: "group", "aria-label": "Steps" }, this.list);
    this.panel = h("div", { class: "steps-panel", role: "dialog", "aria-modal": "true", "aria-labelledby": "steps-title" },
      h("div", { class: "steps-handle", "aria-hidden": "true" }),
      h("div", { class: "steps-head" }, h("h2", { id: "steps-title" }, "Summary"), this.closeButton), this.scroller);
    this.element = h("div", { class: "steps-sheet" }, h("div", { class: "steps-scrim", onclick: () => this.close() }), this.panel);
    this.followSwipes();
    this.update(timeline, isRunning);
    this.body.append(this.element);
    this.shell.setAttribute("inert", "");
    this.element.addEventListener("keydown", this.onKeydown);
    this.history?.pushState({ artySheet: true }, "");
    this.closeButton.focus();
  }

  update(timeline, isRunning) {
    if (!this.isOpen) return;
    const rows = timelineRows(timeline, isRunning);
    const drawing = JSON.stringify(rows);
    if (drawing === this.drawnRows) return;
    this.drawnRows = drawing;
    const focusedKey = this.focusedRow();
    this.toggles = new Map();
    this.list.replaceChildren(...rows.map((row) => this.rowElement(row)));
    if (focusedKey !== null) (this.toggles.get(focusedKey) ?? this.closeButton).focus();
  }

  focusedRow() {
    const focused = globalThis.document?.activeElement;
    if (!focused || !this.list.contains?.(focused)) return null;
    return focused.closest("li[data-key]")?.dataset.key ?? "";
  }

  rowElement(row) {
    const marker = row.marker === "globe" ? drawn(GLOBE, "steps-globe") : h("span", { class: "steps-dot", "aria-hidden": "true" });
    const words = [h("span", { class: "steps-label" }, row.label), row.note ? h("span", { class: "steps-note" }, row.note) : null,
      row.detail ? h("span", { class: "steps-detail" }, row.detail) : null];
    return h("li", { class: `steps-row ${row.state}`, dataset: { key: row.key }, "aria-current": row.state === "live" ? "step" : null }, marker,
      row.pages.length ? this.foldingWords(row, words) : h("div", { class: "steps-words" }, words));
  }

  foldingWords(row, words) {
    const pages = h("ul", { class: "steps-pages", "aria-label": "Pages" }, row.pages.map(pageElement));
    const toggle = h("button", { type: "button", class: "steps-words steps-toggle" }, words, chevron());
    const show = () => {
      const isUnfolded = this.unfolded.has(row.key);
      pages.hidden = !isUnfolded;
      toggle.setAttribute("aria-expanded", String(isUnfolded));
    };
    toggle.addEventListener("click", () => {
      if (!this.unfolded.delete(row.key)) this.unfolded.add(row.key);
      show();
    });
    this.toggles.set(row.key, toggle);
    show();
    return h("div", { class: "steps-fold" }, toggle, pages);
  }

  handleKey(event) {
    if (event.key === "Escape") {
      event.preventDefault();
      this.close();
    } else if (event.key === "Tab") {
      this.keepFocusInside(event);
    }
  }

  keepFocusInside(event) {
    const reachable = [...this.panel.querySelectorAll(FOCUSABLE)].filter((element) => !element.closest("[hidden]"));
    const edge = event.shiftKey ? reachable[0] : reachable.at(-1);
    if (event.target !== edge) return;
    event.preventDefault();
    (event.shiftKey ? reachable.at(-1) : reachable[0]).focus();
  }

  followSwipes() {
    let from = null;
    const moved = (event) => event.touches[0].clientY - from;
    this.panel.addEventListener("touchstart", (event) => {
      const isInTheList = this.scroller.contains(event.target);
      from = event.touches.length === 1 && (!isInTheList || this.scroller.scrollTop <= 0) ? event.touches[0].clientY : null;
      this.swiped = 0;
    }, { passive: true });
    this.panel.addEventListener("touchmove", (event) => {
      if (from === null) return;
      this.swiped = Math.max(0, moved(event));
      if (this.swiped && event.cancelable) event.preventDefault();
      this.panel.style.transform = this.swiped ? `translateY(${this.swiped}px)` : "";
    }, { passive: false });
    const ended = (event) => {
      const wasFarEnough = from !== null && event.type === "touchend" && this.swiped >= SWIPE_CLOSE_PX;
      from = null;
      this.panel.style.transform = "";
      if (wasFarEnough) this.close();
    };
    this.panel.addEventListener("touchend", ended);
    this.panel.addEventListener("touchcancel", ended);
  }

  handleBack() {
    if (this.isLeaving) {
      this.isLeaving = false;
      return;
    }
    this.dismiss();
  }

  close() {
    if (!this.isOpen) return;
    this.dismiss();
    if (!this.history) return;
    this.isLeaving = true;
    this.history.back();
  }

  dismiss() {
    if (!this.isOpen) return;
    this.element.remove();
    this.element = null;
    this.shell.removeAttribute("inert");
    this.findOpener()?.focus();
  }
}
