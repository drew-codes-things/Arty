'use strict';

const crypto = require('crypto');
const nodeFs = require('fs');
const path = require('path');

const PREVIOUS_SUFFIX = '.previous';
const PREVIOUS_BUILD_SUFFIX = '.previous.building';
const FAILED_SUFFIX = '.failed';
const MARKER_SUFFIX = '.update-state';
const MARKER_BUILD_SUFFIX = '.update-state.tmp';
const HEALTH_POLL_MS = 500;
const DEFAULT_HEALTH_TIMEOUT_MS = 120000;
const INSTALL_RETRY_AFTER_MS = 60 * 60 * 1000;

const STATE_UPDATING = 'updating';
const STATE_ROLLING_BACK = 'rolling-back';
const STATE_RESTORING = 'restoring';
const STATE_CLEANING = 'cleaning';

const KEPT = 'kept';
const ROLLED_BACK = 'rolled-back';
const NOT_STARTED = 'not-started';
const ROLLBACK_PENDING = 'rollback-pending';
const UNPROTECTED = 'unprotected';

const FAILED_INSTALL = 'install';
const FAILED_START = 'start';
const FAILED_HEALTH = 'health';
const FAILED_STOP = 'stop';

function pathsFor(live) {
  return {
    live,
    previous: live + PREVIOUS_SUFFIX,
    previousBuild: live + PREVIOUS_BUILD_SUFFIX,
    failed: live + FAILED_SUFFIX,
    marker: live + MARKER_SUFFIX,
    markerBuild: live + MARKER_BUILD_SUFFIX,
  };
}

function describeError(error) {
  const code = error && error.code ? ` (${error.code})` : '';
  return `${error && error.message ? error.message : String(error)}${code}`;
}

function explainFileError(error, action) {
  if (error && (error.code === 'ENOSPC' || error.code === 'EDQUOT')) return `there is not enough free disk space to ${action}`;
  if (error && (error.code === 'EACCES' || error.code === 'EPERM' || error.code === 'EROFS')) return `Arty is not allowed to ${action}`;
  return `could not ${action}: ${describeError(error)}`;
}

function removeQuietly(fs, target) {
  fs.rmSync(target, { recursive: true, force: true });
}

function discardLeftover(fs, target) {
  try {
    removeQuietly(fs, target);
  } catch (error) {
    return error;
  }
  return null;
}

function listEntries(fs, root, relative = '') {
  const found = [];
  for (const entry of fs.readdirSync(path.join(root, relative), { withFileTypes: true })) {
    const child = path.join(relative, entry.name);
    if (entry.isDirectory()) {
      found.push(`d ${child}`, ...listEntries(fs, root, child));
    } else if (entry.isSymbolicLink()) {
      found.push(`l ${child} ${fs.readlinkSync(path.join(root, child))}`);
    } else {
      found.push(`f ${child} ${fs.statSync(path.join(root, child)).size}`);
    }
  }
  return found;
}

function fingerprintOf(fs, root) {
  const lines = listEntries(fs, root).sort();
  return crypto.createHash('sha256').update(lines.join('\n')).digest('hex');
}

function isLink(fs, target) {
  try {
    return fs.lstatSync(target).isSymbolicLink();
  } catch (error) {
    if (error && error.code === 'ENOENT') return false;
    throw error;
  }
}

function writeMarker(fs, paths, state, fingerprint) {
  fs.writeFileSync(paths.markerBuild, JSON.stringify({ state, fingerprint }));
  fs.renameSync(paths.markerBuild, paths.marker);
}

function readMarker(fs, paths) {
  try {
    const parsed = JSON.parse(fs.readFileSync(paths.marker, 'utf8'));
    return { state: typeof parsed.state === 'string' ? parsed.state : STATE_ROLLING_BACK, fingerprint: parsed.fingerprint || null };
  } catch (error) {
    if (error && error.code === 'ENOENT') return null;
    return { state: STATE_ROLLING_BACK, fingerprint: null };
  }
}

function verifyRestored(fs, paths, fingerprint) {
  if (!fs.existsSync(paths.live)) throw new Error('the earlier version is missing after going back');
  if (fingerprint && fingerprintOf(fs, paths.live) !== fingerprint) throw new Error('the files after going back do not match the earlier version');
}

function runRollback(fs, paths, fromState, fingerprint) {
  let state = fromState === STATE_UPDATING ? STATE_ROLLING_BACK : fromState;
  if (state === STATE_ROLLING_BACK) {
    writeMarker(fs, paths, STATE_ROLLING_BACK, fingerprint);
    removeQuietly(fs, paths.failed);
    if (fs.existsSync(paths.live)) fs.renameSync(paths.live, paths.failed);
    writeMarker(fs, paths, STATE_RESTORING, fingerprint);
    state = STATE_RESTORING;
  }
  if (state === STATE_RESTORING) {
    if (fs.existsSync(paths.previous)) {
      fs.renameSync(paths.previous, paths.live);
    } else if (!fs.existsSync(paths.live) && fs.existsSync(paths.failed)) {
      fs.renameSync(paths.failed, paths.live);
    }
    verifyRestored(fs, paths, fingerprint);
    writeMarker(fs, paths, STATE_CLEANING, fingerprint);
  } else {
    verifyRestored(fs, paths, fingerprint);
  }
  removeQuietly(fs, paths.failed);
  removeQuietly(fs, paths.marker);
}

function recoverInterruptedUpdate({ live, fs = nodeFs, log = () => {} }) {
  const paths = pathsFor(live);
  removeQuietly(fs, paths.previousBuild);
  removeQuietly(fs, paths.markerBuild);
  const marker = readMarker(fs, paths);
  if (!marker) return { status: KEPT, recovered: false };
  const { state, fingerprint } = marker;
  if (!fs.existsSync(paths.previous) && state !== STATE_CLEANING) {
    if (!fs.existsSync(paths.live) && fs.existsSync(paths.failed)) fs.renameSync(paths.failed, paths.live);
    if (fs.existsSync(paths.live)) removeQuietly(fs, paths.failed);
    removeQuietly(fs, paths.marker);
    log(`update: a half-finished update left no earlier copy of ${live}; keeping what is there`);
    return { status: KEPT, recovered: false };
  }
  log(`update: a previous update was interrupted (${state}); going back to the earlier version of ${live}`);
  try {
    runRollback(fs, paths, state, fingerprint);
  } catch (error) {
    const message = `Arty could not finish going back to the earlier version: ${explainFileError(error, 'restore the earlier version')}`;
    log(`update: ${message}`);
    return { status: ROLLBACK_PENDING, recovered: false, message };
  }
  return { status: ROLLED_BACK, recovered: true, message: 'Arty finished going back to the earlier version after an interrupted update.' };
}

function copyPrevious(fs, paths) {
  removeQuietly(fs, paths.previousBuild);
  try {
    fs.cpSync(paths.live, paths.previousBuild, { recursive: true, verbatimSymlinks: true, preserveTimestamps: true });
    removeQuietly(fs, paths.previous);
    fs.renameSync(paths.previousBuild, paths.previous);
  } catch (error) {
    discardLeftover(fs, paths.previousBuild);
    throw error;
  }
}

async function waitUntilHealthy({ healthy, timeoutMs, sleep, now }) {
  const deadline = now() + timeoutMs;
  for (;;) {
    if (await healthy()) return true;
    if (now() >= deadline) return false;
    await sleep(HEALTH_POLL_MS);
  }
}

async function stopQuietly(stop) {
  try {
    await stop();
    return true;
  } catch {
    return false;
  }
}

async function attemptNewVersion({ install, start, stop, healthy, healthTimeoutMs, sleep, now }) {
  try {
    await install();
  } catch (error) {
    return { ok: false, failedAt: FAILED_INSTALL, reason: `the new version did not install: ${describeError(error)}` };
  }
  try {
    await start();
  } catch (error) {
    const stopped = await stopQuietly(stop);
    return { ok: false, failedAt: stopped ? FAILED_START : FAILED_STOP, reason: `the new version did not start: ${describeError(error)}` };
  }
  const answered = await waitUntilHealthy({ healthy, timeoutMs: healthTimeoutMs, sleep, now });
  if (answered) return { ok: true };
  const stopped = await stopQuietly(stop);
  return { ok: false, failedAt: stopped ? FAILED_HEALTH : FAILED_STOP, reason: `the new version started but did not answer within ${Math.round(healthTimeoutMs / 1000)} seconds` };
}

function shouldRetry({ record, stamp, now }) {
  if (!record || record.stamp !== stamp) return true;
  if (record.failedAt === FAILED_INSTALL) return now - record.at >= INSTALL_RETRY_AFTER_MS;
  return false;
}

function keepNewVersion(fs, paths, live, log) {
  removeQuietly(fs, paths.marker);
  discardLeftover(fs, paths.previous);
  log(`update: the new version of ${live} is healthy and kept`);
  return { status: KEPT, message: 'Arty updated and the new version is running.' };
}

async function updateWithRollback({
  live, install, start, stop, healthy,
  healthTimeoutMs = DEFAULT_HEALTH_TIMEOUT_MS, fs = nodeFs, log = () => {},
  sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms)), now = Date.now,
}) {
  const paths = pathsFor(live);
  if (isLink(fs, live)) {
    const message = `${live} is a link, so Arty cannot keep an earlier copy of it. It will install in place without a way back.`;
    log(`update: ${message}`);
    return { status: UNPROTECTED, message };
  }
  const recovery = recoverInterruptedUpdate({ live, fs, log });
  if (recovery.status === ROLLBACK_PENDING) return { status: NOT_STARTED, message: recovery.message };
  let fingerprint;
  try {
    fingerprint = fingerprintOf(fs, live);
    copyPrevious(fs, paths);
    writeMarker(fs, paths, STATE_UPDATING, fingerprint);
  } catch (error) {
    const message = `Arty did not update: ${explainFileError(error, 'keep a copy of the current version')}. The current version is unchanged.`;
    log(`update: ${message}`);
    return { status: NOT_STARTED, message };
  }
  const outcome = await attemptNewVersion({ install, start, stop, healthy, healthTimeoutMs, sleep, now });
  if (outcome.ok) return keepNewVersion(fs, paths, live, log);
  if (outcome.failedAt === FAILED_STOP) {
    const message = `Arty's update failed (${outcome.reason}) and the new version could not be stopped, so Arty will go back to the earlier version the next time it starts.`;
    log(`update: ${message}`);
    return { status: ROLLBACK_PENDING, failedAt: outcome.failedAt, message };
  }
  try {
    runRollback(fs, paths, STATE_UPDATING, fingerprint);
  } catch (error) {
    const message = `Arty's update failed (${outcome.reason}) and going back also failed: ${explainFileError(error, 'restore the earlier version')}. It will try again the next time Arty starts.`;
    log(`update: ${message}`);
    return { status: ROLLBACK_PENDING, failedAt: outcome.failedAt, message };
  }
  const message = `Arty's update failed (${outcome.reason}), so it went back to the earlier version.`;
  log(`update: ${message}`);
  return { status: ROLLED_BACK, failedAt: outcome.failedAt, message };
}

module.exports = {
  updateWithRollback, recoverInterruptedUpdate, shouldRetry, pathsFor,
  KEPT, ROLLED_BACK, NOT_STARTED, ROLLBACK_PENDING, UNPROTECTED, FAILED_INSTALL, FAILED_START, FAILED_HEALTH, FAILED_STOP,
  DEFAULT_HEALTH_TIMEOUT_MS, INSTALL_RETRY_AFTER_MS,
};
