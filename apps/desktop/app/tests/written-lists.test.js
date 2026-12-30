'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createWorld, settleAll } = require('./fakedom');

const ok = (body) => async () => ({ status: 200, body });
const TEXT = 'Read [the guide](https://example.com/guide) or https://example.org/news.\n\n[Bank](javascript:alert(1)) <img src=x onerror=alert(1)>';
const SHOWN = ['https://example.com/guide', 'https://example.org/news'];

const PLACES = [
  { name: 'an answer in Later', view: 'later', list: 'later-list', route: 'GET /later',
    body: { items: [{ id: 4, message: 'Which guide?', status: 'done', answer: TEXT, created: 1 }], jobs: [] } },
  { name: 'a finished job in Later', view: 'later', list: 'later-list', route: 'GET /later',
    body: { items: [], jobs: [{ id: 7, title: 'Find guides', status: 'done', answer: TEXT }] } },
  { name: 'an update', view: 'updates', list: 'update-list', route: 'GET /updates',
    body: { updates: [{ id: 1, kind: 'message', title: 'Guides', message: TEXT, created: 1 }], waiting: [] } },
];

async function opened({ view, list, route, body }) {
  const world = createWorld({ routes: { 'GET /connection': ok({ configured: true }), [route]: ok(body) } });
  world.pages = [];
  world.context.window.arty.openPage = (address) => world.pages.push(address);
  await settleAll();
  world.run(`showView('${view}')`);
  await settleAll();
  return { world, list: world.element(list) };
}

for (const place of PLACES) {
  test(`${place.name} has links that open in the browser of the person`, async () => {
    const { world, list } = await opened(place);
    const links = list.querySelectorAll('a');
    assert.deepEqual(links.map((link) => link.href), SHOWN);
    for (const link of links) await link.click();
    assert.deepEqual(world.pages, SHOWN);
  });

  test(`${place.name} never turns its text into anything else`, async () => {
    const { list } = await opened(place);
    assert.equal(list.querySelectorAll('img').length, 0);
    assert.match(list.textContent, /javascript:alert\(1\)/);
    assert.match(list.textContent, /<img src=x onerror=alert\(1\)>/);
  });
}

test('written text looks the same in a reply, in Later and in Updates', () => {
  const styles = fs.readFileSync(path.join(__dirname, '..', 'renderer', 'style.css'), 'utf8');
  for (const rule of ['a {', ':is(ul, ol) {', 'code {', 'blockquote {']) assert.ok(styles.includes(`:is(.msg.arty, .later-answer, .update .body) ${rule}`), rule);
});
