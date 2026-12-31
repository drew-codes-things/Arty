import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";
import { hideSignOnceSeen, seenLines } from "../js/seentext.js";

const LINE = 20;
const PAGE = { top: 100, bottom: 500 };
let measured;
let scrolled;
let resized;
let fontsLoaded;

function linesFrom(top, count) {
  return Array.from({ length: count }, (_, index) => ({ top: top + index * LINE, bottom: top + (index + 1) * LINE }));
}

function part({ top, lines, height = lines * LINE }) {
  const element = {
    top, lines, height, scrollTop: 0, isConnected: true,
    get clientHeight() { return element.height; },
    get scrollHeight() { return element.lines * LINE; },
    getClientRects: () => linesFrom(element.top - element.scrollTop, element.lines),
    getBoundingClientRect: () => ({ top: element.top, bottom: element.top + element.height }),
    closest: (name) => (name === ".view" ? { getBoundingClientRect: () => PAGE } : {
      querySelector: (inner) => ({ getBoundingClientRect: () => (inner === ".remote-dock" ? { top: 400, bottom: 500 } : { top: 100, bottom: 140 }) }),
    }),
  };
  return element;
}

function watched(heading, box) {
  const sign = { hidden: false, style: {} };
  hideSignOnceSeen(sign, heading, box);
  return () => !sign.hidden && sign.style.visibility !== "hidden";
}

beforeEach(() => {
  globalThis.ResizeObserver = class {
    constructor(look) { measured = look; }
    observe() {}
  };
  globalThis.document = {
    createRange: () => ({ selectNodeContents(element) { this.element = element; }, getClientRects() { return this.element.getClientRects(); } }),
    addEventListener: (type, look) => { scrolled = look; },
    removeEventListener: () => { scrolled = null; },
    fonts: {
      addEventListener: (type, look) => { fontsLoaded = type === "loadingdone" ? look : null; },
      removeEventListener: () => { fontsLoaded = null; },
    },
  };
  globalThis.addEventListener = (type, look) => { resized = look; };
  globalThis.removeEventListener = () => { resized = null; };
});

afterEach(() => {
  delete globalThis.ResizeObserver;
  delete globalThis.document;
  delete globalThis.addEventListener;
  delete globalThis.removeEventListener;
});

test("a line counts once all of it was in sight, and every line has to", () => {
  const lines = seenLines();
  lines.see(linesFrom(0, 4), { top: 0, bottom: 50 });
  assert.equal(lines.isAllSeen, false);
  lines.see(linesFrom(-50, 4), { top: 0, bottom: 50 });
  assert.equal(lines.isAllSeen, false);
  lines.see(linesFrom(-30, 4), { top: 0, bottom: 50 });
  assert.equal(lines.isAllSeen, true);
});

test("lines laid out anew have to be seen anew", () => {
  const lines = seenLines();
  lines.see(linesFrom(0, 4), { top: 0, bottom: 60 });
  lines.see(linesFrom(-80, 6), { top: 0, bottom: 60 });
  assert.equal(lines.isAllSeen, false);
});

test("lines of a new height have to be seen anew, although their number stays", () => {
  const lines = seenLines();
  lines.see(linesFrom(0, 4), { top: 0, bottom: 60 });
  lines.see(linesFrom(0, 4).map(({ top, bottom }) => ({ top: top * 2, bottom: bottom * 2 })), { top: 120, bottom: 160 });
  assert.equal(lines.isAllSeen, false);
});

test("lines a few pixels taller have to be seen anew", () => {
  const lines = seenLines();
  const taller = (line) => linesFrom(0, 4).map(({ top, bottom }) => ({ top: (top / LINE) * line, bottom: (bottom / LINE) * line }));
  lines.see(taller(LINE), { top: 0, bottom: 60 });
  lines.see(taller(LINE + 1), { top: 63, bottom: 84 });
  assert.equal(lines.isAllSeen, false);
});

test("another number of lines has to be seen anew, although the height stays", () => {
  const lines = seenLines();
  lines.see(linesFrom(0, 4), { top: 0, bottom: 60 });
  lines.see(linesFrom(0, 5).map(({ top, bottom }) => ({ top: top * 0.8, bottom: bottom * 0.8 })), { top: 48, bottom: 80 });
  assert.equal(lines.isAllSeen, false);
});

test("a height rounded to another pixel forgets nothing", () => {
  const lines = seenLines();
  const tall = (height) => [{ top: 0, bottom: 340 }, { top: 340, bottom: height }];
  lines.see(tall(680.4), { top: 0, bottom: 340 });
  lines.see(tall(680.6), { top: 340, bottom: 681 });
  assert.equal(lines.isAllSeen, true);
});

test("nothing laid out is not all seen", () => {
  const lines = seenLines();
  lines.see([], { top: 0, bottom: 50 });
  assert.equal(lines.isAllSeen, false);
});

test("the sign stands until the layout is known and goes when all is in sight", () => {
  const isShown = watched(part({ top: 150, lines: 1 }), part({ top: 180, lines: 3 }));
  assert.equal(isShown(), true);
  measured();
  assert.equal(isShown(), false);
});

test("the sign stays for a text whose box cuts it, whatever its number of letters, and comes back when the end is cut again", () => {
  const box = part({ top: 180, lines: 5, height: 70 });
  const isShown = watched(part({ top: 150, lines: 1 }), box);
  measured();
  assert.equal(isShown(), true);
  box.scrollTop = 30;
  scrolled();
  assert.equal(isShown(), false);
  box.scrollTop = 0;
  scrolled();
  assert.equal(isShown(), true);
});

test("a question behind the header or the bar below has not been in sight", () => {
  for (const top of [120, 390]) {
    const heading = part({ top, lines: 1 });
    const isShown = watched(heading, null);
    measured();
    assert.equal(isShown(), true);
    heading.top = 200;
    scrolled();
    assert.equal(isShown(), false);
  }
});

test("lines above the edge of the box have not been in sight, although the page has room there", () => {
  const box = part({ top: 220, lines: 5, height: 70 });
  box.scrollTop = 30;
  const isShown = watched(part({ top: 150, lines: 1 }), box);
  measured();
  assert.equal(isShown(), true);
  box.scrollTop = 0;
  scrolled();
  box.scrollTop = 30;
  scrolled();
  assert.equal(isShown(), false);
});

test("what a keyboard or a zoom takes from the screen has not been in sight", (t) => {
  t.after(() => { delete globalThis.visualViewport; });
  for (const visible of [{ offsetTop: 0, height: 300 }, { offsetTop: 330, height: 200 }]) {
    globalThis.visualViewport = visible;
    const isShown = watched(part({ top: 310, lines: 1 }), null);
    measured();
    assert.equal(isShown(), true);
    globalThis.visualViewport = { offsetTop: 0, height: 500 };
    resized();
    assert.equal(isShown(), false);
  }
});

test("a screen that grows shows more of the text", () => {
  const box = part({ top: 180, lines: 5, height: 70 });
  const isShown = watched(part({ top: 150, lines: 1 }), box);
  measured();
  assert.equal(isShown(), true);
  box.height = 100;
  resized();
  assert.equal(isShown(), false);
});

test("lines in sight stay seen when a font arrives late and lays them out anew", () => {
  const box = part({ top: 180, lines: 5, height: 70 });
  const isShown = watched(part({ top: 150, lines: 1 }), box);
  measured();
  box.lines = 6;
  fontsLoaded();
  box.scrollTop = 50;
  scrolled();
  assert.equal(isShown(), false);
});

test("a card that is gone is no longer watched", () => {
  const heading = part({ top: 200, lines: 1 });
  watched(heading, null);
  heading.isConnected = false;
  scrolled();
  assert.equal(scrolled, null);
  assert.equal(resized, null);
  assert.equal(fontsLoaded, null);
});
