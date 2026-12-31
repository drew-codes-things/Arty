import { fill, formatMoment, fromUnixSeconds, h, sectionHead } from "./dom.js";
import { hiddenNote, marked } from "./hiddentext.js";

const TITLE = "Undo";
const COUNTING_REFRESH_MS = 2000;
const HELP = "What Arty added for you in the last two hours, and messages or deletes it is still holding. One tap takes one back.";
const EMPTY = "Nothing to undo. What Arty adds for you shows up here for two hours.";
const ASK_IN_CHAT = "For Starfire Calendar and Drive, say \"undo that\" in the chat. Sent email can't be taken back.";
const NOT_THERE_YET = "This Arty can't list what can be undone yet. Update Arty's server first.";
const NOT_FOUND = 404;
const refreshTimers = new WeakMap();
const latestRound = new WeakMap();

export function undoState(item) {
  if (!Number.isFinite(item.seconds_left)) return item.state;
  const left = Math.ceil(item.seconds_left);
  return `${item.state}, goes ahead in ${left} ${left === 1 ? "second" : "seconds"}`;
}

function undoCard(item, undo) {
  const created = fromUnixSeconds(item.created);
  const button = item.can_undo
    ? h("button", { type: "button", class: "button small", dataset: { undo: item.id }, "aria-label": `Undo: ${marked(item.what)}`, onclick: () => undo(item, button) }, "Undo") : null;
  return h("article", { class: "card undo-item" },
    h("div", { class: "card-meta" }, h("span", {}, undoState(item)), h("span", {}, created ? formatMoment(created) : "")),
    h("div", { class: "card-title" }, marked(item.what)),
    hiddenNote(item.what),
    button ? h("div", { class: "row" }, button) : null);
}

function isOnScreen(container) {
  return container.isConnected && !container.closest?.("[hidden]") && globalThis.document?.visibilityState !== "hidden";
}

export async function renderUndo(container, api, { schedule = setTimeout, cancel = clearTimeout, isShowing = isOnScreen } = {}) {
  const status = h("p", { class: "notice", role: "status" }, "Loading...");
  const list = h("div");
  const say = (text, isError = false) => {
    status.textContent = text;
    status.classList.toggle("error-text", isError);
  };
  const undo = async (item, button) => {
    button.disabled = true;
    try {
      say((await api.undo(item.id)).message);
    } catch (error) {
      say(error.message, true);
    }
    await show().catch(() => {});
    status.focus();
  };
  const show = async () => {
    cancel(refreshTimers.get(container));
    const round = (latestRound.get(container) ?? 0) + 1;
    latestRound.set(container, round);
    const { items } = await api.undoList();
    if (latestRound.get(container) !== round) return;
    const focused = list.contains(globalThis.document?.activeElement) ? globalThis.document.activeElement.dataset.undo : undefined;
    fill(list, items.length ? items.map((item) => undoCard(item, undo)) : h("p", { class: "notice" }, EMPTY));
    if (focused !== undefined) [...list.querySelectorAll("button")].find((button) => button.dataset.undo === focused)?.focus();
    if (items.some((item) => Number.isFinite(item.seconds_left))) refreshSoon();
  };
  const refreshSoon = () => refreshTimers.set(container, schedule(() => {
    if (!container.isConnected) return undefined;
    return isShowing(container) ? refresh() : refreshSoon();
  }, COUNTING_REFRESH_MS));
  const refresh = async () => {
    try {
      await show();
    } catch (error) {
      say(error.status === NOT_FOUND ? NOT_THERE_YET : error.message, true);
    }
  };
  status.setAttribute("tabindex", "-1");
  const reload = () => {
    say("");
    return refresh();
  };
  fill(container, sectionHead(TITLE, h("button", { type: "button", class: "button small", onclick: reload }, "Refresh")),
    h("p", { class: "notice" }, HELP), status, list, h("p", { class: "notice" }, ASK_IN_CHAT));
  await reload();
}
