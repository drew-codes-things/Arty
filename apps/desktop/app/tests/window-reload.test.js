'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createRequire } = require('node:module');

const appFolder = path.join(__dirname, '..');
const appRequire = createRequire(path.join(appFolder, 'main.js'));
const PAGE = 'file:///opt/arty/renderer/index.html';

function windowOfTheMainProcess() {
  const pageListeners = {};
  const webContents = {
    setWindowOpenHandler() {}, getURL: () => PAGE, send() {},
    on: (name, listener) => { pageListeners[name] = listener; },
  };
  class BrowserWindow {
    constructor() { this.webContents = webContents; }

    loadFile() {}

    on() {}
  }
  const app = {
    isPackaged: false, commandLine: { getSwitchValue: () => 'x11' }, getPath: () => '/nowhere', getVersion: () => '0.0.0',
    requestSingleInstanceLock: () => false, quit() {}, on() {},
  };
  const screen = { getAllDisplays: () => [], getPrimaryDisplay: () => ({ workArea: { x: 0, y: 0, width: 1920, height: 1080 } }) };
  const electron = new Proxy({ app, BrowserWindow, screen, ipcMain: { on() {} } }, { get: (target, name) => target[name] ?? {} });
  const context = vm.createContext({
    require: (name) => (name === 'electron' ? electron : appRequire(name)), __dirname: appFolder, process: { ...process, platform: 'linux' }, console,
  });
  vm.runInContext(fs.readFileSync(path.join(appFolder, 'main.js'), 'utf8'), context, { filename: 'main.js' });
  vm.runInContext('createWindow()', context);
  return pageListeners;
}

function isStopped(address) {
  let stopped = false;
  windowOfTheMainProcess()['will-navigate']({ preventDefault: () => { stopped = true; } }, address);
  return stopped;
}

test('the window may load its own page again, as it does after connecting to Arty', () => {
  assert.equal(isStopped(PAGE), false);
});

test('the window goes to no other page', () => {
  for (const address of ['https://example.com/', 'file:///opt/arty/renderer/control.html', `${PAGE}?a=b`, 'file:///etc/passwd', '']) {
    assert.equal(isStopped(address), true, address);
  }
});
