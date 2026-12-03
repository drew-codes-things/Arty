'use strict';

const HOLD_POLL_MS = 1000;
const HOLD_MS_PER_SECOND = 1000;
const HOLD_STATES_SHOWN = ['waiting', 'counting'];
const HOLD_SEND_WINDOW_SECONDS = 10;
const UNDO_NOTES = {
  stopped: 'Stopped. It was not done.',
  'too-late': 'Too late to stop it, it already went.',
  gone: 'That is no longer held.',
  failed: 'Couldn’t reach Arty to stop it. Try again.',
};
const UNDO_OUTCOMES = { 200: 'stopped', 409: 'too-late', 404: 'gone' };
const HOLD_HIDDEN_THING = { send: 'a message', delete: 'something' };

function holdSecondsLeft(hold, fetchedAt, now) {
  if (typeof hold.seconds_left !== 'number') return null;
  return Math.max(0, Math.ceil(hold.seconds_left - (now - fetchedAt) / HOLD_MS_PER_SECOND));
}

function stoppableHolds(items, fetchedAt, now) {
  return (items ?? []).filter((hold) => HOLD_STATES_SHOWN.includes(hold.state) && holdSecondsLeft(hold, fetchedAt, now) !== 0);
}

function holdText(hold, secondsLeft, hideDetails = false) {
  const verb = hold.kind === 'delete' ? 'Deleting' : 'Sending';
  const what = hideDetails ? HOLD_HIDDEN_THING[hold.kind === 'delete' ? 'delete' : 'send'] : hold.summary;
  const when = secondsLeft === null ? ` ${HOLD_SEND_WINDOW_SECONDS} s after this reply` : ` in ${secondsLeft} s`;
  return `${verb} ${what}${when}`;
}

function undoOutcome(status) {
  return UNDO_OUTCOMES[status] ?? 'failed';
}

function undoNote(outcome, stopped = 0, total = 0) {
  if (outcome === 'partial') return `Stopped ${stopped} of ${total}, the rest already went.`;
  if (outcome === 'partial-unreached') return `Stopped ${stopped} of ${total}. Couldn’t reach Arty for the rest, try again.`;
  return UNDO_NOTES[outcome];
}

function wasStopped(answer) {
  return answer.status === 200 && Array.isArray(answer.body?.undone) && answer.body.undone.length > 0;
}

function wasNotReached(answer) {
  return answer.status === 0 || answer.status >= 500;
}

function undoResult(answers) {
  const total = answers.length;
  const stopped = answers.filter(wasStopped).length;
  const unreached = answers.some(wasNotReached);
  if (stopped === total && total > 0) return { outcome: 'stopped', stopped, total };
  if (stopped > 0) return { outcome: unreached ? 'partial-unreached' : 'partial', stopped, total };
  const failure = answers.find(wasNotReached) ?? answers.find((answer) => answer.status !== 200);
  return { outcome: failure ? undoOutcome(failure.status) : 'too-late', stopped, total };
}

function createHoldWatch({ fetchHeld, undoHeld, turnActive, isHidden = () => false, hideDetails = () => false, now, show, setTimer, clearTimer }) {
  let items = [];
  let fetchedAt = 0;
  let failing = false;
  let baseline = new Set();
  let baselineKnown = false;
  const ownIds = new Set();

  const visible = () => stoppableHolds(items, fetchedAt, now());
  const rows = () => visible().map((hold) => {
    const secondsLeft = holdSecondsLeft(hold, fetchedAt, now());
    const own = ownIds.has(hold.id);
    const text = holdText(hold, secondsLeft, hideDetails());
    return { id: hold.id, own, text: own ? text : `Background task: ${text}`, secondsLeft };
  });
  const refreshRows = async () => show(rows(), failing);

  async function tick() {
    items = await fetchHeld();
    fetchedAt = now();
    failing = false;
    if (!baselineKnown) {
      baseline = new Set(items.map((hold) => hold.id));
      baselineKnown = true;
    }
    for (const hold of items) if (!baseline.has(hold.id)) ownIds.add(hold.id);
    await refreshRows();
  }

  const poller = createPoller({
    tick,
    keepGoing: () => !isHidden() && (turnActive() || visible().length > 0),
    onError: () => { failing = true; refreshRows(); },
    everyMs: HOLD_POLL_MS,
    setTimer,
    clearTimer,
  });

  async function beginTurn() {
    const stillCounting = new Set(visible().map((hold) => hold.id));
    for (const id of [...ownIds]) if (!stillCounting.has(id)) ownIds.delete(id);
    try {
      baseline = new Set((await fetchHeld()).map((hold) => hold.id));
      baselineKnown = true;
    } catch {
      baselineKnown = false;
    }
    return poller.start();
  }

  async function undo(ids) {
    const answers = [];
    for (const id of ids) answers.push(await undoHeld(id));
    await poller.start();
    return undoResult(answers);
  }

  return { start: () => poller.start(), beginTurn, stop: () => poller.stop(), refreshRows, undo };
}
