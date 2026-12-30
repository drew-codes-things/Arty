'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');
const { createRequire } = require('node:module');
const { singleFlight, isStuck } = require('../service-start');

const appFolder = path.join(__dirname, '..');
const appRequire = createRequire(path.join(appFolder, 'main.js'));
const HEALTH_CHECK_MS = 5000;
const SLOW_ANSWER_MS = 30;
const SLOW_MACHINE_STARTUP_MS = 100000;
const FAR_PAST_ANY_STARTUP_MS = 400000;
const START_TIME_MS = 1_700_000_000_000;

function loadMain(options = {}) {
  const spawned = [];
  const timers = [];
  const quits = [];
  const heard = {};
  const waits = [];
  const clock = { now: START_TIME_MS };
  const userData = fs.mkdtempSync(path.join(os.tmpdir(), 'arty-main-'));
  const spawn = () => {
    const child = Object.assign(new EventEmitter(), { killed: [], kill(signal) { this.killed.push(signal); } });
    spawned.push(child);
    return child;
  };
  const app = {
    isPackaged: false,
    commandLine: { getSwitchValue: () => 'x11' },
    getPath: () => userData,
    getVersion: () => '0.0.0',
    requestSingleInstanceLock: () => false,
    quit() { quits.push(clock.now); },
    on(name, handler) { heard[name] = handler; },
    whenReady: () => new Promise(() => {}),
  };
  const ipcMain = { on() {}, handle() {} };
  const stubs = {
    electron: new Proxy({ app, ipcMain, dialog: options.dialog }, { get: (target, name) => target[name] ?? {} }),
    child_process: { spawn },
    fs: { ...fs, existsSync: () => true },
  };
  class FakeDate extends Date {
    static now() { return clock.now; }
  }
  const slowRefusal = () => new Promise((_, reject) => setTimeout(() => reject(new Error('refused')), SLOW_ANSWER_MS));
  const context = vm.createContext({
    require: (name) => stubs[name] ?? appRequire(name),
    __dirname: appFolder,
    process: options.platform ? Object.create(process, { platform: { value: options.platform } }) : process,
    console,
    Buffer,
    Date: FakeDate,
    AbortSignal,
    URL,
    Promise,
    fetch: options.fetch ?? slowRefusal,
    setTimeout: (callback, ms) => { waits.push({ callback, ms }); return waits.length; },
    clearTimeout: () => {},
    setInterval: (callback, ms) => { timers.push({ callback, ms }); return timers.length; },
    clearInterval: () => {},
    setImmediate,
  });
  vm.runInContext(fs.readFileSync(path.join(appFolder, 'main.js'), 'utf8'), context, { filename: 'main.js' });
  const inMain = (code) => vm.runInContext(code, context);
  return { inMain, spawned, timers, clock, quits, heard, waits };
}

test('callers that overlap share one run', async () => {
  let runs = 0;
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const once = singleFlight(async () => { runs += 1; await gate; return 'started'; });
  const first = once();
  const second = once();
  release();
  assert.deepEqual(await Promise.all([first, second]), ['started', 'started']);
  assert.equal(runs, 1);
});

test('a finished run lets the next caller start a new one', async () => {
  let runs = 0;
  const once = singleFlight(async () => { runs += 1; });
  await once();
  await once();
  assert.equal(runs, 2);
});

test('a failed run does not block the next caller', async () => {
  let runs = 0;
  const once = singleFlight(async () => { runs += 1; if (runs === 1) throw new Error('first failed'); });
  await assert.rejects(once(), /first failed/);
  await once();
  assert.equal(runs, 2);
});

test('a service is only stuck when it is silent and past its startup time', () => {
  const settings = { stuckAfterMs: 45000, startupGraceMs: 150000 };
  assert.equal(isStuck({ now: 100000, lastHealthy: 0, startedAt: 90000, ...settings }), false);
  assert.equal(isStuck({ now: 200000, lastHealthy: 0, startedAt: 10000, ...settings }), true);
  assert.equal(isStuck({ now: 200000, lastHealthy: 190000, startedAt: 10000, ...settings }), false);
});

test('two overlapping startBridge calls spawn the service once', async () => {
  const { inMain, spawned } = loadMain();
  await Promise.all([inMain('startBridge()'), inMain('startBridge()')]);
  assert.equal(spawned.length, 1);
});

test('the health check starting the service while a start is under way does not spawn a second copy', async () => {
  const { inMain, spawned, timers } = loadMain();
  inMain('watchBridge()');
  const starting = inMain('startBridge()');
  await timers[0].callback();
  await starting;
  assert.equal(spawned.length, 1);
});

test('a service that is still starting on a slow machine is not killed', async () => {
  const { inMain, spawned, timers, clock } = loadMain();
  await inMain('startBridge()');
  inMain('watchBridge()');
  clock.now += SLOW_MACHINE_STARTUP_MS;
  await timers[0].callback();
  assert.deepEqual(spawned[0].killed, []);
});

test('a service that never comes up is killed once its startup time has passed', async () => {
  const { inMain, spawned, timers, clock } = loadMain();
  await inMain('startBridge()');
  inMain('watchBridge()');
  clock.now += FAR_PAST_ANY_STARTUP_MS;
  await timers[0].callback();
  assert.deepEqual(spawned[0].killed, ['SIGKILL']);
});

test('quitting while a start is under way does not spawn a service', async () => {
  const { inMain, spawned } = loadMain();
  const starting = inMain('startBridge()');
  inMain('quitting = true');
  await starting;
  assert.equal(spawned.length, 0);
});

function loadMainWithPortTaken() {
  const warnings = [];
  const dialog = { showMessageBox: async (shown) => { warnings.push(shown.title); return { response: 1 }; } };
  const notOurService = async () => ({ ok: false });
  return { ...loadMain({ fetch: notOurService, dialog }), warnings };
}

test('another program on the port gets one warning', async () => {
  const { inMain, spawned, warnings } = loadMainWithPortTaken();
  await inMain('startBridge()');
  assert.equal(warnings.length, 1);
  assert.equal(spawned.length, 0);
});

test('quitting while the port is being checked shows no warning', async () => {
  const { inMain, spawned, warnings } = loadMainWithPortTaken();
  const starting = inMain('startBridge()');
  inMain('quitting = true');
  await starting;
  assert.deepEqual(warnings, []);
  assert.equal(spawned.length, 0);
});

test('the health check runs on its usual beat', () => {
  const { inMain, timers } = loadMain();
  inMain('watchBridge()');
  assert.equal(timers[0].ms, HEALTH_CHECK_MS);
});

const QUIT_WAIT_MS = 13000;

async function quitting(platform, { isTrusted = true, answer = async () => ({ ok: true, json: async () => ({ ok: true }) }) } = {}) {
  const asked = [];
  const main = loadMain({ platform, fetch: async (address, options) => {
    if (!address.endsWith('/quit')) throw new Error('refused');
    asked.push(options.method);
    return answer();
  } });
  await main.inMain('spawnBridgeOnce()');
  main.inMain(`bridgeTrusted = ${isTrusted}; saveBounds = () => {}; globalShortcut.unregisterAll = () => {};`);
  main.waits.length = 0;
  main.quits.length = 0;
  const press = () => { const event = { isHeld: false, preventDefault() { this.isHeld = true; } }; main.heard['before-quit'](event); return event.isHeld; };
  const letItRun = async () => { for (let turn = 0; turn < 10; turn += 1) await new Promise(setImmediate); };
  main.inMain('globalThis.hides = []; win = { hide: () => hides.push(1) };');
  return { ...main, child: main.spawned[0], asked, press, letItRun, hides: main.inMain('hides') };
}

test('on Windows quitting asks the service to finish and waits until it has', async () => {
  const { child, asked, press, letItRun, quits, waits, hides } = await quitting('win32');
  assert.equal(press(), true);
  assert.equal(hides.length, 1);
  assert.equal(press(), true);
  await letItRun();
  assert.deepEqual([asked, child.killed, quits.length], [['POST'], [], 0]);
  assert.ok(waits.some(({ ms }) => ms === QUIT_WAIT_MS));
  child.emit('exit', 0);
  await letItRun();
  assert.equal(quits.length, 1);
  assert.equal(press(), false);
  assert.deepEqual(asked, ['POST']);
});

test('on Windows a service that does not finish in time is ended', async () => {
  for (const answer of [undefined, async () => { throw new Error('refused'); }]) {
    const { child, press, letItRun, quits, waits } = await quitting('win32', { answer });
    press();
    await letItRun();
    assert.deepEqual([child.killed, quits.length], [[], 0]);
    waits.find(({ ms }) => ms === QUIT_WAIT_MS).callback();
    await letItRun();
    assert.deepEqual([child.killed, quits.length], [['SIGTERM'], 1]);
    assert.equal(press(), false);
  }
});

test('on Windows a service that has not proved itself is ended without a word', async () => {
  const { child, asked, press, letItRun, quits } = await quitting('win32', { isTrusted: false });
  press();
  await letItRun();
  assert.deepEqual([asked, child.killed, quits.length], [[], ['SIGTERM'], 1]);
});

test('on Linux and macOS quitting ends the service as before', async () => {
  for (const platform of ['linux', 'darwin']) {
    const { child, asked, press } = await quitting(platform);
    assert.equal(press(), false);
    assert.deepEqual([asked, child.killed], [[], ['SIGTERM']]);
  }
});
