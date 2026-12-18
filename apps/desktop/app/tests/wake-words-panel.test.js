'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const appFolder = path.join(__dirname, '..');
const read = (...parts) => fs.readFileSync(path.join(appFolder, ...parts), 'utf8');

function load() {
  const context = {};
  vm.createContext(context);
  vm.runInContext(read('renderer', 'wakewords.js'), context);
  return context;
}

test('the window has a hidden Wake words panel with the list box, a status line, Save and Done', () => {
  const page = read('renderer', 'index.html');
  assert.match(page, /<section id="wake-words" class="wake-words"[^>]*\bhidden\b/);
  for (const id of ['wake-words-form', 'wake-words-input', 'wake-words-status', 'wake-words-save', 'wake-words-close']) {
    assert.match(page, new RegExp(`id="${id}"`));
  }
  assert.match(page, /<script src="wakewords\.js"><\/script>\s*\n[\s\S]*<script src="app\.js">/);
});

test('the tray menu opens the panel and the preload carries the message', () => {
  assert.match(read('main.js'), /label: 'Wake words…'[^\n]*send\('wake-words'\)/);
  assert.match(read('preload.js'), /onWakeWords: \(callback\) => ipcRenderer\.on\('wake-words'/);
});

test('the panel reads and saves the shared list only through the local service, sending the version it showed', () => {
  const script = read('renderer', 'app.js');
  assert.ok(script.includes("api('/wake/words')"));
  assert.match(script, /api\('\/wake\/words', \{\s*method: 'PUT'/);
  assert.match(script, /JSON\.stringify\(\{ words, version: wakeWordsVersion \}\)/);
  assert.match(script, /window\.arty\?\.onWakeWords\(whenNotPresenting\(showWakeWords\)\)/);
});

test('opening another full-panel view closes the wake words panel', () => {
  const script = read('renderer', 'app.js');
  for (const opener of ['showPhoneCode', 'showChromeSites', 'showStarfireLink']) {
    const start = script.indexOf(`async function ${opener}()`);
    const body = script.slice(start, script.indexOf('\n}\n', start));
    assert.ok(body.includes('hideWakeWords();'), opener);
  }
  assert.match(read('renderer', 'style.css'), /\.panel\.showing-wake > :not\(\.bar\):not\(\.wake-words\)/);
});

test('typed words are split on commas and new lines, trimmed, and blanks dropped', () => {
  const { parseWakeWords } = load();
  assert.deepEqual([...parseWakeWords('Arty,  Jarvis\nFriday,, \n ')], ['Arty', 'Jarvis', 'Friday']);
  assert.deepEqual([...parseWakeWords('   ')], []);
});

test('the list is shown comma separated', () => {
  assert.equal(load().wakeWordsText(['Arty', 'Jarvis']), 'Arty, Jarvis');
});

test('the status line says where the words came from', () => {
  const { wakeWordsSourceLine } = load();
  assert.match(wakeWordsSourceLine({ source: 'brain' }), /every device/);
  assert.match(wakeWordsSourceLine({ source: 'cache' }), /last list/);
  assert.match(wakeWordsSourceLine({ source: 'built-in' }), /built-in/);
});

test('a refusal is shown in plain words, and a change made elsewhere asks to try again', () => {
  const { wakeWordsProblem } = load();
  assert.equal(wakeWordsProblem(400, { error: { message: 'keep at least one wake word' } }), 'keep at least one wake word');
  assert.match(wakeWordsProblem(409, { error: { message: 'changed' } }), /another device/);
  assert.match(wakeWordsProblem(422, {}), /names/);
  assert.match(wakeWordsProblem(502, {}), /502/);
});
