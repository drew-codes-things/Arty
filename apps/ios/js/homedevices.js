import { h } from "./dom.js";
import { inputLine, newId, problemLine, tellProblem, tick } from "./settingsfields.js";

const USE = "allowed";
const CHANGE = "may change";
const SEARCH_FROM = 20;
const NO_DEVICES = "Home Assistant has no devices Arty could show.";
const NO_MATCH = "No device matches.";

const wordsIn = (text) => text.toLowerCase().split(/\s+/).filter(Boolean);

function deviceItem(device, value) {
  const line = problemLine();
  const name = h("h3", { id: newId("device"), class: "card-title" }, device.name);
  const facts = h("p", { class: "device-facts" }, [device.room, device.kind, device.id].filter(Boolean).join(", "));
  const may = h("p", { id: newId("may") }, device.may);
  const use = tick(`Arty may use ${device.name}`, Boolean(value), {}, may, line);
  const change = device.change ? tick(device.change, value === CHANGE, {}, name, line) : null;
  const showSecondTick = () => {
    if (!change) return;
    change.element.hidden = !use.box.checked;
    if (!use.box.checked) change.box.checked = false;
  };
  use.box.addEventListener("change", showSecondTick);
  showSecondTick();
  const element = h("div", { class: "card home-device", role: "group", "aria-labelledby": name.id }, name, facts, may, use.element, change?.element, line);
  const controls = [use, change].filter(Boolean).map(({ box }) => box);
  const found = `${device.name} ${device.room} ${device.kind} ${device.id}`.toLowerCase();
  return { name: device.id, element, controls, matches: (words) => words.every((word) => found.includes(word)),
    tell: (message) => {
      if (message) element.hidden = false;
      tellProblem(line, controls, message);
    },
    read: () => {
      if (!use.box.checked) return null;
      return change?.box.checked ? CHANGE : USE;
    } };
}

function deviceSearch(items) {
  const typed = inputLine("Search by name, room or kind", "", { type: "search" });
  const count = h("p", { class: "notice", role: "status" });
  const search = () => {
    const words = wordsIn(typed.input.value);
    for (const item of items) item.element.hidden = !item.matches(words);
    const seen = items.filter((item) => !item.element.hidden).length;
    count.textContent = seen ? `${words.length ? `${seen} of ` : ""}${items.length} devices` : NO_MATCH;
  };
  search();
  typed.input.addEventListener("input", search);
  typed.input.addEventListener("keydown", (event) => {
    if (event.key === "Enter") event.preventDefault();
  });
  return [typed.element, count];
}

export function homeDevicesField(setting, view) {
  const { devices = [], notes = [] } = view;
  const value = setting.value ?? {};
  const line = problemLine();
  const items = devices.map((device) => deviceItem(device, value[device.id]));
  return { element: h("div", { class: "form" }, h("p", { class: "notice" }, setting.help),
    view.home_answers === false ? h("p", { class: "error-text", role: "alert" }, view.why_no_list) : null, notes.map((note) => h("p", { class: "notice" }, note)),
    view.home_answers !== false && !items.length ? h("p", { class: "notice" }, NO_DEVICES) : null,
    items.length > SEARCH_FROM ? deviceSearch(items) : null, line, items.map((item) => item.element)),
  controls: items.flatMap((item) => item.controls), line, items,
  read: () => Object.fromEntries(items.map((item) => [item.name, item.read()]).filter(([, found]) => found !== null)) };
}
