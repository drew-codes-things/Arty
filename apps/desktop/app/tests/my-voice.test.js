'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createWorld, settleAll } = require('./fakedom');

const page = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'index.html'), 'utf8');
const ROUTE = '/listen/my-voice';
const TAUGHT = { available: true, taught: 1_800_000_000, on: false, kept: true, note: '', folder: '/made/up/voice-id' };
const NO_MODEL = { ...TAUGHT, available: false, taught: 0, kept: false, note: 'There is no sound model.' };

const answer = (body, status = 200) => async () => ({ status, body });

async function openedWith(routes) {
  const world = createWorld({ routes });
  await settleAll();
  world.run('showWakeWords()');
  await settleAll();
  return world;
}

const disabled = (world) => ['only', 'teach', 'forget'].map((name) => world.element(`my-voice-${name}`).disabled);

test('the window has the switch, off and locked until the state is known, and says a voice is no proof', () => {
  assert.match(page, /<input id="my-voice-only" type="checkbox" disabled>/);
  assert.match(page, /A voice is never proof/);
  assert.match(page, /voice parts in starfire Desktop don't check voices yet/);
});

test('a taught voice can be switched on, taught again and forgotten', async () => {
  const world = await openedWith({ [`GET ${ROUTE}`]: answer(TAUGHT) });
  assert.deepEqual(disabled(world), [false, false, false]);
  assert.equal(world.element('my-voice-only').checked, false);
  assert.match(world.element('my-voice-status').textContent, /check is off/);
});

test('without a sound model nothing can be pressed and the folder is named', async () => {
  const world = await openedWith({ [`GET ${ROUTE}`]: answer(NO_MODEL) });
  assert.deepEqual(disabled(world), [true, true, true]);
  assert.equal(world.element('my-voice-status').textContent, 'There is no sound model. Its files go in /made/up/voice-id.');
});

test('a check that is on can be switched off also when its sound model is gone', async () => {
  const world = await openedWith({ [`GET ${ROUTE}`]: answer({ ...NO_MODEL, on: true, kept: true }) });
  assert.deepEqual(disabled(world), [false, true, false]);
});

for (const [name, does, wish] of [
  ['switching on', (world) => { world.element('my-voice-only').checked = true; world.element('my-voice-only').listeners.change[0](); }, 'on'],
  ['forgetting', (world) => world.element('my-voice-forget').listeners.click[0](), 'forget'],
]) {
  test(`${name} sends the wish and shows the new state`, async () => {
    const world = await openedWith({ [`GET ${ROUTE}`]: answer(TAUGHT), [`POST ${ROUTE}`]: answer({ ...TAUGHT, note: 'Made up.' }) });
    does(world);
    await settleAll();
    const sent = world.calls.filter((call) => call.method === 'POST' && call.path === ROUTE);
    assert.equal(JSON.stringify(sent.map((call) => call.body)), JSON.stringify([{ wish }]));
    assert.equal(world.element('my-voice-status').textContent, 'Made up.');
  });
}

test('a switch that could not be saved goes back and says so', async () => {
  const world = await openedWith({ [`GET ${ROUTE}`]: answer(TAUGHT), [`POST ${ROUTE}`]: answer({}, 500) });
  world.element('my-voice-only').checked = true;
  world.run("syncMyVoice('on')");
  await settleAll();
  assert.equal(world.element('my-voice-only').checked, false);
  assert.match(world.element('my-voice-status').textContent, /500/);
});

test('a lesson shows each sentence and ends with what became of it', async () => {
  const world = await openedWith({ [`GET ${ROUTE}`]: answer(TAUGHT) });
  world.run("run = async (kind) => { current = { kind, lessonNote: 'Arty knows it.' }; showLesson({ sentence: 'Made up.', number: 2, of: 5, note: 'Too short.' }); }");
  const lesson = world.run('teachMyVoice()');
  assert.equal(world.element('my-voice-teach').textContent, 'Stop teaching');
  assert.equal(world.element('my-voice-sentence').textContent, 'Read this out loud (2 of 5): Made up.');
  assert.equal(world.element('my-voice-status').textContent, 'Too short.');
  await lesson;
  assert.equal(world.element('my-voice-teach').textContent, 'Teach my voice');
  assert.equal(world.element('my-voice-sentence').hidden, true);
  assert.equal(world.element('my-voice-status').textContent, 'Arty knows it.');
});
