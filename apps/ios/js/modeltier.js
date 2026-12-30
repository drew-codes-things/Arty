import { h } from "./dom.js";
import { loadPreferences } from "./settings.js";

export const TIER_UNKNOWN = "Model in use: Arty can't tell how well it was checked.";

export function tierLine(models, choice) {
  const withTier = models.filter((model) => model.tierWords);
  const usesTheMainModel = !choice || choice === "auto";
  const inUse = usesTheMainModel ? withTier[0] : withTier.find((model) => model.id === choice);
  return inUse ? `Model in use: ${inUse.label || inUse.model || inUse.name}, ${inUse.tierWords}` : TIER_UNKNOWN;
}

export function renderModelTier(api, storage) {
  const line = h("p", { class: "notice" }, "Model in use: checking...");
  api.models()
    .then((models) => { line.textContent = tierLine(models, loadPreferences(storage).modelChoice); })
    .catch(() => { line.textContent = TIER_UNKNOWN; });
  return line;
}
