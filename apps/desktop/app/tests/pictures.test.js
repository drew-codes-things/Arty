'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const ok = (body) => ({ status: 200, body });
const PICTURE = { id: 'p1', state: 'waiting', note: '', description: 'a boat on a lake', made_by: 'Drawn by Arty' };
const ROUTES = {
  'GET /connection': async () => ok({ configured: true }),
  'GET /models': async () => ok({ models: [], current: 'Arty' }),
  'GET /history': async () => ok({ messages: [] }),
  'GET /health': async () => ok({ brain: 'http://homelab-host:8081/v1' }),
  'GET /held': async () => ok({ held: [] }),
  'GET /wait': async () => ok({ busy: false }),
};

async function started(answers, extra = {}) {
  const left = [...answers];
  const world = createWorld({ routes: { ...ROUTES,
    'GET /pictures/p1': async () => {
      const next = left.length > 1 ? left.shift() : left[0];
      return next.status ? next : ok(next);
    },
    ...extra } });
  const plainFetch = world.context.fetch;
  world.context.fetch = async (...args) => ({ ...(await plainFetch(...args)), blob: async () => ({}) });
  world.context.URL = { createObjectURL: () => 'blob:shapes', revokeObjectURL: (address) => { world.revoked = address; } };
  await settleAll(20);
  return world;
}

function reply(world, arty) {
  const stream = { kind: 'chat', engaged: true, replying: false, reply: null, finished: false, controller: { abort() {} } };
  world.context.handle({ type: 'start', id: 1, transcript: 'draw me a boat' }, stream);
  world.context.handle({ type: 'numbers', arty }, stream);
}

const pictureTimers = (world) => world.timers.filter(({ ms }) => ms === 3000);
const figures = (world) => world.element('log').querySelectorAll('.picture');

async function nextLook(world) {
  pictureTimers(world).at(-1).callback();
  await settleAll();
}

test('a picture is followed until it is done, then shown with its words, its note and a way to save it', async () => {
  const world = await started([PICTURE, { ...PICTURE, state: 'drawing' }, { ...PICTURE, state: 'done' }]);
  reply(world, { picture: PICTURE });
  await settleAll();
  const [figure] = figures(world);
  assert.match(figure.textContent, /Waiting to draw/);
  await nextLook(world);
  assert.match(figure.textContent, /Drawing/);
  assert.equal(figure.querySelector('img'), null);
  const looks = pictureTimers(world).length;
  await nextLook(world);
  assert.equal(figure.querySelector('img').alt, 'a boat on a lake');
  assert.match(figure.textContent, /Drawn by Arty/);
  assert.equal(figure.querySelector('a').download, 'a-boat-on-a-lake.png');
  assert.equal(pictureTimers(world).length, looks);
});

test('a picture from the saved conversation is shown again once', async () => {
  const world = await started([{ ...PICTURE, state: 'done' }], { 'GET /history': async () => ok({ messages: [
    { role: 'user', content: 'draw me a boat', time: 1 }, { role: 'assistant', content: 'I am starting.', time: 2, arty: { picture: PICTURE } }] }) });
  assert.equal(figures(world).length, 1);
  reply(world, { picture: PICTURE });
  assert.equal(figures(world).length, 1);
});

test('a refused or missing picture leaves a sentence and no picture', async () => {
  const refused = await started([{ ...PICTURE, state: 'refused', note: 'That one did not come out right.' }]);
  reply(refused, { picture: PICTURE });
  await settleAll();
  assert.equal(figures(refused)[0].textContent, 'That one did not come out right.');
  const gone = await started([{ status: 404, body: {} }]);
  reply(gone, { picture: PICTURE });
  await settleAll();
  assert.match(figures(gone)[0].textContent, /no longer there/);
  assert.equal(pictureTimers(gone).length, 0);
});

test('stop drawing stops the picture', async () => {
  const world = await started([PICTURE, { ...PICTURE, state: 'stopped', note: 'Stopped.' }], { 'POST /pictures/p1/stop': async () => ok({ stopped: true }) });
  reply(world, { picture: PICTURE });
  await settleAll();
  await figures(world)[0].querySelector('button').click();
  await settleAll();
  assert.ok(world.calls.some(({ method, path }) => method === 'POST' && path === '/pictures/p1/stop'));
  assert.equal(figures(world)[0].textContent, 'Stopped.');
});

test('a new conversation takes the pictures away and stops following them', async () => {
  const world = await started([PICTURE], { 'POST /reset': async () => ok({ ok: true }) });
  reply(world, { picture: PICTURE });
  await settleAll();
  world.run('current = null');
  await world.element('forget').click();
  const looks = world.calls.length;
  await nextLook(world);
  assert.equal(world.calls.length, looks);
});

test('replies without a usable picture id show nothing', async () => {
  const world = await started([PICTURE]);
  for (const arty of [null, {}, { picture: null }, { picture: { id: '../x' } }]) reply(world, arty);
  assert.equal(figures(world).length, 0);
});

test('the settings say why pictures are off', async () => {
  const world = await started([PICTURE], { 'GET /pictures/status': async () => ok({ available: false, reason: 'Nobody has set it up yet.' }) });
  await world.context.showWatchSettings();
  await settleAll();
  assert.equal(world.element('picture-status').textContent, 'Nobody has set it up yet.');
  world.routes['GET /pictures/status'] = async () => ({ status: 502, body: {} });
  await world.context.showWatchSettings();
  await settleAll();
  assert.match(world.element('picture-status').textContent, /can’t say right now/);
});
