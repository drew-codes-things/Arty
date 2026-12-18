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
  vm.runInContext(read('renderer', 'watchsettings.js'), context);
  return context;
}

test('the window has a hidden panel for quiet hours and watchers with its form controls', () => {
  const page = read('renderer', 'index.html');
  assert.match(page, /<section id="watch-settings" class="watch-settings"[^>]*\bhidden\b/);
  const ids = ['quiet-form', 'quiet-enabled', 'quiet-zone', 'quiet-start', 'quiet-end', 'quiet-days', 'quiet-urgent', 'quiet-held',
    'watch-list', 'watch-form', 'watch-kind', 'watch-name', 'watch-target', 'watch-interval', 'watch-threshold', 'watch-urgent',
    'watch-status', 'watch-close'];
  for (const id of ids) assert.match(page, new RegExp(`id="${id}"`), id);
  assert.match(page, /<script src="watchsettings\.js"><\/script>\s*\n[\s\S]*<script src="app\.js">/);
});

test('the tray menu opens the panel and the preload carries the message', () => {
  assert.match(read('main.js'), /label: 'Quiet hours and watchers…'[^\n]*send\('watch-settings'\)/);
  assert.match(read('preload.js'), /onWatchSettings: \(callback\) => ipcRenderer\.on\('watch-settings'/);
});

test('the panel only talks to the local service, never straight to the brain', () => {
  const script = read('renderer', 'app.js');
  for (const route of ["'/quiet-hours'", "'/watchers'", '`/watchers/${']) assert.ok(script.includes(route), route);
  assert.match(script, /window\.arty\?\.onWatchSettings\(whenNotPresenting\(showWatchSettings\)\)/);
  assert.ok(!script.includes('/v1/watchers'));
});

test('opening another full-panel view closes this panel, and it hides like the others', () => {
  const script = read('renderer', 'app.js');
  for (const opener of ['showPhoneCode', 'showChromeSites', 'showStarfireLink', 'showWakeWords']) {
    const start = script.indexOf(`async function ${opener}()`);
    const body = script.slice(start, script.indexOf('\n}\n', start));
    assert.ok(body.includes('hideWatchSettings();'), opener);
  }
  const styles = read('renderer', 'style.css');
  assert.match(styles, /\.panel\.showing-watch > :not\(\.bar\):not\(\.watch-settings\)/);
  assert.match(styles, /\.watch-settings\[hidden\]/);
});

test('the form turns into one quiet window, or none when no day is picked', () => {
  const { quietHoursBody } = load();
  const body = quietHoursBody({ enabled: true, timezone: ' Europe/London ', days: ['mon', 'tue'], start: '22:00', end: '07:00' });
  assert.equal(JSON.stringify(body), JSON.stringify({ enabled: true, timezone: 'Europe/London',
    windows: [{ days: ['mon', 'tue'], start: '22:00', end: '07:00' }] }));
  assert.equal(quietHoursBody({ enabled: false, timezone: 'UTC', days: [], start: '22:00', end: '07:00' }).windows.length, 0);
});

test('a new watcher leaves blank fields out', () => {
  const { newWatcherBody } = load();
  assert.equal(JSON.stringify(newWatcherBody({ kind: 'model_server', name: ' Models ', target: ' http://a.example ', interval: '10', threshold: '', urgent: true })),
    JSON.stringify({ kind: 'model_server', name: 'Models', urgent: true, target: 'http://a.example', interval_minutes: 10 }));
  assert.equal(JSON.stringify(newWatcherBody({ kind: 'disk_space', name: 'Disk', target: '', interval: '', threshold: '92', urgent: false })),
    JSON.stringify({ kind: 'disk_space', name: 'Disk', urgent: false, threshold: 92 }));
});

test('the state line says fine, failing, paused or not checked yet', () => {
  const { watcherStateLine } = load();
  assert.equal(watcherStateLine({ enabled: true, state: 'failing', detail: 'no answer' }), 'failing: no answer');
  assert.equal(watcherStateLine({ enabled: true, state: 'ok', detail: 'answering (200)' }), 'fine: answering (200)');
  assert.equal(watcherStateLine({ enabled: false, state: 'ok', detail: '' }), 'paused');
  assert.equal(watcherStateLine({ enabled: true, state: 'unknown', detail: '' }), 'not checked yet');
});

test('a refusal is shown in plain words', () => {
  const { watchSettingsProblem } = load();
  assert.equal(watchSettingsProblem(400, { error: { message: 'that is not a time zone I know' } }), 'that is not a time zone I know');
  assert.match(watchSettingsProblem(502, {}), /502/);
});

test('the panel writes what the brain says as text, never as markup', () => {
  const script = read('renderer', 'app.js');
  const start = script.indexOf('function fillWatchers');
  const body = script.slice(start, script.indexOf('\n}\n', start));
  assert.ok(body.includes('textContent'));
  assert.ok(!body.includes('innerHTML'));
});
