'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { createRequire } = require('node:module');

const { webPageUrl } = require('../page-link');

const appFolder = path.join(__dirname, '..');
const appRequire = createRequire(path.join(appFolder, 'main.js'));
const read = (name) => fs.readFileSync(path.join(appFolder, name), 'utf8');

function loadPreload() {
  const sent = [];
  let exposed = null;
  const electron = {
    contextBridge: { exposeInMainWorld: (_name, api) => { exposed = api; } },
    ipcRenderer: { send: (...message) => sent.push(message), sendSync() {}, on() {} },
  };
  vm.runInContext(read('preload.js'), vm.createContext({ require: () => electron }));
  return { api: exposed, sent };
}

function loadMainHandlers() {
  const handlers = {};
  const opened = [];
  const app = {
    isPackaged: false, commandLine: { getSwitchValue: () => 'x11' }, getPath: () => appFolder, getVersion: () => '0.0.0',
    requestSingleInstanceLock: () => false, quit() {}, on() {}, whenReady: () => new Promise(() => {}),
  };
  const electron = new Proxy({
    app,
    ipcMain: { on: (channel, handler) => { handlers[channel] = handler; }, handle() {} },
    shell: { openExternal: async (url) => { opened.push(url); } },
  }, { get: (target, name) => target[name] ?? {} });
  const context = vm.createContext({
    require: (name) => (name === 'electron' ? electron : appRequire(name)),
    __dirname: appFolder, process: { ...process, platform: 'linux', env: process.env },
    console: { log() {}, error() {}, info() {} }, Buffer, Date, AbortSignal, URL, Promise, setTimeout, clearTimeout,
    setInterval: () => 0, clearInterval() {}, setImmediate,
  });
  vm.runInContext(read('main.js'), context, { filename: 'main.js' });
  return { handlers, opened };
}

test('an address longer than the main process allows is not opened', () => {
  const start = 'https://example.com/';
  const longest = start + 'a'.repeat(2000 - start.length);
  assert.equal(webPageUrl(longest), longest);
  assert.equal(webPageUrl(`${longest}a`), '');
});

test('a tap reaches the main process, which opens web pages and nothing else', () => {
  const { api, sent } = loadPreload();
  const { handlers, opened } = loadMainHandlers();
  for (const address of ['https://sea.example/list', 'file:///etc/passwd', 'javascript:alert(1)', 'smb://host/share', 'https://a:b@sea.example/']) api.openPage(address);
  for (const [channel, address] of sent) handlers[channel]({}, address);
  assert.equal(sent.length, 5);
  assert.deepEqual(opened, ['https://sea.example/list']);
});

test('every local file the main process and preload load is packaged', () => {
  const packaged = JSON.parse(read('package.json')).build.files;
  for (const name of ['main.js', 'preload.js']) {
    for (const [, required] of read(name).matchAll(/require\('\.\/([^']+)'\)/g)) {
      const file = required.endsWith('.js') ? required : `${required}.js`;
      assert.ok(packaged.includes(file), `${file} is not packaged`);
    }
  }
  assert.ok(packaged.includes('page-link.js'));
});

test('the window loads the steps scripts before the app uses them', () => {
  const scripts = [...read('renderer/index.html').matchAll(/<script src="([^"]+)"><\/script>/g)].map(([, source]) => source);
  const order = ['steps.js', 'stepsview.js', 'app.js'].map((name) => scripts.indexOf(name));
  assert.ok(order[0] >= 0 && order[0] < order[1] && order[1] < order[2], scripts.join(' '));
});
