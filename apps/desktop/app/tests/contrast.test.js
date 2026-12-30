'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const read = (...parts) => fs.readFileSync(path.join(__dirname, '..', ...parts), 'utf8');
const styles = read('renderer', 'style.css');
const LEAST_CONTRAST = 4.5;
const WHITE = [255, 255, 255];
const BLACK = [0, 0, 0];
const NAMES = ['faint', 'muted', 'accent-text', 'warn'];

function declaredIn(selector) {
  const block = styles.slice(styles.indexOf(`\n${selector} {`)).match(/\{([^{}]*)\}/)[1];
  return Object.fromEntries([...block.matchAll(/--([\w-]+):\s*([^;]+);/g)].map(([, name, value]) => [name, value]));
}

const plain = declaredIn(':root');
const seeThrough = { ...plain, ...declaredIn('.see-through') };

const solidities = [...read('main.js').matchAll(/solidity: ([\d.]+) \}/g)].map(([, value]) => Number(value));

const rgb = (hex) => [1, 3, 5].map((at) => Number.parseInt(hex.slice(at, at + 2), 16));

function amount(expression, glass) {
  const sum = expression.replace(/var\(--lighter\)/g, () => `(${seeThrough.lighter})`).replace(/var\(--glass\)/g, String(glass))
    .replace(/calc/g, '').replace(/%/g, '').replace(/\b(min|max)\(/g, 'Math.$1(');
  assert.match(sum, /^(?:Math\.(?:min|max)|[\d\s.()*+,-])+$/);
  return Math.min(1, Math.max(0, Function(`return ${sum}`)() / 100));
}

const mixed = (over, share, under) => over.map((value, index) => value * share + under[index] * (1 - share));

function colour(name, glass) {
  const value = (glass < 1 ? seeThrough : plain)[name];
  if (value.startsWith('#')) return rgb(value);
  const [, over, share, under] = value.match(/^color-mix\(in srgb, (#\w{6}) (.+), (#\w{6})\)$/);
  return mixed(rgb(over), amount(share, glass), rgb(under));
}

function panelBehindText(glass, desktop) {
  const base = rgb(plain.bg);
  const panel = mixed(base, glass, desktop);
  if (glass === 1) return panel;
  const share = seeThrough.backing?.match(/^color-mix\(in srgb, var\(--bg\) (.+), transparent\)$/)?.[1];
  return share ? mixed(base, amount(share, glass), panel) : panel;
}

function light(values) {
  const [red, green, blue] = values.map((value) => value / 255).map((value) => (value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4));
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

function contrast(one, other) {
  const [darker, lighter] = [light(one), light(other)].sort((a, b) => a - b);
  return (lighter + 0.05) / (darker + 0.05);
}

test('small text can be read over a white and a black desktop at every see-through setting', () => {
  assert.equal(solidities.length, 4);
  for (const glass of solidities) {
    for (const desktop of [WHITE, BLACK]) {
      for (const name of NAMES) {
        const found = contrast(colour(name, glass), panelBehindText(glass, desktop));
        assert.ok(found >= LEAST_CONTRAST, `--${name} at ${glass} over ${desktop}: ${found.toFixed(2)}`);
      }
    }
  }
});

test('the places with small text on the glass have the dark backing', () => {
  const backed = [...styles.matchAll(/([^{}]+)\{[^{}]*linear-gradient\(var\(--backing\)[^{}]*\}/g)].map(([, selectors]) => selectors).join(' ');
  for (const name of ['.bar', '.state', '.wait-note', '.status-bar', '.inbox-tabs', '.hold-note', '.reply-mode-note', '.reply-option span', '.msg-model', '.rate-note',
    '.steps-line', '.act', '.log > .empty', '.msg.arty', '.msg.error', '.updates', '.calendar', '.later', '.undo', '.memory', '.connect', '.phone-code', '.chrome-sites',
    '.starfire-link', '.wake-words', '.watch-settings', '.arty-page']) assert.ok(backed.includes(name), name);
});
