import { answerGuard, flashNewQuestion } from "./answerguard.js";
import { fill, formatMoment, fromUnixSeconds, h, sectionHead, showToast, withBusy } from "./dom.js";
import { forgetButton } from "./forgetask.js";
import { hiddenNote, marked } from "./hiddentext.js";
import { needsOwnKey, ownKeyForm } from "./ownkey.js";
import { OUTSIDE_WORDS, answerCard, askForFile, askForPlaced, cardParts, readShelf, removePlugin, switchAll, switchOne } from "./plugins.js";
import { inputLine } from "./settingsfields.js";

const TITLE = "Plugins";
const HELP = "A plugin adds tools and skills somebody else made. You see what it may do before anything is installed.";
const OFF = "Plugins are off. Switch on Use plugins here to install one or to use the ones below.";
const NONE = "No plugins installed.";
const NOT_THERE_YET = "This Arty can't show its plugins yet. Update Arty's server first.";
const NOT_WHOLE = "This card didn't arrive whole, or its question is no longer open, so it can't be allowed here. Refresh to load it again.";
const STILL_INSTALLING = "Your answer was sent, and Arty is still working on it. Refresh in a moment.";
const ITS_WORDS = "In the plugin's own words, not checked by Arty:";
const UNKNOWN_ORIGIN = "It isn't known which file it came from";
const SHOW_CARD = "Show what it may do";
const NOT_FOUND = 404;

function pluginWords(...words) {
  return h("div", { class: "plugin-words" }, h("p", { class: "learned-meta" }, ITS_WORDS), words);
}

function toggle(label, isOn, change) {
  const box = h("input", { type: "checkbox", checked: isOn });
  box.checked = isOn;
  box.addEventListener("change", async () => {
    box.disabled = true;
    try {
      await change(box.checked);
    } catch (error) {
      box.checked = !box.checked;
      showToast(error.message);
    } finally {
      box.disabled = false;
    }
  });
  return { box, element: h("label", { class: "toggle" }, h("span", {}, label), box) };
}

function waitingCard(asked, api, container, reload) {
  const guard = answerGuard();
  const { ours, theirs } = cardParts(asked.card);
  const answer = (action, label) => {
    const button = h("button", { type: "button", class: `button small${action === "approve" ? " primary" : ""}`, "aria-label": marked(`${label}: ${asked.name} ${asked.version}`) }, label);
    button.addEventListener("click", () => {
      if (!guard.isReady()) return undefined;
      buttons.forEach((one) => { one.disabled = true; });
      return answerCard(api, asked, action, { isWanted: () => container.isConnected })
        .then((result) => reload({ outcome: result || STILL_INSTALLING }), (error) => reload({ outcome: error.message, isError: true }));
    });
    return button;
  };
  const buttons = [...(asked.answers ? [answer("approve", "Allow")] : []), answer("deny", "Deny")];
  const card = h("article", { class: "card kind-approval plugin-card", tabindex: "-1", dataset: { task: String(asked.task_id) } },
    hiddenNote(asked.card),
    h("div", { class: "card-body plugin-asks" }, marked(ours)),
    theirs ? h("div", { class: "plugin-words" }, h("p", { class: "learned-meta" }, OUTSIDE_WORDS), h("div", { class: "card-body" }, marked(theirs))) : null,
    asked.answers ? null : h("p", { class: "error-text" }, NOT_WHOLE),
    h("div", { class: "row" }, buttons));
  return flashNewQuestion(card, buttons, guard);
}

function toolsOf(plugin) {
  const lines = [...plugin.tools.map((tool) => `${tool.name}: ${tool.about}`), ...plugin.skills.map((skill) => `Skill "${skill.name}"`)];
  return h("details", {}, h("summary", {}, `Tools and skills (${lines.length})`), pluginWords(h("ul", {}, lines.map((line) => h("li", {}, line)))));
}

function pluginCard(plugin, api, reload) {
  const remove = forgetButton("Remove", `Remove ${plugin.name}`, `Remove ${plugin.name}? Its tools, skills and permissions go. To use it again you have to install it again.`, async () => {
    await removePlugin(api, plugin.name);
    await reload({ outcome: `${plugin.name} was removed.` });
  }, { yes: "Remove it", no: "Keep it" });
  const installed = formatMoment(fromUnixSeconds(plugin.installed));
  return h("article", { class: "card plugin-card" },
    h("h4", { class: "card-title" }, `${plugin.name} ${plugin.version}`),
    h("p", { class: "learned-meta" }, `${plugin.from ? `From ${plugin.from}` : UNKNOWN_ORIGIN}. Installed ${installed}.`),
    h("p", { class: "plugin-may" }, "What it may do:"), h("ul", {}, plugin.may.map((line) => h("li", {}, line))),
    pluginWords(h("p", { class: "card-body" }, plugin.about), plugin.file ? h("p", { class: "card-body" }, `The file is called: ${plugin.file}`) : null), toolsOf(plugin),
    toggle(`Use ${plugin.name}`, plugin.on !== false, (on) => switchOne(api, plugin.name, on)).element,
    h("div", { class: "row" }, remove.open), remove.slot);
}

function installForm(typed, readTyped, name, ask, reload) {
  const send = h("button", { type: "submit", class: "button primary", "aria-label": `${SHOW_CARD}: ${name}` }, SHOW_CARD);
  const form = h("form", { class: "form" }, typed.element, send);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    typed.tell("");
    return withBusy(send, async () => {
      try {
        const asked = await ask(readTyped());
        await reload({ task: asked.task_id });
      } catch (error) {
        typed.tell(error.message);
      }
    });
  });
  return form;
}

function installSection(api, reload) {
  const file = inputLine("Plugin file (.zip) on this phone", "", { type: "file", accept: ".zip,application/zip" });
  const placed = inputLine("Its name in the plugin folder", "", { placeholder: "dice.zip" });
  return [h("h3", { class: "kicker" }, "Install or update one"),
    installForm(file, () => file.input.files[0], "file on this phone", (chosen) => askForFile(api, chosen), reload),
    h("details", {}, h("summary", {}, "It is on the computer Arty runs on"),
      installForm(placed, () => placed.input.value.trim(), "file in the plugin folder", (name) => askForPlaced(api, name), reload))];
}

function showShelf(container, api, shelf, { outcome = "", isError = false, task = null, isSwitched = false } = {}) {
  const reload = (next) => load(container, api, next);
  const all = toggle("Use plugins", shelf.on, async (on) => {
    await switchAll(api, on);
    await reload({ isSwitched: true });
  });
  const status = h("p", { class: `notice${isError ? " error-text" : ""}`, role: "status", tabindex: "-1" }, outcome);
  const waiting = shelf.waiting.map((asked) => waitingCard(asked, api, container, reload));
  fill(container, sectionHead(TITLE, h("button", { type: "button", class: "button small", onclick: () => reload() }, "Refresh")),
    h("p", { class: "notice" }, HELP), all.element, shelf.on ? null : h("p", { class: "notice" }, OFF), status,
    waiting.length ? [h("h3", { class: "kicker" }, "Waiting for your answer"), waiting] : null,
    shelf.on ? installSection(api, reload) : null,
    h("h3", { class: "kicker" }, `Installed (${shelf.plugins.length})`),
    shelf.plugins.length ? shelf.plugins.map((plugin) => pluginCard(plugin, api, reload)) : h("p", { class: "notice" }, NONE));
  if (isSwitched) all.box.focus();
  else if (outcome) status.focus();
  else waiting.find((card) => card.dataset.task === String(task))?.focus();
}

async function load(container, api, next) {
  try {
    showShelf(container, api, await readShelf(api), next);
  } catch (error) {
    if (needsOwnKey(error)) {
      fill(container, sectionHead(TITLE), ownKeyForm(api, "Open plugins", async (keyed) => showShelf(container, keyed, await readShelf(keyed))));
      return;
    }
    fill(container, sectionHead(TITLE), h("p", { class: "notice error-text", role: "alert" }, error.status === NOT_FOUND ? NOT_THERE_YET : error.message),
      h("button", { type: "button", class: "button", onclick: () => renderPlugins(container, api) }, "Try again"));
  }
}

export async function renderPlugins(container, api) {
  fill(container, sectionHead(TITLE), h("p", { class: "notice" }, "Loading..."));
  await load(container, api);
}
