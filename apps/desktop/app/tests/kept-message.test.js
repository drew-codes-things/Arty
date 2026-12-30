'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const ok = (body) => async () => ({ status: 200, body });
const away = async () => { throw new TypeError('Failed to fetch'); };
const KEPT = /your message wasn’t sent\. It is still in the box/;

async function typed(text, answer) {
  const world = createWorld({ routes: { 'GET /connection': ok({ configured: true }), 'POST /chat/stream': answer } });
  await settleAll(20);
  world.element('input').value = text;
  world.element('input').scrollHeight = 40;
  return world;
}

async function press(world, id = 'composer') {
  if (id === 'composer') world.element(id).requestSubmit();
  else await world.element(id).click();
  await settleAll(20);
}

function streaming(world, events) {
  const fetchPlain = world.context.fetch;
  world.context.fetch = async (url, options) => {
    const answer = await fetchPlain(url, options);
    if (!String(url).endsWith('/chat/stream')) return answer;
    const lines = events.map((event) => new TextEncoder().encode(`${JSON.stringify(event)}\n`));
    return { ...answer, body: { getReader: () => ({ read: async () => {
      if (lines.length) return { value: lines.shift(), done: false };
      if (events.at(-1).type !== 'done') throw new TypeError('network error');
      return { done: true };
    } }) } };
  };
}

const sent = (world) => world.calls.filter((call) => call.path === '/chat/stream').map((call) => call.body.text);
const words = (world, selector) => world.element('log').querySelectorAll(selector).map((element) => element.textContent);

test('a message typed while the service is away stays in the box and the page says so', async () => {
  const world = await typed('buy milk\nand bread', away);
  await press(world);
  assert.equal(world.element('input').value, 'buy milk\nand bread');
  assert.equal(world.element('input').disabled, false);
  assert.deepEqual(words(world, '.you'), []);
  assert.equal(words(world, '.error').length, 1);
  assert.match(words(world, '.error')[0], KEPT);
});

test('it is sent once when the person presses again, and never by itself', async () => {
  const world = await typed('buy milk', away);
  await press(world);
  await press(world);
  assert.equal(words(world, '.error').length, 1);
  const before = sent(world).length;
  for (const timer of world.timers.filter(({ cleared }) => !cleared)) await timer.callback();
  await settleAll(20);
  assert.equal(sent(world).length, before);
  world.routes['POST /chat/stream'] = ok({});
  streaming(world, [{ type: 'start' }, { type: 'done', reply: '' }]);
  await press(world);
  assert.deepEqual(sent(world).slice(before), ['buy milk']);
  assert.deepEqual(words(world, '.you'), ['buy milk']);
  assert.deepEqual(words(world, '.error'), []);
  assert.equal(world.element('input').value, '');
});

test('a message the service refuses is kept as well', async () => {
  const world = await typed('buy milk', async () => ({ status: 403, body: { error: 'not allowed' } }));
  await press(world);
  assert.equal(world.element('input').value, 'buy milk');
  assert.match(words(world, '.error')[0], KEPT);
});

test('a question about the screen is kept too', async () => {
  const world = await typed('what is this', away);
  await press(world, 'look');
  assert.equal(world.element('input').value, 'what is this');
  assert.deepEqual(words(world, '.you'), []);
});

test('a message the service has taken is not put back when the answer breaks off', async () => {
  const world = await typed('buy milk', ok({}));
  streaming(world, [{ type: 'start' }]);
  await press(world);
  assert.equal(world.element('input').value, '');
  assert.deepEqual(words(world, '.you'), ['buy milk']);
  assert.match(words(world, '.error')[0], /^Can’t reach the local Arty service/);
  assert.doesNotMatch(words(world, '.error')[0], KEPT);
});
