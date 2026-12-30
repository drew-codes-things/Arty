'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const NOW = 1790000000;
const READY = { id: 3, title: 'Your check-in is ready', due: NOW - 5, phase: 'ready', way: 'message', until: NOW + 1800, asks_to_go_on: false };
const CALL = { ...READY, way: 'call' };
const PAST_DUE = { ...READY, title: 'A check-in is past due', phase: 'past_due', until: null };
const ASKS = { ...PAST_DUE, title: 'Shall I go on checking in?', asks_to_go_on: true };
const LISTED = { id: 3, about: 'how my day was', own: [], way: 'call', wait_minutes: 30, when: 'every day at 20:00', paused: false, once_a_week_for_now: false, next: NOW + 9000, waiting: null };
const OPENING = 'Hello. How was your day?';
const RINGS = { checkInRings: 'true' };

const answer = (body, status = 200) => async () => ({ status, body });
const labels = (world, id) => world.element(id).querySelectorAll('button').map((button) => button.textContent);
const press = async (world, id, label) => {
  await world.element(id).querySelectorAll('button').find((button) => button.textContent === label).click();
  await settleAll();
};
const posts = (world, end) => world.calls.filter((call) => call.method === 'POST' && call.path.endsWith(end)).map((call) => call.body);
const isRinging = (world) => !world.element('check-in-ring').hidden;
const soundOf = (world) => world.sounds.filter((sound) => sound.loop && sound.playing).length;

async function openWindow({ waiting = [], routes = {}, storage = {}, hidden = false } = {}) {
  const world = createWorld({ storage, hidden, routes: {
    'GET /connection': answer({ configured: true }), 'GET /own-pc': () => new Promise(() => {}), 'GET /wake/listen': () => new Promise(() => {}),
    'POST /check-ins/3/start': answer({ opening: OPENING, audio: '' }), ...routes,
  } });
  world.waiting = waiting;
  world.sounds = [];
  world.shown = 0;
  world.routes['GET /check-ins/waiting'] = async () => ({ status: 200, body: { waiting: world.waiting } });
  world.context.Audio = class {
    constructor(src) { Object.assign(this, { src, playing: false, listeners: {} }); world.sounds.push(this); }
    addEventListener(type, handler) { this.listeners[type] = handler; }
    async play() { this.playing = true; }
    pause() { this.playing = false; }
  };
  world.context.window.arty.show = () => { world.shown += 1; };
  world.context.Date.now = () => world.nowMs;
  world.nowMs = NOW * 1000;
  world.element('check-in-ring').hidden = true;
  await settleAll(12);
  return world;
}

const refresh = async (world) => {
  world.run('void checkIns.refresh()');
  await settleAll();
};

test('a waiting check-in is started with one tap, in a new conversation with Arty\'s words', async () => {
  const world = await openWindow({ waiting: [READY] });
  assert.match(world.element('check-in-bar').textContent, /Your check-in is ready/);
  assert.deepEqual(labels(world, 'check-in-bar'), ['Start', 'Skip']);
  world.run("add('you', 'an older question')");
  world.waiting = [];
  await press(world, 'check-in-bar', 'Start');
  assert.deepEqual(posts(world, '/check-ins/3/start'), [{ due: READY.due, by: 'chat' }]);
  assert.equal(world.element('log').textContent, OPENING);
  assert.equal(world.element('check-in-bar').hidden, true);
  assert.equal(world.run('callState.on'), false);
});

test('one tap skips it', async () => {
  const world = await openWindow({ waiting: [PAST_DUE] });
  world.waiting = [];
  await press(world, 'check-in-bar', 'Skip');
  assert.deepEqual(posts(world, '/check-ins/3/skip'), [{ due: PAST_DUE.due }]);
  assert.equal(world.element('check-in-bar').hidden, true);
});

test('a check-in that asks whether to go on can be kept, paused or deleted', async () => {
  const world = await openWindow({ waiting: [ASKS] });
  assert.deepEqual(labels(world, 'check-in-bar'), ['Start', 'Skip', 'Go on', 'Pause', 'Delete']);
  await press(world, 'check-in-bar', 'Go on');
  assert.equal(posts(world, '/check-ins/3/go-on').length, 1);
});

test('a start that comes too late says so and leaves the conversation alone', async () => {
  const world = await openWindow({ waiting: [READY], routes: { 'POST /check-ins/3/start': answer({ error: { message: 'that check-in was already started' } }, 409) } });
  world.run("add('you', 'an older question')");
  await press(world, 'check-in-bar', 'Start');
  assert.match(world.element('toast').textContent, /already started/);
  assert.match(world.element('log').textContent, /an older question/);
});

test('nothing is started while Arty is still answering', async () => {
  const world = await openWindow({ waiting: [READY] });
  world.run("current = { kind: 'chat', engaged: true, controller: new AbortController() }");
  await press(world, 'check-in-bar', 'Start');
  assert.equal(posts(world, '/check-ins/3/start').length, 0);
  assert.match(world.element('toast').textContent, /still answering/);
});

test('a check-in by call does not ring until the person allowed it', async () => {
  const world = await openWindow({ waiting: [CALL] });
  assert.equal(isRinging(world), false);
  assert.equal(soundOf(world), 0);
  assert.deepEqual(posts(world, '/check-ins/app')[0], { calls: false, in_call: false });
  assert.deepEqual(labels(world, 'check-in-bar'), ['Start', 'Skip']);
});

test('an allowed ring rings, and answering it is a call that begins with Arty\'s words', async () => {
  const world = await openWindow({ waiting: [CALL], storage: { ...RINGS }, hidden: true,
    routes: { 'POST /check-ins/3/start': answer({ opening: OPENING, audio: 'c291bmQ=' }) } });
  assert.deepEqual(posts(world, '/check-ins/app')[0], { calls: true, in_call: false });
  assert.equal(isRinging(world), true);
  assert.equal(soundOf(world), 1);
  assert.equal(world.shown, 1);
  world.waiting = [];
  await world.element('check-in-answer').click();
  await settleAll();
  assert.deepEqual(posts(world, '/check-ins/3/start'), [{ due: CALL.due, by: 'call' }]);
  assert.equal(isRinging(world), false);
  assert.equal(soundOf(world), 0);
  assert.equal(world.run('callState.on'), true);
  assert.equal(world.sounds.at(-1).src, 'data:audio/wav;base64,c291bmQ=');
  assert.deepEqual(posts(world, '/check-ins/app').at(-1), { calls: true, in_call: true });
  await world.element('call-end').click();
  await settleAll();
  assert.deepEqual(posts(world, '/check-ins/app').at(-1), { calls: true, in_call: false });
});

test('a declined ring stops and does not count as missed', async () => {
  const world = await openWindow({ waiting: [CALL], storage: { ...RINGS } });
  await world.element('check-in-decline').click();
  await settleAll();
  assert.deepEqual(posts(world, '/check-ins/3/declined'), [{ due: CALL.due }]);
  assert.equal(posts(world, '/missed').length, 0);
  assert.equal(isRinging(world), false);
  await refresh(world);
  assert.equal(isRinging(world), false, 'the same one never rings twice');
});

test('a ring nobody answers ends at its time and is told as missed', async () => {
  const world = await openWindow({ waiting: [CALL], storage: { ...RINGS } });
  const quiet = world.timers.find((timer) => timer.ms === 60000 && !timer.cleared && /quiet/i.test(String(timer.callback)));
  quiet.callback();
  assert.equal(soundOf(world), 0);
  assert.equal(isRinging(world), true);
  const end = world.timers.find((timer) => timer.ms === 1800 * 1000 && !timer.cleared);
  world.nowMs = CALL.until * 1000;
  end.callback();
  await settleAll();
  assert.deepEqual(posts(world, '/check-ins/3/missed'), [{ due: CALL.due }]);
  assert.equal(isRinging(world), false);
});

test('a ring stops when the check-in was answered elsewhere', async () => {
  const world = await openWindow({ waiting: [CALL], storage: { ...RINGS } });
  world.waiting = [];
  await refresh(world);
  assert.equal(isRinging(world), false);
  assert.equal(soundOf(world), 0);
  assert.equal(posts(world, '/missed').length, 0);
});

test('nothing rings and nothing shows while presenting', async () => {
  const world = await openWindow({ waiting: [CALL], storage: { ...RINGS, presenting: 'true' } });
  assert.equal(isRinging(world), false);
  assert.equal(world.element('check-in-bar').hidden, true);
  assert.equal(world.element('check-in-bar').textContent, '');
  assert.deepEqual(posts(world, '/check-ins/app')[0], { calls: false, in_call: false });
});

test('a ring stops at once when a presentation begins', async () => {
  const world = await openWindow({ waiting: [CALL], storage: { ...RINGS } });
  assert.equal(isRinging(world), true);
  world.run('presentation.set(true)');
  await settleAll();
  assert.equal(isRinging(world), false);
  assert.equal(soundOf(world), 0);
  assert.equal(posts(world, '/missed').length + posts(world, '/declined').length, 0);
  assert.deepEqual(posts(world, '/check-ins/app').at(-1), { calls: false, in_call: false });
});

test('nothing rings during a call, while Arty answers, or for one that is past due', async () => {
  const world = await openWindow({ storage: { ...RINGS } });
  world.run('callState.on = true');
  world.waiting = [CALL];
  await refresh(world);
  assert.equal(isRinging(world), false);
  world.run("callState.on = false; current = { kind: 'chat', engaged: true, controller: new AbortController() }");
  await refresh(world);
  assert.equal(isRinging(world), false);
  world.run('current = null');
  world.waiting = [{ ...CALL, phase: 'past_due', until: null }];
  await refresh(world);
  assert.equal(isRinging(world), false);
  world.waiting = [CALL];
  await refresh(world);
  assert.equal(isRinging(world), true);
});

test('an announced check-in is looked up and never read out', async () => {
  let given = 0;
  const note = { id: 5, kind: 'arty', update_kind: 'check_in', check_in: 3, summary: READY.title, body: 'Open it to talk.', actions: ['start', 'skip'] };
  const events = async () => {
    given += 1;
    if (given === 1) return { status: 200, body: { notifications: [], last: 4 } };
    if (given === 2) return { status: 200, body: { notifications: [note], last: 5 } };
    return new Promise(() => {});
  };
  const world = await openWindow({ routes: { 'GET /history': answer({ messages: [] }) } });
  world.waiting = [READY];
  world.routes['GET /events'] = events;
  world.run('lastNotification = null; void watchNotifications()');
  await settleAll(16);
  assert.match(world.element('check-in-bar').textContent, /Your check-in is ready/);
  assert.equal(posts(world, '/say').length, 0);
});

test('the page shows the check-ins and switches them', async () => {
  const world = await openWindow({ routes: { 'GET /check-ins': answer({ check_ins: [LISTED, { ...LISTED, id: 4, about: '', way: 'message', paused: true, next: null }], most: 8 }) } });
  world.run('void showCheckIns()');
  await settleAll();
  const page = world.element('arty-page-body');
  assert.match(page.textContent, /how my day was/);
  assert.match(page.textContent, /every day at 20:00/);
  assert.match(page.textContent, /How you are/);
  await press(world, 'arty-page-body', 'Pause');
  assert.equal(posts(world, '/check-ins/3/pause').length, 1);
  await press(world, 'arty-page-body', 'Resume');
  assert.equal(posts(world, '/check-ins/4/resume').length, 1);
  await press(world, 'arty-page-body', 'Start now');
  assert.deepEqual(posts(world, '/check-ins/3/start'), [{ by: 'chat' }]);
  assert.equal(world.element('arty-page').hidden, true);
});

test('the switch on the page is what lets Arty ring, and Arty is told at once', async () => {
  const storage = {};
  const world = await openWindow({ storage, routes: { 'GET /check-ins': answer({ check_ins: [LISTED], most: 8 }) } });
  world.run('void showCheckIns()');
  await settleAll();
  const box = world.element('arty-page-body').querySelector('input');
  assert.equal(box.checked, false);
  box.checked = true;
  for (const handler of box.listeners.change) handler({ target: box });
  await settleAll();
  assert.equal(storage.checkInRings, 'true');
  assert.deepEqual(posts(world, '/check-ins/app').at(-1), { calls: true, in_call: false });
});

test('Arty is told every hour, and more often during a call', async () => {
  const world = await openWindow({ storage: { ...RINGS } });
  const next = (ms) => world.timers.filter((timer) => timer.ms === ms && !timer.cleared).at(-1);
  const before = posts(world, '/check-ins/app').length;
  next(60 * 60 * 1000).callback();
  await settleAll();
  assert.equal(posts(world, '/check-ins/app').length, before + 1);
  world.run('callState.on = true; checkIns.changed()');
  await settleAll();
  assert.ok(next(4 * 60 * 1000));
});

test('an update about a check-in has the same buttons while it waits', async () => {
  const update = { id: 9, kind: 'check_in', title: READY.title, message: '', created: NOW, task_id: null, check_in: 3, actions: ['start', 'skip'] };
  const world = await openWindow({ waiting: [READY], routes: { 'GET /updates': answer({ updates: [update, { ...update, id: 10, check_in: 8 }], waiting: [] }) } });
  world.run('void showUpdates()');
  await settleAll();
  assert.deepEqual(labels(world, 'update-list'), ['Start', 'Skip']);
});
