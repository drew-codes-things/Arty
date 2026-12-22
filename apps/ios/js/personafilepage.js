import { fill, formatMoment, fromUnixSeconds, h, sectionHead, showToast, twoStepButton, withBusy } from "./dom.js";
import { exportSummary, importSummary, readPersonaFile } from "./personafile.js";

const TITLE = "Persona file";
const SAVE_HELP = "Saves Arty's persona and how it talks as one file you can keep or give to someone.";
const MEMORY_WARNING = "With this ticked the file also holds what Arty remembers about you and the people around you, in plain words. Anyone who gets the file can read it.";
const LOAD_HELP = "Choose a persona file. You see everything it would change first, and nothing changes until you tap Use this.";
const IN_USE = "In use now. Undo works again, also after a restart.";
const WAITING = "Arty is still taking imported facts out of its memory. It finishes on its own when the memory store answers.";
const REMOVED = "All imported memory was removed.";
const FILE_TYPE = "application/json";

async function saveToPhone(answer) {
  const blob = new Blob([JSON.stringify(answer.file, null, 2)], { type: FILE_TYPE });
  const file = new File([blob], answer.filename, { type: FILE_TYPE });
  try {
    if (navigator.canShare?.({ files: [file] })) return await navigator.share({ files: [file] });
  } catch (error) {
    if (error.name === "AbortError") return undefined;
  }
  return h("a", { href: URL.createObjectURL(blob), download: answer.filename }).click();
}

function tick(label) {
  const box = h("input", { type: "checkbox", "aria-label": label });
  return { box, line: h("label", { class: "toggle" }, h("span", {}, label), box) };
}

function lines(title, items) {
  return items.length ? [h("h3", { class: "kicker" }, title), h("ul", { class: "learned-list" }, items.map((item) => h("li", { class: "memory-fact" }, item)))] : [];
}

function previewParts(shown, use) {
  return [
    h("h3", { class: "kicker" }, `What "${shown.from}" would change`),
    h("ul", { class: "learned-list" }, shown.changes.map((change) => h("li", { class: "memory-fact" }, change))),
    ...(shown.persona ? [h("h3", { class: "kicker" }, "The whole style text"), h("pre", { class: "memory-text-view" }, shown.persona)] : []),
    ...shown.memory.flatMap((entry) => lines(entry.name, entry.facts)),
    ...lines("Left out", shown.left_out),
    h("p", { class: "notice" }, shown.undo),
    ...(shown.nothing ? [] : [use]),
  ];
}

function saveSection(api) {
  const memory = tick("Include what Arty remembers");
  const outcome = h("p", { class: "notice" }, SAVE_HELP);
  const save = h("button", { type: "button", class: "button primary" }, "Save the file");
  save.addEventListener("click", () => withBusy(save, async () => {
    const answer = await api.exportPersona(memory.box.checked);
    fill(outcome, exportSummary(answer));
    await saveToPhone(answer);
  }));
  return [h("h3", { class: "kicker" }, "Save as a file"), memory.line, h("p", { class: "notice" }, MEMORY_WARNING), save, outcome];
}

function loadSection(api, reload) {
  const memory = tick("Also use the memory in the file");
  const input = h("input", { type: "file", accept: `.json,${FILE_TYPE}`, "aria-label": "Persona file to load" });
  const preview = h("div", { class: "form" }, h("p", { class: "notice" }, LOAD_HELP));
  let newest = 0;
  const show = async () => {
    const [chosen] = input.files;
    if (!chosen) return;
    newest += 1;
    const asked = newest;
    const withMemory = memory.box.checked;
    fill(preview, h("p", { class: "notice" }, "Reading the file..."));
    try {
      const file = await readPersonaFile(chosen);
      const shown = await api.previewPersona(file, withMemory);
      if (asked !== newest) return;
      const use = h("button", { type: "button", class: "button primary" }, "Use this");
      use.addEventListener("click", () => withBusy(use, async () => {
        await api.importPersona(file, withMemory, shown.preview);
        await reload(IN_USE);
      }));
      fill(preview, previewParts(shown, use));
    } catch (error) {
      if (asked === newest) fill(preview, h("p", { class: "notice error-text" }, error.message));
    }
  };
  input.addEventListener("change", show);
  memory.box.addEventListener("change", show);
  return [h("h3", { class: "kicker" }, "Load a file"), memory.line, input, preview];
}

async function thenReload(work, reload) {
  try {
    await reload(await work());
  } catch (error) {
    showToast(error.message);
    await reload();
  }
}

function importItem(item, isNewest, api, reload) {
  const undo = twoStepButton("Undo", "Tap again to undo", () => thenReload(async () => {
    const answer = await api.undoPersona(item.id);
    return answer.warning ?? `"${item.from}" was undone.`;
  }, reload));
  return h("li", { class: "memory-fact" }, h("span", {}, item.from),
    h("small", { class: "learned-meta" }, `${formatMoment(fromUnixSeconds(item.time))}: ${importSummary(item)}`), isNewest ? undo : null);
}

function importsSection(state, api, reload) {
  if (!state.imports.length) return [];
  const remove = twoStepButton("Remove all imported memory", "Tap again to remove it", () => thenReload(async () => {
    const answer = await api.forgetPersonaMemory();
    return answer.warning ?? REMOVED;
  }, reload));
  return [h("h3", { class: "kicker" }, "Loaded files"),
    h("ul", { class: "learned-list" }, state.imports.map((item, position) => importItem(item, position === 0, api, reload))), remove];
}

export async function renderPersonaFile(container, api, outcome = "") {
  const reload = (message = "") => renderPersonaFile(container, api, message);
  fill(container, sectionHead(TITLE), h("p", { class: "notice" }, "Loading..."));
  let state;
  try {
    state = await api.personaImports();
  } catch (error) {
    fill(container, sectionHead(TITLE), h("p", { class: "notice error-text" }, error.message),
      h("button", { type: "button", class: "button", onclick: () => reload() }, "Try again"));
    return;
  }
  fill(container, sectionHead(TITLE), outcome ? h("p", { class: "notice" }, outcome) : null,
    state.memory_waiting ? h("p", { class: "notice" }, WAITING) : null,
    importsSection(state, api, reload), loadSection(api, reload), saveSection(api));
}
