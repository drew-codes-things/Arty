import { fill, h, sectionHead, showToast, withBusy } from "./dom.js";

const TITLE = "Wake words";
const SEPARATORS = /[,\n]/;
const CHANGED_ELSEWHERE = 409;
const EXPLAINED = "The names Arty answers to on every device that listens for a wake word: the room speakers, the headset and Arty Desktop. One list, kept on Arty's server. Include the spellings speech-to-text might use, separated by commas.";
const SAVED = "Saved. Devices that listen for a wake word pick it up within a minute.";
const NONE_LEFT = "Keep at least one name.";
const RELOADED = "The list changed on another device. The latest is shown: make your change again.";

export function parseWakeWords(text) {
  return String(text ?? "").split(SEPARATORS).map((word) => word.trim()).filter(Boolean);
}

function loading(container) {
  fill(container, sectionHead(TITLE), h("p", { class: "notice" }, "Loading..."));
}

function failed(container, error, retry) {
  fill(container, sectionHead(TITLE), h("p", { class: "notice error-text" }, error.message),
    h("button", { type: "button", class: "button", onclick: retry }, "Try again"));
}

function showList(container, api, state) {
  const input = h("input", { value: state.words.join(", "), "aria-label": TITLE, autocapitalize: "words", spellcheck: "false" });
  const save = h("button", { type: "submit", class: "button primary" }, "Save");
  const form = h("form", { class: "form" }, h("label", {}, "Names", input), save);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    withBusy(save, () => saveList(container, api, state, input.value));
  });
  fill(container, sectionHead(TITLE), h("p", { class: "notice" }, EXPLAINED), form);
}

async function saveList(container, api, state, typed) {
  const words = parseWakeWords(typed);
  if (!words.length) {
    showToast(NONE_LEFT);
    return;
  }
  try {
    showList(container, api, await api.saveWakeWords(words, state.version));
    showToast(SAVED);
  } catch (error) {
    if (error.status !== CHANGED_ELSEWHERE) throw error;
    await renderWakeWords(container, api);
    showToast(RELOADED);
  }
}

export async function renderWakeWords(container, api) {
  loading(container);
  try {
    showList(container, api, await api.wakeWords());
  } catch (error) {
    failed(container, error, () => renderWakeWords(container, api));
  }
}
