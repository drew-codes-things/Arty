'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { load, fakeClock } = require('./helpers');

const context = load('poller.js', 'waitnote.js');

const BUSY = { busy: true, reason: 'training', message: 'the GPU is training my own model', ahead: 0, delayed: true, estimate_seconds: 45, estimate: 'about 45 seconds' };

function watchWith({ answers, waiting = true }) {
  const clock = fakeClock();
  const seen = { fetches: 0, shown: [] };
  const state = { answers: [...answers], waiting };
  const watch = context.createWaitWatch({
    fetchWait: async () => { seen.fetches += 1; const next = state.answers.length > 1 ? state.answers.shift() : state.answers[0]; if (next instanceof Error) throw next; return next; },
    waiting: () => state.waiting,
    isHidden: () => state.hidden === true,
    show: (line) => seen.shown.push(line),
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
  });
  return { watch, clock, seen, state };
}

test('a busy GPU with an estimate says about how many seconds', () => {
  assert.equal(context.waitLine(BUSY), 'Arty is busy, about 45 s');
  assert.equal(context.waitLine({ ...BUSY, estimate_seconds: 150 }), 'Arty is busy, about 3 min');
});

test('a busy GPU without an estimate says so without a number', () => {
  assert.equal(context.waitLine({ ...BUSY, estimate_seconds: null, estimate: null }), 'Arty is busy, this may take a while');
});

test('a free GPU or no answer says nothing', () => {
  assert.equal(context.waitLine({ ...BUSY, busy: false, delayed: false }), '');
  assert.equal(context.waitLine({ busy: false, delayed: true, ahead: 1 }), '');
  assert.equal(context.waitLine(null), '');
  assert.equal(context.waitLine(undefined), '');
});

test('it checks at once, keeps checking while the reply has not started, and clears the line when it ends', async () => {
  const { watch, clock, seen, state } = watchWith({ answers: [BUSY] });
  await watch.start();
  assert.deepEqual(seen.shown, ['Arty is busy, about 45 s']);
  await clock.fire();
  assert.equal(seen.fetches, 2);
  state.waiting = false;
  watch.stop();
  assert.equal(clock.pending, 0);
  assert.equal(seen.shown.at(-1), '');
});

test('it stops polling by itself when the reply is no longer being waited for', async () => {
  const { watch, clock, seen, state } = watchWith({ answers: [BUSY] });
  await watch.start();
  state.waiting = false;
  await clock.fire();
  assert.equal(seen.fetches, 2);
  assert.equal(clock.pending, 0);
});

test('when the GPU frees up the line goes away', async () => {
  const { watch, clock, seen } = watchWith({ answers: [BUSY, { ...BUSY, busy: false, delayed: false }] });
  await watch.start();
  await clock.fire();
  assert.deepEqual(seen.shown, ['Arty is busy, about 45 s', '']);
});

test('a failed check leaves no line and polling goes on', async () => {
  const { watch, clock, seen } = watchWith({ answers: [new Error('down'), BUSY] });
  await watch.start();
  assert.deepEqual(seen.shown, ['']);
  assert.equal(clock.pending, 1);
  await clock.fire();
  assert.equal(seen.shown.at(-1), 'Arty is busy, about 45 s');
});

test('M2: a wait answer that arrives after the first words is ignored', async () => {
  const clock = fakeClock();
  const shown = [];
  let release;
  let waiting = true;
  const watch = context.createWaitWatch({
    fetchWait: () => new Promise((resolve) => { release = () => resolve(BUSY); }),
    waiting: () => waiting,
    show: (line) => shown.push(line),
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
  });
  const started = watch.start();
  waiting = false;
  watch.stop();
  release();
  await started;
  assert.deepEqual(shown, ['']);
  assert.equal(clock.pending, 0);
});

test('L7: a hidden window stops the wait polling', async () => {
  const { watch, clock, state } = watchWith({ answers: [BUSY] });
  await watch.start();
  state.hidden = true;
  await clock.fire();
  assert.equal(clock.pending, 0);
});
