'use strict';

const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const RENDERER = path.join(__dirname, '..', 'renderer');
const SCRIPTS = ['bridge.js', 'sites.js', 'phones.js', 'questions.js', 'resultcards.js', 'pictures.js', 'turnstatus.js', 'steps.js', 'stepsview.js', 'markdown.js', 'messagestamp.js', 'presenting.js', 'replymode.js', 'poller.js',
  'holds.js', 'waitnote.js', 'later.js', 'undolist.js', 'recentmemory.js', 'memoryask.js', 'ratings.js', 'ratingreason.js', 'wakewords.js', 'watchsettings.js', 'iphonepages.js', 'artypages.js', 'checkins.js', 'app.js'];

function matches(element, compound) {
  const negated = [...compound.matchAll(/:not\(([^)]*)\)/g)];
  if (negated.some(([, inner]) => matches(element, inner))) return false;
  const plain = compound.replace(/:not\([^)]*\)/g, '');
  const parts = plain.match(/[#.]?[A-Za-z0-9_-]+/g) || [];
  return parts.every((part) => {
    if (part.startsWith('#')) return element.id === part.slice(1);
    if (part.startsWith('.')) return element.classList.contains(part.slice(1));
    return element.tag === part.toLowerCase();
  });
}

class FakeClassList {
  constructor() { this.names = new Set(); }
  add(...names) { names.forEach((name) => this.names.add(name)); }
  remove(...names) { names.forEach((name) => this.names.delete(name)); }
  contains(name) { return this.names.has(name); }
  toggle(name, force) {
    const on = force === undefined ? !this.names.has(name) : Boolean(force);
    if (on) this.names.add(name); else this.names.delete(name);
    return on;
  }
}

class FakeElement {
  constructor(tag, id = '') {
    this.tag = String(tag).toLowerCase();
    this.id = id;
    this.children = [];
    this.parent = null;
    this.attrs = {};
    this.dataset = {};
    this.classList = new FakeClassList();
    this.listeners = {};
    this.hidden = false;
    this.disabled = false;
    this.value = '';
    this.title = '';
    this.own = '';
    this.scrollTop = 0;
    this.scrollHeight = 0;
    this.style = { setProperty() {} };
  }

  get className() { return [...this.classList.names].join(' '); }
  set className(value) { this.classList = new FakeClassList(); this.classList.add(...String(value).split(/\s+/).filter(Boolean)); }
  get textContent() { return this.own + this.children.map((child) => child.textContent).join(''); }
  set textContent(value) { this.children.forEach((child) => { child.parent = null; }); this.children = []; this.own = String(value); }
  set innerHTML(value) { this.textContent = ''; this.html = value; }
  get parentElement() { return this.parent; }
  get isConnected() { return this.parent ? this.parent.isConnected : this.id !== ''; }
  get siblings() { return this.parent ? this.parent.children : []; }
  get previousElementSibling() { return this.siblings[this.siblings.indexOf(this) - 1] ?? null; }
  get nextElementSibling() { return this.siblings[this.siblings.indexOf(this) + 1] ?? null; }

  adopt(node) { node.remove(); node.parent = this; return node; }
  append(...nodes) { nodes.forEach((node) => { if (typeof node === 'string') this.own += node; else this.children.push(this.adopt(node)); }); }
  prepend(...nodes) { nodes.reverse().forEach((node) => this.children.unshift(this.adopt(node))); }
  replaceChildren(...nodes) { this.children.forEach((child) => { child.parent = null; }); this.children = []; this.own = ''; this.append(...nodes); }
  before(node) { const parent = this.parent; parent.adopt(node); parent.children.splice(parent.children.indexOf(this), 0, node); }
  after(...nodes) { const parent = this.parent; nodes.reverse().forEach((node) => { parent.adopt(node); parent.children.splice(parent.children.indexOf(this) + 1, 0, node); }); }
  replaceWith(node) { this.before(node); this.remove(); }
  remove() { if (this.parent) { this.parent.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; } }
  setAttribute(name, value) { this.attrs[name] = String(value); }
  removeAttribute(name) { delete this.attrs[name]; }
  getAttribute(name) { return this.attrs[name] ?? null; }
  addEventListener(type, handler) { (this.listeners[type] ||= []).push(handler); }
  focus() { this.focused = (this.focused ?? 0) + 1; }
  contains(other) { return other === this || this.descendants().includes(other); }
  closest() { return null; }
  descendants() { return this.children.flatMap((child) => [child, ...child.descendants()]); }
  querySelectorAll(selector) { return this.descendants().filter((node) => selector.split(',').some((compound) => matches(node, compound.trim()))); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
  async click() { for (const handler of this.listeners.click || []) await handler({ target: this, preventDefault() {} }); }
  requestSubmit() { for (const handler of this.listeners.submit || []) handler({ preventDefault() {} }); }
}

function createWorld({ routes = {}, hidden = false, storage = {} } = {}) {
  const byId = new Map();
  const documentListeners = {};
  const document = {
    hidden,
    body: new FakeElement('body'),
    documentElement: new FakeElement('html'),
    getElementById(id) { if (!byId.has(id)) byId.set(id, new FakeElement('div', id)); return byId.get(id); },
    createElement: (tag) => new FakeElement(tag),
    createTextNode(text) { const node = new FakeElement('#text'); node.textContent = text; return node; },
    createElementNS: (_ns, tag) => new FakeElement(tag),
    addEventListener(type, handler) { (documentListeners[type] ||= []).push(handler); },
    removeEventListener(type, handler) { documentListeners[type] = (documentListeners[type] || []).filter((other) => other !== handler); },
    press(key) { for (const handler of documentListeners.keydown || []) handler({ key, target: document, preventDefault() {}, stopPropagation() {} }); },
    hasFocus: () => true,
    fire(type) { for (const handler of documentListeners[type] || []) handler({ target: document }); },
  };
  const calls = [];
  const timers = [];
  const fetch = async (url, options = {}) => {
    const route = String(url).replace('http://127.0.0.1:8765', '');
    const method = options.method || 'GET';
    const body = options.body ? JSON.parse(options.body) : undefined;
    calls.push({ method, path: route, body, headers: options.headers });
    const handler = world.routes[`${method} ${route.split('?')[0]}`];
    const answer = handler ? await handler(body, route, options.headers) : { status: 200, body: {} };
    return { ok: answer.status >= 200 && answer.status < 300, status: answer.status, headers: { get: (name) => answer.headers?.[name] ?? null }, json: async () => answer.body, text: async () => (answer.body === undefined ? '' : JSON.stringify(answer.body)), blob: async () => answer.blob };
  };
  const resized = [];
  const context = vm.createContext({
    document, fetch, console, Promise, Math, Number, Array, Set, Map, Object, String, JSON, Date, Error, URL, URLSearchParams, Node: FakeElement, TextDecoder, AbortController, AbortSignal,
    localStorage: { getItem: (key) => storage[key] ?? null, setItem: (key, value) => { storage[key] = String(value); } },
    Notification: class { close() {} },
    Audio: class {},
    ResizeObserver: class { constructor(notice) { resized.push(notice); } observe() {} },
    performance: { now: () => world.clock },
    setTimeout: (callback, ms) => { timers.push({ callback, ms }); return timers.length; },
    clearTimeout: (timer) => { if (timers[timer - 1]) timers[timer - 1].cleared = true; },
    setInterval: () => 0,
    clearInterval: () => {},
    queueMicrotask, btoa,
  });
  context.window = { addEventListener() {}, arty: { token: () => 't', show() {}, hide() {}, onListen() {}, onLook() {}, onExplain() {}, onTransparency() {}, onConnect() {}, onPhoneCode() {}, onChromeSites() {}, onStarfireLink() {}, onWakeWords() {}, onWatchSettings() {}, onOwnPc() {}, onArtySettings() {}, onCheckIns() {}, onScreenLocked() {}, onUpdateNotice() {} } };
  context.location = { reload() {} };
  const world = { clock: 1000, resized, document, context, calls, timers, routes: { ...routes }, byId, element: (id) => document.getElementById(id), run: (code) => vm.runInContext(code, context) };
  for (const file of SCRIPTS) vm.runInContext(fs.readFileSync(path.join(RENDERER, file), 'utf8'), context, { filename: file });
  return world;
}

const settled = () => new Promise((resolve) => setImmediate(resolve));
async function settleAll(times = 8) { for (let i = 0; i < times; i += 1) await settled(); }

module.exports = { createWorld, settleAll };
