'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const ok = (body) => ({ status: 200, body });
const LATER = [{ id: 4, message: 'Tallest tree?', status: 'done', answer: 'A coast redwood.', created: 1000 },
  { id: 5, message: 'Plan a trip', status: 'waiting', answer: null, created: 900 }];
const MADE = { id: 9, kind: 'later', source_id: 4, title: 'Tallest tree?', created: 1000, expires: 1_800_000_000,
  files: [], path: '/shared/abc', url: 'http://arty.home:8081/shared/abc', reach: 'home' };

function routes(extra = {}) {
  return {
    'GET /connection': async () => ok({ configured: true }),
    'GET /models': async () => ok({ models: [], current: 'Arty' }),
    'GET /history': async () => ok({ messages: [] }),
    'GET /health': async () => ok({ brain: 'http://homelab-host:8081/v1' }),
    'GET /held': async () => ok({ held: [] }),
    'GET /wait': async () => ok({ busy: false }),
    'GET /later': async () => ok({ items: LATER }),
    'GET /shares': async () => ok({ shares: [] }),
    ...extra,
  };
}

async function laterShown(extra) {
  const world = createWorld({ routes: routes(extra) });
  await settleAll(20);
  await world.element('tab-later').click();
  await settleAll(10);
  return world;
}

const shareButtons = (world) => world.element('later-list').querySelectorAll('button')
  .filter((button) => button.textContent === 'Share');

test('only the answered item gets a Share button', async () => {
  const world = await laterShown();
  assert.equal(shareButtons(world).length, 1);
});

test('sharing shows the link, when it stops and Revoke, and revoking ends it', async () => {
  let revoked = null;
  let listed = [];
  const world = await laterShown({
    'POST /shares': async () => { listed = [MADE]; return { status: 201, body: MADE }; },
    'GET /shares': async () => ok({ shares: listed }),
    'DELETE /shares/9': async () => { revoked = 9; listed = []; return ok({ ok: true }); },
  });
  await shareButtons(world)[0].click();
  const make = world.element('later-list').querySelectorAll('button').find((button) => button.textContent === 'Make link');
  await make.click();
  await settleAll(10);
  const posted = world.calls.find((call) => call.method === 'POST' && call.path === '/shares');
  assert.deepEqual(posted.body, { kind: 'later', id: 4, hours: 168 });
  const panel = world.element('later-list').querySelector('.later-share');
  assert.equal(panel.querySelector('input').value, MADE.url);
  assert.match(panel.textContent, /Works until/);
  assert.match(panel.textContent, /Only opens on your home network/);
  assert.doesNotMatch(panel.textContent, /Works anywhere/);
  assert.match(world.element('later-shares').textContent, /Tallest tree\?/);
  const revoke = panel.querySelectorAll('button').find((button) => button.textContent === 'Revoke');
  await revoke.click();
  await revoke.click();
  await settleAll(10);
  assert.equal(revoked, 9);
  assert.match(panel.textContent, /Link revoked/);
  assert.match(world.element('later-shares').textContent, /No live share links/);
});

test('a link made on a brain with a public address says it works anywhere', async () => {
  const world = await laterShown({ 'POST /shares': async () => ({ status: 201, body: { ...MADE, reach: 'anywhere' } }) });
  await shareButtons(world)[0].click();
  const make = world.element('later-list').querySelectorAll('button').find((button) => button.textContent === 'Make link');
  await make.click();
  await settleAll(10);
  const panel = world.element('later-list').querySelector('.later-share');
  assert.match(panel.textContent, /Works anywhere/);
  assert.doesNotMatch(panel.textContent, /home network/);
});

test('a refused share says why and shows no link', async () => {
  const world = await laterShown({ 'POST /shares': async () => ({ status: 409, body: { error: { message: 'x' } } }) });
  await shareButtons(world)[0].click();
  const make = world.element('later-list').querySelectorAll('button').find((button) => button.textContent === 'Make link');
  await make.click();
  await settleAll(10);
  assert.equal(world.element('later-status').textContent, 'Only a finished answer can be shared.');
  assert.equal(world.element('later-list').querySelector('.later-share').querySelector('input.share-url'), null);
});

test('the shared links list is cleared when the view closes to an audience', async () => {
  const world = await laterShown({ 'GET /shares': async () => ok({ shares: [MADE] }) });
  assert.match(world.element('later-shares').textContent, /Tallest tree\?/);
  world.element('phone-code-image').removeAttribute = () => {};
  world.run('hideWhatTheAudienceMustNotSee()');
  assert.equal(world.element('later-shares').textContent, '');
});
