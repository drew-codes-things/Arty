'use strict';

const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const RENDERER = path.join(__dirname, '..', 'renderer');

function load(...files) {
  const context = vm.createContext({ Math, Number, Array, Set, String, Object, Promise });
  for (const file of files) vm.runInContext(fs.readFileSync(path.join(RENDERER, file), 'utf8'), context);
  return context;
}

function fakeClock() {
  const pending = new Map();
  let nextId = 1;
  let now = 1_000_000;
  return {
    now: () => now,
    setTimer: (callback, ms) => { const id = nextId++; pending.set(id, { callback, ms }); return id; },
    clearTimer: (id) => { pending.delete(id); },
    get pending() { return pending.size; },
    async fire() {
      const [id, timer] = [...pending.entries()][0];
      pending.delete(id);
      now += timer.ms;
      await timer.callback();
    },
    advance(ms) { now += ms; },
  };
}

const settle = () => new Promise((resolve) => setImmediate(resolve));

module.exports = { load, fakeClock, settle };
