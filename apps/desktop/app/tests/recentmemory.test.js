'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { load } = require('./helpers');

const context = load('recentmemory.js');
const json = (value) => JSON.parse(JSON.stringify(value));

const NOW = 1_700_000_000;
const FACTS = [
  { entity: 'Rowan', type: 'person', fact: 'Likes tea', learned: NOW - 120, source: 'chat' },
  { entity: 'Rowan', type: 'person', fact: 'Has a cat', learned: NOW - 7200, source: 'tool' },
  { entity: 'Nova', type: 'pet', fact: null, learned: null, source: null },
  { entity: 'Atlas', type: 'place', fact: 'Old fact', learned: null, source: null },
];

test('only facts Arty noted the time of are shown as recent', () => {
  assert.deepEqual(json(context.recentlyLearned(FACTS)).map((item) => item.fact), ['Likes tea', 'Has a cat']);
  assert.deepEqual(json(context.recentlyLearned(undefined)), []);
});

test('at most eight recent facts are shown', () => {
  const many = Array.from({ length: 12 }, (_, index) => ({ entity: 'Rowan', fact: `Fact ${index}`, learned: NOW - index }));
  assert.equal(context.recentlyLearned(many).length, 8);
});

test('when it was learned reads in plain words', () => {
  assert.equal(context.learnedAgo(NOW - 20, NOW), 'just now');
  assert.equal(context.learnedAgo(NOW - 120, NOW), '2 min ago');
  assert.equal(context.learnedAgo(NOW - 7200, NOW), '2 h ago');
  assert.equal(context.learnedAgo(NOW - 3 * 86400, NOW), '3 days ago');
  assert.equal(context.learnedAgo(NOW + 50, NOW), 'just now');
});

test('where it was learned from reads in plain words', () => {
  assert.equal(context.sourceLabel('chat'), 'from a chat');
  assert.equal(context.sourceLabel('tool'), 'saved by Arty');
  assert.equal(context.sourceLabel('app'), 'added in an app');
  assert.equal(context.sourceLabel('other'), '');
});

test('forgetting the last ten minutes asks for ten minutes and says what went', () => {
  assert.equal(context.forgetRecentRequest().minutes, 10);
  assert.equal(context.forgetSummary({ minutes: 10, removed: 2, facts: [], entities_removed: [] }), 'Forgot 2 things from the last 10 minutes.');
  assert.equal(context.forgetSummary({ minutes: 10, removed: 1 }), 'Forgot 1 thing from the last 10 minutes.');
  assert.equal(context.forgetSummary({ minutes: 10, removed: 0 }), 'Nothing was learned in the last 10 minutes.');
});

test('a refusal to forget says why in plain words', () => {
  assert.equal(context.forgetFailureText(503), 'Arty can’t read when it learned things right now, so nothing was forgotten.');
  assert.equal(context.forgetFailureText(404), 'This Arty server can’t forget by time yet.');
  assert.equal(context.forgetFailureText(502), 'Couldn’t reach Arty.');
  assert.equal(context.forgetFailureText(504), 'Arty is still working on it. Open Memory again in a moment to check.');
});

test('a memory change or forget that was only partly applied says so', () => {
  const warning = 'It is out of my memory, but not everything worked.';
  assert.equal(context.withMemoryWarning('', { entity: 'Rowan', warning }), warning);
  assert.equal(context.withMemoryWarning('Forgot 1 thing from the last 10 minutes.', { removed: 1, warning }),
    `Forgot 1 thing from the last 10 minutes. ${warning}`);
  assert.equal(context.withMemoryWarning('Forgot 1 thing.', { removed: 1 }), 'Forgot 1 thing.');
  assert.equal(context.withMemoryWarning('', { warning: { html: '<b>x</b>' } }), '');
});

test('the memory page shows the warning after a change and after forgetting recent facts', () => {
  const page = require('node:fs').readFileSync(require('node:path').join(__dirname, '..', 'renderer', 'app.js'), 'utf8');
  assert.equal((page.match(/withMemoryWarning\(/g) ?? []).length, 2);
});
