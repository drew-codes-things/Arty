'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const styles = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'style.css'), 'utf8');
const DEFAULT_WINDOW_WIDTH = 400;

function blocksIn(text) {
  return [...text.matchAll(/([^{}@;]+)\{([^{}]*)\}/g)].map(([, selectors, body]) => ({ selectors: selectors.split(',').map((one) => one.trim()), body }));
}

function declared(selector, text = styles) {
  return blocksIn(text).filter((block) => block.selectors.includes(selector)).map((block) => block.body).join(';');
}

function narrowStyles(width) {
  return [...styles.matchAll(/@media \(max-width: (\d+)px\) \{((?:[^{}]*\{[^{}]*\})*)\s*\}/g)]
    .filter(([, most]) => width <= Number(most)).map(([, , inner]) => inner).join('\n');
}

test('in the default small window the header buttons get a row of their own', () => {
  const narrow = narrowStyles(DEFAULT_WINDOW_WIDTH);
  assert.match(declared('.bar', narrow), /flex-wrap: wrap/);
  assert.match(declared('.bar-actions', narrow), /flex-basis: 100%/);
});

test('the add forms scroll with their page and wrap when the window is small', () => {
  assert.doesNotMatch(declared('.event-form'), /sticky/);
  assert.match(declared('.event-form'), /flex-wrap: wrap/);
});

test('the waiting line keeps clear of the window edges', () => {
  assert.match(declared('.wait-note'), /padding: 0 var\(--s-4\)/);
  assert.match(declared('.wait-note'), /text-align: center/);
});

test('an empty code box is not drawn', () => {
  assert.match(declared('.pairing-code:empty'), /display: none/);
});

test('the parts of a long tray page are never squeezed together', () => {
  for (const name of ['.phone-code', '.chrome-sites', '.starfire-link']) assert.match(declared(`${name} > *`), /flex-shrink: 0/);
});

test('lists, tick boxes and small buttons on the setting pages have the look of the window', () => {
  assert.match(declared('.connect-form select'), /background: var\(--bg\)/);
  assert.match(declared('.connect-form input[type="checkbox"]'), /width: 18px/);
  assert.match(declared('.connect-form label:has(> input[type="checkbox"])'), /flex-direction: row/);
  assert.match(declared('#watch-list .cancel'), /border-radius: var\(--r-pill\)/);
  assert.match(declared('.memory-text-actions .add'), /border-radius: var\(--r-pill\)/);
});

test('the hint in the memory search has the colour of the other hints', () => {
  assert.match(declared('.memory-search::placeholder'), /color: var\(--faint\); opacity: 1/);
});

test('the new question mark sits on the edge of the card and not on its words', () => {
  assert.match(declared('.new-question'), /top: -\d+px/);
});
