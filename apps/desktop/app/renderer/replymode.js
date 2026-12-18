'use strict';

const REPLY_MODE_STORAGE_KEY = 'replyMode';
const DEFAULT_REPLY_MODE = 'instant';
const REPLY_MODES = Object.freeze({
  instant: Object.freeze({ label: 'Instant', thinking: false, description: 'Instant: quick replies' }),
  thinking: Object.freeze({ label: 'Thinking', thinking: true, description: 'Thinking: works it through step by step, a little slower' }),
});

function storedReplyMode(value) {
  return Object.hasOwn(REPLY_MODES, String(value)) ? String(value) : DEFAULT_REPLY_MODE;
}

const CANT_THINK_NOTE = "This model can't think; replies are Instant.";
const THINKING_NOT_USED_NOTE = "Thinking wasn't used for this reply.";

function thinkingNotUsed(numbers, asked) {
  return asked === true && !!numbers && numbers.thinking_used === false;
}

function thinkingAvailable(models, modelId) {
  const entry = (models || []).find((model) => model.id === modelId);
  return !entry || entry.can_think !== false;
}

function shownReplyMode(mode, available) {
  return available ? storedReplyMode(mode) : DEFAULT_REPLY_MODE;
}

const REPLY_MODE_ORDER = Object.freeze(Object.keys(REPLY_MODES));
const ARROW_STEPS = Object.freeze({ ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 });

function nextReplyMode(mode, key) {
  if (key === 'Home') return REPLY_MODE_ORDER[0];
  if (key === 'End') return REPLY_MODE_ORDER.at(-1);
  const step = ARROW_STEPS[key];
  if (!step) return null;
  const at = REPLY_MODE_ORDER.indexOf(storedReplyMode(mode));
  return REPLY_MODE_ORDER[(at + step + REPLY_MODE_ORDER.length) % REPLY_MODE_ORDER.length];
}

function listenPath(replyMode, look = false) {
  const looking = look ? 'look=true&' : '';
  return `/listen/auto?${looking}thinking=${replyMode.thinking === true}`;
}

function createReplyMode({ initial, save, changed }) {
  let mode = storedReplyMode(initial);
  let available = true;
  const shown = () => shownReplyMode(mode, available);
  return {
    get mode() { return mode; },
    get available() { return available; },
    get thinking() { return REPLY_MODES[shown()].thinking; },
    start() { changed(shown(), available); },
    setAvailable(value) {
      available = value !== false;
      changed(shown(), available);
    },
    set(value) {
      if (!available) return;
      mode = storedReplyMode(value);
      save(mode);
      changed(mode, available);
    },
  };
}
