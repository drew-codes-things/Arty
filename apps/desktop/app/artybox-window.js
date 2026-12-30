'use strict';

const path = require('node:path');

const ARTYBOX_PATH = '/artybox/';
const NATIVE_SEARCH = '?native=1';
const KEYED_PATHS = new Set(['/v1/chat/completions', '/v1/artybox/character', '/v1/artybox/characters']);
const KEYED_CHARACTER_PATH = /^\/v1\/artybox\/characters\/[0-9a-f]{16}$/;
const KEYED_GET_PATHS = new Set(['/v1/artybox/jobs', '/v1/artybox/addons', '/v1/artybox/memory', '/v1/artybox/memory/facts']);
const KEYED_ADDON_PATH = /^\/v1\/artybox\/addons\/[0-9a-f]{16}$/;
const KEYED_FACT_PATH = /^\/v1\/artybox\/memory\/facts\/[0-9a-f]{32}$/;
const KEYED_FACT_METHODS = new Set(['PATCH', 'DELETE']);
const KEYED_POST_PATH = /^\/v1\/(speech|artybox\/memory\/undo|chat\/turns\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\/stop)$/;
const DESKTOP_PRELOAD = path.join(__dirname, 'artybox-preload.js');
const KEY_HEADER = 'Authorization';
const ACCESS_HEADERS = ['CF-Access-Client-Id', 'CF-Access-Client-Secret'];
const HANDED_HEADERS = new Set([KEY_HEADER, ...ACCESS_HEADERS]);
const WINDOW_SIZE = { width: 1100, height: 760 };
const MIN_SIZE = { width: 480, height: 480 };
const SESSION_PARTITION = 'artybox';
const LINK_TIMEOUT_MS = 10000;
const RECHECK_MS = 10000;
const PROOF_LIFETIME_MS = 25000;
const MICROPHONE_PERMISSION = 'media';
const MICROPHONE_MEDIA = 'audio';
const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]']);
const ACCESS_LOGIN_SUFFIX = '.cloudflareaccess.com';

function parseUrl(text) {
  try {
    return new URL(text);
  } catch {
    return null;
  }
}

function isArtyboxPage(text) {
  const url = parseUrl(text);
  return url !== null && (url.protocol === 'http:' || url.protocol === 'https:') && url.pathname.startsWith(ARTYBOX_PATH);
}

function stayedOnArtybox(pageUrl, targetUrl) {
  const page = parseUrl(pageUrl);
  const target = parseUrl(targetUrl);
  return page !== null && target !== null && target.origin === page.origin && isArtyboxPage(targetUrl);
}

function isPlainPageAddress(text) {
  const url = parseUrl(text);
  return url !== null && isArtyboxPage(text) && url.hash === '' && url.username === '' && url.password === '' && url.search === NATIVE_SEARCH;
}

function isKeyedPath(pathname) {
  return KEYED_PATHS.has(pathname) || KEYED_CHARACTER_PATH.test(pathname);
}

function isPlainPath(url) {
  return url.href === `${url.origin}${url.pathname}`;
}

function isKeyedGet(url, method) {
  return method === 'GET' && isPlainPath(url) && (KEYED_GET_PATHS.has(url.pathname) || KEYED_ADDON_PATH.test(url.pathname));
}

function isKeyedPost(url, method) {
  return method === 'POST' && isPlainPath(url) && KEYED_POST_PATH.test(url.pathname);
}

function isKeyedFactChange(url, method) {
  return KEYED_FACT_METHODS.has(method) && isPlainPath(url) && KEYED_FACT_PATH.test(url.pathname);
}

function isKeyed(url, method) {
  return isKeyedPath(url.pathname) || isKeyedGet(url, method) || isKeyedPost(url, method) || isKeyedFactChange(url, method);
}

function handedHeaders(raw) {
  if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const entries = Object.entries(raw);
  const wellFormed = entries.every(([name, value]) => HANDED_HEADERS.has(name) && typeof value === 'string' && value !== '');
  return wellFormed && typeof raw[KEY_HEADER] === 'string' ? Object.fromEntries(entries) : null;
}

async function fetchLink({ fetch, bridgeUrl, token }) {
  const response = await fetch(`${bridgeUrl}/artybox-link`, { headers: { 'X-Arty-Token': token }, signal: AbortSignal.timeout(LINK_TIMEOUT_MS) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || `Arty's local service answered ${response.status}.`);
  if (!isPlainPageAddress(body.url)) throw new Error('Arty’s local service did not give an ArtyBox address.');
  const headers = handedHeaders(body.headers);
  if (!headers) throw new Error('Arty’s local service did not give ArtyBox its key.');
  return { url: body.url, headers };
}

function createBrainAuth({ url, headers, now = Date.now }) {
  const origin = new URL(url).origin;
  let proven = { headers, at: now() };

  function headersFor(requestUrl, method) {
    if (proven === null || now() - proven.at > PROOF_LIFETIME_MS) return {};
    const target = parseUrl(requestUrl);
    if (target === null || target.origin !== origin) return {};
    const extra = {};
    for (const name of ACCESS_HEADERS) if (proven.headers[name]) extra[name] = proven.headers[name];
    if (isKeyed(target, method)) extra[KEY_HEADER] = proven.headers[KEY_HEADER];
    return extra;
  }

  function confirm(link) {
    if (proven === null || new URL(link.url).origin !== origin) {
      proven = null;
      return false;
    }
    proven = { headers: link.headers, at: now() };
    return true;
  }

  return { origin, headersFor, confirm, revoke: () => { proven = null; }, isRevoked: () => proven === null };
}

function keepProving({ auth, fetchLink: relink, onLost, schedule = setInterval, cancel = clearInterval }) {
  let stopped = false;
  let timer = null;

  function stop() {
    stopped = true;
    cancel(timer);
  }

  function lose(message) {
    auth.revoke();
    if (stopped) return;
    stop();
    onLost(message);
  }

  async function recheck() {
    if (stopped) return;
    let link;
    try {
      link = await relink();
    } catch (error) {
      lose(`Arty’s brain could not be confirmed again (${error.message}), so ArtyBox stopped sending the key. Open ArtyBox again from the tray.`);
      return;
    }
    if (!auth.confirm(link)) lose('Arty is now reached at a different address, so ArtyBox stopped sending the key. Open ArtyBox again from the tray.');
  }

  timer = schedule(recheck, RECHECK_MS);
  return { recheck, stop };
}

function microphoneAllowedFor(origin) {
  const url = parseUrl(origin);
  if (url === null) return false;
  return url.protocol === 'https:' || (url.protocol === 'http:' && LOOPBACK_HOSTS.has(url.hostname));
}

function onlyAudio(details) {
  if (Array.isArray(details.mediaTypes)) return details.mediaTypes.length > 0 && details.mediaTypes.every((type) => type === MICROPHONE_MEDIA);
  return details.mediaType === MICROPHONE_MEDIA;
}

function permissionGranted(origin, permission, details) {
  if (permission !== MICROPHONE_PERMISSION || !microphoneAllowedFor(origin)) return false;
  if (details.isMainFrame === false) return false;
  return parseUrl(details.requestingUrl)?.origin === origin && onlyAudio(details);
}

function blockedRedirectMessage(target) {
  const host = parseUrl(target)?.host ?? 'another address';
  if (host.endsWith(ACCESS_LOGIN_SUFFIX)) {
    return 'Cloudflare Access sent ArtyBox to its login page, so the window stopped there. Check the Cloudflare service token under Connect to another Arty.';
  }
  return `Arty’s address sent ArtyBox to ${host}, which is not Arty, so the window stopped there.`;
}

function windowOptions(icon) {
  return {
    ...WINDOW_SIZE,
    minWidth: MIN_SIZE.width,
    minHeight: MIN_SIZE.height,
    title: 'ArtyBox',
    icon,
    autoHideMenuBar: true,
    webPreferences: { contextIsolation: true, nodeIntegration: false, sandbox: true, partition: SESSION_PARTITION, preload: DESKTOP_PRELOAD },
  };
}

function guardSession(session, auth) {
  const redirected = new Set();
  session.webRequest.onBeforeRedirect((details) => redirected.add(details.id));
  session.webRequest.onBeforeSendHeaders({ urls: [`${auth.origin}/*`] }, (details, callback) => {
    const requestHeaders = { ...details.requestHeaders, ...auth.headersFor(details.url, details.method) };
    if (redirected.has(details.id)) delete requestHeaders[KEY_HEADER];
    callback({ requestHeaders });
  });
  session.setPermissionRequestHandler((contents, permission, callback, details) => callback(permissionGranted(auth.origin, permission, details ?? {})));
  session.setPermissionCheckHandler((contents, permission, requestingOrigin, details) =>
    permissionGranted(auth.origin, permission, { requestingUrl: requestingOrigin, ...details }));
}

function openWindow({ BrowserWindow, link, auth, icon, onBlocked = () => {} }) {
  const window = new BrowserWindow(windowOptions(icon));
  const { webContents } = window;
  let reported = false;
  const report = (message) => {
    if (reported) return;
    reported = true;
    onBlocked(message);
  };
  guardSession(webContents.session, auth);
  webContents.setWindowOpenHandler(() => ({ action: 'deny' }));
  webContents.on('will-navigate', (event, target) => {
    if (!stayedOnArtybox(link.url, target)) event.preventDefault();
  });
  webContents.on('will-frame-navigate', (event) => {
    if (!stayedOnArtybox(link.url, event.url)) event.preventDefault();
  });
  webContents.on('will-redirect', (event, target) => {
    if (stayedOnArtybox(link.url, target)) return;
    event.preventDefault();
    report(blockedRedirectMessage(target));
  });
  window.setMenuBarVisibility(false);
  Promise.resolve(window.loadURL(link.url)).catch((error) => {
    report(`ArtyBox could not load from ${new URL(link.url).host}: ${error.code || error.message}`);
  });
  return window;
}

module.exports = {
  ARTYBOX_PATH,
  PROOF_LIFETIME_MS,
  RECHECK_MS,
  createBrainAuth,
  fetchLink,
  isArtyboxPage,
  keepProving,
  openWindow,
  permissionGranted,
  stayedOnArtybox,
  windowOptions,
};
