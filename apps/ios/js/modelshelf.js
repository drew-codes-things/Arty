import { ANSWERED_VIA } from "./api.js";
import { fill, h, showToast, withBusy } from "./dom.js";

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

export function sizeWords(bytes) {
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

export function modelShelfParts({ api, listing, open }) {
  const { downloading, last_download: last, models, limits } = listing;
  return [h("p", { class: "notice" }, ABOUT), listing.can_change ? null : h("p", { class: "notice" }, listing.why_not),
    last ? lastLine(last) : null, ...cardParts(listing), h("h2", {}, "On the engine's disk"),
    models.length ? null : h("p", { class: "notice" }, NONE_HERE), ...models.map((model) => modelCard(api, listing, model, open)),
    ...(downloading ? [runningCard(api, downloading, open)] : offerParts(api, listing, open)),
    limits.length ? h("details", { open: true }, h("summary", {}, "What isn't possible here yet"), h("ul", {}, limits.map((limit) => h("li", {}, limit)))) : null].filter(Boolean);
}
