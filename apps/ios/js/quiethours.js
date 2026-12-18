import { fill, h, sectionHead, showToast, withBusy } from "./dom.js";

const TITLE = "Quiet hours";
const DEFAULT_START = "22:00";
const DEFAULT_END = "07:00";
const FALLBACK_ZONE = "UTC";
const EXPLAINED = "During quiet hours Arty holds its notifications and sends one summary when they end. These alerts still come through straight away:";
const SAVED = "Saved. Quiet hours apply to every app.";
const SEVERAL_WINDOWS = "Several quiet windows are set on Arty's server. Saving here replaces them with this one.";
export const DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];

export function deviceZone() {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || FALLBACK_ZONE;
  } catch {
    return FALLBACK_ZONE;
  }
}

export function quietBody({ enabled, timezone, days, start, end }) {
  const windows = days.length ? [{ days, start, end }] : [];
  return { enabled: Boolean(enabled), timezone: String(timezone ?? "").trim(), windows };
}

function firstWindow(state) {
  return state.windows?.[0] ?? { days: DAYS.map(([key]) => key), start: DEFAULT_START, end: DEFAULT_END };
}

function heldLine(state) {
  const count = state.held ?? 0;
  return count ? `${count} held right now. They arrive as one summary when quiet hours end.` : "Nothing is being held right now.";
}

function loading(container) {
  fill(container, sectionHead(TITLE), h("p", { class: "notice" }, "Loading..."));
}

function failed(container, error, retry) {
  fill(container, sectionHead(TITLE), h("p", { class: "notice error-text" }, error.message),
    h("button", { type: "button", class: "button", onclick: retry }, "Try again"));
}

function showForm(container, api, state) {
  const window = firstWindow(state);
  const enabled = h("input", { type: "checkbox", checked: state.enabled, "aria-label": "Use quiet hours" });
  const zone = h("input", { value: state.enabled ? state.timezone : deviceZone(), "aria-label": "Time zone", autocapitalize: "none", spellcheck: "false" });
  const start = h("input", { type: "time", value: window.start, "aria-label": "Quiet from" });
  const end = h("input", { type: "time", value: window.end, "aria-label": "Quiet until" });
  const days = DAYS.map(([key, label]) => ({ key, box: h("input", { type: "checkbox", checked: window.days.includes(key), "aria-label": label }), label }));
  const save = h("button", { type: "submit", class: "button primary" }, "Save");
  const form = h("form", { class: "form" },
    h("label", { class: "toggle" }, h("span", {}, "Use quiet hours"), enabled),
    h("label", {}, "Time zone", zone),
    h("label", {}, "From", start),
    h("label", {}, "Until", end),
    h("div", { class: "form" }, ...days.map((day) => h("label", { class: "toggle" }, h("span", {}, day.label), day.box))),
    save);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const body = quietBody({ enabled: enabled.checked, timezone: zone.value, days: days.filter((day) => day.box.checked).map((day) => day.key),
      start: start.value, end: end.value });
    withBusy(save, () => saveSettings(container, api, body));
  });
  fill(container, sectionHead(TITLE), h("p", { class: "notice" }, EXPLAINED),
    h("ul", {}, ...state.urgent.map((item) => h("li", {}, item.label))),
    state.windows?.length > 1 ? h("p", { class: "notice" }, SEVERAL_WINDOWS) : null,
    h("p", { class: "notice" }, heldLine(state)), form);
}

async function saveSettings(container, api, body) {
  showForm(container, api, await api.saveQuietHours(body).then(() => api.quietHours()));
  showToast(SAVED);
}

export async function renderQuietHours(container, api) {
  loading(container);
  try {
    showForm(container, api, await api.quietHours());
  } catch (error) {
    failed(container, error, () => renderQuietHours(container, api));
  }
}
