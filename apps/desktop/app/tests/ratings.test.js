'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { load } = require('./helpers');

const json = (value) => JSON.parse(JSON.stringify(value));
const context = load('presenting.js', 'turnstatus.js', 'ratings.js');

const MODELS = [
  { id: 'Arty', model: 'qwen3:14b', label: 'Arty' },
  { id: 'arty/nova', model: 'nova', name: 'Nova (private)', private: true },
];

function raterWith(statuses, removals = []) {
  const sent = [];
  const removed = [];
  const rater = context.createRater({
    send: async (body) => { sent.push(body); const next = statuses.shift(); if (next instanceof Error) throw next; return { status: next, body: { id: 7 } }; },
    remove: async (id) => { removed.push(id); const next = removals.shift(); if (next instanceof Error) throw next; return next; },
  });
  return { rate: rater.rate, unrate: rater.unrate, off: rater.off, sent, removed };
}

test('a reply from an ordinary model can be rated', () => {
  assert.equal(context.canRate({ model: 'qwen3:14b' }, MODELS, 'Arty'), true);
  assert.equal(context.canRate(undefined, MODELS, 'Arty'), true);
});

test('a reply from a private model shows no thumbs', () => {
  assert.equal(context.canRate({ model: 'nova' }, MODELS, 'Arty'), false);
  assert.equal(context.canRate({ model: 'arty/nova' }, MODELS, 'Arty'), false);
});

test('a reply with no model recorded follows the model that is picked now', () => {
  assert.equal(context.canRate(undefined, MODELS, 'arty/nova'), false);
});

test('a rating sends the reply, the message before it and the rating, and keeps the rating id', async () => {
  const { rate, sent } = raterWith([201]);
  const result = await rate({ reply: 'A coast redwood.', message: 'Tallest tree?', rating: 'up' });
  assert.deepEqual(json(result), { outcome: 'saved', id: 7 });
  assert.deepEqual(sent, [{ reply: 'A coast redwood.', message: 'Tallest tree?', rating: 'up' }]);
});

test('a rating that replaces an earlier one is saved too', async () => {
  const { rate } = raterWith([200]);
  assert.equal((await rate({ reply: 'x', message: 'y', rating: 'down' })).outcome, 'saved');
});

test('M4: one 403 refuses that reply only and ratings stay on', async () => {
  const { rate, off, sent } = raterWith([403, 201]);
  assert.equal((await rate({ reply: 'private one', rating: 'up' })).outcome, 'refused');
  assert.equal(off(), false);
  assert.equal((await rate({ reply: 'ordinary', rating: 'up' })).outcome, 'saved');
  assert.equal(sent.length, 2);
});

test('M4: refusals for two different replies switch ratings off for the session, quietly', async () => {
  const { rate, off, sent } = raterWith([403, 403, 201]);
  await rate({ reply: 'a', rating: 'up' });
  await rate({ reply: 'b', rating: 'up' });
  assert.equal(off(), true);
  assert.equal((await rate({ reply: 'c', rating: 'up' })).outcome, 'refused');
  assert.equal(sent.length, 2);
});

test('M4: the same reply refused twice does not switch ratings off', async () => {
  const { rate, off } = raterWith([403, 403]);
  await rate({ reply: 'a', rating: 'up' });
  await rate({ reply: 'a', rating: 'down' });
  assert.equal(off(), false);
});

test('a reply Arty cannot find in its history is a plain miss, not a switch-off', async () => {
  const { rate, off } = raterWith([404]);
  assert.equal((await rate({ reply: 'x', message: 'y', rating: 'up' })).outcome, 'missing');
  assert.equal(off(), false);
});

test('a network failure is reported as failed', async () => {
  const { rate } = raterWith([new Error('down')]);
  assert.equal((await rate({ reply: 'x', message: 'y', rating: 'up' })).outcome, 'failed');
});

test('L3: taking a rating back calls delete with its id; a 404 counts as gone', async () => {
  const { unrate, removed } = raterWith([], [200, 404, 500, new Error('down')]);
  assert.equal(await unrate(7), 'removed');
  assert.equal(await unrate(7), 'removed');
  assert.equal(await unrate(7), 'failed');
  assert.equal(await unrate(7), 'failed');
  assert.deepEqual(removed, [7, 7, 7, 7]);
});

test('each outcome has a short plain note, and a quiet one has none', () => {
  assert.equal(context.ratingNote('saved'), '');
  assert.equal(context.ratingNote('refused'), '');
  assert.equal(context.ratingNote('missing'), 'Arty can’t rate this reply.');
  assert.equal(context.ratingNote('failed'), 'Couldn’t send that.');
});
