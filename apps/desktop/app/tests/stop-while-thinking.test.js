'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const ok = (body) => async () => ({ status: 200, body });

async function thinkingWorld() {
  const world = createWorld({ routes: { 'GET /connection': ok({ configured: true }), 'GET /wait': ok({ busy: true, estimate_seconds: 30 }) } });
  world.element('model-menu').hidden = true;
  await settleAll(20);
  world.run("current = { kind: 'chat', engaged: true, replying: false, finished: false }; handle({ type: 'start' }, current);");
  await settleAll();
  return world;
}

const interrupts = (world) => world.calls.filter((call) => call.path === '/interrupt').length;
const state = (world) => world.element('state').textContent;

test('Escape stops a reply that is still being thought about', async () => {
  const world = await thinkingWorld();
  world.document.press('Escape');
  await settleAll();
  assert.equal(interrupts(world), 1);
  assert.equal(state(world), 'Stopping…');
  assert.equal(world.element('wait-note').hidden, true);
});

test('a tap on the orb stops a reply that is still being thought about', async () => {
  const world = await thinkingWorld();
  await world.element('orb').click();
  await settleAll();
  assert.equal(interrupts(world), 1);
});

test('Escape closes an open model list first, gives the focus back and leaves the reply alone', async () => {
  const world = await thinkingWorld();
  world.element('model-menu').hidden = false;
  world.document.press('Escape');
  await settleAll();
  assert.equal(world.element('model-menu').hidden, true);
  assert.equal(world.element('model').focused, 1);
  assert.equal(interrupts(world), 0);
});

test('with nothing going on Escape does nothing', async () => {
  const world = await thinkingWorld();
  world.run('current = null');
  world.document.press('Escape');
  await settleAll();
  assert.equal(interrupts(world), 0);
});

test('choosing a model gives the focus back to the model button', async () => {
  const world = await thinkingWorld();
  world.run("void chooseModel({ id: 'Arty', name: 'Arty' })");
  await settleAll();
  assert.equal(world.element('model').focused, 1);
});
