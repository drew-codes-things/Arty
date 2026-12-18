'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { load } = require('./helpers');

const context = load('recentmemory.js', 'memorytext.js');
const json = (value) => JSON.parse(JSON.stringify(value));
const read = (file) => fs.readFileSync(path.join(__dirname, '..', 'renderer', file), 'utf8');
const TEXT = '## Rowan\n- Likes tea\n';

test('a saved text comes back as the latest text with what changed', () => {
  assert.deepEqual(json(context.memoryTextOutcome(200, { text: TEXT, version: 'v2', changed: true, added: 1, removed: 0, saved_version: 4 })),
    { kind: 'saved', message: 'Saved as #4: 1 added, 0 removed.', text: TEXT, version: 'v2' });
  assert.equal(context.memoryTextOutcome(200, { text: TEXT, version: 'v2', changed: false }).message, 'No changes to save.');
  assert.equal(context.memoryTextOutcome(200, { text: TEXT, version: 'v2', changed: false, warning: 'Facts you asked Arty to forget were left out of the rollback.' }).message,
    'No changes to save. Facts you asked Arty to forget were left out of the rollback.');
  assert.equal(context.memoryTextOutcome(200, { text: TEXT, version: 'v3', changed: true, added: 0, removed: 1, saved_version: 5,
    warning: 'Not fully forgotten.' }).message, 'Saved as #5: 0 added, 1 removed. Not fully forgotten.');
});

test('a save that only changed how sure Arty is says so', () => {
  assert.equal(context.memoryTextOutcome(200, { text: TEXT, version: 'v2', changed: false, evidence_changed: 1 }).message,
    'Updated how sure Arty is about 1 fact.');
  assert.equal(context.memoryTextOutcome(200, { text: TEXT, version: 'v3', changed: true, added: 1, removed: 0, saved_version: 6,
    evidence_changed: 2 }).message, 'Saved as #6: 1 added, 0 removed. Updated how sure Arty is about 2 facts.');
});

test('a stale save keeps the latest text to show and says why', () => {
  assert.deepEqual(json(context.memoryTextOutcome(409, { error: { message: 'Arty’s memory changed.' }, text: TEXT, version: 'v9' })),
    { kind: 'stale', message: 'Arty’s memory changed.', text: TEXT, version: 'v9' });
});

test('a save removing most facts asks first, and the confirmed save says so', () => {
  assert.deepEqual(json(context.memoryTextOutcome(409, { error: { message: 'This removes 3 of the 4 facts.' }, confirm_large_delete: 3, facts: 4 })),
    { kind: 'confirm', message: 'Remove 3 facts? You can roll this back from History.', removing: 3 });
  assert.equal(context.memoryTextOutcome(409, { confirm_large_delete: 1, facts: 1 }).message, 'Remove 1 fact? You can roll this back from History.');
  assert.match(read('app.js'), /confirm_large_delete: true/);
});

test('removing many facts sends the text that was counted, or asks again when it changed', () => {
  assert.deepEqual(json(context.memoryConfirmedSave(TEXT, TEXT)), { text: TEXT, confirm: true });
  assert.deepEqual(json(context.memoryConfirmedSave(TEXT, '')), { text: '', confirm: false });
  const app = read('app.js');
  assert.match(app, /memoryConfirmedSave\(sent, \$\('memory-text-box'\)\.value\)/);
  assert.doesNotMatch(app, /saveMemoryText\(true\)/);
});

test('refused lines are listed with their numbers', () => {
  const lines = [{ line: 3, problem: 'can’t be read' }, { line: 7, problem: 'is too long' }];
  assert.deepEqual(json(context.memoryTextOutcome(400, { error: { message: 'Line 3', lines } })),
    { kind: 'refused', message: 'Line 3: can’t be read\nLine 7: is too long' });
});

test('any other failure says what the brain said, or a plain line', () => {
  assert.deepEqual(json(context.memoryTextOutcome(503, { error: { message: 'Arty’s memory store isn’t answering.' } })),
    { kind: 'failed', message: 'Arty’s memory store isn’t answering.' });
  assert.equal(context.memoryTextOutcome(502, {}).message, 'Arty couldn’t change its memory.');
  assert.equal(context.memoryTextOutcome(409, {}).kind, 'failed');
});

test('versions read as who made them and what changed', () => {
  assert.equal(context.memoryVersionSummary({ id: 4, source: 'text', added: 1, removed: 2, facts: 9 }), '#4 Edited as text: 1 added, 2 removed, 9 facts');
  assert.equal(context.memoryVersionSummary({ id: 5, source: 'rollback', rolled_back_to: 2, added: 0, removed: 1, facts: 8 }),
    '#5 Rolled back to #2: 0 added, 1 removed, 8 facts');
  assert.equal(context.memoryVersionSummary({ id: 6, source: 'tool' }), '#6 Arty’s memory tool: 0 added, 0 removed, 0 facts');
  assert.equal(context.memoryVersionSummary({ id: 7, source: 'other', added: 1, removed: 0, facts: 1 }), '#7 Changed: 1 added, 0 removed, 1 facts');
});

test('the memory view has the text editor with save, history and roll back, and the presenter clears it', () => {
  const page = read('index.html');
  for (const id of ['memory-text-open', 'memory-text', 'memory-text-box', 'memory-text-save', 'memory-text-history', 'memory-text-versions',
    'memory-text-unsaved', 'memory-text-confirm']) {
    assert.match(page, new RegExp(`id="${id}"`), id);
  }
  assert.ok(page.indexOf('src="memorytext.js"') > page.indexOf('src="recentmemory.js"'));
  assert.ok(page.indexOf('src="memorytext.js"') < page.indexOf('src="app.js"'));
  const app = read('app.js');
  assert.match(app, /sendMemoryText\('\/memory\/text', 'PUT'/);
  assert.match(app, /'Roll back'/);
  assert.match(app, /function hideWhatTheAudienceMustNotSee\(\) \{[\s\S]*?closeMemoryText\(\);[\s\S]*?\n\}/);
});
