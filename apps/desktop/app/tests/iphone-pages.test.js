'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createWorld, settleAll } = require('./fakedom');

const APP = path.join(__dirname, '..');
const OPEN = { status: 200, body: { configured: true } };
const FREE_PC = { state: 'free', enabled: true, seen: 1, holder: '', here: false };
const HERE = { ...FREE_PC, state: 'held', holder: 'This computer', here: true };
const ELSEWHERE = { ...FREE_PC, state: 'held', holder: 'Pixel', here: false };
const OVERVIEW = { groups: [{ id: 'rules', label: 'Rules' }], can_change: true, why_not: '', safety_floors: ['Asks first'], file_only: [], services: [] };
const SWITCH = { name: 'speaks', label: 'Speaks first', help: '', kind: 'switch', value: false, is_set: true, limits: {}, fixed: [] };
const RULES = { group: 'rules', label: 'Rules', revision: 'r1', can_change: true, why_not: '', settings: [SWITCH] };

const answer = (body, status = 200) => async () => ({ status, body });
const pcState = (view) => async (_body, route) => (route.includes('wait=0') ? { status: 200, body: typeof view === 'function' ? view() : view } : new Promise(() => {}));
const refusal = (status, message, more = {}) => ({ status, body: { error: { message }, ...more } });
const button = (world, id, label) => world.element(id).querySelectorAll('button').find((found) => found.textContent === label);
const page = (world) => world.element('arty-page-body');
const press = async (world, label) => {
  await button(world, 'arty-page-body', label).click();
  await settleAll();
};
const submit = async (world) => {
  page(world).querySelector('form').requestSubmit();
  await settleAll();
};
const callsTo = (world, method, route) => world.calls.filter((call) => call.method === method && call.path.split('?')[0] === route);

async function openWindow(routes = {}, options = {}) {
  const world = createWorld({ routes: { 'GET /connection': async () => OPEN, 'GET /own-pc': pcState(FREE_PC), ...routes }, ...options });
  world.element('arty-page').hidden = true;
  await settleAll();
  return world;
}

async function openPage(show, routes, options) {
  const world = await openWindow(routes, options);
  world.run(`void ${show}()`);
  await settleAll();
  return world;
}

test('the pages are the ones of the iPhone, word for word', () => {
  const { build, COPY } = require('../tools/copy-iphone-pages');
  assert.equal(fs.readFileSync(COPY, 'utf8'), build(), 'run: node tools/copy-iphone-pages.js');
  assert.doesNotMatch(build(), /iPhone|^\s*(?:import|export) /m);
});

test('the window loads the pages before it uses them', () => {
  const scripts = [...fs.readFileSync(path.join(APP, 'renderer', 'index.html'), 'utf8').matchAll(/<script src="([^"]+)"/g)].map(([, name]) => name);
  assert.ok(scripts.indexOf('iphonepages.js') >= 0 && scripts.indexOf('iphonepages.js') < scripts.indexOf('artypages.js'));
  assert.ok(scripts.indexOf('artypages.js') < scripts.indexOf('app.js'));
});

test('the tray menu opens these pages, but not while presenting', () => {
  const read = (...parts) => fs.readFileSync(path.join(APP, ...parts), 'utf8');
  for (const [label, message, listener, show] of [['Check-ins…', 'check-ins', 'onCheckIns', 'showCheckIns'], ['Arty’s PC…', 'own-pc', 'onOwnPc', 'showOwnPc'], ['Arty’s settings…', 'arty-settings', 'onArtySettings', 'showArtySettings']]) {
    assert.ok(read('main.js').includes(`{ label: '${label}', click: () => { win.show(); win.focus(); win.webContents.send('${message}'); } }`), label);
    assert.ok(read('preload.js').includes(`${listener}: (callback) => ipcRenderer.on('${message}'`), message);
    assert.ok(read('renderer', 'app.js').includes(`window.arty?.${listener}(whenNotPresenting(${show}));`), show);
  }
});

test('watching and taking over Arty\'s PC works from the window', async () => {
  let state = FREE_PC;
  const world = await openPage('showOwnPc', {
    'GET /own-pc': pcState(() => state),
    'POST /own-pc/tickets': answer({ ticket: 't1' }), 'POST /own-pc/sessions': answer({ session: 's1' }),
    'GET /own-pc/frame': () => new Promise(() => {}),
    'POST /own-pc/take': async () => { state = HERE; return { status: 200, body: HERE }; },
    'POST /own-pc/hand-back': async () => { state = FREE_PC; return { status: 200, body: FREE_PC }; },
  });
  await press(world, 'Watch');
  assert.deepEqual(callsTo(world, 'POST', '/own-pc/tickets')[0].body, { via: 'desktop' });
  assert.equal(callsTo(world, 'GET', '/own-pc/frame')[0].headers['X-Arty-Pc-Session'], 's1');
  await press(world, 'Take over');
  assert.equal(callsTo(world, 'POST', '/own-pc/take').length, 0, 'taking over needs a second tap');
  await press(world, 'Tap again to take over');
  assert.match(page(world).textContent, /You have Arty's PC/);
  await press(world, 'Enter');
  assert.deepEqual(callsTo(world, 'POST', '/own-pc/input')[0].body, { n: 1, events: [{ type: 'key', keys: ['enter'] }] });
  await press(world, 'Hand back');
  assert.equal(callsTo(world, 'POST', '/own-pc/release').length, 1);
  assert.deepEqual(callsTo(world, 'POST', '/own-pc/hand-back')[0].body, { via: 'desktop' });
  assert.match(world.element('toast').textContent, /Arty has its PC back/);
});

test('watching ends when the page is closed', async () => {
  const frames = [];
  const world = await openPage('showOwnPc', {
    'POST /own-pc/tickets': answer({ ticket: 't1' }), 'POST /own-pc/sessions': answer({ session: 's1' }),
    'GET /own-pc/frame': () => new Promise((resolve) => { frames.push(resolve); }),
  });
  await press(world, 'Watch');
  await world.element('arty-page-close').click();
  assert.equal(world.element('arty-page').hidden, true);
  frames[0]({ status: 204 });
  await settleAll();
  assert.equal(callsTo(world, 'POST', '/own-pc/leave').length, 1);
  assert.equal(frames.length, 1);
});

test('a key meant for Arty\'s PC does nothing else in the window', async () => {
  const world = await openPage('showOwnPc');
  let stopped = 0;
  const stopPropagation = () => { stopped += 1; };
  const [handle] = page(world).listeners.keydown;
  handle({ defaultPrevented: true, stopPropagation });
  handle({ defaultPrevented: false, stopPropagation });
  assert.equal(stopped, 1);
});

test('the window says who has Arty\'s PC and opens the page from there', async () => {
  const world = await openWindow({ 'GET /own-pc': pcState(ELSEWHERE) });
  const banner = world.element('pc-holder');
  assert.equal(banner.hidden, false);
  assert.match(banner.textContent, /^Pixel has Arty's PC\./);
  await button(world, 'pc-holder', 'Open').click();
  await settleAll();
  assert.equal(world.element('arty-page').hidden, false);
  assert.match(page(world).textContent, /See Arty's own PC as it is now/);
});

test('the audience of a presentation never sees who has Arty\'s PC', async () => {
  const world = await openWindow({ 'GET /own-pc': pcState(ELSEWHERE) });
  world.run('presentation.set(true)');
  assert.equal(world.element('pc-holder').hidden, true);
  assert.equal(world.element('pc-holder').textContent, '');
  world.run('presentation.set(false)');
  assert.equal(world.element('pc-holder').hidden, false);
  const started = await openWindow({ 'GET /own-pc': pcState(ELSEWHERE) }, { storage: { presenting: 'true' } });
  assert.equal(started.element('pc-holder').hidden, true);
});

test('a hidden window does not ask who has Arty\'s PC', async () => {
  const world = await openWindow({}, { hidden: true });
  assert.equal(callsTo(world, 'GET', '/own-pc').length, 0);
  world.document.hidden = false;
  world.document.fire('visibilitychange');
  await settleAll();
  assert.ok(callsTo(world, 'GET', '/own-pc').length > 0);
});

test('a setting is changed in the window as on the iPhone', async () => {
  const world = await openPage('showArtySettings', {
    'GET /settings': answer(OVERVIEW), 'GET /settings/rules': answer(RULES),
    'PUT /settings/rules': answer({ ...RULES, saved: true, warning: '' }),
  });
  await press(world, 'Rules');
  page(world).querySelectorAll('input')[0].checked = true;
  await submit(world);
  assert.deepEqual(callsTo(world, 'PUT', '/settings/rules')[0].body, { revision: 'r1', values: { speaks: true }, via: 'desktop' });
  assert.match(world.element('toast').textContent, /^Saved\./);
});

test('the extra runtimes of the engine are shown and installed in the window', async () => {
  const recorded = JSON.parse(fs.readFileSync(path.join(APP, '..', '..', '..', 'brain', 'tests', 'fixtures', 'engine_extra_runtimes.json'), 'utf8'));
  const sent = [];
  const world = await openPage('showArtySettings', {
    'GET /settings': answer(OVERVIEW),
    'GET /engine/extra-runtimes': answer({ ...recorded, runtimes: recorded.runtimes.slice(0, 1), models: [], installing: null, last_install: null }),
    'POST /engine/extra-runtimes': async (body) => {
      sent.push(body);
      return body.agreed ? { status: 200, body: { done: true } } : refusal(409, 'Install it?', { error: { type: 'needs_approval', message: 'Install it?', agree: 'c1' } });
    },
  });
  await press(world, 'Extra runtimes');
  assert.match(page(world).textContent, /Needs 16 GB of memory\. This machine: 31 GB/);
  await press(world, 'Install');
  await press(world, 'Yes, install it');
  assert.deepEqual(sent.map((body) => ({ ...body })), [{ action: 'install', id: 'extra-3' }, { action: 'install', id: 'extra-3', agreed: 'c1' }]);
});

test('a model is removed in the window after the question with its size', async () => {
  const listing = { can_change: true, why_not: '', card_bytes: 11.5e9, free_bytes: null, only_lists: false, offers: [], left_out: [], offer_note: 'Nothing fits.', cards: [], cards_note: '', cards_how: '', downloading: null,
    last_download: null, limits: [], models: [{ name: 'spare:7b', label: 'Spare', bytes: 4e9, fits: true, in_use: '' }] };
  const world = await openPage('showArtySettings', {
    'GET /settings': answer(OVERVIEW), 'GET /engine/models': answer(listing),
    'POST /engine/models': async (body) => (body.agreed ? { status: 200, body: { done: true } }
      : refusal(409, 'Remove it?', { error: { type: 'needs_approval', message: 'Remove "spare:7b" (4.0 GB)?', agree: 'c1' } })),
  });
  await press(world, 'Download and remove models');
  assert.match(page(world).textContent, /On disk: 4\.0 GB/);
  await press(world, 'Remove');
  assert.match(page(world).textContent, /Remove "spare:7b" \(4\.0 GB\)\?/);
  await press(world, 'Yes, remove it');
  assert.deepEqual(callsTo(world, 'POST', '/engine/models').map(({ body }) => ({ ...body })), [{ action: 'remove', model: 'spare:7b' }, { action: 'remove', model: 'spare:7b', agreed: 'c1' }]);
});

test('the graphics card of a model is chosen in the window, with its name as the app', async () => {
  const card = { now: 'chosen automatically', suggested: 'chosen automatically', why: '', set_by: 'nobody, so it is automatic', note: '', fits: true, fits_why: '', waits: false,
    choices: [{ card: 'auto', words: 'Automatic', is_now: true }, { card: 'GPU-aaaa', words: 'Card 1: Big Card', is_now: false }] };
  const cards = ['GPU-aaaa', 'GPU-bbbb'].map((id) => ({ id, name: 'Big Card', bytes: 24e9, free_bytes: null }));
  const listing = { can_change: true, why_not: '', card_bytes: 11.5e9, free_bytes: null, only_lists: false, offers: [], left_out: [], offer_note: '', cards, cards_note: '', cards_how: '', no_card_choice: '',
    downloading: null, last_download: null, limits: [], models: [{ name: 'spare:7b', label: 'Spare', bytes: 4e9, fits: true, in_use: '', card }] };
  const world = await openPage('showArtySettings', {
    'GET /settings': answer(OVERVIEW), 'GET /engine/models': answer(listing),
    'POST /engine/models': async (body) => (body.agreed ? { status: 200, body: { done: true, warning: '' } }
      : refusal(409, 'Use it?', { error: { type: 'needs_approval', message: 'Use Card 1 (Big Card)?', agree: 'c1' } })),
  });
  await press(world, 'Download and remove models');
  await press(world, 'Card 1: Big Card');
  await press(world, 'Yes, change it');
  const sent = { action: 'choose_card', model: 'spare:7b', card: 'GPU-aaaa', via: 'desktop' };
  assert.deepEqual(callsTo(world, 'POST', '/engine/models').map(({ body }) => ({ ...body })), [sent, { ...sent, agreed: 'c1' }]);
});

test('the window says that a yes may have worked when its answer is lost, and reads the models again', async () => {
  const listing = { can_change: true, why_not: '', card_bytes: 11.5e9, free_bytes: null, only_lists: false, offers: [], left_out: [], offer_note: '', cards: [], cards_note: '', cards_how: '', no_card_choice: '',
    downloading: null, last_download: null, limits: [], models: [{ name: 'spare:7b', label: 'Spare', bytes: 4e9, fits: true, in_use: '', card: null }] };
  for (const lost of [refusal(502, 'no answer', { unreached: true }), { status: 500, body: {} }]) {
    const world = await openPage('showArtySettings', {
      'GET /settings': answer(OVERVIEW), 'GET /engine/models': answer(listing),
      'POST /engine/models': async (body) => (body.agreed ? lost : refusal(409, 'Remove it?', { error: { type: 'needs_approval', message: 'Remove?', agree: 'c1' } })),
    });
    await press(world, 'Download and remove models');
    await press(world, 'Remove');
    await press(world, 'Yes, remove it');
    assert.equal(world.element('toast').textContent, 'Arty\'s answer got lost, so it may have worked or still be going on: check the list on this page.', String(lost.status));
    assert.equal(callsTo(world, 'GET', '/engine/models').length, 2, String(lost.status));
  }
});

const SPARE_LISTING = { can_change: true, why_not: '', card_bytes: 11.5e9, free_bytes: null, only_lists: false, offers: [], left_out: [], offer_note: '', cards: [], cards_note: '', cards_how: '', no_card_choice: '',
  downloading: null, last_download: null, limits: [], models: [{ name: 'spare:7b', label: 'Spare', bytes: 4e9, fits: true, in_use: '', card: null }] };

async function removedWith(yesAnswer, before = () => {}) {
  const world = await openPage('showArtySettings', {
    'GET /settings': answer(OVERVIEW), 'GET /engine/models': answer(SPARE_LISTING),
    'POST /engine/models': async (body) => (body.agreed ? yesAnswer : refusal(409, 'Remove it?', { error: { type: 'needs_approval', message: 'Remove?', agree: 'c1' } })),
  });
  await press(world, 'Download and remove models');
  await press(world, 'Remove');
  before(world);
  await press(world, 'Yes, remove it');
  return { said: world.element('toast').textContent, shown: page(world).textContent };
}

test('the window says that a yes that never reached the brain was not sent', async () => {
  const noProof = (world) => { world.context.window.arty.token = () => ''; };
  for (const [name, outcome] of [['refused connection', await removedWith(refusal(502, 'No brain there.', { unreached: true, unsent: true }))],
    ['unproven brain', await removedWith(refusal(502, 'Not your brain.', { unsent: true }))], ['no local service', await removedWith(answer({}), noProof)]]) {
    assert.equal(outcome.said, '', name);
    assert.match(outcome.shown, /That wasn't sent, so nothing changed\. (No brain there|Not your brain|Can’t reach Arty’s local service)/, name);
  }
});

test('the window does not pull anyone back to the models when an answer is lost after they left', async () => {
  let lose;
  const pending = new Promise((resolve) => { lose = resolve; });
  const world = await openPage('showArtySettings', {
    'GET /settings': answer(OVERVIEW), 'GET /engine/models': answer(SPARE_LISTING),
    'POST /engine/models': async (body) => (body.agreed ? pending : refusal(409, 'Remove it?', { error: { type: 'needs_approval', message: 'Remove?', agree: 'c1' } })),
  });
  await press(world, 'Download and remove models');
  await press(world, 'Remove');
  button(world, 'arty-page-body', 'Yes, remove it').click();
  await settleAll();
  await press(world, '\u2039 Arty\'s settings');
  const left = page(world).textContent;
  lose(refusal(502, 'no answer', { unreached: true }));
  await settleAll();
  assert.equal(world.element('toast').textContent, 'Arty\'s answer got lost, so it may have worked or still be going on: check the list on this page.');
  assert.equal(callsTo(world, 'GET', '/engine/models').length, 1);
  assert.equal(page(world).textContent, left);
});

test('the window shows a refused key as it is', async () => {
  const outcome = await removedWith(refusal(502, 'The key was refused.', { refused: true }));
  assert.equal(outcome.said, '');
  assert.match(outcome.shown, /The key was refused\./);
  assert.doesNotMatch(outcome.shown, /wasn't sent|may have worked/);
});

test('the window says that a cancel may have worked when its answer is lost', async () => {
  const world = await openPage('showArtySettings', {
    'GET /settings': answer(OVERVIEW), 'GET /engine/models': answer({ ...SPARE_LISTING, downloading: { name: 'some:8b', total: 5e9, completed: 1e9 } }),
    'POST /engine/models': answer({ error: { message: 'no answer' }, unreached: true }, 502),
  });
  await press(world, 'Download and remove models');
  await press(world, 'Cancel the download');
  assert.equal(world.element('toast').textContent, 'Arty\'s answer got lost, so it may have worked or still be going on: check the list on this page.');
  assert.equal(callsTo(world, 'GET', '/engine/models').length, 2);
});

test('the window says that an extra runtime is not ready yet, also without a reason', async () => {
  const recorded = JSON.parse(fs.readFileSync(path.join(APP, '..', '..', '..', 'brain', 'tests', 'fixtures', 'engine_extra_runtimes.json'), 'utf8'));
  const runtimes = [{ ...recorded.runtimes[0], can_be_installed: false, install_note: '' }];
  const world = await openPage('showArtySettings', {
    'GET /settings': answer(OVERVIEW),
    'GET /engine/extra-runtimes': answer({ ...recorded, runtimes, models: [], installing: null, last_install: null }),
  });
  await press(world, 'Extra runtimes');
  assert.match(page(world).textContent, /Not ready yet/);
});

test('the window asks for all the shared pages need, at the addresses of the iPhone', async () => {
  const world = await openWindow();
  const { ArtyApi } = await import('../../../ios/js/api.js');
  const used = [...new Set([...fs.readFileSync(path.join(APP, 'renderer', 'iphonepages.js'), 'utf8').matchAll(/\bapi\.(\w+)\(/g)].map(([, name]) => name))];
  const given = ['x1', { model: 'm' }];
  const asked = [];
  const phone = new ArtyApi({ apiKey: 'k' }, { fetchImpl: async (address, { method }) => {
    asked.push(`${method} ${address.replace('/v1', '')}`);
    return new Response('{}');
  } });
  assert.ok(used.includes('onlineModels') && used.includes('trustOnlineModel'));
  for (const name of used.filter((one) => !['request', 'exchange', 'withKey'].includes(one))) {
    await phone[name](...given);
    world.calls.length = 0;
    await world.run(`new BrainPages().${name}(...${JSON.stringify(given)}).catch((error) => { if (error instanceof TypeError) throw error; })`);
    assert.deepEqual(world.calls.filter(({ path: route }) => !route.startsWith('/own-pc')).map((call) => `${call.method} ${call.path}`), [asked.at(-1)], name);
  }
});

test('an online model is trusted in the window after a yes with the key', async () => {
  const listed = (trusted) => ({ providers: [{ id: 'acme', name: 'Acme', models: [{ model: 'small', label: 'Small', trusted }] }] });
  const world = await openPage('showArtySettings', {
    'GET /settings': answer(OVERVIEW), 'GET /online-models': answer(listed(false)),
    'PUT /online-models/acme/trust': async (body) => (body.agreed ? { status: 200, body: listed(true) }
      : refusal(409, 'Acme gets this.', { error: { type: 'needs_approval', message: 'Acme gets this.', agree: 'a1' } })),
  });
  await press(world, 'Trusted online models');
  const [toggle] = page(world).querySelectorAll('input');
  toggle.checked = true;
  toggle.listeners.change.forEach((changed) => changed());
  await settleAll();
  assert.match(page(world).textContent, /Acme gets this\./);
  page(world).querySelectorAll('input')[1].value = 'made-up-key';
  await submit(world);
  assert.deepEqual({ ...callsTo(world, 'PUT', '/online-models/acme/trust')[1].body }, { model: 'small', trusted: true, agreed: 'a1', owner_key: 'made-up-key' });
  assert.match(world.element('toast').textContent, /^Trusted\./);
});

test('the key is asked where Arty needs it, used while the page is open and kept nowhere', async () => {
  const storage = {};
  const typed = 'made-up key\u00e9';
  const keyOf = (call) => call.headers['X-Arty-Owner-Key'];
  const world = await openWindow({ 'GET /settings/rules': answer(RULES) }, { storage });
  world.routes['GET /settings'] = async (_body, _path, headers) => (headers['X-Arty-Owner-Key'] ? { status: 200, body: OVERVIEW } : refusal(403, 'only Arty\'s own key'));
  world.run('void showArtySettings()');
  await settleAll();
  assert.match(page(world).textContent, /not kept on this computer/);
  page(world).querySelectorAll('input')[0].value = typed;
  await submit(world);
  await press(world, 'Rules');
  assert.equal(decodeURIComponent(keyOf(callsTo(world, 'GET', '/settings/rules')[0])), typed);
  assert.ok(!JSON.stringify(storage).includes('made-up'));
  await world.element('arty-page-close').click();
  world.run('void showArtySettings()');
  await settleAll();
  assert.equal(keyOf(callsTo(world, 'GET', '/settings').at(-1)), undefined);
});

test('a change that needs a yes is asked with its words and the key typed again', async () => {
  const asks = [{ setting: 'speaks', sentence: 'Arty may speak at night.' }];
  const sent = [];
  const world = await openPage('showArtySettings', {
    'GET /settings': answer(OVERVIEW), 'GET /settings/rules': answer(RULES),
    'PUT /settings/rules': async (body) => {
      sent.push(body);
      return body.owner_key ? { status: 200, body: { ...RULES, warning: '' } } : refusal(409, 'sure?', { type: 'needs_yes', asks });
    },
  });
  await press(world, 'Rules');
  page(world).querySelectorAll('input')[0].checked = true;
  await submit(world);
  assert.match(page(world).textContent, /Are you sure\?Arty may speak at night\./);
  const again = page(world).querySelectorAll('form').at(-1);
  again.querySelector('input').value = 'typed again';
  again.requestSubmit();
  await settleAll();
  assert.deepEqual([sent[1].agreed, sent[1].owner_key], [['Arty may speak at night.'], 'typed again']);
});

test('a brain that was not reached reads as no connection, a refusal keeps its words', async () => {
  const world = await openWindow({ 'POST /own-pc/input': answer({ error: { message: 'no route' }, unreached: true }, 502), 'POST /own-pc/take': answer({ error: { message: 'Pixel has it' } }, 409) });
  const caught = (route) => world.run(`new BrainPages().request('POST', '/v1/own-pc/${route}', {}).then(() => null, (error) => [error.status, error.message, error.answer !== undefined])`);
  assert.deepEqual([...await caught('input')], [0, 'no route', true]);
  assert.deepEqual([...await caught('take')], [409, 'Pixel has it', true]);
  world.context.fetch = async () => { throw new Error('refused'); };
  assert.equal((await caught('take'))[0], 0);
});
