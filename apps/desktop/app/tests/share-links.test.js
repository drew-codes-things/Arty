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

const laterPoll = (world) => world.timers.filter((timer) => timer.ms === 15000).at(-1).callback();

test('a link that is shown only once stays when the list refreshes, until it is revoked or the audience looks', async () => {
  let items = LATER;
  const world = await laterShown({
    'GET /later': async () => ok({ items }), 'GET /shares': async () => ok({ shares: [MADE] }),
    'POST /shares': async () => ({ status: 201, body: MADE }), 'DELETE /shares/9': async () => ok({ ok: true }) });
  const list = world.element('later-list');
  const refreshWith = async (status) => {
    items = [LATER[0], { ...LATER[1], state_words: status }];
    await laterPoll(world);
    await settleAll(10);
    assert.match(list.textContent, new RegExp(status));
  };
  const makeLink = async () => {
    await shareButtons(world)[0].click();
    await list.querySelectorAll('button').find((button) => button.textContent === 'Make link').click();
    await settleAll(10);
  };
  await makeLink();
  await refreshWith('Waiting, number 2');
  assert.equal(list.querySelector('.later-share').querySelector('input').value, MADE.url);
  const revoke = list.querySelectorAll('button').find((button) => button.textContent === 'Revoke');
  await revoke.click();
  await revoke.click();
  await settleAll(10);
  await refreshWith('Waiting, next');
  assert.equal(list.querySelector('.later-share'), null);
  await makeLink();
  world.element('phone-code-image').removeAttribute = () => {};
  world.run('hideWhatTheAudienceMustNotSee()');
  await world.element('tab-later').click();
  await settleAll(10);
  assert.equal(list.querySelector('.later-share'), null);
});

async function withLink() {
  const brain = { listed: [], ids: [9, 10] };
  const world = await laterShown({
    'GET /shares': async () => ok({ shares: brain.listed }),
    'POST /shares': async () => { const made = { ...MADE, id: brain.ids.shift() }; brain.listed = [made]; return { status: 201, body: made }; },
    'DELETE /shares/9': async () => {
      const isListed = brain.listed.length > 0;
      brain.listed = [];
      return isListed ? ok({ ok: true }) : { status: 404, body: { error: { message: 'not found' } } };
    },
  });
  const list = world.element('later-list');
  const makeLink = async () => {
    await shareButtons(world)[0].click();
    await list.querySelectorAll('button').find((button) => button.textContent === 'Make link').click();
    await settleAll(10);
  };
  const reopen = async () => {
    world.run('showView(null)');
    await world.element('tab-later').click();
    await settleAll(10);
  };
  const shownLink = () => list.querySelector('input.share-url');
  await makeLink();
  assert.ok(shownLink());
  return { world, brain, list, makeLink, reopen, shownLink };
}

async function revokeIn(root) {
  const revoke = root.querySelectorAll('button').find((button) => button.textContent === 'Revoke');
  await revoke.click();
  await revoke.click();
  await settleAll(10);
}

test('a link revoked under Shared links goes from its answer, and the answer can be shared again', async () => {
  const { world, list, makeLink, reopen, shownLink } = await withLink();
  await revokeIn(world.element('later-shares'));
  assert.equal(list.querySelector('.later-share'), null);
  await reopen();
  assert.equal(list.querySelector('.later-share'), null);
  await makeLink();
  assert.ok(shownLink());
});

test('a link that ran out or was revoked elsewhere goes when the page opens or asks again', async () => {
  for (const look of ['reopen', 'poll']) {
    const { world, brain, list, makeLink, reopen, shownLink } = await withLink();
    brain.listed = [];
    if (look === 'reopen') await reopen();
    else { await laterPoll(world); await settleAll(10); }
    assert.equal(list.querySelector('.later-share'), null, look);
    await makeLink();
    assert.ok(shownLink(), look);
  }
});

test('revoking a link that is already gone clears it, and the answer can be shared again', async () => {
  const { world, brain, list, makeLink, shownLink } = await withLink();
  brain.listed = [];
  world.routes['GET /shares'] = async () => ({ status: 502, body: {} });
  await revokeIn(list);
  assert.equal(shownLink(), null);
  assert.equal(world.element('later-status').textContent, '');
  await makeLink();
  assert.ok(shownLink());
  assert.equal(list.querySelectorAll('.later-share').length, 1);
});

test('a live link stays when the page opens again, and when the list of links cannot be read', async () => {
  const { world, reopen, shownLink } = await withLink();
  await reopen();
  assert.equal(shownLink().value, MADE.url);
  for (const broken of [async () => ({ status: 502, body: {} }), async () => { throw new Error('down'); }]) {
    world.routes['GET /shares'] = broken;
    await reopen();
    assert.equal(shownLink().value, MADE.url);
  }
});

test('a list of links asked for before a link was made does not take that link away', async () => {
  const { world, brain, list, makeLink, reopen, shownLink } = await withLink();
  let answerOld;
  world.routes['GET /shares'] = () => new Promise((resolve) => { answerOld = () => resolve(ok({ shares: [] })); });
  await reopen();
  const answerEarlier = answerOld;
  world.routes['GET /shares'] = async () => ok({ shares: brain.listed });
  await revokeIn(list);
  await makeLink();
  answerEarlier();
  await settleAll(10);
  await reopen();
  assert.ok(shownLink());
});

test('a link made on a brain with a public address says it works anywhere', async () => {
  const world = await laterShown({ 'POST /shares': async () => ({ status: 201, body: { ...MADE, reach: 'anywhere' } }),
    'GET /shares': async () => ok({ shares: [MADE] }) });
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
