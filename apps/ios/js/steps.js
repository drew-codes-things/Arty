const MS_PER_SECOND = 1000;
const SECONDS_PER_MINUTE = 60;
const MAX_STEPS = 60;
const MAX_PAGES = 8;
const LABEL_CHARS = 80;
const DETAIL_CHARS = 120;
const URL_CHARS = 500;
export const MAX_STORED_CHARS = 1500;
const STORED_PAGES = 3;
const STATES = ["running", "done", "failed", "waiting"];
const WEB_PROTOCOLS = ["http:", "https:"];
const RUNNING = "running";
const WAITING = "waiting";
export const LABEL_STAYS_MS = 700;
const THINKING_KIND = "thinking";
const SEARCH_KIND = "search";
const UNKNOWN_KIND_LABEL = "Step";
const PLAIN_LABEL = "Thinking";
const HIDDEN_CHARACTERS = /[\p{Bidi_Control}\u200b\u2060\ufeff]/gu;
const SEEN_CHARACTER = /[^\s\p{Cc}\p{Cf}\p{Default_Ignorable_Code_Point}\u2800]/u;
const KIND_LABELS = {
  thinking: "Thinking", search: "Search", read: "Reading", calendar: "Calendar", mail: "Mail", memory: "Memory", file: "File",
  computer: "Computer", code: "Code", home: "Home server", job: "Reminders and jobs", check: "Check", writing: "Writing",
};

function plainText(value, most) {
  if (typeof value !== "string") return "";
  const shown = value.replace(HIDDEN_CHARACTERS, "").replace(/\s+/g, " ").trim().slice(0, most);
  return SEEN_CHARACTER.test(shown) ? shown : "";
}

function wholeNumber(value) {
  return Number.isFinite(value) && value >= 0 ? Math.round(value) : null;
}

function webAddress(value) {
  if (typeof value !== "string" || value.length > URL_CHARS) return "";
  try {
    return WEB_PROTOCOLS.includes(new URL(value).protocol) ? value : "";
  } catch {
    return "";
  }
}

function readPage(page) {
  const url = webAddress(page?.url);
  const site = plainText(page?.site, LABEL_CHARS);
  const title = plainText(page?.title, LABEL_CHARS) || site;
  return title ? { title, site, ...(url ? { url } : {}) } : null;
}

function plainWordFor(kind) {
  return Object.hasOwn(KIND_LABELS, kind) ? KIND_LABELS[kind] : UNKNOWN_KIND_LABEL;
}

function labelOfAnEmptiedStep(step) {
  return typeof step?.kind !== "string" || step.label ? "" : plainWordFor(step.kind);
}

function readStep(step, index) {
  const label = plainText(step?.label, LABEL_CHARS) || labelOfAnEmptiedStep(step);
  if (!label) return null;
  const detail = plainText(step.detail, DETAIL_CHARS);
  const pages = (Array.isArray(step.pages) ? step.pages : []).slice(0, MAX_PAGES).map(readPage).filter(Boolean);
  const results = wholeNumber(step.results);
  return {
    id: wholeNumber(step.id) ?? index, kind: plainText(step.kind, LABEL_CHARS), label, state: STATES.includes(step.state) ? step.state : "done",
    ms: wholeNumber(step.ms), ...(detail ? { detail } : {}), ...(pages.length ? { pages } : {}), ...(results !== null ? { results } : {}),
  };
}

function readInOrderOfIds(steps) {
  return steps.map((step, index) => [wholeNumber(step?.id) ?? Infinity, readStep(step, index)])
    .filter(([, read]) => read).sort(([one], [other]) => one - other || 0).map(([, read]) => read);
}

export function readTimeline(timeline) {
  if (!Array.isArray(timeline?.steps)) return null;
  return { steps: readInOrderOfIds(timeline.steps.slice(0, MAX_STEPS)), ms: wholeNumber(timeline.ms) ?? 0 };
}

export function hasSteps(timeline) {
  return Boolean(timeline?.steps?.length);
}

export function storedTimeline(timeline) {
  const read = readTimeline(timeline);
  if (!hasSteps(read)) return null;
  const shorter = [
    ({ pages, ...step }) => ({ ...step, ...(pages ? { pages: pages.slice(0, STORED_PAGES) } : {}) }),
    ({ pages, ...step }) => step,
    ({ pages, detail, ...step }) => step,
  ];
  const forms = [read, ...shorter.map((shorten) => ({ ...read, steps: read.steps.map(shorten) }))];
  return forms.find(fitsTheStore) ?? withTheRestInOne(forms.at(-1));
}

function fitsTheStore(timeline) {
  return JSON.stringify(timeline).length <= MAX_STORED_CHARS;
}

function withTheRestInOne(timeline) {
  const { steps } = timeline;
  for (let kept = steps.length - 1; kept > 0; kept -= 1) {
    const rest = { id: steps[kept].id, kind: "other", label: `${steps.length - kept} more steps`, state: "done", ms: null };
    const shortened = { ...timeline, steps: [...steps.slice(0, kept), rest] };
    if (fitsTheStore(shortened)) return shortened;
  }
  return null;
}

export function durationLabel(ms) {
  const seconds = Math.max(1, Math.round(ms / MS_PER_SECOND));
  if (seconds < SECONDS_PER_MINUTE) return `${seconds}s`;
  return `${Math.floor(seconds / SECONDS_PER_MINUTE)}m ${seconds % SECONDS_PER_MINUTE}s`;
}

export function thoughtLine(timeline) {
  return `Thought for ${durationLabel(timeline.ms)}`;
}

export function plainLine(now) {
  return { id: null, label: PLAIN_LABEL, since: now };
}

function stepGoingOn(steps) {
  return steps.filter(({ state }, index) => state === RUNNING || (state === WAITING && index === steps.length - 1)).at(-1);
}

function mayStillBeShown(line, steps) {
  return line.id === null || steps.some(({ id, kind, label }) => id === line.id && (label === line.label || label !== plainWordFor(kind)));
}

export function nextLine(line, timeline, now) {
  const steps = timeline?.steps ?? [];
  const { id, label } = stepGoingOn(steps) ?? plainLine(now);
  if (label === line.label) return { ...line, id };
  const shownFor = now - line.since;
  const isTooSoon = shownFor >= 0 && shownFor < LABEL_STAYS_MS;
  return isTooSoon && mayStillBeShown(line, steps) ? line : { id, label, since: now };
}

function resultsLabel(count) {
  if (count === 0) return "No results";
  return `${count} result${count === 1 ? "" : "s"}`;
}

function rowFor(step) {
  const notes = [step.kind === SEARCH_KIND && Number.isInteger(step.results) ? resultsLabel(step.results) : "",
    step.ms >= MS_PER_SECOND ? durationLabel(step.ms) : ""].filter(Boolean);
  return { key: `step-${step.id}`, marker: step.kind === SEARCH_KIND ? "globe" : "dot", state: step.state, label: step.label,
    detail: step.detail ?? "", note: notes.join(" · "), pages: step.pages ?? [] };
}

export function timelineRows(timeline, isRunning) {
  const steps = timeline?.steps ?? [];
  if (!isRunning) return steps.map(rowFor);
  const last = steps.at(-1);
  const lastIsTheThinking = last?.kind === THINKING_KIND && last.state === RUNNING;
  const live = { key: "live", marker: "dot", state: "live", label: PLAIN_LABEL, detail: "", note: "", pages: [] };
  return [...(lastIsTheThinking ? steps.slice(0, -1) : steps).map(rowFor), live];
}
