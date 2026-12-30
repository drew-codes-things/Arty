'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createWorld, settleAll } = require('./fakedom');
const { load } = require('./helpers');

const CARD = { id: 'cards-4', kind: 'cards', what: '3 cards on Rivers', state: 'Added', can_undo: true, created: 1000, seconds_left: null };
const HELD = { id: 'held-ab', kind: 'send', what: 'Email to Robin', state: 'Waiting', can_undo: true, created: 1000, seconds_left: 7.2 };

const answer = (body, status = 200) => async () => ({ status, body });
const named = (root, name) => root.querySelectorAll('button').find((button) => !button.hidden && (button.getAttribute('aria-label') ?? button.textContent) === name);

async function worldWith(routes) {
  const world = createWorld({ routes });
  await settleAll();
  return world;
}

async function openView(world, view) {
  world.run(`showView('${view}')`);
  await settleAll();
}

test('one tap undoes a thing, says what happened and loads the list again', async () => {
  let items = [CARD, { ...CARD, id: 'cards-1', what: 'Old card', state: 'Taken back', can_undo: false }];
  const world = await worldWith({
    'GET /undo': async () => ({ status: 200, body: { items } }),
    'POST /undo/cards-4': async () => { items = []; return { status: 200, body: { undone: true, message: 'Took back 3 cards on Rivers.' } }; },
  });
  await openView(world, 'undo');
  const list = world.element('undo-list');
  assert.equal(named(list, 'Undo: Old card'), undefined);
  await named(list, 'Undo: 3 cards on Rivers').click();
  await settleAll();
  assert.equal(world.element('undo-status').textContent, 'Took back 3 cards on Rivers.');
  assert.ok(world.element('undo-status').focused);
  assert.match(list.textContent, /Nothing to undo/);
});

test('a refused undo, an older server and a dead service each say why', async () => {
  const world = await worldWith({ 'GET /undo': answer({ items: [CARD] }), 'POST /undo/cards-4': answer({ error: { message: 'Too late for that one.' } }, 409) });
  await openView(world, 'undo');
  await named(world.element('undo-list'), 'Undo: 3 cards on Rivers').click();
  await settleAll();
  assert.equal(world.element('undo-status').textContent, 'Too late for that one.');
  world.routes['GET /undo'] = answer({ error: { message: 'not found' } }, 404);
  await openView(world, 'undo');
  assert.match(world.element('undo-status').textContent, /Update Arty's server first/);
  world.routes['GET /undo'] = async () => { throw new Error('down'); };
  await openView(world, 'undo');
  assert.match(world.element('undo-status').textContent, /local Arty service/);
});

test('a held send counts down only while the page is open', async () => {
  const world = await worldWith({ 'GET /undo': answer({ items: [HELD] }) });
  await openView(world, 'undo');
  assert.match(world.element('undo-list').textContent, /Waiting, goes ahead in 8 seconds/);
  const asked = () => world.calls.filter((call) => call.path === '/undo').length;
  const tick = world.timers.filter((timer) => timer.ms === 2000).at(-1);
  await tick.callback();
  assert.equal(asked(), 2);
  world.run('showView(null)');
  const planned = world.timers.filter((timer) => timer.ms === 2000).length;
  await world.timers.filter((timer) => timer.ms === 2000).at(-1).callback();
  assert.equal(world.timers.filter((timer) => timer.ms === 2000).length, planned);
  assert.equal(world.element('undo-list').children.length, 0);
});

test('presentation mode closes the undo page, empties it and keeps it closed', async () => {
  const world = await worldWith({ 'GET /undo': answer({ items: [CARD] }) });
  await openView(world, 'undo');
  world.run('presentation.set(true)');
  await settleAll();
  assert.equal(world.element('undo').hidden, true);
  assert.equal(world.element('undo-list').children.length, 0);
  await openView(world, 'undo');
  assert.equal(world.element('undo').hidden, true);
  const styles = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'style.css'), 'utf8');
  assert.match(styles, /\.presenting #undo[^{]*\{ display: none !important; \}/);
});

const planned = (world, ms) => world.timers.filter((timer) => timer.ms === ms && !timer.cleared);
const askedFor = (world, route) => world.calls.filter((call) => call.method === 'GET' && call.path === route).length;

test('closing the undo page or tapping Undo stops the countdown that was planned', async () => {
  let finish;
  const world = await worldWith({ 'GET /undo': answer({ items: [HELD] }),
    'POST /undo/held-ab': () => new Promise((resolve) => { finish = () => resolve({ status: 200, body: { undone: true, message: 'Undone.' } }); }) });
  await openView(world, 'undo');
  assert.equal(planned(world, 2000).length, 1);
  const tapped = named(world.element('undo-list'), 'Undo: Email to Robin').click();
  await settleAll();
  assert.equal(planned(world, 2000).length, 0);
  finish();
  await tapped;
  await settleAll();
  assert.equal(planned(world, 2000).length, 1);
  world.run('showView(null)');
  assert.equal(planned(world, 2000).length, 0);
});

test('presentation mode empties the undo list even when the page is already closed', async () => {
  const world = await worldWith({});
  world.run("showView(null); $('undo-list').append('Email to Robin'); presentation.set(true)");
  await settleAll();
  assert.equal(world.element('undo-list').textContent, '');
});

test('the countdown rests while the window is hidden and goes on when it is back, only if something counts', async () => {
  const world = await worldWith({ 'GET /undo': answer({ items: [HELD] }) });
  await openView(world, 'undo');
  world.document.hidden = true;
  await planned(world, 2000).at(-1).callback();
  const [asked, timers] = [askedFor(world, '/undo'), world.timers.filter((timer) => timer.ms === 2000).length];
  assert.deepEqual([asked, timers], [2, 1]);
  world.document.fire('visibilitychange');
  await settleAll();
  assert.equal(askedFor(world, '/undo'), 2);
  world.document.hidden = false;
  world.routes['GET /undo'] = answer({ items: [CARD] });
  world.document.fire('visibilitychange');
  await settleAll();
  assert.equal(askedFor(world, '/undo'), 3);
  world.document.fire('visibilitychange');
  await settleAll();
  assert.equal(askedFor(world, '/undo'), 3);
});

test('the later page asks again only while it is open, seen and has something going', async () => {
  const going = { items: [], jobs: [{ id: 6, title: 'Sort', status: 'running' }] };
  const world = await worldWith({ 'GET /later': answer(going) });
  const polls = () => world.timers.filter((timer) => timer.ms === 15000).length;
  await openView(world, 'later');
  assert.equal(polls(), 1);
  world.document.hidden = true;
  await planned(world, 15000).at(-1).callback();
  assert.equal(polls(), 1);
  world.document.hidden = false;
  world.document.fire('visibilitychange');
  await settleAll();
  assert.equal(polls(), 2);
  world.run('showView(null)');
  await world.timers.filter((timer) => timer.ms === 15000).at(-1).callback();
  assert.equal(polls(), 2);
  world.document.fire('visibilitychange');
  await settleAll();
  assert.equal(askedFor(world, '/later'), 4);
  world.routes['GET /later'] = answer({ items: [], jobs: [{ id: 6, title: 'Sort', status: 'done' }] });
  await openView(world, 'later');
  assert.equal(polls(), 2);
});

test('an answer is shown as the text it is, never as a page', async () => {
  const words = '<img src=x onerror=alert(1)> **bold**';
  const world = await worldWith({ 'GET /later': answer({ items: [{ id: 1, message: 'Why?', status: 'done', answer: words }],
    jobs: [{ id: 5, title: 'Tidy', status: 'done', answer: words }] }) });
  await openView(world, 'later');
  const shown = world.element('later-list').querySelectorAll('.later-answer');
  const seen = '<img src=x onerror=alert(1)> bold';
  assert.deepEqual(shown.map((element) => [element.textContent, element.html]), [[seen, undefined], [seen, undefined]]);
  for (const inside of shown.flatMap((element) => element.descendants())) assert.deepEqual([inside.html, inside.tag === 'img'], [undefined, false]);
});

test('questions and jobs show their state, the answer on request, Answer next and Cancel', async () => {
  const world = await worldWith({ 'GET /later': answer({
    items: [{ id: 1, message: 'Why?', status: 'waiting', state_words: 'Waiting, number 2 in line, starts in 3 minutes', place: 2, answer: null },
      { id: 2, message: 'Gone?', status: 'expired', answer: null }],
    jobs: [{ id: 5, title: 'Tidy notes', status: 'done', state_words: 'Done', answer: 'Tidied' }, { id: 6, title: 'Sort', status: 'queued', state_words: 'Waiting' }] }),
  'POST /later/1/front': answer({ id: 1 }), 'POST /task/6/cancel': answer({ message: 'Task cancelled.' }) });
  await openView(world, 'later');
  const list = world.element('later-list');
  assert.match(list.textContent, /number 2 in line, starts in 3 minutes/);
  assert.match(list.textContent, /Dropped after waiting too long/);
  assert.equal(list.querySelector('summary').textContent, 'Open the answer');
  await named(list, 'Answer next: Why?').click();
  await settleAll();
  assert.equal(world.element('later-status').textContent, 'Moved to the front.');
  const cancel = list.querySelectorAll('button').filter((button) => button.textContent === 'Cancel').at(-1);
  await cancel.click();
  await cancel.click();
  await settleAll();
  assert.equal(world.element('later-status').textContent, 'Task cancelled.');
  assert.ok(world.calls.some((call) => call.method === 'POST' && call.path === '/task/6/cancel'));
});

test('an unchanged list is not drawn again, so an answer stays open while waiting', async () => {
  const world = await worldWith({ 'GET /later': answer({ items: [{ id: 1, message: 'Why?', status: 'waiting', answer: null }], jobs: [] }) });
  await openView(world, 'later');
  const card = world.element('later-list').children[1];
  await world.timers.filter((timer) => timer.ms === 15000).at(-1).callback();
  assert.equal(world.element('later-list').children[1], card);
});

function memoryRoutes(sent) {
  return { 'GET /memory': answer({ entities: [{ name: 'Robin', entityType: 'person', observations: ['Likes tea', 'Has a dog'] }] }),
    'GET /memory/facts': async (_body, route) => ({ status: 200, body: route.includes('offset=1')
      ? { facts: [{ entity: 'Robin', fact: 'Has a dog', came_from: null }], next_offset: null }
      : { facts: [{ entity: 'Robin', fact: 'Likes tea', came_from: 'you said on 18 Dec 2026, sure' }], next_offset: 1 } }),
    'POST /memory/delete': async (body) => { sent.push(body); return { status: 200, body: {} }; } };
}

test('each fact says where it came from, and forgetting asks once and says what goes', async () => {
  const sent = [];
  const world = await worldWith(memoryRoutes(sent));
  await openView(world, 'memory');
  const list = world.element('memory-list');
  assert.match(list.textContent, /You said on 18 Dec 2026, sure/);
  assert.match(list.textContent, /No record of where this came from/);
  await named(list, 'Forget: Likes tea').click();
  assert.match(list.textContent, /Forget "Likes tea" about Robin\? .*can't be brought back/);
  assert.ok(named(list, 'Keep it').focused);
  await named(list, 'Keep it').click();
  assert.deepEqual(sent, []);
  await named(list, 'Forget all about Robin').click();
  assert.match(list.textContent, /Forget Robin and all 2 facts/);
  await named(list, 'Forget it').click();
  await settleAll();
  assert.deepEqual(sent, [{ entity: 'Robin' }]);
});

test('the facts show at once, each origin as it comes, and an open question stays open', async () => {
  const waiting = [];
  const routes = memoryRoutes([]);
  const world = await worldWith({ ...routes, 'GET /memory/facts': async (body, route) => {
    if (route.includes('offset')) await new Promise((resolve) => { waiting.push(resolve); });
    return routes['GET /memory/facts'](body, route);
  } });
  await openView(world, 'memory');
  const list = world.element('memory-list');
  assert.match(list.textContent, /Likes tea/);
  assert.match(list.textContent, /Has a dog/);
  assert.doesNotMatch(list.textContent, /You said on|No record/);
  await named(list, 'Forget: Likes tea').click();
  waiting.shift()();
  await settleAll();
  assert.match(list.textContent, /You said on 18 Dec 2026, sure/);
  assert.doesNotMatch(list.textContent, /No record/);
  assert.match(list.textContent, /Forget "Likes tea" about Robin\?/);
  waiting.shift()();
  await settleAll();
  assert.match(list.textContent, /No record of where this came from/);
});

test('origins stop loading once the memory page is closed', async () => {
  const waiting = [];
  const world = await worldWith({ ...memoryRoutes([]), 'GET /memory/facts': async (_body, route) => {
    if (route.includes('offset')) await new Promise((resolve) => { waiting.push(resolve); });
    return { status: 200, body: { facts: [], next_offset: 1 } };
  } });
  await openView(world, 'memory');
  world.run('showView(null)');
  waiting.shift()();
  await settleAll();
  assert.equal(world.calls.filter((call) => call.path.includes('offset')).length, 1);
});

const heldBack = () => {
  let release;
  const waiting = new Promise((resolve) => { release = resolve; });
  return { waiting, release };
};
const knows = (fact) => ({ status: 200, body: { entities: [{ name: 'Robin', observations: [fact] }] } });
const learned = (fact) => ({ status: 200, body: { facts: [{ entity: 'Robin', fact, learned: 1, source: 'chat' }] } });

test('an older look at the memory that comes in late never replaces the newer one', async () => {
  const [oldFacts, oldRecent] = [heldBack(), heldBack()];
  const world = await worldWith({ 'GET /memory': answer(knows('Old fact').body), 'GET /memory/facts': async (_body, route) => {
    if (route.includes('offset')) return { status: 200, body: { facts: [] } };
    await oldRecent.waiting;
    return learned('Old recent');
  } });
  await openView(world, 'memory');
  world.routes['GET /memory'] = async () => { await oldFacts.waiting; return knows('Older still'); };
  await openView(world, 'memory');
  world.routes['GET /memory'] = async () => knows('New fact');
  world.routes['GET /memory/facts'] = async () => learned('New recent');
  await openView(world, 'memory');
  oldFacts.release();
  oldRecent.release();
  await settleAll();
  assert.match(world.element('memory-list').textContent, /New fact/);
  assert.doesNotMatch(world.element('memory-list').textContent, /Old/);
  assert.match(world.element('memory-recent').textContent, /New recent/);
  assert.doesNotMatch(world.element('memory-recent').textContent, /Old/);
});

test('what comes in after presentation mode closed the memory page is not put on it', async () => {
  for (const late of ['GET /memory', 'GET /memory/facts']) {
    const held = heldBack();
    const routes = { 'GET /memory': async () => knows('Likes tea'), 'GET /memory/facts': async () => learned('Likes tea') };
    const world = await worldWith({ ...routes, [late]: async () => { await held.waiting; return routes[late](); } });
    await openView(world, 'memory');
    world.run('presentation.set(true)');
    held.release();
    await settleAll();
    assert.equal(world.element('memory-list').textContent, '', late);
    assert.equal(world.element('memory-recent').textContent, '', late);
  }
});

test('origins that cannot be read leave the facts without one, also after they were read before', async () => {
  const world = await worldWith(memoryRoutes([]));
  await openView(world, 'memory');
  const list = world.element('memory-list');
  assert.match(list.textContent, /You said on 18 Dec 2026, sure/);
  const unhandled = [];
  const note = (error) => unhandled.push(error);
  process.on('unhandledRejection', note);
  world.routes['GET /memory/facts'] = answer({}, 500);
  await openView(world, 'memory');
  process.off('unhandledRejection', note);
  assert.deepEqual(unhandled, []);
  assert.match(list.textContent, /Likes tea/);
  assert.doesNotMatch(list.textContent, /You said on/);
});

test('a saved thumb asks for a reason that can be skipped or sent', async () => {
  const world = await worldWith({ 'POST /rating': answer({ id: 9 }, 201) });
  world.run("reply = document.createElement('div'); reply.textContent = 'Dry.'; $('log').append(reply); addRatingButtons(reply);");
  const log = world.element('log');
  await named(log, 'Bad reply').click();
  log.querySelector('textarea').value = ' Wrong town ';
  log.querySelector('form').requestSubmit();
  await settleAll();
  const sent = world.calls.filter((call) => call.path === '/rating').map((call) => call.body);
  assert.equal('note' in sent[0], false);
  assert.deepEqual(sent[1], { ...sent[0], note: 'Wrong town' });
  assert.equal(log.querySelector('form'), null);
  assert.match(log.textContent, /Thanks, Arty kept your reason/);
  await named(log, 'Good reply').click();
  await named(log, 'Skip').click();
  assert.equal(log.querySelector('form'), null);
  assert.equal(world.calls.filter((call) => call.path === '/rating').length, 3);
});

test('the notification for an answer leaves out the question and the answer', async () => {
  const world = await worldWith({});
  world.run("shownNotes = []; Notification = class { constructor(title, options) { shownNotes.push([title, options.body]); } close() {} }; document.hasFocus = () => false;");
  world.run("newUpdate({ summary: 'Arty got back to you', body: 'You asked: my secret. Answer: 42' }); newUpdate({ summary: 'Reminder', body: 'Bins' })");
  assert.deepEqual(JSON.parse(world.run('JSON.stringify(shownNotes)')), [['Arty got back to you', 'Open Later to read the answer.'], ['Reminder', 'Bins']]);
  const brain = fs.readFileSync(path.join(__dirname, '..', '..', '..', '..', 'brain', 'later_queue.py'), 'utf8');
  assert.match(brain, /ANSWERED_TITLE = "Arty got back to you"/);
});

test('the wait line says what the brain says and offers later only when Arty is busy', () => {
  const context = load('poller.js', 'waitnote.js');
  assert.match(context.waitLine({ delayed: true, busy: true, words: 'Arty is busy.' }), /^Arty is busy\. Arty may offer to answer later: .* Updates > Later\.$/);
  assert.equal(context.waitLine({ delayed: true, busy: false, words: 'Arty is answering another chat first.' }), 'Arty is answering another chat first.');
});
