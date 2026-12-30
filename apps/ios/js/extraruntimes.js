import { fill, formatMoment, fromUnixSeconds, h, showToast, withBusy } from "./dom.js";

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

export function extraRuntimesParts({ api, listing, picked, open }) {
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
