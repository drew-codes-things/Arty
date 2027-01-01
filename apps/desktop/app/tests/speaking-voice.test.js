'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const ROUTE = '/speaking-voice';
const state = (voice, choices = ['british', 'american']) => ({ voice, default: 'british', choices });
const answer = (body, status = 200) => async () => ({ status, body });

async function openedWith(routes) {
  const world = createWorld({ routes });
  await settleAll();
  world.run('showWakeWords()');
  await settleAll();
  return world;
}

test('the two voices are shown where the server has them', async () => {
  const world = await openedWith({ [`GET ${ROUTE}`]: answer(state('american')) });
  assert.equal(world.element('speaking-voice-part').hidden, false);
  assert.deepEqual([...world.element('speaking-voice').children].map((option) => option.textContent), ['British', 'American']);
  assert.equal(world.element('speaking-voice').value, 'american');
});

test('nothing is shown where the server has no choice or does not answer', async () => {
  for (const reply of [answer(state('british', [])), answer({ error: 'away' }, 502)]) {
    const world = await openedWith({ [`GET ${ROUTE}`]: reply });
    assert.equal(world.element('speaking-voice-part').hidden, true);
  }
});

test('a new choice is saved', async () => {
  const world = await openedWith({ [`GET ${ROUTE}`]: answer(state('british')), [`PUT ${ROUTE}`]: answer(state('american')) });
  world.element('speaking-voice').value = 'american';
  world.run('saveSpeakingVoice()');
  await settleAll();
  const sent = world.calls.filter((call) => call.method === 'PUT' && call.path === ROUTE);
  assert.equal(JSON.stringify(sent.map((call) => call.body)), JSON.stringify([{ voice: 'american' }]));
  assert.match(world.element('speaking-voice-status').textContent, /Saved/);
});
