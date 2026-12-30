'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const artybox = require('../artybox-window');

const appFolder = path.join(__dirname, '..');
const read = (name) => fs.readFileSync(path.join(appFolder, name), 'utf8');

const HOME_PAGE = 'http://192.0.2.7:8081/artybox/?native=1';
const AWAY_PAGE = 'https://arty.example/artybox/?native=1';
const KEY = { Authorization: 'Bearer k-1' };
const AWAY_HEADERS = { Authorization: 'Bearer k-1', 'CF-Access-Client-Id': 'id.access', 'CF-Access-Client-Secret': 's' };

function answer(body, status = 200) {
  return { ok: status >= 200 && status < 300, status, json: async () => body };
}

function clock(start = 1000) {
  const time = { now: start };
  time.read = () => time.now;
  return time;
}

class FakeWindow {
  constructor(options) {
    FakeWindow.made.push(this);
    this.options = options;
    this.loaded = null;
    this.menuBar = null;
    this.handlers = {};
    this.requestHooks = [];
    this.loadResult = Promise.resolve();
    this.webContents = {
      session: {
        webRequest: {
          onBeforeSendHeaders: (filter, hook) => this.requestHooks.push({ filter, hook }),
          onBeforeRedirect: (listener) => { this.redirected = listener; },
        },
        setPermissionRequestHandler: (handler) => { this.permissionRequest = handler; },
        setPermissionCheckHandler: (handler) => { this.permissionCheck = handler; },
      },
      setWindowOpenHandler: (handler) => { this.openHandler = handler; },
      on: (name, handler) => { this.handlers[name] = handler; },
    };
  }

  setMenuBarVisibility(visible) { this.menuBar = visible; }

  loadURL(url) { this.loaded = url; return this.loadResult; }
}
FakeWindow.made = [];

function sent(window, url, requestHeaders = { Accept: '*/*' }, extra = {}) {
  let result;
  window.requestHooks[0].hook({ url, requestHeaders, ...extra }, (change) => { result = change.requestHeaders; });
  return result;
}

function blockable() {
  return { prevented: false, preventDefault() { this.prevented = true; } };
}

function open(page = AWAY_PAGE, headers = AWAY_HEADERS, extra = {}) {
  FakeWindow.made.length = 0;
  const link = { url: page, headers };
  const auth = artybox.createBrainAuth({ ...link, now: extra.now });
  const window = artybox.openWindow({ BrowserWindow: FakeWindow, link, auth, icon: 'icon.png', ...extra });
  return { window, auth };
}

test('only pages under /artybox/ on http or https count as ArtyBox', () => {
  assert.equal(artybox.isArtyboxPage('https://arty.example/artybox/'), true);
  for (const other of ['https://arty.example/ios/', 'https://arty.example/', 'file:///artybox/', 'javascript:alert(1)', 'nonsense', undefined]) {
    assert.equal(artybox.isArtyboxPage(other), false, String(other));
  }
});

test('navigation stays on the same origin and under /artybox/', () => {
  const page = 'https://arty.example/artybox/';
  assert.equal(artybox.stayedOnArtybox(page, 'https://arty.example/artybox/assets/x.js'), true);
  assert.equal(artybox.stayedOnArtybox(page, 'https://other.example/artybox/'), false);
  assert.equal(artybox.stayedOnArtybox(page, 'https://arty.example/ios/'), false);
  assert.equal(artybox.stayedOnArtybox(page, 'https://arty.example.evil.test/artybox/'), false);
  assert.equal(artybox.stayedOnArtybox(page, 'not a url'), false);
});

test('the window is sandboxed with only the desktop flag preload, no node and its own in-memory session', () => {
  const { webPreferences } = artybox.windowOptions('icon.png');
  assert.equal(webPreferences.nodeIntegration, false);
  assert.equal(webPreferences.contextIsolation, true);
  assert.equal(webPreferences.sandbox, true);
  assert.equal(webPreferences.preload, path.join(appFolder, 'artybox-preload.js'));
  assert.equal(webPreferences.partition, 'artybox');
});

test('the window loads the plain page, with no key anywhere in the address', () => {
  const { window } = open();
  assert.equal(window.loaded, AWAY_PAGE);
  assert.doesNotMatch(window.loaded, /#|k-1|id\.access|Bearer/);
  assert.equal(window.menuBar, false);
  assert.deepEqual(window.openHandler(), { action: 'deny' });
});

test('the key goes only to the chat and character paths of the exact brain origin', () => {
  const { window } = open(HOME_PAGE, KEY);
  assert.deepEqual(window.requestHooks[0].filter, { urls: ['http://192.0.2.7:8081/*'] });
  assert.deepEqual(sent(window, 'http://192.0.2.7:8081/v1/chat/completions'), { Accept: '*/*', Authorization: 'Bearer k-1' });
  assert.deepEqual(sent(window, 'http://192.0.2.7:8081/v1/artybox/character'), { Accept: '*/*', Authorization: 'Bearer k-1' });
  for (const other of [
    'http://192.0.2.7:8081/artybox/', 'http://192.0.2.7:8081/artybox/assets/x.js', 'http://192.0.2.7:8081/v1/memory',
    'http://192.0.2.7:8081/artybox/avatar.vrm', 'http://192.0.2.7:8081/v1/artybox/character/x', 'http://192.0.2.7:8081/v1/artybox/outfits',
    'http://192.0.2.7:8081/v1/chat/completions/x', 'http://192.0.2.7:8082/v1/chat/completions', 'https://192.0.2.7:8081/v1/chat/completions',
    'http://192.0.2.7.evil.test:8081/v1/chat/completions', 'not a url',
  ]) {
    assert.deepEqual(sent(window, other), { Accept: '*/*' }, other);
  }
});

test('the key goes to the owner characters list and to a character id from it, and no wider', () => {
  const { window } = open(HOME_PAGE, KEY);
  const id = '0123456789abcdef';
  assert.deepEqual(sent(window, 'http://192.0.2.7:8081/v1/artybox/characters'), { Accept: '*/*', Authorization: 'Bearer k-1' });
  assert.deepEqual(sent(window, `http://192.0.2.7:8081/v1/artybox/characters/${id}`), { Accept: '*/*', Authorization: 'Bearer k-1' });
  for (const other of [
    'http://192.0.2.7:8081/v1/artybox/characters/', `http://192.0.2.7:8081/v1/artybox/characters/${id}/x`,
    `http://192.0.2.7:8081/v1/artybox/characters/${id.toUpperCase()}`, `http://192.0.2.7:8081/v1/artybox/characters/${id}0`,
    'http://192.0.2.7:8081/v1/artybox/characters/x', 'http://192.0.2.7:8081/v1/artybox/characters/%2e%2e',
    `http://192.0.2.7:8081/artybox/v1/artybox/characters/${id}`, `http://192.0.2.7:8082/v1/artybox/characters/${id}`,
    'http://192.0.2.7:8081/v1/artybox/charactersx',
  ]) {
    assert.deepEqual(sent(window, other), { Accept: '*/*' }, other);
  }
});

const TURN = '3f2b8c1e-9a4d-4e6f-b1c2-0d9e8f7a6b5c';
const post = (window, url, method = 'POST') => sent(window, url, { Accept: '*/*' }, { method });

test('the key goes to a POST that speaks a sentence or stops a turn, on the exact brain origin', () => {
  const { window } = open(HOME_PAGE, KEY);
  for (const url of ['http://192.0.2.7:8081/v1/speech', `http://192.0.2.7:8081/v1/chat/turns/${TURN}/stop`]) {
    assert.deepEqual(post(window, url), { Accept: '*/*', Authorization: 'Bearer k-1' }, url);
    for (const method of ['GET', 'PUT', 'DELETE', 'OPTIONS', 'post', undefined]) {
      assert.deepEqual(post(window, url, method === undefined ? null : method), { Accept: '*/*' }, `${method} ${url}`);
    }
  }
});

test('look-alikes of the speech and turn stop paths get no key', () => {
  const { window } = open(HOME_PAGE, KEY);
  const base = 'http://192.0.2.7:8081';
  const stop = `/v1/chat/turns/${TURN}/stop`;
  for (const other of [
    '/v1/speech/', '/v1/speech/x', '/v1/speechx', '/v1//speech', '/v1/speech?x=1', '/v1/speech?', '/v1/speech#x', '/v1%2Fspeech',
    '/V1/speech', '/artybox/v1/speech', `${stop}/`, `${stop}/x`, `${stop}?x=1`, `${stop}?`, `${stop}#x`, `${stop}ped`,
    `/v1/chat/turns/${TURN}`, `/v1/chat/turns/${TURN}/trace`, `/v1/chat/turns/${TURN.toUpperCase()}/stop`,
    `/v1/chat/turns/${TURN}0/stop`, `/v1/chat/turns/${TURN.slice(1)}/stop`, '/v1/chat/turns//stop', '/v1/chat/turns/abc/stop',
    `/v1/chat/turns/${TURN}%2Fstop`, `/v1/chat/turns/${TURN}%2F..%2Fx/stop`, `/v1/chat/turns/x/${TURN}/stop`,
    `/v1/chat/turns/${TURN}.json/stop`, '/v1/chat/turns/../stop', `/v1/chat/turns/${TURN}/../../../memory`,
    `/v1/chat/turns/${TURN}%00/stop`,
  ]) {
    assert.deepEqual(post(window, `${base}${other}`), { Accept: '*/*' }, other);
  }
  for (const other of [
    `http://192.0.2.7:8082${stop}`, `https://192.0.2.7:8081${stop}`, `http://192.0.2.7.evil.test:8081${stop}`,
    `http://u:p@192.0.2.7:8081${stop}`, 'http://192.0.2.7:8082/v1/speech', 'http://evil.test/v1/speech',
  ]) {
    assert.deepEqual(post(window, other), { Accept: '*/*' }, other);
  }
});

test('the key goes to a GET of the job list and to nothing near it', () => {
  const { window } = open(HOME_PAGE, KEY);
  const base = 'http://192.0.2.7:8081';
  const jobs = `${base}/v1/artybox/jobs`;
  assert.deepEqual(post(window, jobs, 'GET'), { Accept: '*/*', Authorization: 'Bearer k-1' });
  for (const method of ['POST', 'PUT', 'DELETE', 'OPTIONS', 'HEAD', 'get', undefined]) {
    assert.deepEqual(post(window, jobs, method === undefined ? null : method), { Accept: '*/*' }, String(method));
  }
  for (const other of [
    `${jobs}/`, `${jobs}/x`, `${jobs}x`, `${jobs}?x=1`, `${jobs}?`, `${jobs}#x`, `${jobs}%2Fx`, `${base}/v1/artybox//jobs`,
    `${base}/V1/artybox/jobs`, `${base}/v1/artybox%2Fjobs`, `${base}/v1/artybox/%6Aobs`, `${base}/v1/artybox/job`, `${base}/v1/jobs`, `${base}/v1/tasks`,
    `${base}/v1/chat/jobs`, `${base}/artybox/v1/artybox/jobs`, 'http://192.0.2.7:8082/v1/artybox/jobs', 'https://192.0.2.7:8081/v1/artybox/jobs',
    'http://192.0.2.7.evil.test:8081/v1/artybox/jobs', 'http://u:p@192.0.2.7:8081/v1/artybox/jobs', 'http://evil.test/v1/artybox/jobs',
  ]) {
    assert.deepEqual(post(window, other, 'GET'), { Accept: '*/*' }, other);
  }
});

test('the key goes to the memory panel routes, each with its own methods, and to nothing near them', () => {
  const { window } = open(HOME_PAGE, KEY);
  const base = 'http://192.0.2.7:8081';
  const memory = `${base}/v1/artybox/memory`;
  const fact = `${memory}/facts/${'0123456789abcdef'.repeat(2)}`;
  const allowed = [[memory, ['GET']], [`${memory}/facts`, ['GET']], [fact, ['PATCH', 'DELETE']], [`${memory}/undo`, ['POST']]];
  for (const [url, methods] of allowed) {
    for (const method of ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'HEAD', 'patch', 'delete', null]) {
      const expected = methods.includes(method) ? { Accept: '*/*', Authorization: 'Bearer k-1' } : { Accept: '*/*' };
      assert.deepEqual(post(window, url, method), expected, `${method} ${url}`);
    }
    for (const other of [`${url}/`, `${url}/x`, `${url}x`, `${url}?via=web`, `${url}?`, `${url}#x`, `${url}%2Fx`, url.replace('/artybox/', '/artybox//'),
      url.replace('/v1/', '/V1/'), url.replace('memory', '%6Demory'), url.replace(':8081', ':8082'), url.replace('http:', 'https:'),
      url.replace('192.0.2.7', '192.0.2.7.evil.test'), url.replace('//', '//u:p@'), url.replace('/artybox/', '/')]) {
      for (const method of methods) assert.deepEqual(post(window, other, method), { Accept: '*/*' }, `${method} ${other}`);
    }
  }
  for (const id of ['fact_1', '0'.repeat(31), '0'.repeat(33), 'A'.repeat(32), `${'0'.repeat(32)}%00`, '..']) {
    assert.deepEqual(post(window, `${memory}/facts/${id}`, 'DELETE'), { Accept: '*/*' }, id);
  }
});

test('the key goes to a GET of the add-on list and of an add-on id from it, and to nothing near them', () => {
  const { window } = open(HOME_PAGE, KEY);
  const list = 'http://192.0.2.7:8081/v1/artybox/addons';
  const one = `${list}/0123456789abcdef`;
  for (const url of [list, one]) {
    for (const method of ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'HEAD', 'get', null]) {
      const expected = method === 'GET' ? { Accept: '*/*', Authorization: 'Bearer k-1' } : { Accept: '*/*' };
      assert.deepEqual(post(window, url, method), expected, `${method} ${url}`);
    }
    for (const other of [`${url}/`, `${url}/x`, `${url}x`, `${url}?x=1`, `${url}?`, `${url}#x`, `${url}%2Fx`, url.replace('/artybox/', '/artybox//'),
      url.replace('/v1/', '/V1/'), url.replace('addons', '%61ddons'), url.replace(':8081', ':8082'), url.replace('http:', 'https:'),
      url.replace('192.0.2.7', '192.0.2.7.evil.test'), url.replace('//', '//u:p@'), url.replace('/artybox/', '/'), url.replace('/v1/', '/artybox/v1/')]) {
      assert.deepEqual(post(window, other, 'GET'), { Accept: '*/*' }, other);
    }
  }
  for (const id of ['Red-Hat.glb', '0'.repeat(15), '0'.repeat(17), 'A'.repeat(16), `${'0'.repeat(16)}%00`, '..', '%2e%2e']) {
    assert.deepEqual(post(window, `${list}/${id}`, 'GET'), { Accept: '*/*' }, id);
  }
});

test('the headers the page itself sends to the add-ons and the memory panel stay on the request', () => {
  const { window } = open(HOME_PAGE, KEY);
  const base = 'http://192.0.2.7:8081/v1/artybox';
  const fact = `${base}/memory/facts/${'0123456789abcdef'.repeat(2)}`;
  for (const [url, method, own] of [[`${base}/addons`, 'GET', { 'X-ArtyBox-Own-Page': '1' }],
    [fact, 'PATCH', { 'If-Match': '"v1"', 'X-Arty-Via': 'desktop' }], [fact, 'DELETE', { 'If-Match': '"v1"', 'X-Arty-Via': 'desktop' }]]) {
    assert.deepEqual(sent(window, url, own, { method }), { ...own, Authorization: 'Bearer k-1' }, `${method} ${url}`);
  }
});

test('a request that was redirected never carries the key', () => {
  const { window } = open();
  const speech = 'https://arty.example/v1/speech';
  window.redirected({ id: 7, redirectURL: speech });
  const after = sent(window, speech, { Accept: '*/*', Authorization: 'Bearer k-1' }, { id: 7, method: 'POST' });
  assert.deepEqual(after, { Accept: '*/*', 'CF-Access-Client-Id': 'id.access', 'CF-Access-Client-Secret': 's' });
  assert.deepEqual(sent(window, speech, { Accept: '*/*' }, { id: 8, method: 'POST' }), { Accept: '*/*', ...AWAY_HEADERS });
});

test('the preload hands the page only a frozen desktop flag and no way to reach the app', () => {
  const Module = require('node:module');
  const exposed = [];
  const fakeElectron = { contextBridge: { exposeInMainWorld: (name, value) => exposed.push([name, value]) } };
  const realLoad = Module._load;
  Module._load = (request, ...rest) => (request === 'electron' ? fakeElectron : realLoad(request, ...rest));
  try {
    const preload = path.join(appFolder, 'artybox-preload.js');
    delete require.cache[preload];
    require(preload);
  } finally {
    Module._load = realLoad;
  }
  assert.equal(exposed.length, 1);
  const [name, value] = exposed[0];
  assert.equal(name, 'ArtyBoxDesktop');
  assert.deepEqual(value, { desktop: true });
  assert.ok(Object.isFrozen(value));
  assert.doesNotMatch(read('artybox-preload.js'), /ipcRenderer|require\('(?!electron')/);
});

test('the preload is packaged with the app', () => {
  assert.ok(JSON.parse(read('package.json')).build.files.includes('artybox-preload.js'));
});

test('away from home the Access token goes to every request on the brain origin, the key only to the API paths', () => {
  const { window } = open();
  assert.deepEqual(sent(window, 'https://arty.example/artybox/assets/x.js'), { Accept: '*/*', 'CF-Access-Client-Id': 'id.access', 'CF-Access-Client-Secret': 's' });
  assert.deepEqual(sent(window, 'https://arty.example/v1/chat/completions'), { Accept: '*/*', ...AWAY_HEADERS });
  assert.deepEqual(sent(window, 'https://arty.example/v1/artybox/character'), { Accept: '*/*', ...AWAY_HEADERS });
  assert.deepEqual(sent(window, 'https://other.example/v1/chat/completions'), { Accept: '*/*' });
  assert.deepEqual(sent(window, 'https://other.example/v1/artybox/character'), { Accept: '*/*' });
});

test('a redirect off the page origin is blocked and reported once, without the address', () => {
  const blocked = [];
  const { window } = open(AWAY_PAGE, AWAY_HEADERS, { onBlocked: (message) => blocked.push(message) });
  const toLogin = blockable();
  window.handlers['will-redirect'](toLogin, 'https://team.cloudflareaccess.com/cdn-cgi/access/login/arty.example?kid=1');
  assert.equal(toLogin.prevented, true);
  assert.match(blocked[0], /Cloudflare Access/);
  assert.doesNotMatch(blocked[0], /kid=1/);
  const again = blockable();
  window.handlers['will-redirect'](again, 'https://team.cloudflareaccess.com/other');
  assert.equal(again.prevented, true);
  assert.equal(blocked.length, 1);
  const other = open(HOME_PAGE, KEY, { onBlocked: (message) => blocked.push(message) }).window;
  const elsewhere = blockable();
  other.handlers['will-redirect'](elsewhere, 'http://localhost:18083/landing');
  assert.equal(elsewhere.prevented, true);
  assert.match(blocked[1], /localhost/);
  const inside = blockable();
  other.handlers['will-redirect'](inside, 'http://192.0.2.7:8081/artybox/index.html');
  assert.equal(inside.prevented, false);
});

test('navigation and frame navigation away from ArtyBox are blocked', () => {
  const { window } = open();
  const away = blockable();
  window.handlers['will-navigate'](away, 'https://other.example/');
  assert.equal(away.prevented, true);
  const stay = blockable();
  window.handlers['will-navigate'](stay, 'https://arty.example/artybox/assets/x.js');
  assert.equal(stay.prevented, false);
  const frame = Object.assign(blockable(), { url: 'https://other.example/frame' });
  window.handlers['will-frame-navigate'](frame);
  assert.equal(frame.prevented, true);
});

test('a load that fails is reported, without the key', async () => {
  const problems = [];
  FakeWindow.made.length = 0;
  const link = { url: HOME_PAGE, headers: KEY };
  class Failing extends FakeWindow {
    loadURL(url) { this.loaded = url; return Promise.reject(new Error(`ERR_CONNECTION_REFUSED (-102) loading '${url}'`)); }
  }
  artybox.openWindow({ BrowserWindow: Failing, link, auth: artybox.createBrainAuth(link), icon: 'i', onBlocked: (message) => problems.push(message) });
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(problems.length, 1);
  assert.match(problems[0], /could not load/);
  assert.doesNotMatch(problems[0], /k-1/);
});

test('every permission is denied, except microphone audio for an https or loopback brain', () => {
  const ask = (window, permission, details) => {
    let granted;
    window.permissionRequest({}, permission, (answer) => { granted = answer; }, details);
    return granted;
  };
  const away = open().window;
  const top = { requestingUrl: 'https://arty.example/artybox/', isMainFrame: true };
  for (const permission of ['notifications', 'geolocation', 'clipboard-read', 'midi', 'openExternal', 'fullscreen', 'pointerLock']) {
    assert.equal(ask(away, permission, top), false, permission);
    assert.equal(away.permissionCheck({}, permission, 'https://arty.example', top), false, permission);
  }
  assert.equal(ask(away, 'media', { ...top, mediaTypes: ['audio'] }), true);
  assert.equal(ask(away, 'media', { ...top, mediaTypes: ['video'] }), false);
  assert.equal(ask(away, 'media', { ...top, mediaTypes: ['audio', 'video'] }), false);
  assert.equal(ask(away, 'media', { ...top, mediaTypes: [] }), false);
  assert.equal(ask(away, 'media', { requestingUrl: 'https://other.example/', isMainFrame: true, mediaTypes: ['audio'] }), false);
  assert.equal(ask(away, 'media', { ...top, isMainFrame: false, mediaTypes: ['audio'] }), false);
  assert.equal(away.permissionCheck({}, 'media', 'https://arty.example', { requestingUrl: 'https://arty.example/artybox/', mediaType: 'audio' }), true);
  assert.equal(away.permissionCheck({}, 'media', 'https://arty.example', { requestingUrl: 'https://arty.example/artybox/', mediaType: 'video' }), false);
  const plainHome = open(HOME_PAGE, KEY).window;
  assert.equal(ask(plainHome, 'media', { requestingUrl: HOME_PAGE, isMainFrame: true, mediaTypes: ['audio'] }), false);
  const loopback = open('http://127.0.0.1:8081/artybox/?native=1', KEY).window;
  assert.equal(ask(loopback, 'media', { requestingUrl: 'http://127.0.0.1:8081/artybox/', isMainFrame: true, mediaTypes: ['audio'] }), true);
});

test('the key stops when the last proof is too old, and comes back with a fresh one', () => {
  const time = clock();
  const { window, auth } = open(HOME_PAGE, KEY, { now: time.read });
  const chat = 'http://192.0.2.7:8081/v1/chat/completions';
  assert.equal(sent(window, chat).Authorization, 'Bearer k-1');
  time.now += artybox.PROOF_LIFETIME_MS + 1;
  assert.equal(sent(window, chat).Authorization, undefined);
  assert.equal(auth.confirm({ url: HOME_PAGE, headers: KEY }), true);
  assert.equal(sent(window, chat).Authorization, 'Bearer k-1');
});

test('a re-check that lands on another address or fails stops the key for good', async () => {
  const losses = [];
  const timers = [];
  const schedule = (run, ms) => { timers.push({ run, ms }); return timers.length; };
  const cancelled = [];
  const moved = open(HOME_PAGE, KEY);
  const proving = artybox.keepProving({
    auth: moved.auth, fetchLink: async () => ({ url: AWAY_PAGE, headers: AWAY_HEADERS }), onLost: (message) => losses.push(message), schedule, cancel: (id) => cancelled.push(id),
  });
  assert.equal(timers[0].ms, artybox.RECHECK_MS);
  await proving.recheck();
  assert.equal(moved.auth.isRevoked(), true);
  assert.equal(sent(moved.window, 'http://192.0.2.7:8081/v1/chat/completions').Authorization, undefined);
  assert.match(losses[0], /different address/);
  assert.deepEqual(cancelled, [1]);
  assert.equal(moved.auth.confirm({ url: HOME_PAGE, headers: KEY }), false);

  const failed = open(HOME_PAGE, KEY);
  const unproven = artybox.keepProving({
    auth: failed.auth, fetchLink: async () => { throw new Error('the brain did not prove it holds the key'); }, onLost: (message) => losses.push(message), schedule, cancel: () => {},
  });
  await unproven.recheck();
  assert.equal(failed.auth.isRevoked(), true);
  assert.match(losses[1], /could not be confirmed/);
});

test('a re-check on the same brain keeps the key going', async () => {
  const time = clock();
  const kept = open(HOME_PAGE, KEY, { now: time.read });
  const proving = artybox.keepProving({ auth: kept.auth, fetchLink: async () => ({ url: HOME_PAGE, headers: KEY }), onLost: () => assert.fail('lost'), schedule: () => 1, cancel: () => {} });
  time.now += artybox.PROOF_LIFETIME_MS - 1;
  await proving.recheck();
  time.now += artybox.PROOF_LIFETIME_MS - 1;
  assert.equal(sent(kept.window, 'http://192.0.2.7:8081/v1/chat/completions').Authorization, 'Bearer k-1');
  proving.stop();
});

test('the link comes from the local service with the window token', async () => {
  const calls = [];
  const fetch = async (url, options) => {
    calls.push({ url, headers: options.headers });
    return answer({ url: AWAY_PAGE, headers: AWAY_HEADERS });
  };
  const link = await artybox.fetchLink({ fetch, bridgeUrl: 'http://127.0.0.1:8765', token: 'tok' });
  assert.deepEqual(link, { url: AWAY_PAGE, headers: AWAY_HEADERS });
  assert.deepEqual(calls, [{ url: 'http://127.0.0.1:8765/artybox-link', headers: { 'X-Arty-Token': 'tok' } }]);
});

test('the service error is passed on, and a link with a secret in it or odd headers is refused', async () => {
  const refuse = async () => answer({ error: 'This computer is not connected to an Arty yet.' }, 400);
  await assert.rejects(artybox.fetchLink({ fetch: refuse, bridgeUrl: 'http://127.0.0.1:8765', token: 't' }), /not connected/);
  const silent = async () => ({ ok: false, status: 500, json: async () => { throw new SyntaxError('no json'); } });
  await assert.rejects(artybox.fetchLink({ fetch: silent, bridgeUrl: 'http://127.0.0.1:8765', token: 't' }), /answered 500/);
  for (const url of ['https://evil.example/login', 'https://arty.example/artybox/#arty=abc', 'https://arty.example/artybox/?native=1#arty=abc',
    'https://arty.example/artybox/?native=1&key=k', 'https://u:p@arty.example/artybox/?native=1', 'https://arty.example/artybox/']) {
    const given = async () => answer({ url, headers: KEY });
    await assert.rejects(artybox.fetchLink({ fetch: given, bridgeUrl: 'http://127.0.0.1:8765', token: 't' }), /did not give an ArtyBox address/, url);
  }
  for (const headers of [undefined, {}, { Cookie: 'x', ...KEY }, { Authorization: 5 }, { 'CF-Access-Client-Id': 'id' }, [KEY]]) {
    const given = async () => answer({ url: AWAY_PAGE, headers });
    await assert.rejects(artybox.fetchLink({ fetch: given, bridgeUrl: 'http://127.0.0.1:8765', token: 't' }), /did not give ArtyBox its key/, JSON.stringify(headers));
  }
});

test('the tray has an ArtyBox item, the window is re-checked on wake, and the installer ships the module', () => {
  const main = read('main.js');
  assert.match(main, /label: 'ArtyBox', click: openArtybox/);
  assert.match(main, /artyboxWindow\.keepProving\(/);
  assert.match(main, /powerMonitor\.on\('resume'/);
  assert.ok(JSON.parse(read('package.json')).build.files.includes('artybox-window.js'));
});
