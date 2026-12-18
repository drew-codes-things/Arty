import { fill, h, sectionHead, showToast, twoStepButton, withBusy } from "./dom.js";

const TITLE = "Watchers";
const EXPLAINED = "Arty keeps an eye on these by itself, with read-only checks, and tells you only when something changes. Quiet hours hold the notices unless a watcher is marked urgent.";
const STATE_WORDS = { ok: "fine", failing: "failing", unknown: "not checked yet" };
const SAVED = "Saved.";

export function newWatcherBody({ kind, name, target, interval, threshold, urgent }) {
  const body = { kind, name: String(name ?? "").trim(), urgent: Boolean(urgent) };
  if (String(target ?? "").trim()) body.target = String(target).trim();
  if (String(interval ?? "").trim()) body.interval_minutes = Number(interval);
  if (String(threshold ?? "").trim()) body.threshold = Number(threshold);
  return body;
}

export function stateLine(watcher) {
  const word = STATE_WORDS[watcher.state] ?? STATE_WORDS.unknown;
  const detail = watcher.detail ? `: ${watcher.detail}` : "";
  return `${watcher.enabled ? word : "paused"}${detail}`;
}

function loading(container) {
  fill(container, sectionHead(TITLE), h("p", { class: "notice" }, "Loading..."));
}

function failed(container, error, retry) {
  fill(container, sectionHead(TITLE), h("p", { class: "notice error-text" }, error.message),
    h("button", { type: "button", class: "button", onclick: retry }, "Try again"));
}

function watcherCard(container, api, watcher) {
  const toggle = h("button", { type: "button", class: "link-button accent", onclick: (event) => withBusy(event.currentTarget, async () => {
    await api.changeWatcher(watcher.id, { enabled: !watcher.enabled });
    await renderWatchers(container, api);
  }) }, watcher.enabled ? "Pause" : "Resume");
  const remove = twoStepButton("Delete", "Tap again to delete", async () => {
    await api.deleteWatcher(watcher.id);
    await renderWatchers(container, api);
  });
  return h("div", { class: "card" }, h("strong", {}, watcher.name), h("p", { class: "notice" }, stateLine(watcher)),
    h("div", { class: "row" }, toggle, remove));
}

function kindOptions(kinds) {
  return Object.entries(kinds).map(([key, kind]) => h("option", { value: key }, kind.label));
}

function addForm(container, api, listing) {
  const kind = h("select", { "aria-label": "What to watch" }, ...kindOptions(listing.kinds));
  const name = h("input", { "aria-label": "Name", maxlength: "60" });
  const target = h("input", { "aria-label": "Address or owner/name", autocapitalize: "none", spellcheck: "false" });
  const interval = h("input", { type: "number", "aria-label": "Check every (minutes)" });
  const threshold = h("input", { type: "number", "aria-label": "Limit" });
  const urgent = h("input", { type: "checkbox", "aria-label": "Urgent" });
  const add = h("button", { type: "submit", class: "button primary" }, "Add watcher");
  const form = h("form", { class: "form" }, h("label", {}, "What to watch", kind), h("label", {}, "Name", name),
    h("label", {}, "Address (model server) or owner/name (CI run)", target), h("label", {}, "Check every (minutes)", interval),
    h("label", {}, "Limit (speed, memory, queue and disk)", threshold),
    h("label", { class: "toggle" }, h("span", {}, "Urgent: also tell me during quiet hours"), urgent), add);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const body = newWatcherBody({ kind: kind.value, name: name.value, target: target.value, interval: interval.value,
      threshold: threshold.value, urgent: urgent.checked });
    withBusy(add, async () => {
      await api.addWatcher(body);
      await renderWatchers(container, api);
      showToast(SAVED);
    });
  });
  return form;
}

function showListing(container, api, listing) {
  const limit = `Up to ${listing.limits.max_watchers} watchers and ${listing.limits.max_checks_per_hour} checks an hour.`;
  fill(container, sectionHead(TITLE), h("p", { class: "notice" }, EXPLAINED), h("p", { class: "notice" }, limit),
    ...listing.watchers.map((watcher) => watcherCard(container, api, watcher)), addForm(container, api, listing));
}

export async function renderWatchers(container, api) {
  loading(container);
  try {
    showListing(container, api, await api.watchers());
  } catch (error) {
    failed(container, error, () => renderWatchers(container, api));
  }
}
