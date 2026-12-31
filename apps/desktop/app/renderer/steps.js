'use strict';

const STEP_LIMIT = 60;
const STEP_PAGE_LIMIT = 8;
const STEP_LABEL_CHARS = 80;
const STEP_DETAIL_CHARS = 120;
const STEP_URL_CHARS = 500;
const STEP_STATES = ['running', 'done', 'failed', 'waiting'];
const STEP_KINDS = ['thinking', 'search', 'read', 'calendar', 'mail', 'memory', 'file', 'computer', 'code', 'home', 'job', 'check', 'writing', 'other'];
const STEP_KIND_WORDS = {
  thinking: 'Thinking', search: 'Search', read: 'Reading', calendar: 'Calendar', mail: 'Mail', memory: 'Memory', file: 'File',
  computer: 'Computer', code: 'Code', home: 'Home server', job: 'Reminders and jobs', check: 'Check', writing: 'Writing', other: 'Step',
};
const STEP_PLAIN_LABEL = 'Thinking';
const STEP_LABEL_STAYS_MS = 700;
const STEP_MS_PER_SECOND = 1000;
const STEP_SECONDS_PER_MINUTE = 60;
const HIDDEN_CHARACTERS = /[\p{Bidi_Control}\p{Cs}\u200b\u2060\ufeff]/gu;
const SPACING_CHARACTERS = /[\s\p{Cc}]+/gu;
const SEEN_CHARACTER = /[^\s\p{Cc}\p{Cf}\p{Default_Ignorable_Code_Point}\u2800]/u;
const CODE_UNITS_PER_CHARACTER = 4;

function stepText(value, most) {
  if (typeof value !== 'string') return '';
  const plain = value.slice(0, most * CODE_UNITS_PER_CHARACTER).replace(HIDDEN_CHARACTERS, '').replace(SPACING_CHARACTERS, ' ').trim();
  const shown = Array.from(plain).slice(0, most).join('');
  return SEEN_CHARACTER.test(shown) ? shown : '';
}

function stepNumber(value) {
  return Number.isFinite(value) && value >= 0 ? Math.round(value) : null;
}

function webAddress(value, mostCharacters) {
  if (typeof value !== 'string' || value.length > mostCharacters) return null;
  try {
    const address = new URL(value);
    const isWeb = address.protocol === 'http:' || address.protocol === 'https:';
    return isWeb && !address.username && !address.password ? address : null;
  } catch {
    return null;
  }
}

function stepPage(page) {
  const address = webAddress(page?.url, STEP_URL_CHARS);
  const host = address ? address.host : stepText(page?.site ?? page?.host, STEP_LABEL_CHARS);
  const title = stepText(page?.title, STEP_LABEL_CHARS) || host;
  return title ? { title, host, url: address ? address.href : '' } : null;
}

function knownStepKind(kind) {
  return STEP_KINDS.includes(kind) ? kind : 'other';
}

function labelOfAnEmptiedStep(step) {
  return typeof step?.kind !== 'string' || step.label ? '' : STEP_KIND_WORDS[knownStepKind(step.kind)];
}

function readStep(step) {
  const label = stepText(step?.label, STEP_LABEL_CHARS) || labelOfAnEmptiedStep(step);
  if (!label || !STEP_STATES.includes(step.state)) return null;
  const pages = Array.isArray(step.pages) ? step.pages.slice(0, STEP_PAGE_LIMIT) : [];
  return {
    id: stepNumber(step.id),
    kind: knownStepKind(step.kind),
    label,
    state: step.state,
    ms: stepNumber(step.ms),
    detail: stepText(step.detail, STEP_DETAIL_CHARS),
    count: stepNumber(step.count),
    results: stepNumber(step.results),
    pages: pages.map(stepPage).filter(Boolean),
  };
}

function createStepList() {
  const kept = new Map();
  return {
    take(raw) {
      const step = readStep(raw);
      if (!step) return false;
      const key = step.id ?? `${step.kind} ${step.label}`;
      const known = kept.get(key);
      if (!known && kept.size >= STEP_LIMIT) return false;
      kept.set(key, step);
      return true;
    },
    all: () => [...kept.values()].sort((one, other) => (one.id ?? Infinity) - (other.id ?? Infinity) || 0),
  };
}

function readTimeline(timeline) {
  if (!Array.isArray(timeline?.steps)) return null;
  const list = createStepList();
  timeline.steps.slice(0, STEP_LIMIT).forEach((step) => list.take(step));
  return { steps: list.all(), ms: stepNumber(timeline.ms) ?? 0 };
}

function settledSteps(steps) {
  const settle = (step) => (step.kind === 'thinking' || step.kind === 'writing' ? 'done' : 'failed');
  return steps.map((step) => (step.state === 'running' ? { ...step, state: settle(step) } : step));
}

function durationLabel(ms) {
  const seconds = Math.max(1, Math.round(ms / STEP_MS_PER_SECOND));
  if (seconds < STEP_SECONDS_PER_MINUTE) return `${seconds}s`;
  return `${Math.floor(seconds / STEP_SECONDS_PER_MINUTE)}m ${seconds % STEP_SECONDS_PER_MINUTE}s`;
}

function thoughtLabel(ms) {
  return `Thought for ${durationLabel(ms)}`;
}

function stepGoingOn(steps) {
  return steps.filter(({ state }, index) => state === 'running' || (state === 'waiting' && index === steps.length - 1)).at(-1);
}

function mayStillBeShown(line, steps) {
  return line.id === null || steps.some(({ id, kind, label }) => id === line.id && (label === line.label || label !== STEP_KIND_WORDS[kind]));
}

function nextWorkingLine(line, steps, now) {
  const { id, label } = stepGoingOn(steps) ?? { id: null, label: STEP_PLAIN_LABEL };
  if (label === line?.label) return { ...line, id };
  const isTooSoon = line !== null && now - line.since < STEP_LABEL_STAYS_MS;
  return isTooSoon && mayStillBeShown(line, steps) ? line : { id, label, since: now };
}

function workingSeconds(elapsedMs) {
  return ` ${Math.floor(elapsedMs / STEP_MS_PER_SECOND)}s`;
}

function stepNotes(step) {
  const found = step.results === null ? '' : step.results === 0 ? 'No results' : `${step.results} result${step.results === 1 ? '' : 's'}`;
  const state = step.state === 'failed' ? 'Failed' : step.state === 'waiting' ? 'Waiting for your OK' : '';
  return [state === step.label ? '' : state, found, step.ms >= STEP_MS_PER_SECOND ? durationLabel(step.ms) : ''].filter(Boolean).join(' · ');
}

function stepRows(steps, isRunning) {
  const rows = steps.map((step) => ({
    key: `step ${step.id ?? `${step.kind} ${step.label}`}`, kind: step.kind, state: step.state, label: step.label, detail: step.detail,
    note: stepNotes(step), pages: step.pages,
  }));
  if (!isRunning) return rows;
  const last = steps.at(-1);
  const lastIsTheThinking = last?.kind === 'thinking' && last.state === 'running';
  const live = { key: 'live', kind: 'thinking', state: 'live', label: STEP_PLAIN_LABEL, detail: '', note: '', pages: [] };
  return [...(lastIsTheThinking ? rows.slice(0, -1) : rows), live];
}
