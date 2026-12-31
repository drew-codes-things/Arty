import { UNKNOWABLE_HELD_TOOL } from "./confidence.js";

const CONFIRMED = "confirmed";
const STARTED = "started";
const UNKNOWN = "unknown";
const FAILED = "failed";
const HELD = "held";
const OWN_STEPS = new Set(["use_tools", UNKNOWABLE_HELD_TOOL]);
export const STOPPED_BEFORE_SENDING = "You stopped this before it was sent.";
export const TOO_LATE_TO_STOP = "Too late to stop: Arty had already finished. The answer is on its way.";
const STOPPED = "You stopped this answer.";
const WITHDRAWN = "Arty was waiting for your OK. That question is withdrawn, so nothing was allowed.";

export function stopFailure(error) {
  return `Arty is still answering: the stop didn't arrive. ${error.message}`;
}

function outcomeOf({ state, worked }) {
  if (state === STARTED) return STARTED;
  if (state === FAILED || worked === false) return FAILED;
  return state === CONFIRMED && worked === true ? CONFIRMED : UNKNOWN;
}

function stepNames(steps, outcome) {
  const names = steps.filter((step) => outcomeOf(step) === outcome && !OWN_STEPS.has(step.name)).map((step) => String(step.name).split("__").pop().replaceAll("_", " "));
  return [...new Set(names)].join(", ");
}

function stepLines({ steps = [], pending = [] }) {
  const done = stepNames(steps, CONFIRMED);
  const failed = stepNames(steps, FAILED);
  const unknown = stepNames(steps, UNKNOWN);
  const begun = stepNames(steps, STARTED);
  const held = pending.filter((item) => item.kind === HELD).map((item) => item.summary).join(", ");
  return [
    done && `Done before that, and it stands: ${done}.`,
    failed && `Didn't work or wasn't run: ${failed}.`,
    unknown && `Ran, but it isn't known whether it worked: ${unknown}. Check before trying again.`,
    begun && `Had begun when you pressed Stop, and it isn't known how far it got: ${begun}. Check before trying again.`,
    held && `Not stopped, it still goes ahead unless you press Undo: ${held}.`,
  ].filter(Boolean);
}

export function stopNote({ turn, withdrawn = 0, problem = "" }) {
  const steps = turn ? stepLines(turn) : [`Arty couldn't say which steps had already run (${problem}). Check before trying again.`];
  return [STOPPED, ...steps, ...(withdrawn ? [WITHDRAWN] : [])];
}
