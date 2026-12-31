import { fill, formatMoment, fromUnixSeconds, h, sectionHead, twoStepButton, withBusy } from "./dom.js";
import { hiddenNote, marked } from "./hiddentext.js";

const TITLE = "Check-ins";
const EXPLAINED = "A check-in is a chat that Arty starts by itself, at a time you picked, with one question.";
const HOW_TO_ADD = "To make or change one, say it in a chat: \"check in with me every evening at 8 and ask how my day was\".";
const COMES_AS_A_NOTIFICATION = "On this iPhone a check-in comes as a notification and never rings. iOS decides when a closed app may look for news, so it can be late.";
const SHOWS_ON_THIS_PAGE = "Here a check-in shows under Updates while this page is open. It never rings.";
const ASKS_TO_GO_ON = "You missed the last three, so it comes once a week for now. Start it, let it go on, or switch it off.";
const ONCE_A_WEEK = "Once a week for now, because three were missed.";
const HOW_YOU_ARE = "how you are";
const PAGE = "chat";

export function startCheckIn(api, id, due) {
  return api.checkInStep(id, "start", { by: PAGE, ...(Number.isFinite(due) ? { due } : {}) });
}

function stepButton(label, work, refresh, isMain = false) {
  const button = h("button", { type: "button", class: `button small${isMain ? " primary" : ""}`, onclick: () => withBusy(button, async () => {
    try {
      await work();
    } finally {
      await refresh();
    }
  }) }, label);
  return button;
}

export function waitingButtons(api, waiting, { onStarted, refresh }) {
  const { id, due } = waiting;
  return [
    stepButton("Start", async () => onStarted(await startCheckIn(api, id, due)), refresh, true),
    stepButton("Skip", () => api.checkInStep(id, "skip", { due }), refresh),
    waiting.asks_to_go_on ? stepButton("Go on", () => api.checkInStep(id, "go-on"), refresh) : null,
  ].filter(Boolean);
}

function stateLine(checkIn) {
  if (checkIn.paused) return "Off";
  return checkIn.next ? `Next: ${formatMoment(fromUnixSeconds(checkIn.next))}` : "";
}

function checkInCard(api, checkIn, hooks) {
  const { id, about, paused, waiting } = checkIn;
  const isOn = h("input", { type: "checkbox", checked: !paused, onchange: () => withBusy(isOn, async () => {
    try {
      await api.checkInStep(id, paused ? "resume" : "pause");
    } finally {
      await hooks.refresh();
    }
  }) });
  const remove = twoStepButton("Delete", "Tap again to delete", () => withBusy(remove, async () => {
    await api.deleteCheckIn(id);
    await hooks.refresh();
  }));
  const startNow = stepButton("Start now", async () => hooks.onStarted(await startCheckIn(api, id)), hooks.refresh);
  return h("div", { class: "card" },
    h("label", { class: "toggle" }, h("span", {}, `Asks about ${about || HOW_YOU_ARE}`), isOn),
    h("p", { class: "notice" }, [`Comes ${checkIn.when}`, stateLine(checkIn)].filter(Boolean).join(". ")),
    checkIn.once_a_week_for_now && !waiting?.asks_to_go_on ? h("p", { class: "notice" }, ONCE_A_WEEK) : null,
    waiting ? h("div", { class: "card-title" }, marked(waiting.title)) : null,
    waiting ? hiddenNote(waiting.title) : null,
    waiting?.asks_to_go_on ? h("p", { class: "notice" }, ASKS_TO_GO_ON) : null,
    h("div", { class: "row" }, waiting ? waitingButtons(api, waiting, hooks) : paused ? null : startNow, remove));
}

export async function renderCheckIns(container, api, onStarted) {
  const refresh = () => renderCheckIns(container, api, onStarted);
  try {
    const { check_ins: checkIns } = await api.checkIns();
    const waitingFirst = checkIns.toSorted((one, other) => Boolean(other.waiting) - Boolean(one.waiting));
    fill(container, sectionHead(TITLE), h("p", { class: "notice" }, EXPLAINED), h("p", { class: "notice" }, HOW_TO_ADD),
      h("p", { class: "notice" }, api.settings.native ? COMES_AS_A_NOTIFICATION : SHOWS_ON_THIS_PAGE),
      checkIns.length ? waitingFirst.map((checkIn) => checkInCard(api, checkIn, { onStarted, refresh })) : h("p", { class: "notice" }, "You have none yet."));
  } catch (error) {
    fill(container, sectionHead(TITLE), h("p", { class: "notice error-text" }, error.message),
      h("button", { type: "button", class: "button", onclick: refresh }, "Try again"));
  }
}
