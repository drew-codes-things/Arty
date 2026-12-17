import { PERCENT_CHOICES, storedPercent } from "./confidence.js";
import { h } from "./dom.js";
import { loadPreferences, savePreferences } from "./settings.js";

export const SWITCH_TITLE = "Only answer when sure";
export const SWITCH_DESCRIPTION = "Arty says when it isn't sure enough instead of guessing. Answers from a search or a tool carry their source and aren't held back.";

export function renderConfidenceSetting(storage) {
  const saved = loadPreferences(storage);
  const percent = h("select", { "aria-label": "How sure Arty must be", disabled: !saved.confidenceOn,
    onchange: () => savePreferences(storage, { confidencePercent: storedPercent(Number(percent.value)) }) },
  ...PERCENT_CHOICES.map((choice) => h("option", { value: String(choice), selected: choice === saved.confidencePercent }, `${choice}% sure`)));
  const toggle = h("input", { type: "checkbox", checked: saved.confidenceOn, "aria-label": SWITCH_TITLE,
    onchange: () => {
      savePreferences(storage, { confidenceOn: toggle.checked });
      percent.disabled = !toggle.checked;
    } });
  return [
    h("label", { class: "toggle described" },
      h("span", { class: "toggle-text" }, h("span", {}, SWITCH_TITLE), h("small", {}, SWITCH_DESCRIPTION)), toggle),
    h("label", { class: "toggle" }, h("span", {}, "At least"), percent),
  ];
}
