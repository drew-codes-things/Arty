'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createRequire } = require('node:module');

const appFolder = path.join(__dirname, '..');
const appRequire = createRequire(path.join(appFolder, 'main.js'));

function mainProcess({ isVisible, isFocused }) {
  const done = [];
  const shown = { isVisible, isFocused };
  class BrowserWindow {
    constructor() { this.webContents = { setWindowOpenHandler() {}, on() {}, send() {} }; }

    loadFile() {}

    on() {}

    isVisible() { return shown.isVisible; }

    isFocused() { return shown.isFocused; }

    hide() { done.push('hide'); Object.assign(shown, { isVisible: false, isFocused: false }); }

    showInactive() { done.push('showInactive'); shown.isVisible = true; }

    show() { done.push('show'); }

    focus() { done.push('focus'); }
  }
  const app = {
    isPackaged: false, commandLine: { getSwitchValue: () => 'x11' }, getPath: () => '/nowhere', getVersion: () => '0.0.0',
    requestSingleInstanceLock: () => false, quit() {}, on() {},
  };
  const screen = { getAllDisplays: () => [], getPrimaryDisplay: () => ({ workArea: { x: 0, y: 0, width: 1920, height: 1080 } }) };
  const electron = new Proxy({ app, BrowserWindow, screen, ipcMain: { on() {} } }, { get: (target, name) => target[name] ?? {} });
  const posted = [];
  const timers = [];
  const context = vm.createContext({
    require: (name) => (name === 'electron' ? electron : appRequire(name)), __dirname: appFolder, process: { ...process, platform: 'linux' },
    console, AbortSignal,
    setTimeout: (act, ms) => timers.push({ act, ms }), clearTimeout: (id) => { if (id) timers[id - 1] = null; },
    fetch: async (address, options) => { posted.push([address, options.body]); return { ok: true, json: async () => ({ ok: true }) }; },
  });
  vm.runInContext(fs.readFileSync(path.join(appFolder, 'main.js'), 'utf8'), context, { filename: 'main.js' });
  vm.runInContext('createWindow()', context);
  return { done, shown, posted, timers, run: (code) => vm.runInContext(code, context) };
}

test('Arty\'s window goes out of the way and comes back without taking the focus', () => {
  const main = mainProcess({ isVisible: true, isFocused: true });
  assert.equal(main.run('stepAside()'), true);
  assert.equal(main.run('stepAside()'), true);
  main.run('comeBack(); comeBack()');
  assert.deepEqual(main.done, ['hide', 'showInactive']);
});

test('a window that wasn\'t in front or was hidden already is left alone', () => {
  for (const state of [{ isVisible: true, isFocused: false }, { isVisible: false, isFocused: false }]) {
    const main = mainProcess(state);
    assert.equal(main.run('stepAside()'), false);
    main.run('comeBack()');
    assert.deepEqual(main.done, []);
  }
});

test('a window the person brought back, or a quit, is not shown again', () => {
  const main = mainProcess({ isVisible: true, isFocused: true });
  main.run('stepAside()');
  main.shown.isVisible = true;
  main.run('comeBack()');
  main.shown.isFocused = true;
  main.run('stepAside(); quitting = true; comeBack()');
  assert.deepEqual(main.done, ['hide', 'hide']);
});

test('the main process follows the service: aside when asked, an answer, and back', async () => {
  const main = mainProcess({ isVisible: true, isFocused: true });
  const states = [
    { version: 1, active: true, session: 0, enabled: true, aside: 5 }, { version: 2, active: false, session: 0, enabled: true, aside: 0 },
  ];
  main.run('bridgeTrusted = true');
  main.run('globalThis.follow = (overrides) => { const real = controlIndicator.followControl; controlIndicator.followControl = (deps) => real({ ...deps, ...overrides }); return watchScreenControl(); }');
  await main.run('follow')({ fetchState: async () => states.shift(), keepGoing: () => states.length > 0 });
  await new Promise((resolve) => setImmediate(resolve));
  assert.deepEqual(main.done, ['hide', 'showInactive']);
  assert.deepEqual(main.posted, [['http://127.0.0.1:8765/control/aside', '{"aside":5,"is_aside":true}']]);
});

test('Arty\'s window comes back by itself after 3 seconds, also when the service says nothing', () => {
  const main = mainProcess({ isVisible: true, isFocused: true });
  main.run('stepAside()');
  assert.deepEqual(main.timers.map(({ ms }) => ms), [3000]);
  main.timers[0].act();
  main.run('comeBack()');
  assert.deepEqual(main.done, ['hide', 'showInactive']);
});

test('a window that came back in time isn\'t shown once more by the old timer', () => {
  const main = mainProcess({ isVisible: true, isFocused: true });
  main.run('stepAside(); comeBack()');
  assert.deepEqual(main.timers, [null]);
});

test('the timer of an earlier time out of the way doesn\'t end a later one', () => {
  const main = mainProcess({ isVisible: true, isFocused: true });
  main.run('stepAside()');
  Object.assign(main.shown, { isVisible: true, isFocused: true });
  main.run('stepAside()');
  assert.deepEqual(main.timers.map((timer) => timer?.ms), [undefined, 3000]);
});

test('a later time out of the way in the same step hides the window without the focus and has its own 3 seconds', () => {
  const main = mainProcess({ isVisible: true, isFocused: true });
  main.run('stepAside()');
  main.timers[0].act();
  assert.equal(main.run('stepAside()'), true);
  assert.deepEqual(main.timers.map((timer) => timer?.ms), [undefined, 3000]);
  main.run('comeBack()');
  assert.equal(main.run('stepAside()'), false);
  assert.deepEqual(main.done, ['hide', 'showInactive', 'hide', 'showInactive']);
});

test('a window still out of the way gets 3 seconds more when the step asks again', () => {
  const main = mainProcess({ isVisible: true, isFocused: true });
  main.run('stepAside()');
  assert.equal(main.run('stepAside()'), true);
  assert.deepEqual(main.timers.map((timer) => timer?.ms), [undefined, 3000]);
  assert.deepEqual(main.done, ['hide']);
});

test('a window the person hid meanwhile counts as out of the way and stays hidden', () => {
  const main = mainProcess({ isVisible: true, isFocused: true });
  main.run('stepAside()');
  main.timers[0].act();
  main.shown.isVisible = false;
  assert.equal(main.run('stepAside()'), true);
  main.run('comeBack()');
  assert.deepEqual(main.done, ['hide', 'showInactive']);
});
