'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { load } = require('./helpers');

const context = load('later.js');
const json = (value) => JSON.parse(JSON.stringify(value));

const ITEMS = [
  { id: 4, message: 'What is the tallest tree?', status: 'done', answer: 'A coast redwood.', created: 1000, finished: 1100 },
  { id: 3, message: 'Plan a trip to Lisbon', status: 'answering', answer: null, created: 900 },
  { id: 2, message: 'Summarise this week', status: 'waiting', answer: null, created: 800 },
  { id: 1, message: 'Old question', status: 'expired', answer: null, created: 100 },
  { id: 0, message: 'Dropped', status: 'cancelled', answer: null, created: 50 },
];

test('the list splits into waiting (waiting and being answered) and answered, newest first as sent', () => {
  const sections = json(context.laterSections(ITEMS));
  assert.deepEqual(sections.waiting.map((item) => item.id), [3, 2]);
  assert.deepEqual(sections.answered.map((item) => item.id), [4]);
});

test('expired, failed and cancelled items are left out', () => {
  const sections = json(context.laterSections([ITEMS[3], ITEMS[4], { id: 9, status: 'failed' }]));
  assert.deepEqual(sections, { waiting: [], answered: [] });
});

test('nothing at all gives two empty lists', () => {
  assert.deepEqual(json(context.laterSections(undefined)), { waiting: [], answered: [] });
});

test('each status reads as plain words', () => {
  assert.equal(context.laterStatusText('waiting'), 'Waiting for the GPU to be free');
  assert.equal(context.laterStatusText('answering'), 'Answering now');
  assert.equal(context.laterStatusText('done'), 'Answered');
});

test('only a waiting item can be cancelled', () => {
  assert.equal(context.canCancelLater({ status: 'waiting' }), true);
  assert.equal(context.canCancelLater({ status: 'answering' }), false);
  assert.equal(context.canCancelLater({ status: 'done' }), false);
});

test('an empty list is explained', () => {
  assert.equal(context.laterEmptyText(), 'Nothing waiting. When Arty offers to answer later and you say yes, it shows up here.');
});

test('L6: each failing status has its own plain line and none shows service text', () => {
  assert.equal(context.laterFailureText(409), 'Too late to cancel, Arty has started on it.');
  assert.equal(context.laterFailureText(404), 'That question is gone.');
  assert.equal(context.laterFailureText(403), 'Later is switched off on this Arty.');
  assert.equal(context.laterFailureText(502), 'Couldn’t reach Arty.');
  assert.equal(context.laterFailureText(500), 'Couldn’t reach Arty.');
});

test('only an answered item with an answer can be shared', () => {
  assert.equal(context.canShareLater({ status: 'done', answer: 'A coast redwood.' }), true);
  assert.equal(context.canShareLater({ status: 'done', answer: null }), false);
  assert.equal(context.canShareLater({ status: 'waiting', answer: null }), false);
  assert.equal(context.canShareLater({ status: 'answering', answer: 'part' }), false);
});

test('a share asks for that item only, with the chosen length when it is a whole number', () => {
  assert.deepEqual(json(context.shareRequest({ id: 4 }, 24)), { kind: 'later', id: 4, hours: 24 });
  assert.deepEqual(json(context.shareRequest({ id: 4 }, Number.NaN)), { kind: 'later', id: 4 });
});

test('the reach line says in one plain line where a link opens', () => {
  assert.equal(context.shareReachText('anywhere'), 'Works anywhere');
  assert.equal(context.shareReachText('home'), 'Only opens on your home network');
  assert.equal(context.shareReachText(undefined), 'Only opens on your home network');
  assert.equal(context.shareReachText('public'), 'Only opens on your home network');
});

test('each share refusal has its own plain line', () => {
  assert.equal(context.shareFailureText(409), 'Only a finished answer can be shared.');
  assert.equal(context.shareFailureText(429), 'Too many share links are live. Revoke some first.');
  assert.equal(context.shareFailureText(413), 'That answer is too long to share.');
  assert.equal(context.shareFailureText(404), 'That answer is gone.');
  assert.equal(context.shareFailureText(502), 'Couldn’t reach Arty.');
});

test('the end of a link reads as a date', () => {
  assert.match(context.shareUntilText(1_800_000_000), /^Works until .*2027/);
});
