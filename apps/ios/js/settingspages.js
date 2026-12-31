import { connectionsField } from "./connectionfields.js";
import { fill, formatMoment, fromUnixSeconds, h, showToast, withBusy } from "./dom.js";
import { extraRuntimesParts } from "./extraruntimes.js";
import { homeDevicesField } from "./homedevices.js";
import { modelShelfParts } from "./modelshelf.js";
import { clearProblems, inputLine, placeProblems, settingField } from "./settingsfields.js";

const TITLE = "Arty's settings";
const EARLIER = "Earlier changes";
const FORBIDDEN = 403;
const LOADING = "Loading...";
const KEY_HELP = "This needs Arty's own key, the one set on its server. It is used while this page is open and not kept on this iPhone.";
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

export async function renderSettingsHome(container, api, open = showHome) {
  show(container, TITLE, h("p", { class: "notice" }, LOADING));
  try {
    open(container, api, await api.settingsOverview());
  } catch (error) {
    if (error.status === FORBIDDEN && !error.cloudflare) askForKey(container, api, open);
    else showFailure(container, TITLE, error, () => renderSettingsHome(container, api, open));
  }
}

export function renderExtraRuntimes(container, api) {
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

export function valueWords(value) {
  if (value === null || value === undefined) return NOT_SET;
  if (value === "" || (Array.isArray(value) && !value.length)) return EMPTY;
  if (typeof value === "boolean") return value ? "on" : "off";
  if (typeof value !== "object") return String(value);
  const words = Array.isArray(value) ? value.join(", ") : value.name ?? JSON.stringify(value);
  return words.length > LONGEST_VALUE ? `${words.slice(0, LONGEST_VALUE)}...` : words;
}

export function changeWords(change) {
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
