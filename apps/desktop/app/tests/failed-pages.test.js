'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const WHY = 'Arty\'s brain refused the API key.';
const refused = (body) => async () => ({ status: 502, body });
const PAGES = [
  { view: 'updates', route: 'GET /updates', body: { updates: [], waiting: [], error: WHY }, empty: /Nothing yet/ },
  { view: 'calendar', route: 'GET /calendar', body: { events: [], error: WHY }, empty: /Nothing in the next/ },
  { view: 'memory', route: 'GET /memory', body: { entities: [], error: WHY }, empty: /remembered anything yet/ },
  { view: 'later', route: 'GET /later', body: { error: { message: WHY } }, empty: /Nothing waiting/ },
];

for (const page of PAGES) {
  test(`${page.view} says why it could not be read and not that it is empty`, async () => {
    const world = createWorld({ routes: { 'GET /connection': async () => ({ status: 200, body: { configured: true } }), [page.route]: refused(page.body) } });
    await settleAll(20);
    world.run(`showView('${page.view}')`);
    await settleAll(20);
    const shown = [page.view, 'update-list', 'events', 'memory-list', 'memory-status', 'later-list', 'later-status'].map((id) => world.element(id).textContent).join(' ');
    assert.ok(shown.includes(WHY), shown);
    assert.doesNotMatch(shown, page.empty);
  });
}
