'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { load, fakeClock, settle } = require('./helpers');

const { createPoller } = load('poller.js');

function pollerWith(clock, overrides = {}) {
  const calls = { ticks: 0, errors: [] };
  const state = { going: true, failWith: null };
  const poller = createPoller({
    tick: async () => { calls.ticks += 1; if (state.failWith) throw state.failWith; },
    keepGoing: () => state.going,
    onError: (error) => calls.errors.push(error),
    everyMs: 1000,
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
    ...overrides,
  });
  return { poller, calls, state };
}

test('start ticks at once and schedules the next tick while it should keep going', async () => {
  const clock = fakeClock();
  const { poller, calls } = pollerWith(clock);
  await poller.start();
  assert.equal(calls.ticks, 1);
  assert.equal(clock.pending, 1);
  await clock.fire();
  assert.equal(calls.ticks, 2);
  assert.equal(clock.pending, 1);
});

test('it stops by itself the moment keepGoing says no, and a stop clears the timer', async () => {
  const clock = fakeClock();
  const { poller, calls, state } = pollerWith(clock);
  await poller.start();
  state.going = false;
  await clock.fire();
  assert.equal(calls.ticks, 2);
  assert.equal(clock.pending, 0);
  assert.equal(poller.active, false);
  state.going = true;
  await poller.start();
  assert.equal(clock.pending, 1);
  poller.stop();
  assert.equal(clock.pending, 0);
  assert.equal(poller.active, false);
});

test('a failing tick is reported and polling goes on', async () => {
  const clock = fakeClock();
  const { poller, calls, state } = pollerWith(clock);
  state.failWith = new Error('down');
  await poller.start();
  assert.equal(calls.errors.length, 1);
  assert.equal(calls.errors[0].message, 'down');
  assert.equal(clock.pending, 1);
});

test('starting while a tick is running does not start a second one', async () => {
  const clock = fakeClock();
  let release;
  const slow = pollerWith(clock, { tick: () => new Promise((resolve) => { release = resolve; }) });
  const first = slow.poller.start();
  await settle();
  await slow.poller.start();
  release();
  await first;
  assert.equal(clock.pending, 1);
});
