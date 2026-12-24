import { h, sectionHead, showToast, withBusy } from "./dom.js";
import { forgetButton, forgetFactQuestion } from "./forgetask.js";
import { forgetMinutes, forgetSummary, learnedLine, withMemoryWarning } from "./live.js";
import { changeMemory, factEditor } from "./memoryedit.js";

const LEARNED_PAGE_SIZE = 20;
const DEFAULT_FORGET_MINUTES = "10";
const FORGET_RANGE_HINT = "Enter a whole number of minutes from 1 to 1440.";
const nowInSeconds = () => Date.now() / 1000;

function isTimedFact(item) {
  return typeof item.fact === "string" && item.fact !== "" && Number.isFinite(item.learned);
}

function learnedItem(item, api, reload, now) {
  const li = h("li", { class: "memory-fact learned" });
  const edit = h("button", { type: "button", class: "link-button" }, "Edit");
  edit.addEventListener("click", () => {
    li.replaceChildren(factEditor({ name: item.entity }, item.fact, api, reload));
    li.querySelector("textarea").focus();
  });
  const remove = forgetButton("Forget", `Forget: ${item.fact}`, forgetFactQuestion(item.entity, item.fact),
    () => changeMemory(() => api.deleteMemory(item.entity, item.fact), "Forgotten", reload));
  const meta = [item.entity, learnedLine(item, now())].filter(Boolean).join(" · ");
  li.replaceChildren(h("span", {}, item.fact), h("small", { class: "learned-meta" }, meta), h("div", { class: "row" }, edit, remove.open), remove.slot);
  return li;
}

export async function renderRecentlyLearned(container, api, reload, { now = nowInSeconds } = {}) {
  const list = h("ul", { class: "learned-list" });
  const more = h("button", { type: "button", class: "button small" }, "Show more");
  const status = h("p", { class: "notice" }, "Loading...");
  container.replaceChildren(sectionHead("Recently learned"), status, list, more);
  more.hidden = true;
  let offset = 0;
  const loadPage = async () => {
    const page = await api.memoryFacts({ offset, limit: LEARNED_PAGE_SIZE });
    const listed = page.facts ?? [];
    const facts = listed.filter(isTimedFact);
    list.append(...facts.map((item) => learnedItem(item, api, reload, now)));
    const timedFactsEnded = facts.length < listed.length;
    offset = Number.isInteger(page.next_offset) && !timedFactsEnded ? page.next_offset : null;
    more.hidden = offset === null;
    status.hidden = list.children.length > 0;
    status.textContent = "Nothing has been learned lately. Facts Arty learns from now on appear here with when and how.";
  };
  more.addEventListener("click", () => withBusy(more, loadPage));
  try {
    await loadPage();
  } catch (error) {
    status.hidden = false;
    status.classList.add("error-text");
    status.textContent = error.message;
  }
}

export function forgetRecentForm(api, reload) {
  const minutes = h("input", { type: "number", inputmode: "numeric", min: "1", max: "1440", step: "1", name: "minutes",
    value: DEFAULT_FORGET_MINUTES, "aria-label": "Minutes to forget" });
  const ask = h("button", { type: "submit", class: "button" }, "Forget");
  const form = h("form", { class: "form forget-recent" },
    h("label", {}, "Forget what Arty learned in the last (minutes)", minutes), ask);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const chosen = forgetMinutes(minutes.value);
    if (chosen === null) return showToast(FORGET_RANGE_HINT);
    form.replaceChildren(confirmForget(api, chosen, reload));
    return undefined;
  });
  return form;
}

function confirmForget(api, minutes, reload) {
  const confirm = h("button", { type: "button", class: "button primary" }, "Forget them");
  confirm.addEventListener("click", () => withBusy(confirm, async () => {
    const answer = await api.forgetRecent(minutes);
    showToast(withMemoryWarning(forgetSummary(answer, minutes), answer));
    reload();
  }));
  return h("div", { class: "forget-confirm" },
    h("p", { class: "notice" }, `Forget everything Arty learned in the last ${minutes} ${minutes === 1 ? "minute" : "minutes"}? This can't be undone.`),
    h("div", { class: "row" }, confirm, h("button", { type: "button", class: "button", onclick: reload }, "Cancel")));
}
