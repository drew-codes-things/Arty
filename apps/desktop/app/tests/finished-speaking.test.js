'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createWorld, settleAll } = require('./fakedom');

const page = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'index.html'), 'utf8');
const AUTOMATIC = { choice: 'automatic', using: 'automatic', line: 'Automatic: made up.', files: [] };
const SIMPLE = { choice: 'simple', using: 'simple', line: 'Simple: made up.', files: [] };
const ROUTE = '/listen/finished-speaking';

const answer = (body, status = 200) => async () => ({ status, body });

async function openedWith(routes) {
  const world = createWorld({ routes });
  await settleAll();
  world.run('showWakeWords()');
  await settleAll();
  return world;
}

async function choose(world, choice) {
  world.element('finished-speaking').value = choice;
  world.run('saveFinishedSpeaking()');
  await settleAll();
}

test('the window has the setting with its two choices and a status line', () => {
  assert.match(page, /Notice when I've finished speaking\s*<select id="finished-speaking"/);
  assert.match(page, /<option value="automatic">Automatic<\/option>\s*<option value="simple">Simple<\/option>/);
  assert.match(page, /id="finished-speaking-status"[^>]*role="status"/);
});

test('opening the panel shows the choice and which way is in use', async () => {
  const world = await openedWith({ [`GET ${ROUTE}`]: answer(AUTOMATIC) });
  assert.equal(world.element('finished-speaking').value, 'automatic');
  assert.equal(world.element('finished-speaking').disabled, false);
  assert.equal(world.element('finished-speaking-status').textContent, AUTOMATIC.line);
});

test('a new choice is saved and its line shown', async () => {
  const world = await openedWith({ [`GET ${ROUTE}`]: answer(AUTOMATIC), [`PUT ${ROUTE}`]: answer(SIMPLE) });
  await choose(world, 'simple');
  const sent = world.calls.filter((call) => call.method === 'PUT' && call.path === ROUTE);
  assert.equal(JSON.stringify(sent.map((call) => call.body)), JSON.stringify([{ choice: 'simple' }]));
  assert.equal(world.element('finished-speaking-status').textContent, SIMPLE.line);
});

test('a choice that could not be saved goes back to the saved one and says so', async () => {
  const world = await openedWith({ [`GET ${ROUTE}`]: answer(AUTOMATIC), [`PUT ${ROUTE}`]: answer({}, 500) });
  await choose(world, 'simple');
  assert.equal(world.element('finished-speaking').value, 'automatic');
  assert.match(world.element('finished-speaking-status').textContent, /500/);
});
