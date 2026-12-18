export const DEFAULT_REPLY_MODE = "instant";
export const REPLY_MODES = Object.freeze({
  instant: Object.freeze({ label: "Instant", thinking: false, description: "Instant: quick replies" }),
  thinking: Object.freeze({ label: "Thinking", thinking: true, description: "Thinking: works it through step by step, a little slower" }),
});

export function storedReplyMode(value) {
  return typeof value === "string" && Object.hasOwn(REPLY_MODES, value) ? value : DEFAULT_REPLY_MODE;
}

export function thinksFor(mode) {
  return REPLY_MODES[storedReplyMode(mode)].thinking;
}

export const CANT_THINK_NOTE = "This model can't think; replies are Instant.";
export const THINKING_NOT_USED_NOTE = "Thinking wasn't used for this reply.";

export function thinkingAvailable(models, modelId) {
  const entry = (models ?? []).find((model) => model.id === modelId);
  return entry?.canThink !== false;
}

export function shownReplyMode(mode, available) {
  return available ? storedReplyMode(mode) : DEFAULT_REPLY_MODE;
}

export function thinkingNotUsed(arty, asked) {
  return asked === true && arty?.thinking_used === false;
}

const REPLY_MODE_ORDER = Object.freeze(Object.keys(REPLY_MODES));
const ARROW_STEPS = Object.freeze({ ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 });

export function nextReplyMode(mode, key) {
  if (key === "Home") return REPLY_MODE_ORDER[0];
  if (key === "End") return REPLY_MODE_ORDER.at(-1);
  const step = ARROW_STEPS[key];
  if (!step) return null;
  const at = REPLY_MODE_ORDER.indexOf(storedReplyMode(mode));
  return REPLY_MODE_ORDER[(at + step + REPLY_MODE_ORDER.length) % REPLY_MODE_ORDER.length];
}
