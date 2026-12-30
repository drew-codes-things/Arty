'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { createWorld, settleAll } = require('./fakedom');

const TRAY_PAGES = {
  connect: { open: 'showConnect({}, true)', panel: 'connecting' },
  'phone-code': { open: 'showPhoneCode()', panel: 'showing-code' },
  'chrome-sites': { open: 'showChromeSites()', panel: 'showing-sites' },
  'starfire-link': { open: 'showStarfireLink()', panel: 'showing-link' },
  'wake-words': { open: 'showWakeWords()', panel: 'showing-wake' },
  'watch-settings': { open: 'showWatchSettings()', panel: 'showing-watch' },
  'arty-page': { open: 'showOwnPc()', panel: 'showing-arty' },
};
const PANEL_CLASSES = Object.values(TRAY_PAGES).map((page) => page.panel);

const CONNECTED = { 'GET /connection': async () => ({ status: 200, body: { configured: true } }) };

async function windowWithClosedPages(options = {}) {
  const world = createWorld({ routes: CONNECTED, ...options });
  for (const id of [...Object.keys(TRAY_PAGES), 'connect-cancel']) world.element(id).hidden = true;
  await settleAll();
  return world;
}

const openPages = (world) => Object.keys(TRAY_PAGES).filter((id) => !world.element(id).hidden);
const panelClasses = (world) => PANEL_CLASSES.filter((name) => world.element('panel').classList.contains(name));

test('opening a tray page closes the one that was open, whichever came first', async () => {
  for (const first of Object.keys(TRAY_PAGES)) {
    for (const second of Object.keys(TRAY_PAGES)) {
      const world = await windowWithClosedPages();
      world.run(`void ${TRAY_PAGES[first].open}`);
      await settleAll();
      world.run(`void ${TRAY_PAGES[second].open}`);
      await settleAll();
      assert.deepEqual(openPages(world), [second], `${first}, then ${second}`);
      assert.deepEqual(panelClasses(world), [TRAY_PAGES[second].panel], `${first}, then ${second}`);
    }
  }
});

test('presentation mode closes every tray page', async () => {
  for (const [id, page] of Object.entries(TRAY_PAGES)) {
    const world = await windowWithClosedPages();
    world.run(`void ${page.open}`);
    await settleAll();
    world.run('presentation.set(true)');
    assert.deepEqual(openPages(world), [], id);
    assert.deepEqual(panelClasses(world), [], id);
  }
});

test('the first connection form stays when a tray page is asked for', async () => {
  const world = await windowWithClosedPages();
  world.run('showConnect({}, false)');
  world.run('void whenNotPresenting(showPhoneCode)()');
  await settleAll();
  assert.deepEqual(openPages(world), ['connect']);
});

test('a window that starts in presentation mode still loads its page', async () => {
  const world = await windowWithClosedPages({ storage: { presenting: 'true' } });
  assert.equal(world.run('presentation.on'), true);
  assert.ok(world.calls.some((call) => call.path === '/connection'));
});
