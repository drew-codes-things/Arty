'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const read = (name) => fs.readFileSync(path.join(__dirname, '..', 'renderer', name), 'utf8');
const QUESTION_PAUSE_MS = 1000;

class FakeElement {
  constructor(tag) {
    this.tagName = tag;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.textContent = '';
    this.parent = null;
    this.classes = new Set();
    const element = this;
    this.classList = {
      add(name) { element.classes.add(name); },
      remove(name) { element.classes.delete(name); },
      contains(name) { return element.classes.has(name); },
    };
  }

  set className(value) { this.classes = new Set(String(value).split(/\s+/).filter(Boolean)); }

  get className() { return [...this.classes].join(' '); }

  setAttribute(name, value) { this.attributes[name] = value; }

  getAttribute(name) { return this.attributes[name] ?? null; }

  removeAttribute(name) { delete this.attributes[name]; }

  append(...children) {
    for (const child of children) child.parent = this;
    this.children.push(...children);
  }

  remove() { if (this.parent) this.parent.children = this.parent.children.filter((child) => child !== this); }

  addEventListener(kind, listener) { this.listeners[kind] = listener; }
}

function allElements(element) {
  return element.children.flatMap((child) => [child, ...allElements(child)]);
}

function button(card, label) {
  return allElements(card).find((element) => element.tagName === 'button' && element.textContent === label) ?? null;
}

function shownText(card) {
  return [card, ...allElements(card)].map((element) => element.textContent).join(' ');
}

function loadQuestions(t) {
  t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: 1_000_000 });
  const document = { createElement: (tag) => new FakeElement(tag), addEventListener() {} };
  const context = { document, Date, setTimeout };
  vm.createContext(context);
  vm.runInContext(read('questions.js'), context);
  return context;
}

test('Stop withdraws every open Allow card: its buttons go and it says nothing was done', (t) => {
  const { stepQuestionCard, linkQuestionCard, withdrawOpenQuestions } = loadQuestions(t);
  const answers = [];
  const step = stepQuestionCard('Arty wants to click "Buy now"', (ok) => answers.push(ok));
  const link = linkQuestionCard('starfire Desktop wants to type', async () => true);
  t.mock.timers.tick(QUESTION_PAUSE_MS);
  withdrawOpenQuestions();
  for (const card of [step, link]) {
    assert.equal(button(card, 'Allow'), null);
    assert.match(shownText(card), /withdrawn when you interrupted, nothing was done/);
  }
  assert.deepEqual(answers, []);
});

test('an answered card is left as answered when Stop comes later', (t) => {
  const { stepQuestionCard, withdrawOpenQuestions } = loadQuestions(t);
  const card = stepQuestionCard('Arty wants to scroll', () => true);
  t.mock.timers.tick(QUESTION_PAUSE_MS);
  button(card, 'Allow').listeners.click();
  withdrawOpenQuestions();
  assert.match(shownText(card), /\(allowed\)/);
  assert.doesNotMatch(shownText(card), /withdrawn/);
});

test('a press the local service refuses as withdrawn shows withdrawn, not allowed', async (t) => {
  const { stepQuestionCard } = loadQuestions(t);
  const card = stepQuestionCard('Arty wants to send it', async () => false);
  t.mock.timers.tick(QUESTION_PAUSE_MS);
  button(card, 'Allow').listeners.click();
  await new Promise((resolve) => setImmediate(resolve));
  assert.match(shownText(card), /withdrawn when you interrupted/);
  assert.doesNotMatch(shownText(card), /\(allowed\)/);
});
