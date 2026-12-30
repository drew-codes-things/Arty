'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const ok = (body) => async () => ({ status: 200, body });
const BUSY = { type: 'busy', audio: 'BUSY' };
const chunk = (text) => ({ type: 'chunk', index: 0, reply: text, text, speech: text, audio: text, quoted: false });

const startReply = (world) => world.run("current = { kind: 'chat', engaged: true, replying: false, finished: false }; handle({ type: 'start' }, current);");

async function replyingWorld() {
  const world = createWorld({ routes: { 'GET /connection': ok({ configured: true }) } });
  const played = [];
  world.context.Audio = class {
    constructor(source) { this.sound = source.split(',')[1]; this.duration = 4; this.currentTime = 2; this.heard = {}; played.push(this); }
    addEventListener(type, handler) { this.heard[type] = handler; }
    async play() {}
    pause() { this.isPaused = true; }
  };
  await settleAll(20);
  startReply(world);
  return { world, played, sounds: () => played.map((player) => player.sound), hear: (event) => world.run(`handle(${JSON.stringify(event)}, current)`) };
}

const lastStop = (world) => world.calls.filter((call) => call.path === '/interrupt').at(-1).body;

test('a busy line is spoken, stands nowhere in the chat and leaves Arty thinking', async () => {
  const { world, played, sounds, hear } = await replyingWorld();
  const before = world.element('log').textContent;
  hear(BUSY);
  assert.deepEqual(sounds(), ['BUSY']);
  assert.equal(world.element('log').textContent, before);
  played[0].heard.ended();
  assert.equal(world.element('orb').dataset.state, 'thinking');
});

test('the end of a busy line leaves a question to the person on screen', async () => {
  const { world, played, hear } = await replyingWorld();
  hear(BUSY);
  hear({ type: 'confirm', id: 'a', text: 'Open Files?' });
  played[0].heard.ended();
  assert.equal(world.element('orb').dataset.state, 'asking');
});

test('a busy line that has not been spoken yet is dropped when the answer begins', async () => {
  const { played, sounds, hear } = await replyingWorld();
  hear(BUSY);
  hear({ ...BUSY, audio: 'BUSY2' });
  hear(chunk('Two meetings.'));
  played[0].heard.ended();
  assert.deepEqual(sounds(), ['BUSY', 'Two meetings.']);
});

test('a busy line that arrives after the answer began is not spoken', async () => {
  const { played, sounds, hear } = await replyingWorld();
  hear(chunk('Let me check your calendar.'));
  hear(BUSY);
  played[0].heard.ended();
  assert.deepEqual(sounds(), ['Let me check your calendar.']);
});

test('a busy line is not spoken once the call was hung up', async () => {
  const { world, sounds, hear } = await replyingWorld();
  world.run('current.hungUp = true');
  hear(BUSY);
  assert.deepEqual(sounds(), []);
});

test('a busy line that arrives after Stop is not spoken', async () => {
  const { world, sounds, hear } = await replyingWorld();
  await world.context.stopSpeaking();
  hear(BUSY);
  assert.deepEqual(sounds(), []);
  assert.equal(world.element('state').textContent, 'Stopping…');
});

test('a busy line does not count as a part of the answer that was heard', async () => {
  const { world, played, hear } = await replyingWorld();
  hear(BUSY);
  await world.context.stopSpeaking();
  assert.deepEqual(lastStop(world), { chunks: 0, share: 0 });
  startReply(world);
  hear(BUSY);
  played.at(-1).heard.ended();
  hear(chunk('Two meetings.'));
  await world.context.stopSpeaking();
  assert.deepEqual(lastStop(world), { chunks: 0, share: 0.5 });
});

test('sound that arrives after Stop is thrown away, and its words stay', async () => {
  const { world, played, sounds, hear } = await replyingWorld();
  hear(chunk('One.'));
  const stopping = world.context.stopSpeaking();
  hear(chunk('Two.'));
  hear({ ...BUSY, audio: 'LATE' });
  await stopping;
  hear(chunk('Three.'));
  assert.deepEqual(sounds(), ['One.']);
  assert.equal(played[0].isPaused, true);
  assert.match(world.element('log').textContent, /One\.Two\.Three\./);
  startReply(world);
  hear(chunk('Next.'));
  assert.deepEqual(sounds(), ['One.', 'Next.']);
});

test('the next answer in the same call is spoken again after Stop', async () => {
  const { world, sounds, hear } = await replyingWorld();
  hear(chunk('One.'));
  await world.context.stopSpeaking();
  hear({ type: 'start' });
  hear(chunk('Two.'));
  assert.deepEqual(sounds(), ['One.', 'Two.']);
});
