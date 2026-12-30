'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const QUIET = { enabled: true, timezone: 'Europe/London', windows: [], urgent: [], held: 0 };
const answer = (body, status = 200) => async () => ({ status, body });

async function openedWith(routes) {
  const world = createWorld({ routes: { 'GET /quiet-hours': answer(QUIET), 'GET /watchers': answer({ watchers: [], kinds: {} }), 'PUT /quiet-hours': answer(QUIET), ...routes } });
  await settleAll();
  await world.run('showWatchSettings()');
  await settleAll();
  return world;
}

test('the page says what failed: the brain in its own words, or the local service', async () => {
  const brainAway = await openedWith({ 'GET /quiet-hours': answer({ error: { message: "Couldn't read the quiet hours: made up." } }, 502) });
  assert.equal(brainAway.element('watch-status').textContent, "Couldn't read the quiet hours: made up.");
  const serviceAway = await openedWith({ 'GET /quiet-hours': async () => { throw new Error('Failed to fetch'); } });
  assert.match(serviceAway.element('watch-status').textContent, /^Can’t reach the local Arty service/);
});

test('saving quiet hours is told beside their button', async () => {
  const world = await openedWith({});
  world.element('quiet-form').requestSubmit();
  await settleAll();
  assert.equal(world.element('quiet-status').textContent, 'Saved. Quiet hours apply to every app.');
  assert.equal(world.element('watch-status').textContent, '');
});

const KINDS = { disk: { label: 'Disk space' }, ci: { label: 'CI run' } };
const FILLED = { 'watch-name': 'The big disk', 'watch-target': 'http://box:1/v1', 'watch-interval': '15', 'watch-threshold': '90' };

async function addedWith(routes, filled = FILLED) {
  const world = await openedWith({ 'GET /watchers': answer({ watchers: [], kinds: KINDS }), 'POST /watchers': answer({ id: 1, name: 'The big disk' }), ...routes });
  world.element('watch-kind').value = 'disk';
  for (const [id, value] of Object.entries(filled)) world.element(id).value = value;
  world.element('watch-urgent').checked = true;
  world.element('watch-form').requestSubmit();
  await settleAll();
  return world;
}

const formOf = (world) => Object.keys(FILLED).map((id) => world.element(id).value);

test('the watcher form is empty after adding and the page says what was added', async () => {
  const world = await addedWith({});
  assert.deepEqual(formOf(world), ['', '', '', '']);
  assert.equal(world.element('watch-urgent').checked, false);
  assert.equal(world.element('watch-status').textContent, 'Added “The big disk”.');
  assert.equal(world.calls.filter(({ method, path }) => method === 'POST' && path === '/watchers').length, 1);
});

test('a watcher added without a name is told by the name it was given', async () => {
  const world = await addedWith({ 'POST /watchers': answer({ id: 1, name: 'Disk space' }) }, { ...FILLED, 'watch-name': '' });
  assert.equal(world.element('watch-status').textContent, 'Added “Disk space”.');
});

test('a watcher that was refused leaves the form as it was typed', async () => {
  const world = await addedWith({ 'POST /watchers': answer({ error: { message: 'That address is not one Arty can check.' } }, 400) });
  assert.deepEqual(formOf(world), Object.values(FILLED));
  assert.equal(world.element('watch-urgent').checked, true);
  assert.equal(world.element('watch-status').textContent, 'That address is not one Arty can check.');
});

test('a list that can not be read after adding does not make the person add it twice', async () => {
  let reads = 0;
  const world = await addedWith({ 'GET /watchers': async () => {
    reads += 1;
    return reads === 1 ? { status: 200, body: { watchers: [], kinds: KINDS } } : { status: 502, body: { error: { message: 'Arty is away.' } } };
  } });
  assert.deepEqual(formOf(world), ['', '', '', '']);
  assert.equal(world.element('watch-status').textContent, 'Added “The big disk”. The list couldn’t be read again: Arty is away.');
});
