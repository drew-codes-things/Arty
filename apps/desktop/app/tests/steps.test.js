'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const { createWorld, settleAll } = require('./fakedom');
const { webPageUrl } = require('../page-link');

function loadSteps() {
  const context = vm.createContext({ URL });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'renderer', 'steps.js'), 'utf8'), context);
  return context;
}

const plain = (value) => JSON.parse(JSON.stringify(value));
const step = (id, more = {}) => ({ id, kind: 'search', label: 'Searched the web', state: 'done', ms: 2100, ...more });

test('text from the brain loses control and right-to-left characters', () => {
  const steps = loadSteps();
  const [read] = plain(steps.readTimeline({ steps: [step(1, {
    label: 'Read\u202e a\u0007\npage\u2066', detail: 'one\u200f\ttwo', pages: [{ title: '\u202eevil', url: 'https://example.com/a' }],
  })], ms: 5 })).steps;
  assert.equal(read.label, 'Read a page');
  assert.equal(read.detail, 'one two');
  assert.deepEqual(read.pages, [{ title: 'evil', host: 'example.com', url: 'https://example.com/a' }]);
});

test('only http and https pages can be opened', () => {
  const steps = loadSteps();
  const addresses = ['javascript:alert(1)', 'file:///etc/passwd', 'https://name:word@example.com/', 'nonsense', `https://example.com/${'a'.repeat(600)}`];
  for (const url of addresses) {
    const [page] = plain(steps.readTimeline({ steps: [step(1, { pages: [{ title: 'A page', site: 'site.example', url }] })] })).steps[0].pages;
    assert.deepEqual(page, { title: 'A page', host: 'site.example', url: '' }, url);
  }
  assert.equal(webPageUrl('http://example.com'), 'http://example.com/');
  for (const url of ['javascript:alert(1)', 'file:///c:/', 'ftp://example.com', 'https://a:b@example.com', 5, null]) assert.equal(webPageUrl(url), '');
});

test('unknown kinds, repeats, repeats, late news, no ids and thousands of steps do no harm', () => {
  const steps = loadSteps();
  const list = steps.createStepList();
  assert.equal(list.take(step(2, { kind: 'teleport' })), true);
  assert.equal(list.take(step(1)), true);
  for (const broken of [null, 'x', [], {}, { label: 3 }, { label: '\u202e' }]) assert.equal(list.take(broken), false);
  list.take({ label: 'No number', state: 'done' });
  list.take({ label: 'No number', state: 'done' });
  assert.deepEqual(plain(list.all().map((one) => [one.id, one.kind, one.state])), [[1, 'search', 'done'], [2, 'other', 'done'], [null, 'other', 'done']]);
  for (let id = 3; id < 5000; id += 1) list.take(step(id));
  assert.equal(list.all().length, 60);
  assert.equal(steps.readTimeline({ steps: Array.from({ length: 5000 }, (_, id) => step(id)) }).steps.length, 60);
  assert.equal(steps.readTimeline({ steps: 'no' }), null);
});

test('rows say what was found, how long it took and what failed, and the line counts seconds', () => {
  const steps = loadSteps();
  const read = steps.readTimeline({ steps: [step(1, { results: 2 }), step(2, { state: 'failed', ms: 20, results: 0 }),
    step(3, { kind: 'thinking', label: 'Thinking', state: 'running', ms: null })] });
  assert.deepEqual(plain(steps.stepRows(read.steps, false).map((row) => row.note)), ['2 results · 2s', 'Failed · No results', '']);
  assert.deepEqual(plain(steps.stepRows(read.steps, true).map((row) => row.key)), ['step 1', 'step 2', 'live']);
  assert.deepEqual(plain(steps.stepRows(steps.readTimeline({ steps: [step(1, { state: 'waiting', label: 'Waiting for your OK', ms: 0 })] }).steps, false).map((row) => row.note)), ['']);
  assert.equal(steps.workingLabel(read.steps, 9400), 'Thinking... 9s');
  assert.equal(steps.workingLabel([{ kind: 'search', state: 'running', label: 'Searching the web' }], 9400), 'Searching the web');
  assert.equal(steps.thoughtLabel(12300), 'Thought for 12s');
  assert.equal(steps.thoughtLabel(65000), 'Thought for 1m 5s');
});

async function chat({ history = [], events = [], msBetweenEvents = 0 } = {}) {
  const world = createWorld({ routes: {
    'GET /history': () => ({ status: 200, body: { messages: history } }),
    'GET /connection': () => ({ status: 200, body: { configured: true } }),
  } });
  const opened = [];
  world.context.window.arty.openPage = (url) => opened.push(url);
  const fetch = world.context.fetch;
  world.context.fetch = async (url, options) => {
    if (!String(url).endsWith('/chat/stream')) return fetch(url, options);
    const chunks = events.map((event) => new TextEncoder().encode(`${JSON.stringify(event)}\n`));
    const read = async () => {
      world.clock += msBetweenEvents;
      return chunks.length ? { value: chunks.shift(), done: false } : { done: true };
    };
    return { ok: true, body: { getReader: () => ({ read }) } };
  };
  await settleAll(20);
  const log = world.element('log');
  const body = world.document.body;
  const line = () => log.querySelector('.steps-line');
  const sheet = () => body.querySelector('.steps-sheet');
  const send = async (text) => {
    world.run(`sendText(${JSON.stringify(text)})`);
    await settleAll(20);
  };
  return { world, log, body, line, sheet, send, opened };
}

const page = { title: '<img src=x onerror=alert(1)>', url: 'https://sea.example/list' };
const finished = { steps: [step(1, { detail: 'tallest lighthouse', results: 2, pages: [page] })], ms: 12300 };
const reply = [{ type: 'start' }, { type: 'step', step: step(1, { state: 'running', label: 'Searching the web' }) },
  { type: 'chunk', reply: 'The tallest one.' }, { type: 'timeline', timeline: finished }, { type: 'done', reply: 'The tallest one.' }];

test('a reply with steps gets a line above it that opens and closes the Summary', async () => {
  const { world, log, body, line, sheet, send, opened } = await chat({ events: reply });
  await send('find it');
  assert.equal(line().textContent, 'Thought for 12s');
  assert.equal(line().getAttribute('aria-label'), 'Thought for 12s. Show the steps');
  assert.equal(line().tag, 'button');
  assert.ok(log.children.indexOf(line()) < log.children.indexOf(log.querySelector('.msg.arty')));
  await line().click();
  assert.equal(world.element('panel').getAttribute('inert'), '');
  assert.equal(sheet().querySelector('h2').textContent, 'Summary');
  assert.equal(sheet().querySelector('.steps-detail').textContent, 'tallest lighthouse');
  assert.equal(sheet().querySelector('.steps-note').textContent, '2 results · 2s');
  assert.equal(sheet().querySelector('.steps-page-title').textContent, page.title);
  assert.equal(sheet().querySelector('.steps-page-title').html, undefined);
  assert.equal(sheet().querySelector('.steps-page-host').textContent, 'sea.example');
  await sheet().querySelector('.steps-page').click();
  assert.deepEqual(opened, ['https://sea.example/list']);
  const focusedBefore = line().focused ?? 0;
  world.document.press('Escape');
  assert.equal(sheet(), null);
  assert.equal(world.element('panel').getAttribute('inert'), null);
  assert.equal(line().focused, focusedBefore + 1);
  await line().click();
  await sheet().querySelector('.icon-button').click();
  assert.equal(body.children.length, 0);
});

test('without steps the chat is as before', async () => {
  const { log, line, send } = await chat({ events: [{ type: 'start' }, { type: 'chunk', reply: 'Hello.' }, { type: 'done', reply: 'Hello.' }] });
  await send('hi');
  assert.equal(line(), null);
  assert.equal(log.querySelectorAll('.msg').length, 2);
});

test('a stream that breaks off leaves a settled line with the running step failed', async () => {
  const { line, sheet, send } = await chat({ events: reply.slice(0, 2) });
  await send('find it');
  assert.equal(line().textContent, 'Thought for 1s');
  await line().click();
  assert.equal(sheet().querySelector('.steps-row').className, 'steps-row failed');
});

test('the seconds count from the start of the reply, not from when listening began', async () => {
  const listening = [{ type: 'armed' }, { type: 'speech' }, { type: 'transcribing' }, { type: 'transcript', text: 'find it' }];
  const { line, send } = await chat({ events: [...listening, ...reply.slice(0, 2)], msBetweenEvents: 4000 });
  await send('find it');
  assert.equal(line().textContent, 'Thought for 8s');
});

test('each reply keeps its own steps, also after a restart', async () => {
  const history = [
    { role: 'user', content: 'one' }, { role: 'assistant', content: 'First.', time: 1, timeline: finished },
    { role: 'user', content: 'two' }, { role: 'assistant', content: 'Second.', time: 2, timeline: { steps: [step(1, { label: 'Read a page' })], ms: 3000 } },
    { role: 'user', content: 'three' }, { role: 'assistant', content: 'Third.', time: 3 },
  ];
  const { log, sheet } = await chat({ history });
  const lines = log.querySelectorAll('.steps-line');
  assert.deepEqual(lines.map((one) => one.textContent), ['Thought for 12s', 'Thought for 3s']);
  await lines[1].click();
  assert.deepEqual(sheet().querySelectorAll('.steps-label').map((label) => label.textContent), ['Read a page']);
});

test('a page without an address keeps its site name in the Summary', async () => {
  const timeline = { steps: [step(1, { pages: [{ title: 'A page', site: 'site.example' }] })], ms: 2000 };
  const { line, sheet } = await chat({ history: [{ role: 'assistant', content: 'First.', time: 1, timeline }] });
  await line().click();
  assert.equal(sheet().querySelector('.steps-page-host').textContent, 'site.example');
});

test('a question for the user and presentation mode close the Summary', async () => {
  const history = [{ role: 'assistant', content: 'First.', time: 1, timeline: finished }];
  const { world, line, sheet } = await chat({ history });
  await line().click();
  world.run("addQuestion('abc', 'Run it?')");
  assert.equal(sheet(), null);
  await line().click();
  world.run('presentation.set(true)');
  assert.equal(sheet(), null);
  assert.ok(line().classList.contains('past'));
});

const readAgain = (more) => step(1, { kind: 'read', label: 'Read a page', ...more });
const ranAgain = [{ type: 'start' },
  { type: 'step', step: readAgain({ state: 'running', label: 'Reading a page' }) },
  { type: 'step', step: readAgain({}) },
  { type: 'step', step: readAgain({ state: 'running', label: 'Reading a page', count: 2, ms: null }) }];

test('a step that runs again shows as running again and keeps the count the brain sends', () => {
  const steps = loadSteps();
  const list = steps.createStepList();
  ranAgain.slice(1).forEach((event) => assert.equal(list.take(event.step), true));
  assert.deepEqual(plain(list.all().map((one) => [one.state, one.label, one.count])), [['running', 'Reading a page', 2]]);
  assert.equal(steps.workingLabel(list.all(), 9000), 'Reading a page');
});

test('a connection lost while a step runs again leaves it interrupted', async () => {
  const { line, sheet, send } = await chat({ events: ranAgain });
  await send('read it');
  await line().click();
  assert.deepEqual(sheet().querySelectorAll('.steps-row').map((row) => row.className), ['steps-row failed']);
  assert.equal(sheet().querySelector('.steps-label').textContent, 'Reading a page');
});

test('a step in a state the window does not know is never shown as done', () => {
  const steps = loadSteps();
  const list = steps.createStepList();
  for (const state of ['odd', undefined, 'DONE', 3]) assert.equal(list.take(step(1, { state })), false);
  assert.equal(list.all().length, 0);
  list.take(step(1, { state: 'running' }));
  assert.equal(list.take(step(1, { state: 'cancelled' })), false);
  assert.equal(list.all()[0].state, 'running');
});

test('a page on a port that is not the usual one shows the port beside the host', () => {
  const steps = loadSteps();
  const shown = (url) => steps.readTimeline({ steps: [step(1, { pages: [{ title: 'A page', url }] })] }).steps[0].pages[0].host;
  assert.equal(shown('http://192.168.1.1:8080/reboot'), '192.168.1.1:8080');
  assert.equal(shown('https://sea.example:80/list'), 'sea.example:80');
  assert.equal(shown('http://sea.example:443/list'), 'sea.example:443');
  assert.equal(shown('http://sea.example:80/list'), 'sea.example');
  assert.equal(shown('https://sea.example:443/list'), 'sea.example');
});

const UNSEEN_TITLES = ['\u3164', '\u115f\u1160', '\uffa0', '\u2800 \u2800', '\u00ad\u034f', '\u180e', '\u200c\u200d', '\ufe0f', '\u2061\u2064', '\u{e0041}'];

test('a title nobody can see falls back to the usual words', () => {
  const steps = loadSteps();
  for (const unseen of UNSEEN_TITLES) {
    const [read] = plain(steps.readTimeline({ steps: [step(1, { detail: unseen, pages: [{ title: unseen, url: 'https://sea.example/a' }] })] })).steps;
    assert.equal(read.pages[0].title, 'sea.example', escape(unseen));
    assert.equal(read.detail, '', escape(unseen));
    assert.equal(steps.readTimeline({ steps: [step(1, { label: unseen })] }).steps.length, 0, escape(unseen));
    const list = steps.createStepList();
    list.take(step(1, { label: unseen, state: 'running' }));
    assert.equal(steps.workingLabel(list.all(), 3000), 'Thinking... 3s');
  }
  const emoji = '\u{1F468}\u200d\u{1F469} \u2764\ufe0f';
  assert.equal(steps.readTimeline({ steps: [step(1, { label: emoji })] }).steps[0].label, emoji);
});

test('addresses in the steps are hidden while presenting', async () => {
  const addressed = step(1, { label: 'Read 10.0.0.5', detail: '10.0.0.6', pages: [{ title: 'Router 10.0.0.7', url: 'http://192.168.1.1:8080/reboot' }] });
  const { world, line, sheet } = await chat({ history: [{ role: 'assistant', content: 'First.', time: 1, timeline: { steps: [addressed], ms: 2000 } }] });
  world.run('presentation.set(true)');
  await line().click();
  for (const part of ['label', 'detail', 'page-title', 'page-host']) {
    assert.doesNotMatch(sheet().querySelector(`.steps-${part}`).textContent, /\d+\.\d+/, part);
  }
  const running = JSON.stringify({ ...addressed, state: 'running' });
  assert.equal(world.run(`stepsView.start(1000, ${running}).element.textContent`), 'Read the server');
});

test('a question from a linked app closes the Summary', async () => {
  const { world, line, sheet } = await chat({ history: [{ role: 'assistant', content: 'First.', time: 1, timeline: finished }] });
  await line().click();
  world.run("showLinkQuestion({ ask: 'abc', summary: 'Open a file' })");
  assert.equal(sheet(), null);
});

test('a line that arrives after the reply began moves above it when the reply is stopped', async () => {
  const events = [{ type: 'start' }, { type: 'chunk', reply: 'The tallest one.' }, reply[1], { type: 'timeline', timeline: finished },
    { type: 'interrupted', reply: 'The tallest one.' }];
  const { log, line, send } = await chat({ events });
  await send('find it');
  assert.ok(log.children.indexOf(line()) < log.children.indexOf(log.querySelector('.msg.arty')));
});

test('the drawings and the ticking words are hidden from a screen reader', async () => {
  const { line, sheet } = await chat({ history: [{ role: 'assistant', content: 'First.', time: 1, timeline: finished }] });
  await line().click();
  for (const hidden of [line().querySelector('.steps-line-words'), line().querySelector('.steps-chevron'),
    sheet().querySelector('.steps-icon'), sheet().querySelector('.steps-close-icon')]) {
    assert.equal(hidden.getAttribute('aria-hidden'), 'true', hidden.className);
  }
});

test('the focused page keeps the focus when the Summary is drawn again', async () => {
  const { world, log, sheet } = await chat();
  const first = JSON.stringify(step(1, { state: 'running', pages: [page] }));
  world.run(`var shownLine = stepsView.start(1000, ${first}); log.append(shownLine.element);`);
  await log.querySelector('.steps-line').click();
  const before = sheet().querySelector('.steps-page');
  const closer = sheet().querySelector('.icon-button');
  world.document.activeElement = before;
  world.run(`stepsView.take(shownLine, ${JSON.stringify(step(2))})`);
  const after = sheet().querySelector('.steps-page');
  assert.notEqual(after, before);
  assert.equal(after.focused, 1);
  world.document.activeElement = after;
  const closerFocused = closer.focused;
  world.run(`stepsView.take(shownLine, ${JSON.stringify(step(1))})`);
  assert.equal(closer.focused, closerFocused + 1);
});
