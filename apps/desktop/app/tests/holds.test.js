'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { load, fakeClock } = require('./helpers');

const context = load('poller.js', 'holds.js');
const json = (value) => JSON.parse(JSON.stringify(value));

const SEND = { id: 'h1', tool: 'email_send', kind: 'send', summary: 'email to Rowan', state: 'counting', seconds_left: 8 };
const DELETE = { id: 'h2', tool: 'note_delete', kind: 'delete', summary: 'the note Shopping', state: 'counting', seconds_left: 10 };

function watchWith({ items = [SEND], turn = false, undoStatus = 200 } = {}) {
  const clock = fakeClock();
  const seen = { fetches: 0, shown: [], undone: [] };
  const state = { items, turn, undoStatus };
  const watch = context.createHoldWatch({
    fetchHeld: async () => { seen.fetches += 1; if (state.fail) throw new Error('down'); return state.items; },
    undoHeld: async (id) => { seen.undone.push(id); return state.answer ? state.answer(id) : { status: state.undoStatus, body: { undone: [{ id }] } }; },
    isHidden: () => state.hidden === true,
    hideDetails: () => state.hideDetails === true,
    turnActive: () => state.turn,
    now: clock.now,
    show: (rows, failing) => seen.shown.push({ rows: json(rows), failing }),
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
  });
  return { watch, clock, seen, state };
}

test('what will happen is said in words, with the seconds left', () => {
  assert.equal(context.holdText(SEND, 8), 'Sending email to Rowan in 8 s');
  assert.equal(context.holdText(DELETE, 3), 'Deleting the note Shopping in 3 s');
  assert.equal(context.holdText({ ...SEND, state: 'waiting', seconds_left: null }, null), 'Sending email to Rowan 10 s after this reply');
});

test('the countdown runs down on the local clock between answers', () => {
  assert.equal(context.holdSecondsLeft(SEND, 1000, 1000), 8);
  assert.equal(context.holdSecondsLeft(SEND, 1000, 3500), 6);
  assert.equal(context.holdSecondsLeft(SEND, 1000, 60000), 0);
  assert.equal(context.holdSecondsLeft({ ...SEND, seconds_left: undefined }, 1000, 5000), null);
});

test('only holds that can still be stopped are shown', () => {
  const items = [SEND, { ...SEND, id: 'h3', state: 'done', seconds_left: null }, { ...SEND, id: 'h4', state: 'cancelled' },
    { ...SEND, id: 'h5', state: 'waiting', seconds_left: null }, { ...SEND, id: 'h6', state: 'failed' }];
  assert.deepEqual(json(context.stoppableHolds(items, 0, 0)).map((hold) => hold.id), ['h1', 'h5']);
});

test('a hold whose seconds ran out locally is not shown any more', () => {
  assert.deepEqual(json(context.stoppableHolds([SEND], 0, 9000)), []);
});

test('polling goes on while a chat turn is active, even with nothing held, and stops after it', async () => {
  const { watch, clock, seen, state } = watchWith({ items: [], turn: true });
  await watch.start();
  await clock.fire();
  await clock.fire();
  assert.equal(seen.fetches, 3);
  assert.equal(clock.pending, 1);
  state.turn = false;
  await clock.fire();
  assert.equal(seen.fetches, 4);
  assert.equal(clock.pending, 0);
});

test('polling goes on while something is held and stops when the last hold is gone', async () => {
  const { watch, clock, seen, state } = watchWith();
  await watch.start();
  assert.equal(seen.shown.at(-1).rows.length, 1);
  assert.equal(clock.pending, 1);
  state.items = [{ ...SEND, state: 'cancelled' }];
  await clock.fire();
  assert.deepEqual(seen.shown.at(-1).rows, []);
  assert.equal(clock.pending, 0);
});

test('with no turn and nothing held one check is made and no timer is left running', async () => {
  const { watch, clock, seen } = watchWith({ items: [] });
  await watch.start();
  assert.equal(seen.fetches, 1);
  assert.equal(clock.pending, 0);
});

test('each row carries its own text and seconds left', async () => {
  const { watch, clock, seen, state } = watchWith({ items: [] });
  await watch.beginTurn();
  state.items = [SEND, DELETE];
  await watch.start();
  clock.advance(2000);
  await watch.refreshRows();
  const rows = seen.shown.at(-1).rows;
  assert.deepEqual(rows.map((row) => [row.id, row.text]), [['h1', 'Sending email to Rowan in 6 s'], ['h2', 'Deleting the note Shopping in 8 s']]);
});

test('Undo calls the brain with that hold and checks again', async () => {
  const { watch, seen, state } = watchWith();
  await watch.start();
  const fetchesBefore = seen.fetches;
  state.items = [{ ...SEND, state: 'cancelled' }];
  const result = json(await watch.undo(['h1']));
  assert.deepEqual(seen.undone, ['h1']);
  assert.equal(result.outcome, 'stopped');
  assert.equal(seen.fetches, fetchesBefore + 1);
  assert.deepEqual(seen.shown.at(-1).rows, []);
});

test('Undo all sends each shown id one by one, never the undo-everything route', async () => {
  const { watch, seen } = watchWith({ items: [SEND, DELETE] });
  await watch.start();
  await watch.undo(['h1', 'h2']);
  assert.deepEqual(seen.undone, ['h1', 'h2']);
});

test('M1: an undo the brain answers 200 with nothing undone is too late, not stopped', async () => {
  const { watch, state } = watchWith({ items: [SEND, DELETE] });
  state.answer = () => ({ status: 200, body: { undone: [] } });
  await watch.start();
  const result = json(await watch.undo(['h1', 'h2']));
  assert.equal(result.outcome, 'too-late');
  assert.equal(context.undoNote(result.outcome), 'Too late to stop it, it already went.');
});

test('M1: when only some were cancelled the note says how many', async () => {
  const { watch, state } = watchWith({ items: [SEND, DELETE] });
  state.answer = (id) => ({ status: 200, body: { undone: id === 'h1' ? [{ id }] : [] } });
  await watch.start();
  const result = json(await watch.undo(['h1', 'h2']));
  assert.deepEqual(result, { outcome: 'partial', stopped: 1, total: 2 });
  assert.equal(context.undoNote('partial', 1, 2), 'Stopped 1 of 2, the rest already went.');
});

test('M1: a 409 on the one hold is too late and a network failure is failed', async () => {
  const { watch, state } = watchWith();
  await watch.start();
  state.answer = () => ({ status: 409, body: {} });
  assert.equal((await watch.undo(['h1'])).outcome, 'too-late');
  state.answer = () => ({ status: 0, body: {} });
  assert.equal((await watch.undo(['h1'])).outcome, 'failed');
});

test('L4: holds that were already there when the turn began are labelled as background and are not own', async () => {
  const { watch, seen, state } = watchWith({ items: [DELETE] });
  await watch.beginTurn();
  state.items = [DELETE, SEND];
  await watch.start();
  const rows = seen.shown.at(-1).rows;
  assert.deepEqual(rows.map((row) => [row.id, row.own]), [['h2', false], ['h1', true]]);
  assert.match(rows[0].text, /^Background task: Deleting the note Shopping in \d+ s$/);
  assert.match(rows[1].text, /^Sending email to Rowan in \d+ s$/);
});

test('L5: while presenting the bar does not say who or what', async () => {
  const { watch, seen, state } = watchWith({ items: [] });
  state.hideDetails = true;
  await watch.beginTurn();
  state.items = [SEND];
  await watch.start();
  assert.equal(seen.shown.at(-1).rows[0].text, 'Sending a message in 8 s');
  assert.equal(context.holdText(DELETE, 3, true), 'Deleting something in 3 s');
});

test('L7: a hidden window stops the polling', async () => {
  const { watch, clock, seen, state } = watchWith({ turn: true });
  await watch.start();
  assert.equal(clock.pending, 1);
  state.hidden = true;
  await clock.fire();
  assert.equal(clock.pending, 0);
  assert.equal(seen.fetches, 2);
});

test('what the brain says to an undo becomes a plain outcome and a plain sentence', () => {
  assert.equal(context.undoOutcome(200), 'stopped');
  assert.equal(context.undoOutcome(409), 'too-late');
  assert.equal(context.undoOutcome(404), 'gone');
  assert.equal(context.undoOutcome(502), 'failed');
  assert.equal(context.undoNote('stopped'), 'Stopped. It was not done.');
  assert.equal(context.undoNote('too-late'), 'Too late to stop it, it already went.');
  assert.equal(context.undoNote('gone'), 'That is no longer held.');
  assert.equal(context.undoNote('failed'), 'Couldn’t reach Arty to stop it. Try again.');
});

test('a failed check keeps the holds running down and says it is not updating', async () => {
  const { watch, clock, seen, state } = watchWith();
  await watch.start();
  state.fail = true;
  await clock.fire();
  const last = seen.shown.at(-1);
  assert.equal(last.rows.length, 1);
  assert.equal(last.failing, true);
  state.fail = false;
  await clock.fire();
  assert.equal(seen.shown.at(-1).failing, false);
});

test('R3: a hold this window made in the last turn is still its own when the next turn begins', async () => {
  const { watch, seen, state } = watchWith({ items: [] });
  await watch.beginTurn();
  state.items = [SEND];
  await watch.start();
  await watch.beginTurn();
  const rows = seen.shown.at(-1).rows;
  assert.deepEqual(rows.map((row) => [row.id, row.own]), [['h1', true]]);
  assert.ok(!rows[0].text.startsWith('Background task'));
});

test('R3: an own hold that is gone is forgotten at the next turn, so its id is not own again', async () => {
  const { watch, seen, state } = watchWith({ items: [] });
  await watch.beginTurn();
  state.items = [SEND];
  await watch.start();
  state.items = [{ ...SEND, state: 'done', seconds_left: null }];
  await watch.start();
  await watch.beginTurn();
  state.items = [SEND];
  await watch.start();
  assert.equal(seen.shown.at(-1).rows[0].own, false);
});

test('R4: when the first check of a turn fails, holds seen first afterwards are background, not own', async () => {
  const { watch, seen, state } = watchWith({ items: [DELETE] });
  state.fail = true;
  await watch.beginTurn();
  state.fail = false;
  await watch.start();
  assert.deepEqual(seen.shown.at(-1).rows.map((row) => row.own), [false]);
});

test('R5: stopped some and could not reach Arty for the rest says so, not "already went"', async () => {
  const { watch, state } = watchWith({ items: [SEND, DELETE] });
  state.answer = (id) => (id === 'h1' ? { status: 200, body: { undone: [{ id }] } } : { status: 0, body: {} });
  await watch.start();
  const result = json(await watch.undo(['h1', 'h2']));
  assert.deepEqual(result, { outcome: 'partial-unreached', stopped: 1, total: 2 });
  assert.equal(context.undoNote(result.outcome, 1, 2), 'Stopped 1 of 2. Couldn’t reach Arty for the rest, try again.');
});

test('R5: a 5xx counts as not reached, a 409 as already went', async () => {
  const { watch, state } = watchWith({ items: [SEND, DELETE] });
  await watch.start();
  state.answer = (id) => (id === 'h1' ? { status: 200, body: { undone: [{ id }] } } : { status: 502, body: {} });
  assert.equal((await watch.undo(['h1', 'h2'])).outcome, 'partial-unreached');
  state.answer = (id) => (id === 'h1' ? { status: 200, body: { undone: [{ id }] } } : { status: 409, body: {} });
  assert.equal((await watch.undo(['h1', 'h2'])).outcome, 'partial');
});

test('R2: hidden during a countdown, then shown again with no turn: the bar is redrawn from a fresh check', async () => {
  const { watch, clock, seen, state } = watchWith();
  await watch.start();
  state.hidden = true;
  await clock.fire();
  assert.equal(clock.pending, 0);
  state.items = [];
  state.hidden = false;
  const before = seen.fetches;
  await watch.start();
  assert.equal(seen.fetches, before + 1);
  assert.deepEqual(seen.shown.at(-1).rows, []);
});
