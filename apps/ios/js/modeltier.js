import { h } from "./dom.js";
import { loadPreferences } from "./settings.js";
import { AUTO_MODEL_ID, AUTO_MODEL_NAME } from "./turnstatus.js";

export const TIER_UNKNOWN = "Model in use: Arty can't tell how well it was checked.";
const AUTO_IN_USE = `Model in use: ${AUTO_MODEL_NAME} picks one for each message.`;

const CHAT_ONLY_LINE = /\s*This model can only talk, so nothing (?:else )?was done, sent, saved or set\./g;

export function withoutChatOnlyLine(text) {
  return text.replace(CHAT_ONLY_LINE, "");
}

export function tierLine(models, choice) {
  if (choice === AUTO_MODEL_ID) return AUTO_IN_USE;
  const withTier = models.filter((model) => model.tierWords);
  const inUse = choice ? withTier.find((model) => model.id === choice) : withTier[0];
  return inUse ? `Model in use: ${inUse.label || inUse.model || inUse.name}, ${inUse.tierWords}` : TIER_UNKNOWN;
}

export function renderModelTier(api, storage) {
  const line = h("p", { class: "notice" }, "Model in use: checking...");
  api.models()
    .then((models) => { line.textContent = tierLine(models, loadPreferences(storage).modelChoice); })
    .catch(() => { line.textContent = TIER_UNKNOWN; });
  return line;
}
