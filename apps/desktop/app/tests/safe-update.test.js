'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const safeUpdate = require('../safe-update');

const { updateWithRollback, recoverInterruptedUpdate, shouldRetry, pathsFor, KEPT, ROLLED_BACK, NOT_STARTED, ROLLBACK_PENDING, UNPROTECTED } = safeUpdate;

const OLD = 'old-version';
const NEW = 'new-version';
const HEALTH_TIMEOUT_MS = 3000;
const MAX_CRASH_POINT = 40;
const tempFolders = [];

test.after(() => {
  for (const folder of tempFolders) fs.rmSync(folder, { recursive: true, force: true });
});

function makeLive() {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'arty-safe-update-'));
  tempFolders.push(base);
  const live = path.join(base, 'venv');
  fs.mkdirSync(path.join(live, 'lib'), { recursive: true });
  fs.writeFileSync(path.join(live, 'version'), OLD);
  fs.writeFileSync(path.join(live, 'lib', 'module.py'), OLD);
  fs.symlinkSync('lib/module.py', path.join(live, 'link'));
  return { base, live };
}

function readVersion(live) {
  return fs.readFileSync(path.join(live, 'version'), 'utf8');
}

function installNew(live) {
  return async () => {
    fs.writeFileSync(path.join(live, 'version'), NEW);
    fs.writeFileSync(path.join(live, 'lib', 'module.py'), NEW);
  };
}

function fakeClock() {
  const clock = { time: 0 };
  clock.now = () => clock.time;
  clock.sleep = async (ms) => { clock.time += ms; };
  return clock;
}

function harness(live, overrides = {}) {
  const clock = fakeClock();
  const calls = { start: 0, stop: 0, logs: [] };
  const options = {
    live,
    install: installNew(live),
    start: async () => { calls.start += 1; },
    stop: async () => { calls.stop += 1; },
    healthy: async () => true,
    healthTimeoutMs: HEALTH_TIMEOUT_MS,
    log: (line) => calls.logs.push(line),
    sleep: clock.sleep,
    now: clock.now,
    ...overrides,
  };
  return { options, calls };
}

function crashingFs(method, crashAt) {
  let count = 0;
  const wrapped = { ...fs };
  wrapped[method] = (...args) => {
    count += 1;
    if (count === crashAt) throw Object.assign(new Error(`crash in ${method} #${crashAt}`), { code: 'ECRASH' });
    return fs[method](...args);
  };
  return wrapped;
}

function assertWhole(live, allowed) {
  const version = readVersion(live);
  assert.ok(allowed.includes(version), `live version was ${version}`);
  assert.equal(fs.readFileSync(path.join(live, 'lib', 'module.py'), 'utf8'), version);
  assert.equal(fs.readlinkSync(path.join(live, 'link')), 'lib/module.py');
}

test('a healthy new version is kept and the old copy is removed', async () => {
  const { live } = makeLive();
  const { options, calls } = harness(live);
  const result = await updateWithRollback(options);
  assert.equal(result.status, KEPT);
  assert.equal(readVersion(live), NEW);
  assert.ok(!fs.existsSync(pathsFor(live).previous));
  assert.ok(!fs.existsSync(pathsFor(live).marker));
  assert.equal(calls.start, 1);
  assert.equal(calls.stop, 0);
  assert.ok(calls.logs.some((line) => line.includes('healthy and kept')));
});

test('a new version that fails to install is rolled back', async () => {
  const { live } = makeLive();
  const { options } = harness(live, {
    install: async () => { fs.writeFileSync(path.join(live, 'version'), 'broken'); throw new Error('pip said no'); },
  });
  const result = await updateWithRollback(options);
  assert.equal(result.status, ROLLED_BACK);
  assert.match(result.message, /pip said no/);
  assertWhole(live, [OLD]);
  assert.ok(!fs.existsSync(pathsFor(live).failed));
  assert.ok(!fs.existsSync(pathsFor(live).marker));
});

test('a new version that fails to start is rolled back and stopped', async () => {
  const { live } = makeLive();
  const { options, calls } = harness(live, { start: async () => { throw new Error('exit code 1'); } });
  const result = await updateWithRollback(options);
  assert.equal(result.status, ROLLED_BACK);
  assert.match(result.message, /did not start: exit code 1/);
  assertWhole(live, [OLD]);
  assert.equal(calls.stop, 1);
  assert.ok(calls.logs.some((line) => line.includes('went back to the earlier version')));
});

test('a new version that starts but never answers is rolled back after the timeout', async () => {
  const { live } = makeLive();
  const { options, calls } = harness(live, { healthy: async () => false });
  const result = await updateWithRollback(options);
  assert.equal(result.status, ROLLED_BACK);
  assert.match(result.message, /did not answer within 3 seconds/);
  assertWhole(live, [OLD]);
  assert.equal(calls.stop, 1);
});

test('a new version that answers late but inside the timeout is kept', async () => {
  const { live } = makeLive();
  let asked = 0;
  const { options } = harness(live, { healthy: async () => { asked += 1; return asked >= 3; } });
  const result = await updateWithRollback(options);
  assert.equal(result.status, KEPT);
  assert.equal(readVersion(live), NEW);
});

test('a crash at any file step during a failing update still leaves the old version after recovery', async () => {
  for (let crashAt = 1; crashAt <= MAX_CRASH_POINT; crashAt += 1) {
    for (const method of ['renameSync', 'writeFileSync', 'rmSync']) {
      const { live } = makeLive();
      const { options } = harness(live, { healthy: async () => false, fs: crashingFs(method, crashAt) });
      const result = await updateWithRollback(options).catch(() => ({ status: ROLLBACK_PENDING }));
      assert.ok([ROLLED_BACK, ROLLBACK_PENDING, NOT_STARTED].includes(result.status), `${method} ${crashAt}: ${result.status}`);
      const recovery = recoverInterruptedUpdate({ live });
      assert.notEqual(recovery.status, ROLLBACK_PENDING, `${method} ${crashAt}`);
      assertWhole(live, [OLD]);
      assert.ok(!fs.existsSync(pathsFor(live).marker), `${method} ${crashAt}`);
    }
  }
});

test('a crash at any file step during a healthy update leaves one whole version after recovery', async () => {
  for (let crashAt = 1; crashAt <= MAX_CRASH_POINT; crashAt += 1) {
    for (const method of ['renameSync', 'writeFileSync', 'rmSync']) {
      const { live } = makeLive();
      const { options } = harness(live, { fs: crashingFs(method, crashAt) });
      await updateWithRollback(options).catch(() => {});
      recoverInterruptedUpdate({ live });
      assertWhole(live, [OLD, NEW]);
    }
  }
});

test('an update killed halfway through installing is rolled back by the next start', () => {
  const { live } = makeLive();
  const paths = pathsFor(live);
  fs.cpSync(live, paths.previous, { recursive: true, verbatimSymlinks: true });
  fs.writeFileSync(paths.marker, JSON.stringify({ state: 'updating' }));
  fs.writeFileSync(path.join(live, 'version'), 'half-written');
  fs.rmSync(path.join(live, 'lib'), { recursive: true });
  const logs = [];
  const recovery = recoverInterruptedUpdate({ live, log: (line) => logs.push(line) });
  assert.equal(recovery.status, ROLLED_BACK);
  assertWhole(live, [OLD]);
  assert.ok(logs.some((line) => line.includes('interrupted')));
});

test('a rollback that was itself interrupted is finished by the next start', () => {
  const { live } = makeLive();
  const paths = pathsFor(live);
  fs.cpSync(live, paths.previous, { recursive: true, verbatimSymlinks: true });
  fs.renameSync(live, paths.failed);
  fs.writeFileSync(paths.marker, JSON.stringify({ state: 'rolling-back' }));
  const recovery = recoverInterruptedUpdate({ live });
  assert.equal(recovery.status, ROLLED_BACK);
  assertWhole(live, [OLD]);
  assert.ok(!fs.existsSync(paths.failed));
});

test('with nothing interrupted, recovery changes nothing', () => {
  const { live } = makeLive();
  assert.deepEqual(recoverInterruptedUpdate({ live }), { status: KEPT, recovered: false });
  assertWhole(live, [OLD]);
});

test('a full disk while keeping the old copy gives a clear error and leaves the old version alone', async () => {
  const { live } = makeLive();
  const full = { ...fs, cpSync: () => { throw Object.assign(new Error('no space left on device'), { code: 'ENOSPC' }); } };
  const { options, calls } = harness(live, { fs: full, install: async () => { throw new Error('install must not run'); } });
  const result = await updateWithRollback(options);
  assert.equal(result.status, NOT_STARTED);
  assert.match(result.message, /not enough free disk space/);
  assert.match(result.message, /current version is unchanged/);
  assertWhole(live, [OLD]);
  assert.equal(calls.start, 0);
  assert.ok(!fs.existsSync(pathsFor(live).previousBuild));
  assert.ok(calls.logs.length > 0);
});

test('a permission error while keeping the old copy gives a clear error and leaves the old version alone', async () => {
  const { live } = makeLive();
  const denied = { ...fs, cpSync: () => { throw Object.assign(new Error('permission denied'), { code: 'EACCES' }); } };
  const { options } = harness(live, { fs: denied });
  const result = await updateWithRollback(options);
  assert.equal(result.status, NOT_STARTED);
  assert.match(result.message, /not allowed to keep a copy/);
  assertWhole(live, [OLD]);
});

test('a rollback that cannot finish says so, keeps the marker and finishes on the next start', async () => {
  const { live } = makeLive();
  const paths = pathsFor(live);
  let renames = 0;
  const blocked = { ...fs, renameSync: (from, to) => {
    renames += 1;
    if (from === paths.previous) throw Object.assign(new Error('busy'), { code: 'EBUSY' });
    return fs.renameSync(from, to);
  } };
  const { options } = harness(live, { fs: blocked, healthy: async () => false });
  const result = await updateWithRollback(options);
  assert.equal(result.status, ROLLBACK_PENDING);
  assert.match(result.message, /try again the next time Arty starts/);
  assert.ok(fs.existsSync(paths.marker));
  assert.ok(renames > 0);
  recoverInterruptedUpdate({ live });
  assertWhole(live, [OLD]);
});

test('a linked live folder is refused with a clear message and nothing is copied', async () => {
  const { base, live } = makeLive();
  const link = path.join(base, 'linked');
  fs.symlinkSync(live, link);
  const { options, calls } = harness(link, { install: async () => { throw new Error('install must not run'); } });
  const result = await updateWithRollback(options);
  assert.equal(result.status, UNPROTECTED);
  assert.match(result.message, /is a link/);
  assert.equal(calls.start, 0);
  assert.ok(!fs.existsSync(pathsFor(link).previous));
});

test('a rollback whose restored files do not match is not reported as going back', async () => {
  const { live } = makeLive();
  const paths = pathsFor(live);
  const { options } = harness(live, {
    install: async () => {
      fs.writeFileSync(path.join(paths.previous, 'version'), 'a-much-longer-version-text');
      throw new Error('pip said no');
    },
  });
  const result = await updateWithRollback(options);
  assert.equal(result.status, ROLLBACK_PENDING);
  assert.doesNotMatch(result.message, /went back to the earlier version\./);
  assert.ok(fs.existsSync(paths.marker));
  assert.ok(fs.existsSync(paths.failed));
});

test('a rolling-back marker with no earlier copy never deletes the only copy', () => {
  const { live } = makeLive();
  const paths = pathsFor(live);
  fs.renameSync(live, paths.failed);
  fs.writeFileSync(paths.marker, JSON.stringify({ state: 'rolling-back' }));
  recoverInterruptedUpdate({ live });
  assertWhole(live, [OLD]);
  assert.ok(!fs.existsSync(paths.failed));
});

test('a restoring marker with no earlier copy and the only copy set aside brings it back', () => {
  const { live } = makeLive();
  const paths = pathsFor(live);
  fs.renameSync(live, paths.failed);
  fs.writeFileSync(paths.marker, JSON.stringify({ state: 'restoring' }));
  recoverInterruptedUpdate({ live });
  assertWhole(live, [OLD]);
});

test('a new version that cannot be stopped is not swapped under a running process', async () => {
  const { live } = makeLive();
  const { options } = harness(live, { healthy: async () => false, stop: async () => { throw new Error('still running'); } });
  const result = await updateWithRollback(options);
  assert.equal(result.status, ROLLBACK_PENDING);
  assert.equal(result.failedAt, 'stop');
  assert.equal(readVersion(live), NEW);
  assert.ok(fs.existsSync(pathsFor(live).marker));
  recoverInterruptedUpdate({ live });
  assertWhole(live, [OLD]);
});

test('the failure kind is reported so only a failed health check blocks retries', async () => {
  const install = harness(makeLive().live, { install: async () => { throw new Error('offline'); } });
  assert.equal((await updateWithRollback(install.options)).failedAt, 'install');
  const health = harness(makeLive().live, { healthy: async () => false });
  assert.equal((await updateWithRollback(health.options)).failedAt, 'health');
  const start = harness(makeLive().live, { start: async () => { throw new Error('exit 1'); } });
  assert.equal((await updateWithRollback(start.options)).failedAt, 'start');
});

test('a pip failure is retried after the backoff, a failed health check only for new requirements', () => {
  const now = 10_000_000;
  const stamp = 'abc';
  assert.equal(shouldRetry({ record: null, stamp, now }), true);
  assert.equal(shouldRetry({ record: { stamp: 'old', failedAt: 'health', at: now }, stamp, now }), true);
  assert.equal(shouldRetry({ record: { stamp, failedAt: 'health', at: 0 }, stamp, now }), false);
  assert.equal(shouldRetry({ record: { stamp, failedAt: 'start', at: 0 }, stamp, now }), false);
  assert.equal(shouldRetry({ record: { stamp, failedAt: 'install', at: now - 1000 }, stamp, now }), false);
  assert.equal(shouldRetry({ record: { stamp, failedAt: 'install', at: now - safeUpdate.INSTALL_RETRY_AFTER_MS }, stamp, now }), true);
});
