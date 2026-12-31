'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { load } = require('./helpers');
const { createWorld, settleAll } = require('./fakedom');

const read = (file) => fs.readFileSync(path.join(__dirname, '..', 'renderer', file), 'utf8');
const ok = (body) => ({ status: 200, body });
const ROUTES = {
  'GET /connection': async () => ok({ configured: true }),
  'GET /models': async () => ok({ models: [{ id: 'Arty', name: 'Arty', model: 'arty' }], current: 'Arty' }),
  'GET /history': async () => ok({ messages: [] }),
  'GET /held': async () => ok({ held: [] }),
  'GET /wait': async () => ok({ busy: false }),
};

function replyMode(initial) {
  const saved = [];
  const shown = [];
  const context = load('replymode.js');
  const mode = context.createReplyMode({ initial, save: (value) => saved.push(value), changed: (value) => shown.push(value) });
  return { mode, saved, shown, context };
}

async function window(storage = {}) {
  const world = createWorld({ routes: ROUTES, storage });
  await settleAll(20);
  return world;
}

async function typed(world, text) {
  world.element('input').value = text;
  world.element('composer').requestSubmit();
  await settleAll();
  return world.calls.filter((call) => call.path === '/chat/stream').at(-1).body;
}

test('a window that never chose starts on Instant, and an unreadable stored value is Instant too', () => {
  for (const initial of [null, undefined, '', 'Thinking', 'true', '__proto__', 'constructor']) {
    const { mode } = replyMode(initial);
    assert.equal(mode.mode, 'instant', String(initial));
    assert.equal(mode.thinking, false);
  }
});

test('choosing Thinking is saved and shown, and only Thinking asks the brain to think', () => {
  const { mode, saved, shown } = replyMode(null);
  mode.set('thinking');
  assert.equal(mode.thinking, true);
  mode.set('instant');
  assert.equal(mode.thinking, false);
  assert.deepEqual(saved, ['thinking', 'instant']);
  assert.deepEqual(shown, ['thinking', 'instant']);
});

test('the two options are labelled Instant and Thinking with a longer description for screen readers', () => {
  const { context } = replyMode(null);
  const modes = JSON.parse(JSON.stringify(vm.runInContext('REPLY_MODES', context)));
  assert.deepEqual(Object.values(modes).map((mode) => mode.label), ['Instant', 'Thinking']);
  for (const mode of Object.values(modes)) assert.ok(mode.description.startsWith(`${mode.label}:`));
});

test('the mic and screen buttons ask with the reply mode', () => {
  const { mode, context } = replyMode('thinking');
  assert.equal(context.listenPath(mode), '/listen/auto?thinking=true');
  assert.equal(context.listenPath(mode, true), '/listen/auto?look=true&thinking=true');
  mode.set('instant');
  assert.equal(context.listenPath(mode), '/listen/auto?thinking=false');
});

test('a typed message goes out as Instant until Thinking is chosen, and the choice is remembered', async () => {
  const storage = {};
  const world = await window(storage);
  assert.equal(world.element('reply-instant').getAttribute('aria-checked'), 'true');
  assert.equal(world.element('reply-thinking').getAttribute('aria-checked'), 'false');
  assert.equal((await typed(world, 'hello')).thinking, false);
  await world.element('reply-thinking').click();
  assert.equal(world.element('reply-thinking').getAttribute('aria-checked'), 'true');
  assert.equal(world.element('reply-thinking').getAttribute('aria-label'), 'Thinking: works it through step by step, a little slower');
  assert.equal(storage.replyMode, 'thinking');
  assert.equal((await typed(world, 'how many weekdays in March?')).thinking, true);
  const reopened = await window(storage);
  assert.equal(reopened.element('reply-thinking').getAttribute('aria-checked'), 'true');
  assert.equal((await typed(reopened, 'and April?')).thinking, true);
});

test('the switch sits in the composer with touch-sized buttons, and its script loads before the app', () => {
  const page = read('index.html');
  const composer = page.slice(page.indexOf('<form id="composer"'), page.indexOf('</form>', page.indexOf('<form id="composer"')));
  assert.match(composer, /role="radiogroup" aria-label="Reply mode"/);
  assert.match(composer, /id="reply-instant"[^>]*role="radio"[^>]*aria-checked="true"[^>]*tabindex="0"[^>]*><span>Instant<\/span>/);
  assert.match(composer, /id="reply-thinking"[^>]*role="radio"[^>]*aria-checked="false"[^>]*tabindex="-1"[^>]*><span>Thinking<\/span>/);
  assert.doesNotMatch(composer, /aria-pressed/);
  assert.ok(page.indexOf('src="replymode.js"') > -1 && page.indexOf('src="replymode.js"') < page.indexOf('src="app.js"'));
  const styles = read('style.css');
  assert.match(styles, /--touch-target: 48px;/);
  assert.match(styles, /\.reply-option \{[^}]*min-width: var\(--touch-target\); min-height: var\(--touch-target\);/);
});

function pressed(world, key) {
  let prevented = false;
  for (const handler of world.element('reply-mode').listeners.keydown || []) handler({ key, preventDefault: () => { prevented = true; } });
  return prevented;
}

const checked = (world) => ['reply-instant', 'reply-thinking'].map((id) => world.element(id).getAttribute('aria-checked'));
const tabStops = (world) => ['reply-instant', 'reply-thinking'].map((id) => world.element(id).tabIndex);

test('the arrow keys move the choice round the radio group and focus the chosen option, like Android', async () => {
  const storage = {};
  const world = await window(storage);
  const focused = [];
  for (const id of ['reply-instant', 'reply-thinking']) world.element(id).focus = () => focused.push(id);
  assert.deepEqual(tabStops(world), [0, -1]);
  assert.equal(pressed(world, 'ArrowRight'), true);
  assert.deepEqual(checked(world), ['false', 'true']);
  assert.deepEqual(tabStops(world), [-1, 0]);
  assert.equal(pressed(world, 'ArrowDown'), true);
  assert.deepEqual(checked(world), ['true', 'false']);
  assert.equal(pressed(world, 'ArrowUp'), true);
  assert.equal(pressed(world, 'Home'), true);
  assert.equal(pressed(world, 'End'), true);
  assert.deepEqual(focused, ['reply-thinking', 'reply-instant', 'reply-thinking', 'reply-instant', 'reply-thinking']);
  assert.equal(storage.replyMode, 'thinking');
  assert.equal(pressed(world, 'x'), false);
  assert.deepEqual(checked(world), ['false', 'true']);
});

test('the next option wraps round, and an unknown key moves nothing', () => {
  const { context } = replyMode(null);
  assert.equal(context.nextReplyMode('instant', 'ArrowRight'), 'thinking');
  assert.equal(context.nextReplyMode('thinking', 'ArrowRight'), 'instant');
  assert.equal(context.nextReplyMode('instant', 'ArrowLeft'), 'thinking');
  assert.equal(context.nextReplyMode('thinking', 'Home'), 'instant');
  assert.equal(context.nextReplyMode('instant', 'End'), 'thinking');
  assert.equal(context.nextReplyMode('nonsense', 'ArrowRight'), 'thinking');
  assert.equal(context.nextReplyMode('instant', 'Enter'), null);
});

test('explaining what was copied is always sent as Instant, and says it is copied text', async () => {
  const world = await window({ replyMode: 'thinking' });
  world.run("explainCopied('TypeError: x is undefined')");
  await settleAll();
  const sent = world.calls.filter((call) => call.path === '/chat/stream').at(-1).body;
  assert.equal(sent.thinking, false);
  assert.equal(sent.copied, true);
});

test('a spoken question about the screen listens with the look flag', async () => {
  const world = await window({ replyMode: 'thinking' });
  world.run('askAboutScreen()');
  await settleAll();
  assert.equal(world.calls.filter((call) => call.path.startsWith('/listen/auto')).at(-1).path, '/listen/auto?look=true&thinking=true');
});

test('a call turn listens as Instant whatever the switch says', async () => {
  const world = await window({ replyMode: 'thinking' });
  world.run('callState.on = true; queueCallTurn()');
  world.timers.at(-1).callback();
  await settleAll();
  assert.equal(world.calls.filter((call) => call.path.startsWith('/listen/auto')).at(-1).path, '/listen/auto?thinking=false');
});

test('a model that cannot think makes Thinking unavailable, keeps the stored choice and sends Instant', () => {
  const saved = [];
  const shown = [];
  const context = load('replymode.js');
  const mode = context.createReplyMode({ initial: 'thinking', save: (value) => saved.push(value), changed: (value, available) => shown.push([value, available]) });
  assert.equal(mode.thinking, true);
  mode.setAvailable(false);
  assert.equal(mode.thinking, false);
  assert.equal(mode.mode, 'thinking');
  assert.deepEqual(shown.at(-1), ['instant', false]);
  mode.set('instant');
  mode.set('thinking');
  assert.deepEqual(saved, []);
  mode.setAvailable(true);
  assert.equal(mode.thinking, true);
  assert.deepEqual(shown.at(-1), ['thinking', true]);
});

test('only a model the brain says cannot think is unavailable for Thinking', () => {
  const { thinkingAvailable } = load('replymode.js');
  const models = [{ id: 'a', can_think: true }, { id: 'b', can_think: false }, { id: 'auto', can_think: null }];
  assert.deepEqual(['a', 'b', 'auto', 'missing'].map((id) => thinkingAvailable(models, id)), [true, false, true, true]);
  assert.equal(thinkingAvailable([], 'a'), true);
});

test('the not-used note shows only when Thinking was asked and the reply says it was not used', () => {
  const { thinkingNotUsed } = load('replymode.js');
  assert.equal(thinkingNotUsed({ thinking_used: false }, true), true);
  assert.equal(thinkingNotUsed({ thinking_used: true }, true), false);
  assert.equal(thinkingNotUsed({ thinking_used: false }, false), false);
  assert.equal(thinkingNotUsed({}, true), false);
  assert.equal(thinkingNotUsed(null, true), false);
});

test('the model list says which model is too small for tools, and leaves the others as they are', async () => {
  const label = 'Chat only: too small for tools';
  const models = [{ id: 'Arty', name: 'Arty', model: 'big' }, { id: 'arty/tiny', name: 'Tiny', model: 'tiny:1b', tier_label: label }];
  const world = createWorld({ routes: { ...ROUTES, 'GET /models': async () => ok({ models, current: 'Arty' }) } });
  await settleAll();
  world.context.listed = models;
  const words = [...world.run('listed.map((model) => modelOption(model, "Arty").textContent)')];
  assert.deepEqual(words, ['ArtyDefaultbig', `Tiny${label}tiny:1b`]);
});
