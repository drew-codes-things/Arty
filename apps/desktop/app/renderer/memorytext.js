'use strict';

const MEMORY_TEXT_SOURCES = {
  chat: 'Learned in a chat',
  tool: 'Arty’s memory tool',
  app: 'Memory page',
  text: 'Edited as text',
  forget: 'Forgotten',
  tidy: 'Nightly tidy-up',
  restore: 'Tidy-up undone',
  found: 'As Arty found it',
};
const MEMORY_TEXT_UNKNOWN_SOURCE = 'Changed';
const MEMORY_TEXT_FAILED = 'Arty couldn’t change its memory.';
const MEMORY_TEXT_OK = 200;
const MEMORY_TEXT_REFUSED = 400;
const MEMORY_TEXT_STALE = 409;

function memoryCount(value) {
  return Number.isFinite(value) ? value : 0;
}

function memorySourceWords(version) {
  if (version.source === 'rollback') return `Rolled back to #${version.rolled_back_to}`;
  return MEMORY_TEXT_SOURCES[version.source] ?? MEMORY_TEXT_UNKNOWN_SOURCE;
}

function memoryVersionSummary(version) {
  return `#${version.id} ${memorySourceWords(version)}: ${memoryCount(version.added)} added, ${memoryCount(version.removed)} removed, `
    + `${memoryCount(version.facts)} facts`;
}

function memorySureness(answer) {
  const changed = memoryCount(answer.evidence_changed);
  return changed ? `Updated how sure Arty is about ${changed} ${changed === 1 ? 'fact' : 'facts'}.` : '';
}

function memorySavedMessage(answer) {
  const sure = memorySureness(answer);
  if (!answer.changed) return withMemoryWarning(sure || 'No changes to save.', answer);
  const saved = `Saved as #${answer.saved_version}: ${memoryCount(answer.added)} added, ${memoryCount(answer.removed)} removed.`;
  return withMemoryWarning(sure ? `${saved} ${sure}` : saved, answer);
}

function memoryLargeDeleteQuestion(removing) {
  return `Remove ${removing} ${removing === 1 ? 'fact' : 'facts'}? You can roll this back from History.`;
}

function memoryConfirmedSave(counted, current) {
  return counted === current ? { text: counted, confirm: true } : { text: current, confirm: false };
}

function memoryTextOutcome(status, answer) {
  const body = answer ?? {};
  if (status === MEMORY_TEXT_STALE && Number.isInteger(body.confirm_large_delete)) {
    return { kind: 'confirm', message: memoryLargeDeleteQuestion(body.confirm_large_delete), removing: body.confirm_large_delete };
  }
  if (status === MEMORY_TEXT_OK) return { kind: 'saved', message: memorySavedMessage(body), text: body.text, version: body.version };
  if (status === MEMORY_TEXT_STALE && typeof body.text === 'string') {
    return { kind: 'stale', message: body.error?.message || MEMORY_TEXT_FAILED, text: body.text, version: body.version };
  }
  if (status === MEMORY_TEXT_REFUSED && Array.isArray(body.error?.lines)) {
    return { kind: 'refused', message: body.error.lines.map((item) => `Line ${item.line}: ${item.problem}`).join('\n') };
  }
  return { kind: 'failed', message: body.error?.message || MEMORY_TEXT_FAILED };
}
