'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createWorld, settleAll } = require('./fakedom');

const APP = path.join(__dirname, '..');
const VIEW = { enabled: true, minutes: 10, can_look: true, goes_online: false };
const read = (...parts) => fs.readFileSync(path.join(APP, ...parts), 'utf8');

async function openWindow({ view = VIEW, routes = {} } = {}) {
  const world = createWorld({ routes: {
    'GET /connection': async () => ({ status: 200, body: { configured: true } }), 'GET /own-pc': () => new Promise(() => {}),
    'GET /live-camera': async () => ({ status: 200, body: view }), 'POST /live-camera': async () => ({ status: 201, body: { session: 's1', seconds_left: 600 } }), ...routes,
  } });
  const track = { isLit: true, addEventListener() {}, getSettings: () => ({ deviceId: 'one' }), stop() { this.isLit = false; } };
  const stream = { getTracks: () => [track], getVideoTracks: () => [track] };
  const wanted = [];
  world.run('liveCamera').devices = { getUserMedia: async (asked) => { wanted.push(asked); return stream; }, enumerateDevices: async () => [] };
  const { createElement } = world.document;
  world.document.createElement = (tag) => Object.assign(createElement(tag), tag === 'video' ? { play: async () => {} } : {});
  await settleAll();
  return { world, track, wanted };
}

const press = async (world, label) => {
  const found = world.document.body.querySelectorAll('button').find((button) => button.textContent === label);
  void found.click();
  await settleAll();
};

async function watching(options) {
  const made = await openWindow(options);
  void made.world.element('live').click();
  await settleAll();
  await press(made.world, 'Yes, start watching');
  return made;
}

test('Live shows only when it is switched on', async () => {
  assert.equal((await openWindow()).world.element('live').hidden, false);
  assert.equal((await openWindow({ view: { ...VIEW, enabled: false } })).world.element('live').hidden, true);
  assert.match(read('renderer', 'index.html'), /<button id="live"[^>]* hidden>/);
});

test('the window asks in words for a computer, then watches with a sign', async () => {
  const { world, wanted } = await openWindow();
  void world.element('live').click();
  await settleAll();
  assert.match(world.document.body.textContent, /Let Arty watch through this computer's camera\?/);
  assert.equal(wanted.length, 0);
  await press(world, 'Yes, start watching');
  assert.equal(wanted[0].audio, false);
  assert.deepEqual(world.calls.find((call) => call.method === 'POST' && call.path === '/live-camera').body, { agreed: true, chat_id: 'here', via: 'desktop' });
  assert.match(world.document.body.textContent, /Arty is watching10:00 left/);
});

const CANT_SEE = "This model can't see, so the live camera doesn't work with it.";
const MODELS = [{ id: 'Arty', name: 'Arty', group: 'arty' }, { id: 'solo/side', name: 'Side', group: 'choose', can_watch: false }];

function choosable() {
  let current = 'Arty';
  return { 'GET /models': async () => ({ status: 200, body: { models: MODELS, current } }), 'POST /model': async (body) => { current = body?.id ?? 'solo/side'; return { status: 200, body: {} }; } };
}

test('with a model that cannot see Live is greyed out and one sentence says why', async () => {
  const { world } = await openWindow({ routes: choosable() });
  assert.equal(Boolean(world.element('live').disabled), false);
  assert.equal(world.element('live-note').hidden, true);
  await world.run("chooseModel({ id: 'solo/side', name: 'Side' })");
  await settleAll();
  assert.equal(world.element('live').disabled, true);
  assert.equal(world.element('live-note').hidden, false);
  assert.equal(world.element('live-note').textContent, CANT_SEE);
});

test('a press on Live that ends after such a model was chosen leaves the button grey', async () => {
  const { world } = await openWindow({ routes: choosable() });
  void world.element('live').click();
  await settleAll();
  await world.run("chooseModel({ id: 'solo/side', name: 'Side' })");
  await settleAll();
  assert.equal(world.element('live').disabled, true);
});

test('a server that answers after such a model was chosen shows the sentence at once', async () => {
  const { world } = await openWindow({ routes: choosable() });
  await world.run("chooseModel({ id: 'solo/side', name: 'Side' })");
  await settleAll();
  world.element('live-note').hidden = true;
  await world.run('offerLiveCamera()');
  assert.equal(world.element('live-note').hidden, false);
});

test('without a Live button there is no sentence about it', async () => {
  const { world } = await openWindow({ view: { ...VIEW, enabled: false }, routes: choosable() });
  await world.run("chooseModel({ id: 'solo/side', name: 'Side' })");
  await settleAll();
  assert.equal(world.element('live-note').hidden, true);
  assert.match(read('renderer', 'index.html'), /<p id="live-note"[^>]* role="status" aria-live="polite" hidden>/);
});

test('choosing such a model ends a running camera with the sentence', async () => {
  const { world, track } = await watching({ routes: choosable() });
  await world.run("chooseModel({ id: 'solo/side', name: 'Side' })");
  await settleAll();
  assert.equal(track.isLit, false);
  assert.equal(world.calls.filter((call) => call.path === '/live-camera/stop').length, 1);
  assert.equal(world.element('toast').textContent, CANT_SEE);
});

test('Stop, a new conversation, the end of a call and a hidden window turn the camera off', async () => {
  for (const leave of [(world) => press(world, 'Stop'), (world) => world.run('clearConversation()'),
    (world) => world.run('callState.on = true; void hangUp()'), (world) => { world.document.visibilityState = 'hidden'; world.document.fire('visibilitychange'); }]) {
    const { world, track } = await watching();
    assert.equal(track.isLit, true);
    await leave(world);
    assert.equal(track.isLit, false);
    assert.equal(world.document.body.children.length, 0);
    await settleAll();
    assert.equal(world.calls.filter((call) => call.path === '/live-camera/stop').length, 1);
  }
});

test('Clear and a check-in stop the camera before the conversation changes', async () => {
  for (const [leave, change] of [[(world) => world.element('forget').click(), '/reset'],
    [(world) => world.run("startCheckIn({ id: 1 }, 'chat')"), '/check-ins/1/start']]) {
    let isStopped;
    const lit = [];
    const { world, track } = await watching({ routes: {
      'POST /live-camera/stop': () => new Promise((resolve) => { isStopped = () => resolve({ status: 200, body: { stopped: true } }); }),
      [`POST ${change}`]: async () => { lit.push(track.isLit); return { status: 200, body: { opening: 'Hello.', audio: '' } }; },
    } });
    const leaving = leave(world);
    await settleAll();
    assert.equal(track.isLit, false, change);
    assert.deepEqual(lit, [], change);
    isStopped();
    await leaving;
    await settleAll();
    assert.deepEqual(lit, [false], change);
  }
});

test('a locked or sleeping computer turns it off', () => {
  assert.match(read('main.js'), /LEAVING_THE_COMPUTER = \['lock-screen', 'suspend'\]/);
  assert.match(read('main.js'), /powerMonitor\.on\(leaving, \(\) => win\?\.webContents\.send\('screen-locked'\)\)/);
  assert.match(read('preload.js'), /onScreenLocked: \(callback\) => ipcRenderer\.on\('screen-locked'/);
  assert.match(read('renderer', 'app.js'), /window\.arty\?\.onScreenLocked\(\(\) => liveCamera\.stop\(\)\);/);
});

test('the sign lies above everything else in the window', () => {
  const styles = read('renderer', 'style.css');
  const highest = Math.max(...[...styles.matchAll(/z-index: (\d+)/g)].map(([, height]) => Number(height)));
  assert.match(styles, new RegExp(`\\.live-sign \\{ position: fixed;[^}]*z-index: ${highest};`));
  assert.equal(styles.split(`z-index: ${highest};`).length, 2);
});
