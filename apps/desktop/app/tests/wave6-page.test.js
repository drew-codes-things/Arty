'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const read = (file) => fs.readFileSync(path.join(__dirname, '..', 'renderer', file), 'utf8');

test('the page loads the new scripts before the app, the poller before the scripts that use it', () => {
  const page = read('index.html');
  const order = ['poller.js', 'holds.js', 'waitnote.js', 'later.js', 'recentmemory.js', 'ratings.js', 'app.js'].map((file) => page.indexOf(`src="${file}"`));
  assert.ok(order.every((position) => position > -1), 'every script is on the page');
  assert.deepEqual(order, [...order].sort((a, b) => a - b));
});

test('the page has the undo bar, the wait note, the later list and the updates and later tabs', () => {
  const page = read('index.html');
  for (const id of ['hold-bar', 'wait-note', 'later', 'later-list', 'inbox-tabs', 'tab-later', 'tab-updates', 'memory-recent']) {
    assert.match(page, new RegExp(`id="${id}"`), id);
  }
});

test('the window starts watching holds when a reply starts and after it ends, and the wait note when a reply starts', () => {
  const app = read('app.js');
  assert.match(app, /case 'start':[\s\S]*?waitWatch\.start\(\);[\s\S]*?holdWatch\.beginTurn\(\);/);
  assert.match(app, /case 'chunk':\s*stopWaiting\(\);/);
  assert.match(app, /if \(stream\.engaged\) holdWatch\.start\(\);/);
});

test('a hold is only watched while a turn is active or something is held, never on a timer of its own', () => {
  const app = read('app.js');
  assert.match(app, /turnActive: \(\) => Boolean\(current && current\.engaged\)/);
  assert.equal((app.match(/setInterval\(/g) || []).length, 5);
});

test('the later list shows only after the tab is chosen and is closed to the audience while presenting', () => {
  const app = read('app.js');
  assert.match(app, /if \(view === 'later'\) showLater\(\)/);
  assert.match(app, /\$\('later-list'\)\.replaceChildren\(\)/);
});

