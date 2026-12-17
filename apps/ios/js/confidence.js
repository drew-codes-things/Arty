export const LOWEST_PERCENT = 50;
export const HIGHEST_PERCENT = 95;
export const PERCENT_STEP = 5;
export const DEFAULT_PERCENT = 80;
export const PERCENT_CHOICES = Object.freeze(Array.from({ length: (HIGHEST_PERCENT - LOWEST_PERCENT) / PERCENT_STEP + 1 },
  (_, index) => LOWEST_PERCENT + index * PERCENT_STEP));

export function storedPercent(value) {
  return PERCENT_CHOICES.includes(value) ? value : DEFAULT_PERCENT;
}

export function confidenceFor({ confidenceOn, confidencePercent }) {
  return confidenceOn === true ? storedPercent(confidencePercent) : null;
}

export const HELD_TOOL = "confidence_held";

export function shownTools(tools) {
  return (tools ?? []).filter((tool) => tool !== HELD_TOOL);
}
