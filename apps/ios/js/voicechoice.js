import { h, showToast } from "./dom.js";

const NAMES = { british: "British", american: "American" };
const SAVED = "Saved. Arty uses this voice from the next answer on.";

function showChoice(part, api, state) {
  const picker = h("select", { onchange: () => save(part, api, state, picker) },
    state.choices.map((voice) => h("option", { value: voice }, NAMES[voice] ?? voice)));
  picker.value = state.voice;
  part.replaceChildren(h("span", {}, "Voice"), picker);
  part.hidden = !state.choices.length;
}

async function save(part, api, state, picker) {
  picker.disabled = true;
  try {
    showChoice(part, api, await api.saveSpeakingVoice(picker.value));
    showToast(SAVED);
  } catch (error) {
    showChoice(part, api, state);
    showToast(error.message);
  }
}

export function renderVoiceChoice(api) {
  const part = h("label", { class: "toggle" });
  part.hidden = true;
  api.speakingVoice().then((state) => showChoice(part, api, { voice: state.voice, choices: state.choices ?? [] })).catch(() => {});
  return part;
}
