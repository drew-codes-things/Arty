'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const { EventEmitter } = require('node:events');
const { createRequire } = require('node:module');
const serviceProof = require('../service-proof');
const safeUpdate = require('../safe-update');

const appFolder = path.join(__dirname, '..');
const appRequire = createRequire(path.join(appFolder, 'main.js'));
const TEST_HEALTH_TIMEOUT_MS = 60;
const OLD = 'old';
const GOOD = 'good';
const BAD = 'bad';
const tempFolders = [];

test.after(() => {
  for (const folder of tempFolders) fs.rmSync(folder, { recursive: true, force: true });
});

function makeInstall() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'arty-wiring-'));
  tempFolders.push(root);
  const venv = path.join(root, '.venv');
  fs.mkdirSync(path.join(venv, 'bin'), { recursive: true });
  fs.writeFileSync(path.join(venv, 'bin', 'python'), '');
  fs.writeFileSync(path.join(venv, 'version'), OLD);
  fs.mkdirSync(path.join(root, 'server'));
  fs.writeFileSync(path.join(root, 'server', 'arty_server.py'), '');
  fs.writeFileSync(path.join(root, 'server', 'requirements-linux.txt'), 'package==2\n');
  fs.writeFileSync(path.join(root, 'server', 'requirements-macos.txt'), 'package==2\n');
  fs.writeFileSync(path.join(root, 'server', 'requirements-windows.txt'), 'package==2\n');
  fs.writeFileSync(path.join(root, '.arty_token'), 'secret-token');
  return { root, venv };
}

function versionIn(venv) {
  return fs.readFileSync(path.join(venv, 'version'), 'utf8');
}

function loadMain({ root, venv }, behaviour) {
  const dialogs = [];
  const logs = [];
  const pipRuns = [];
  const state = { running: null, otherProgramOnPort: false, runningFromOutside: false };
  const spawn = (command, args) => {
    const child = Object.assign(new EventEmitter(), { stdout: new EventEmitter(), stderr: new EventEmitter() });
    if (args.includes('pip')) {
      pipRuns.push(args);
      setImmediate(() => {
        if (behaviour.pip === 'offline') {
          child.stderr.emit('data', 'network is unreachable');
          child.emit('close', 1);
          return;
        }
        fs.writeFileSync(path.join(venv, 'version'), behaviour.installs);
        child.emit('close', 0);
      });
      return child;
    }
    if (behaviour.refusesToStart) throw new Error('spawn failed');
    state.running = child;
    child.kill = (signal) => {
      if (behaviour.ignoresSigterm && signal === 'SIGTERM') return;
      state.running = null;
      setImmediate(() => child.emit('exit', 0));
    };
    return child;
  };
  const serviceAnswers = () => {
    if (state.runningFromOutside) return true;
    return state.running && versionIn(venv) !== BAD;
  };
  const fetch = async (url) => {
    const nonce = new URL(url).searchParams.get('nonce');
    if (state.otherProgramOnPort) return { ok: true, json: async () => ({ proof: 'not-a-proof' }) };
    if (!serviceAnswers()) throw new Error('refused');
    return { ok: true, json: async () => ({ proof: serviceProof.expectedProof('secret-token', nonce) }) };
  };
  const app = {
    isPackaged: false,
    commandLine: { getSwitchValue: () => 'x11' },
    getPath: () => root,
    getVersion: () => '0.0.0',
    requestSingleInstanceLock: () => false,
    quit() {},
    on() {},
    whenReady: () => new Promise(() => {}),
  };
  const dialog = { showErrorBox: (title, message) => dialogs.push({ title, message }) };
  const quickChecks = {
    ...safeUpdate,
    updateWithRollback: (options) => safeUpdate.updateWithRollback({
      ...options, healthTimeoutMs: TEST_HEALTH_TIMEOUT_MS, sleep: (ms) => new Promise((resolve) => setTimeout(resolve, Math.min(ms, 5))),
    }),
  };
  const stubs = {
    electron: new Proxy({ app, ipcMain: { on() {}, handle() {} }, dialog }, { get: (target, name) => target[name] ?? {} }),
    child_process: { spawn },
    './safe-update': quickChecks,
  };
  const context = vm.createContext({
    require: (name) => stubs[name] ?? appRequire(name),
    __dirname: path.join(root, 'app'),
    process: { ...process, platform: 'linux', env: process.env },
    console: { log: (line) => logs.push(line), error: (line) => logs.push(line), info: () => {} },
    Buffer, Date, AbortSignal, URL, Promise, fetch, setTimeout, clearTimeout, setInterval: () => 0, clearInterval() {}, setImmediate,
  });
  vm.runInContext(fs.readFileSync(path.join(appFolder, 'main.js'), 'utf8'), context, { filename: 'main.js' });
  return { update: () => vm.runInContext('updatePythonPackages()', context), dialogs, logs, pipRuns, state };
}

test('a healthy new version is kept, the stamp is written and the service keeps running', async () => {
  const install = makeInstall();
  const main = loadMain(install, { installs: GOOD });
  await main.update();
  assert.equal(versionIn(install.venv), GOOD);
  assert.ok(fs.existsSync(path.join(install.venv, '.arty-requirements')));
  assert.equal(main.dialogs.length, 0);
  assert.ok(main.state.running);
  assert.ok(!fs.existsSync(`${install.venv}.previous`));
});

test('a new version that does not answer is rolled back and not retried on the next start', async () => {
  const install = makeInstall();
  const first = loadMain(install, { installs: BAD });
  await first.update();
  assert.equal(versionIn(install.venv), OLD);
  assert.equal(first.dialogs.length, 1);
  assert.match(first.dialogs[0].message, /went back to the earlier version/);
  assert.ok(!first.state.running);
  const second = loadMain(install, { installs: BAD });
  await second.update();
  assert.equal(second.pipRuns.length, 0);
});

test('a new version that cannot be started is rolled back', async () => {
  const install = makeInstall();
  const main = loadMain(install, { installs: GOOD, refusesToStart: true });
  await main.update();
  assert.equal(versionIn(install.venv), OLD);
  assert.match(main.dialogs[0].message, /did not start/);
});

test('a pip failure with no network is rolled back and tried again on the next start', async () => {
  const install = makeInstall();
  const first = loadMain(install, { pip: 'offline' });
  await first.update();
  assert.equal(versionIn(install.venv), OLD);
  assert.match(first.dialogs[0].message, /network is unreachable/);
  const second = loadMain(install, { installs: GOOD });
  await second.update();
  assert.equal(second.pipRuns.length, 0);
  fs.writeFileSync(path.join(install.root, '.arty-requirements-failed'), JSON.stringify({
    stamp: require('../dependencies').requirementsStamp(path.join(install.root, 'server', 'requirements-linux.txt')), failedAt: 'install', at: Date.now() - safeUpdate.INSTALL_RETRY_AFTER_MS,
  }));
  const third = loadMain(install, { installs: GOOD });
  await third.update();
  assert.equal(third.pipRuns.length, 1);
  assert.equal(versionIn(install.venv), GOOD);
});

test('a service that is already running defers the update instead of marking it good unchecked', async () => {
  const install = makeInstall();
  const main = loadMain(install, { installs: BAD });
  main.state.runningFromOutside = true;
  await main.update();
  assert.equal(main.pipRuns.length, 0);
  assert.equal(versionIn(install.venv), OLD);
  assert.ok(!fs.existsSync(path.join(install.venv, '.arty-requirements')));
  assert.ok(main.logs.some((line) => /waits for the next start: a local service is already running/.test(line)));
});

test('another program on the port is named and does not block later retries', async () => {
  const install = makeInstall();
  const main = loadMain(install, { installs: GOOD });
  main.state.otherProgramOnPort = true;
  await main.update();
  assert.equal(main.pipRuns.length, 0);
  assert.ok(main.logs.some((line) => /another program is using the local service's port/.test(line)));
  assert.ok(!fs.existsSync(path.join(install.root, '.arty-requirements-failed')));
});

test('a service that ignores the polite stop is killed before the folders are swapped', async () => {
  const install = makeInstall();
  const main = loadMain(install, { installs: BAD, ignoresSigterm: true });
  await main.update();
  assert.equal(versionIn(install.venv), OLD);
  assert.ok(!main.state.running);
});

test('a linked .venv is installed in place with a clear log line and no copy', async () => {
  const install = makeInstall();
  const target = `${install.venv}-real`;
  fs.renameSync(install.venv, target);
  fs.symlinkSync(target, install.venv);
  const main = loadMain({ ...install, venv: target }, { installs: GOOD });
  await main.update();
  assert.equal(versionIn(target), GOOD);
  assert.ok(main.logs.some((line) => /is a link/.test(line)));
  assert.ok(!fs.existsSync(`${install.venv}.previous`));
});
