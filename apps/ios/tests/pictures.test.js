import assert from "node:assert/strict";
import { test } from "node:test";
import { ArtyApi } from "../js/api.js";

class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, children: [], attributes: {}, listeners: {}, textContent: "", style: { setProperty() {} } });
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  click() { clicked.push(this.attributes); }
}

const clicked = [];
globalThis.Node = FakeElement;
globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: () => new FakeElement("div") };

const { GONE_NOTE, PictureCards, STATUS_UNKNOWN, pictureFileName, pictureOf, renderPictureStatus } = await import("../js/pictures.js");

const WAITING = { id: "p1", state: "waiting", note: "", description: "a boat on a lake", made_by: "Drawn by Arty" };
const DONE = { ...WAITING, state: "done" };

function everything(element) {
  return [element, ...element.children.filter((child) => typeof child !== "string").flatMap(everything)];
}

function find(card, tag, words = "") {
  return everything(card).find((element) => element.tag === tag && (!words || element.children.includes(words)));
}

function words(card) {
  return everything(card).flatMap((element) => element.children.filter((child) => typeof child === "string")).join(" ");
}

async function settled() {
  for (let turn = 0; turn < 10; turn += 1) await Promise.resolve();
}

function cardsWith(answers, extra = {}) {
  const later = [];
  const api = {
    picture: async () => {
      const answer = answers.length > 1 ? answers.shift() : answers[0];
      if (answer instanceof Error) throw answer;
      return answer;
    },
    pictureImage: async () => new Blob(["shapes"], { type: "image/png" }), ...extra,
  };
  return { cards: new PictureCards({ api, wait: (run) => later.push(run) }), later };
}

test("a chat tells the brain that this app can show pictures", async () => {
  let sent = null;
  const fetchImpl = async (url, options) => { sent = JSON.parse(options.body); return new Response(JSON.stringify({ id: "j" })); };
  await new ArtyApi({ apiKey: "k" }, { fetchImpl }).startChat([{ role: "user", content: "hi" }], "Arty", "chat-1");
  assert.deepEqual(sent.features, ["pictures"]);
});

test("a picture is followed until it is done and shown with its words, its note and a save button", async () => {
  const { cards, later } = cardsWith([WAITING, { ...WAITING, state: "drawing" }, DONE]);
  const card = cards.card(WAITING);
  await settled();
  assert.match(words(card), /Waiting to draw/);
  assert.equal(find(card, "img"), undefined);
  later.shift()();
  await settled();
  assert.match(words(card), /Drawing/);
  later.shift()();
  await settled();
  assert.equal(find(card, "img").attributes.alt, "a boat on a lake");
  assert.match(words(card), /Drawn by Arty/);
  find(card, "button", "Save picture").listeners.click();
  await settled();
  assert.equal(clicked.at(-1).download, "a-boat-on-a-lake.png");
  assert.equal(later.length, 0);
});

test("the same picture keeps its card when the chat is drawn again", async () => {
  const { cards } = cardsWith([DONE]);
  assert.equal(cards.card(WAITING), cards.card(WAITING));
});

test("a refused picture shows its sentence and no picture", async () => {
  const { cards, later } = cardsWith([{ ...WAITING, state: "refused", note: "That one didn't come out right." }]);
  const card = cards.card(WAITING);
  await settled();
  assert.equal(words(card), "That one didn't come out right.");
  assert.equal(find(card, "img"), undefined);
  assert.equal(later.length, 0);
});

test("a picture that is gone says so, and a short break in the connection is tried again", async () => {
  const gone = cardsWith([Object.assign(new Error("no"), { status: 404 })]);
  const card = gone.cards.card(DONE);
  await settled();
  assert.equal(words(card), GONE_NOTE);
  const broken = cardsWith([Object.assign(new Error("no"), { status: 0 }), DONE]);
  const other = broken.cards.card(WAITING);
  await settled();
  broken.later.shift()();
  await settled();
  assert.ok(find(other, "img"));
});

test("stop drawing stops the picture", async () => {
  const stopped = [];
  const { cards } = cardsWith([WAITING, { ...WAITING, state: "stopped", note: "Stopped." }], { stopPicture: async (id) => stopped.push(id) });
  const card = cards.card(WAITING);
  await settled();
  find(card, "button", "Stop drawing").listeners.click();
  await settled();
  assert.deepEqual(stopped, ["p1"]);
  assert.equal(words(card), "Stopped.");
});

test("a forgotten card is not followed any more", async () => {
  const { cards, later } = cardsWith([WAITING]);
  cards.card(WAITING);
  await settled();
  cards.forget();
  later.shift()();
  await settled();
  assert.equal(later.length, 0);
});

test("only a report with a usable picture id counts", () => {
  assert.equal(pictureOf({ picture: DONE }), DONE);
  for (const arty of [null, {}, { picture: null }, { picture: { id: "../x" } }, { picture: {} }]) assert.equal(pictureOf(arty), null);
  assert.equal(pictureFileName({ description: "???" }), "picture.png");
});

test("the settings line shows why pictures are off", async () => {
  const line = renderPictureStatus({ pictureStatus: async () => ({ available: false, reason: "Nobody has set it up yet." }) });
  await settled();
  assert.equal(line.textContent, "Making pictures: Nobody has set it up yet.");
  const unknown = renderPictureStatus({ pictureStatus: async () => { throw new Error("off"); } });
  await settled();
  assert.equal(unknown.textContent, STATUS_UNKNOWN);
});
