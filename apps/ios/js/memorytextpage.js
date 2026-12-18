import { fill, formatMoment, fromUnixSeconds, h, sectionHead, showToast, twoStepButton, withBusy } from "./dom.js";
import { confirmedSave, largeDeleteQuestion, refusalText, saveOutcome, versionSummary } from "./memorytext.js";

const TITLE = "Memory as text";
const HELP = "One \"## Name\" line for each name, then one \"- fact\" line for each fact about it. A fact can end in [where it came from, the day, how sure Arty is]: change its last word to sure, fairly sure or unsure. Save keeps the old version in History.";
const TEXT_ROWS = "18";

function backButton(back) {
  return h("button", { type: "button", class: "button small", onclick: back }, "Back");
}

function unsavedCopy(text) {
  const copy = h("textarea", { rows: "6", readonly: true, class: "memory-text", "aria-label": "Your unsaved text" });
  copy.value = text;
  return h("details", { open: true, class: "memory-unsaved" }, h("summary", {}, "Your unsaved text (copy what you need)"), copy);
}

async function confirmed(work) {
  try {
    await work();
  } catch (error) {
    showToast(error.message);
  }
}

function versionItem(version, api, editor) {
  const shown = h("div");
  const view = h("button", { type: "button", class: "link-button" }, "View");
  view.addEventListener("click", () => withBusy(view, async () => {
    const answer = await api.memoryVersion(version.id);
    const text = h("pre", { class: "memory-text-view" }, answer.text || "(empty)");
    const rollBack = twoStepButton("Roll back to this", "Tap to roll back", () => confirmed(async () => editor.rolledBack(
      await api.rollbackMemory(version.id, editor.version()))));
    shown.replaceChildren(text, rollBack);
  }));
  return h("li", { class: "memory-fact" },
    h("span", {}, formatMoment(fromUnixSeconds(version.time))), h("small", { class: "learned-meta" }, versionSummary(version)), view, shown);
}

async function showHistory(list, api, editor) {
  const versions = await api.memoryVersions();
  const items = versions.map((version) => versionItem(version, api, editor));
  list.replaceChildren(sectionHead("History"), items.length ? h("ul", { class: "learned-list" }, items) : h("p", { class: "notice" }, "No versions yet."));
}

export async function renderMemoryText(container, api, back) {
  const reload = () => renderMemoryText(container, api, back);
  fill(container, sectionHead(TITLE, backButton(back)), h("p", { class: "notice" }, "Loading..."));
  let opened;
  try {
    opened = await api.memoryText();
  } catch (error) {
    fill(container, sectionHead(TITLE, backButton(back)), h("p", { class: "notice error-text" }, error.message),
      h("button", { type: "button", class: "button", onclick: reload }, "Try again"));
    return;
  }
  let version = opened.version;
  const box = h("textarea", { rows: TEXT_ROWS, class: "memory-text", spellcheck: "false", autocapitalize: "off",
    "aria-label": "Everything Arty remembers about you, as text" });
  box.value = opened.text;
  const status = h("p", { class: "notice memory-text-status" }, HELP);
  const unsaved = h("div");
  const asking = h("div", { class: "row" });
  const history = h("div", { class: "memory-history" });
  const say = (text, isError = false) => {
    status.textContent = text;
    status.classList.toggle("error-text", isError);
  };
  const showLatest = (answer) => {
    box.value = answer.text;
    version = answer.version;
  };
  const saveText = async (text, confirm = false) => handled(await api.saveMemoryText(text, version, confirm), text);
  const handled = (answer, sent) => {
    asking.replaceChildren();
    if (answer.confirmLargeDelete !== undefined) {
      const sure = h("button", { type: "button", class: "button primary" }, "Remove them");
      sure.addEventListener("click", () => withBusy(sure, () => {
        const next = confirmedSave(sent, box.value);
        return saveText(next.text, next.confirm);
      }));
      asking.replaceChildren(sure);
      return say(largeDeleteQuestion(answer.confirmLargeDelete), true);
    }
    if (answer.stale) {
      unsaved.replaceChildren(unsavedCopy(box.value));
      showLatest(answer);
      return say(answer.message, true);
    }
    if (answer.refused) return say(refusalText(answer.lines), true);
    unsaved.replaceChildren();
    showLatest(answer);
    return say(saveOutcome(answer));
  };
  const editor = {
    version: () => version,
    rolledBack: (answer) => {
      handled(answer);
      if (!answer.stale) history.replaceChildren();
    },
  };
  const save = h("button", { type: "button", class: "button primary" }, "Save");
  save.addEventListener("click", () => withBusy(save, () => saveText(box.value)));
  const historyButton = h("button", { type: "button", class: "button" }, "History");
  historyButton.addEventListener("click", () => withBusy(historyButton, () => showHistory(history, api, editor)));
  fill(container, sectionHead(TITLE, backButton(back)), status, asking, box, h("div", { class: "row" }, save, historyButton), unsaved, history);
}
