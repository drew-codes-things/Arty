'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const ok = (body) => ({ status: 200, body });
const MODELS = [{ id: 'Arty', name: 'Arty', model: 'arty', group: 'arty' }, { id: 'arty/persona', name: 'Persona (private)', model: 'persona', private: true, group: 'choose' }];
const TREE = [{ role: 'user', content: 'Tallest tree?' }, { role: 'assistant', content: 'A coast redwood.', time: 1700000000, arty: { model: 'arty' } }];
const PRIVATE_CHAT = [{ role: 'user', content: 'Hi' }, { role: 'assistant', content: 'Hello from the persona.', time: 1700000000, arty: { model: 'persona' } }];

function baseRoutes(extra = {}) {
  return {
    'GET /connection': async () => ok({ configured: true }),
    'GET /models': async () => ok({ models: MODELS, current: 'Arty' }),
    'GET /history': async () => ok({ messages: TREE }),
    'GET /health': async () => ok({ brain: 'http://homelab-host:8081/v1' }),
    'GET /held': async () => ok({ held: [] }),
    'GET /wait': async () => ok({ busy: false }),
    'POST /rating': async () => ({ status: 201, body: { id: 7 } }),
    'DELETE /rating/7': async () => ok({}),
    ...extra,
  };
}

async function started(extra = {}, options = {}) {
  const world = createWorld({ routes: baseRoutes(extra), ...options });
  await settleAll(20);
  return world;
}

const thumbRows = (world) => world.element('log').querySelectorAll('.msg-rate');
const replyElements = (world) => world.element('log').querySelectorAll('.msg.arty');

test('M4: a reply from a private model gets no thumbs even when the model list is slow', async () => {
  const world = createWorld({
    routes: baseRoutes({
      'GET /history': async () => ok({ messages: PRIVATE_CHAT }),
      'GET /models': async () => { await settleAll(6); return ok({ models: MODELS, current: 'Arty' }); },
    }),
  });
  await settleAll(40);
  assert.equal(replyElements(world).length, 1);
  assert.equal(thumbRows(world).length, 0);
});

test('M4: an ordinary reply from history does get thumbs', async () => {
  const world = await started();
  assert.equal(thumbRows(world).length, 1);
});

async function replyThroughTools(world, rateText) {
  const stream = { kind: 'chat', engaged: true, replying: false, reply: null, finished: false, controller: { abort() {} } };
  world.context.handle({ type: 'start', id: 1, transcript: 'weather?' }, stream);
  world.context.handle({ type: 'chunk', index: 0, reply: 'Let me check the weather.', speech: '', audio: null, quoted: false }, stream);
  world.context.handle({ type: 'activity', id: null, where: 'computer', text: 'looking' }, stream);
  world.context.handle({ type: 'chunk', index: 1, reply: 'It is 14 degrees and sunny.', speech: '', audio: null, quoted: false }, stream);
  world.context.handle({ type: 'numbers', arty: { model: 'arty' } }, stream);
  world.context.handle({ type: 'done', chunks: 2, reply: 'x', rate_text: rateText }, stream);
  await settleAll();
}

test('R1: a rating after a tool turn sends the last round words the service handed back', async () => {
  const world = await started();
  await replyThroughTools(world, 'It is 14 degrees and sunny.');
  const live = replyElements(world).at(-1);
  assert.match(live.textContent, /Let me check the weather\./);
  await live.nextElementSibling.querySelectorAll('button')[0].click();
  await settleAll();
  const sent = world.calls.filter((call) => call.path === '/rating').at(-1).body;
  assert.equal(sent.reply, 'It is 14 degrees and sunny.');
  assert.equal(sent.rating, 'up');
});

test('R1: with no last-round words from the service the shown text is what is rated', async () => {
  const world = await started();
  await replyThroughTools(world, undefined);
  const live = replyElements(world).at(-1);
  await live.nextElementSibling.querySelectorAll('button')[0].click();
  await settleAll();
  const sent = world.calls.filter((call) => call.path === '/rating').at(-1).body;
  assert.equal(sent.reply, 'Let me check the weather. It is 14 degrees and sunny.');
});

test('L2: a second tap while the first rating is being sent is ignored and the buttons are locked', async () => {
  let release;
  const world = await started({ 'POST /rating': () => new Promise((resolve) => { release = () => resolve({ status: 201, body: { id: 7 } }); }) });
  const [up, down] = thumbRows(world)[0].querySelectorAll('button');
  const first = up.click();
  await settleAll();
  assert.equal(up.disabled && down.disabled, true);
  await down.click();
  release();
  await first;
  await settleAll();
  assert.equal(world.calls.filter((call) => call.path === '/rating').length, 1);
  assert.equal(up.getAttribute('aria-pressed'), 'true');
  assert.equal(up.disabled, false);
});

test('L3: a second tap on the pressed thumb takes the rating back with its id', async () => {
  const world = await started();
  const [up] = thumbRows(world)[0].querySelectorAll('button');
  await up.click();
  await settleAll();
  assert.equal(up.getAttribute('aria-pressed'), 'true');
  await up.click();
  await settleAll();
  assert.ok(world.calls.some((call) => call.method === 'DELETE' && call.path === '/rating/7'));
  assert.equal(up.getAttribute('aria-pressed'), 'false');
});

test('M4: a refused rating removes only that reply row and shows no error', async () => {
  const world = await started({ 'POST /rating': async () => ({ status: 403, body: {} }), 'GET /history': async () => ok({ messages: [...TREE, ...TREE] }) });
  assert.equal(thumbRows(world).length, 2);
  await thumbRows(world)[0].querySelectorAll('button')[0].click();
  await settleAll();
  assert.equal(thumbRows(world).length, 1);
  assert.equal(world.element('log').querySelectorAll('.msg.error').length, 0);
});

test('R2: a countdown that stalled while the window was hidden is redrawn when it is shown again with no turn', async () => {
  let items = [{ id: 'aaa', kind: 'send', state: 'counting', seconds_left: 8, summary: 'email to Robin' }];
  const world = await started({ 'GET /held': async () => ok({ held: items }) });
  world.document.hidden = true;
  await world.run('holdWatch').start();
  assert.match(world.element('hold-bar').textContent, /Sending email to Robin in/);
  items = [];
  world.document.hidden = false;
  const before = world.calls.filter((call) => call.path === '/held').length;
  world.document.fire('visibilitychange');
  await settleAll();
  assert.equal(world.calls.filter((call) => call.path === '/held').length, before + 1);
  assert.equal(world.element('hold-bar').hidden, true);
});

test('L7: a hidden window does not start the wait check on show when no reply is being waited for', async () => {
  const world = await started();
  const before = world.calls.filter((call) => call.path === '/wait').length;
  world.document.fire('visibilitychange');
  await settleAll();
  assert.equal(world.calls.filter((call) => call.path === '/wait').length, before);
});

test('S1: a tool-turn reply loaded from history is rated with its saved last-round words', async () => {
  const saved = [{ role: 'user', content: 'weather?' },
    { role: 'assistant', content: 'Let me check the weather. It is 14 degrees.', time: 1700000000, arty: { model: 'arty' }, rate_text: 'It is 14 degrees.' }];
  const world = await started({ 'GET /history': async () => ok({ messages: saved }) });
  await thumbRows(world)[0].querySelectorAll('button')[0].click();
  await settleAll();
  assert.equal(world.calls.filter((call) => call.path === '/rating').at(-1).body.reply, 'It is 14 degrees.');
});

test('S1: an old history entry without the field is rated with its shown text', async () => {
  const world = await started();
  await thumbRows(world)[0].querySelectorAll('button')[0].click();
  await settleAll();
  assert.equal(world.calls.filter((call) => call.path === '/rating').at(-1).body.reply, 'A coast redwood.');
});
