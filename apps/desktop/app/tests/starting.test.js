'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createWorld, settleAll } = require('./fakedom');

const ok = (body) => async () => ({ status: 200, body });
const SERVICE_WAIT_ATTEMPTS = 60;

async function letTheRetriesRun(world, times) {
  for (let count = 0; count < times; count += 1) {
    for (const timer of world.timers.splice(0)) if (!timer.cleared) timer.callback();
    await settleAll(4);
  }
}

test('the window says it is starting until the local service answers', async () => {
  let up = false;
  const answer = async () => { if (!up) throw new Error('refused'); return { status: 200, body: { configured: true } }; };
  const world = createWorld({ routes: { 'GET /connection': answer, 'GET /health': answer } });
  await settleAll();
  assert.equal(world.element('state').textContent, 'Starting…');
  up = true;
  await letTheRetriesRun(world, 2);
  assert.equal(world.element('state').textContent, 'Ready');
});

test('the page does not say Ready before its script has run', () => {
  const page = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'index.html'), 'utf8');
  assert.match(page, /<div id="state" class="state">Starting…<\/div>/);
});

test('a service that never answers is told in the window, and its return too', async () => {
  let up = false;
  const down = () => { if (!up) throw new Error('refused'); };
  const world = createWorld({ routes: { 'GET /connection': async () => down(), 'GET /history': async () => { down(); return { status: 200, body: { messages: [] } }; },
    'GET /health': async () => { down(); return { status: 200, body: { brain: 'http://brain.example/v1' } }; } } });
  await letTheRetriesRun(world, SERVICE_WAIT_ATTEMPTS + 1);
  assert.match(world.element('log').textContent, /Can’t reach the local Arty service/);
  assert.notEqual(world.element('state').textContent, 'Ready');
  up = true;
  await world.run('refreshHealth()');
  assert.equal(world.element('state').textContent, 'Ready');
});

test('a voice that keeps failing is told once in a reply, and again in the next one', async () => {
  const world = createWorld({ routes: { 'GET /connection': ok({ configured: true }) } });
  await settleAll(20);
  const errors = () => world.element('log').querySelectorAll('.error').length;
  world.run("this.stream = { kind: 'chat' }; for (const reply of ['One.', 'Two.', 'Three.']) handle({ type: 'chunk', reply, error: 'No voice.' }, stream);");
  assert.equal(errors(), 1);
  world.run("handle({ type: 'chunk', reply: 'Four.', error: 'No voice.' }, { kind: 'chat' });");
  assert.equal(errors(), 2);
});

test('what Arty is doing is announced once, without the seconds that count up', async () => {
  const page = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'index.html'), 'utf8');
  assert.match(page, /<div id="state-said"[^>]*role="status"><\/div>/);
  const world = createWorld({ routes: { 'GET /connection': ok({ configured: true }) } });
  await settleAll(20);
  const ticks = [];
  world.context.setInterval = (tick) => { ticks.push(tick); return ticks.length; };
  assert.equal(world.element('state-said').textContent, 'Ready');
  world.run("setState('thinking', 'Thinking…')");
  ticks.forEach((tick) => tick());
  assert.equal(world.element('state').textContent, 'Thinking… 0s');
  assert.equal(world.element('state-said').textContent, 'Thinking…');
  world.run("handle({ type: 'cancelled', message: 'Didn’t catch that.' }, { kind: 'listen' })");
  assert.equal(world.element('state-said').textContent, 'Didn’t catch that.');
});

test('a status that is set again unchanged is not announced again', async () => {
  const world = createWorld({ routes: { 'GET /connection': ok({ configured: true }) } });
  await settleAll(20);
  const said = world.element('state-said');
  const announced = [];
  let words = said.textContent;
  Object.defineProperty(said, 'textContent', { get: () => words, set(value) { words = value; announced.push(value); } });
  world.run("setState('thinking', 'Working…'); setState('thinking', 'Working…'); showStateLabel('Working…'); setState('idle', 'Ready')");
  assert.deepEqual(announced, ['Working…', 'Ready']);
});
