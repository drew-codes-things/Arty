'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const ok = (body) => ({ status: 200, body });
const DIFF_CARD = {
  id: '0123456789abcdef', call_id: 'call_git1', tool: 'computer_run_command', kind: 'diff', title: 'Changes',
  text: "--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-print('hi')\n+print('hello')", cut: false,
};
const TEST_CARD = { id: '1123456789abcdef', call_id: 'call_tests', tool: 'research__git', kind: 'tests', title: 'Test results',
  text: 'Ran 2 tests in 0.004s\n\nFAILED (failures=1)', summary: 'Ran 2 tests in 0.004s FAILED (failures=1)', cut: false };
const FILES_CARD = { id: '2123456789abcdef', call_id: 'call_ls', tool: 'computer_list_files', kind: 'files', title: 'Files',
  text: 'M app.py\n?? notes.txt', items: ['M app.py', '?? notes.txt'], cut: false };
const PROPOSED_CARD = { id: '3123456789abcdef', call_id: 'call_restart', tool: 'homelab__restart_guest', kind: 'proposed',
  title: 'Waiting for your OK', text: 'restart guest 104\n\nvmid: 104', reason: 'restart guest 104', cut: false };

async function started() {
  const world = createWorld({
    routes: {
      'GET /connection': async () => ok({ configured: true }),
      'GET /models': async () => ok({ models: [], current: 'Arty' }),
      'GET /history': async () => ok({ messages: [] }),
      'GET /health': async () => ok({ brain: 'http://homelab-host:8081/v1' }),
      'GET /held': async () => ok({ held: [] }),
      'GET /wait': async () => ok({ busy: false }),
      'POST /interrupt': async () => ok({ ok: true, withdrawn: 0 }),
    },
  });
  await settleAll(20);
  return world;
}

function newStream() {
  return { kind: 'chat', engaged: true, replying: false, reply: null, finished: false, controller: { abort() {} } };
}

const cardsIn = (world) => world.element('log').querySelectorAll('.result-card');

test('a spoken reply shows its tool result as a readable card tied to the call', async () => {
  const world = await started();
  const stream = newStream();
  world.context.handle({ type: 'start', id: 1, transcript: 'what changed in my project?' }, stream);
  world.context.handle({ type: 'result_card', card: DIFF_CARD }, stream);
  world.context.handle({ type: 'chunk', index: 0, reply: 'Two lines changed.', speech: 'Two lines changed.', audio: null, quoted: false }, stream);
  const [card] = cardsIn(world);
  assert.ok(card.classList.contains('diff'));
  assert.equal(card.getAttribute('data-call-id'), 'call_git1');
  assert.match(card.textContent, /Changes/);
  const lines = card.querySelectorAll('span');
  assert.ok(lines.some((line) => line.classList.contains('diff-added') && line.textContent.startsWith("+print('hello')")));
  assert.ok(lines.some((line) => line.classList.contains('diff-removed') && line.textContent.startsWith("-print('hi')")));
});

test('the card stays on screen after the speech is interrupted', async () => {
  const world = await started();
  const stream = newStream();
  world.context.handle({ type: 'start', id: 1, transcript: 'what changed?' }, stream);
  world.context.handle({ type: 'result_card', card: DIFF_CARD }, stream);
  world.context.handle({ type: 'chunk', index: 0, reply: 'Two lines changed.', speech: 'Two lines changed.', audio: null, quoted: false }, stream);
  await world.context.stopSpeaking();
  world.context.handle({ type: 'interrupted', chunks: 0, reply: '', rate_text: '' }, stream);
  await settleAll();
  assert.equal(cardsIn(world).length, 1);
  assert.match(cardsIn(world)[0].textContent, /print\('hello'\)/);
});

test('the same card sent twice is shown once', async () => {
  const world = await started();
  const stream = newStream();
  world.context.handle({ type: 'result_card', card: DIFF_CARD }, stream);
  world.context.handle({ type: 'result_card', card: DIFF_CARD }, stream);
  assert.equal(cardsIn(world).length, 1);
});

test('test results lead with their summary, file lists are a list and a proposed change says nothing was done yet', async () => {
  const world = await started();
  const stream = newStream();
  for (const card of [TEST_CARD, FILES_CARD, PROPOSED_CARD]) world.context.handle({ type: 'result_card', card }, stream);
  const [tests, files, proposed] = cardsIn(world);
  assert.equal(tests.querySelector('.result-summary').textContent, TEST_CARD.summary);
  assert.ok(tests.querySelector('.result-summary').classList.contains('failed'));
  assert.deepEqual(files.querySelectorAll('li').map((item) => item.textContent), FILES_CARD.items);
  assert.match(proposed.textContent, /restart guest 104/);
  assert.match(proposed.querySelector('.result-note').textContent, /Nothing has been done yet/);
  assert.equal(proposed.querySelectorAll('button').length, 0);
});

test('a card that is not well formed is not shown', async () => {
  const world = await started();
  const stream = newStream();
  for (const card of [null, { ...DIFF_CARD, id: '' }, { ...DIFF_CARD, kind: 'script' }, { ...DIFF_CARD, text: 7 }]) {
    world.context.handle({ type: 'result_card', card }, stream);
  }
  assert.equal(cardsIn(world).length, 0);
});

test('card text is set as text, never as markup', async () => {
  const world = await started();
  const stream = newStream();
  world.context.handle({ type: 'result_card', card: { ...DIFF_CARD, id: '4123456789abcdef', text: '<img src=x onerror=alert(1)>' } }, stream);
  const [card] = cardsIn(world);
  assert.equal(card.querySelectorAll('img').length, 0);
  assert.match(card.textContent, /<img src=x onerror=alert\(1\)>/);
});

test('a turn with many results keeps the newest 24 on screen and says how many more', async () => {
  const world = await started();
  const stream = newStream();
  world.context.handle({ type: 'start', id: 1, transcript: 'run every check' }, stream);
  for (let number = 0; number < 30; number += 1) {
    world.context.handle({ type: 'result_card', card: { ...DIFF_CARD, id: `card-${number}`, call_id: `call_${number}` } }, stream);
  }
  const cards = cardsIn(world);
  assert.equal(cards.length, 24);
  assert.equal(cards[0].getAttribute('data-call-id'), 'call_6');
  assert.equal(cards.at(-1).getAttribute('data-call-id'), 'call_29');
  const more = world.element('log').querySelectorAll('.result-more');
  assert.equal(more.length, 1);
  assert.equal(more[0].textContent, '6 more results not shown');
  world.context.handle({ type: 'start', id: 2, transcript: 'and again' }, stream);
  world.context.handle({ type: 'result_card', card: { ...DIFF_CARD, id: 'next-turn', call_id: 'call_next' } }, stream);
  assert.equal(cardsIn(world).length, 25);
  assert.equal(world.element('log').querySelectorAll('.result-more').length, 1);
});
