'use strict';

const WAKE_WORD_SEPARATORS = /[,\n]/;
const CHANGED_ELSEWHERE = 409;
const NOT_NAMES = 422;
const WAKE_SOURCE_LINES = {
  brain: 'One list for every device that listens for a wake word. A change here reaches the others within a minute.',
  cache: 'Arty’s server can’t be reached, so this is the last list it sent. Saving needs the server.',
  'built-in': 'Arty’s server can’t be reached and has never sent a list, so these are the built-in words.',
};

function parseWakeWords(text) {
  return String(text || '').split(WAKE_WORD_SEPARATORS).map((word) => word.trim()).filter(Boolean);
}

function wakeWordsText(words) {
  return (words || []).join(', ');
}

function wakeWordsSourceLine(state) {
  return WAKE_SOURCE_LINES[state.source] || WAKE_SOURCE_LINES.brain;
}

function wakeWordsProblem(status, answer) {
  if (status === CHANGED_ELSEWHERE) return 'The list changed on another device. The latest is shown: make your change again.';
  if (status === NOT_NAMES) return 'Type names separated by commas.';
  return answer?.error?.message || `Arty's local service answered ${status}`;
}
