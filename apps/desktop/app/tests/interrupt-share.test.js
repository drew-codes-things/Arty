'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const ok = (body) => ({ status: 200, body });

async function started() {
  const world = createWorld({
    routes: {
      'GET /connection': async () => ok({ configured: true }),
      'GET /models': async () => ok({ models: [], current: 'Arty' }),
      'GET /history': async () => ok({ messages: [] }),
      'GET /health': async () => ok({}),
      'GET /held': async () => ok({ held: [] }),
      'GET /wait': async () => ok({ busy: false }),
      'POST /interrupt': async () => ok({ ok: true, withdrawn: 0 }),
    },
  });
  await settleAll(20);
  return world;
}

const interrupts = (world) => world.calls.filter((call) => call.path === '/interrupt').map((call) => call.body);

test('stopping Arty mid-sentence tells the service how much of that sentence was played', async () => {
  const world = await started();
  world.run('speech.played = 2; speech.playing = { duration: 4, currentTime: 1, pause() {} };');
  await world.context.stopSpeaking();
  await settleAll();
  assert.deepEqual(interrupts(world).at(-1), { chunks: 2, share: 0.25 });
});

test('with nothing playing, or no length known yet, no part of a sentence counts', async () => {
  const world = await started();
  await world.context.stopSpeaking();
  world.run('speech.playing = { duration: NaN, currentTime: 3, pause() {} };');
  await world.context.stopSpeaking();
  await settleAll();
  assert.deepEqual(interrupts(world).map((body) => body.share), [0, 0]);
});
