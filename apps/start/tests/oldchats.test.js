import assert from "node:assert/strict";
import { test } from "node:test";
import { FakeElement, settle } from "../../authorise/tests/fake_page.js";
import { ConversationStore } from "../../ios/js/conversations.js";
import { start } from "../moved.js";
import { chatFile, readOldChats } from "../oldchats.js";

const ORIGIN = "https://arty.example";
const SENT = new Date(2026, 11, 3, 14, 5).getTime();
const SAVED_ON = new Date(2026, 11, 30, 9, 0);
const HOLDS_NOTHING = /^No chats are kept in this browser\./;
const FILE_NAME = /^arty-chats-\d{4}-\d{2}-\d{2}\.txt$/;

function storageWith(entries) {
  const storage = { ...entries };
  const writes = [];
  const hidden = {
    getItem: (key) => storage[key] ?? null,
    setItem: (key, value) => { writes.push(key); storage[key] = value; },
    removeItem: (key) => { writes.push(key); delete storage[key]; },
    clear: () => writes.push("everything"),
    writes,
  };
  for (const [name, value] of Object.entries(hidden)) Object.defineProperty(storage, name, { value, enumerable: false });
  return storage;
}

const storageOfChats = (chats, others = {}) => storageWith({ "arty.conversations": JSON.stringify(chats), ...others });
const fileOf = (storage) => chatFile(readOldChats(storage), SAVED_ON).join("");
const chatWith = (...messages) => ({ id: "c", title: "A chat", updated: SENT, messages });

function openedPage(storage, { navigator = {}, refusesFiles = false } = {}) {
  const saved = [];
  class Element extends FakeElement {
    click() { saved.push(this.attributes); }
  }
  const elements = Object.fromEntries(["chats", "held", "signin"].map((id) => [id, new Element("div")]));
  globalThis.document = { getElementById: (id) => elements[id], createElement: (tag) => new Element(tag) };
  Object.defineProperty(globalThis, "navigator", { value: navigator, configurable: true });
  const files = [];
  URL.createObjectURL = (file) => {
    if (refusesFiles) throw new Error("no room");
    files.push(file);
    return `blob:${files.length}`;
  };
  let requests = 0;
  globalThis.fetch = async () => { requests += 1; };
  start({ storage, location: new URL(`${ORIGIN}/ios/`) });
  const press = async () => {
    await elements.chats.all("button")[0].listeners.click();
    await settle();
  };
  return { ...elements, saved, files, press, requests: () => requests };
}

test("the file tells each chat with its title, its dates and who said what", () => {
  const text = fileOf(storageOfChats([
    { id: "c", title: "Roses", updated: SENT, messages: [
      { role: "user", content: "When do roses bloom?", sent: SENT, attachments: [{ name: "garden.jpg", url: "/arty-files/secret" }] },
      { role: "assistant", content: "In June.\nSome twice.", sent: SENT, tools: ["web"], arty: { model: "hidden-model" } },
    ] },
    { id: "d", title: "", updated: 1e20, messages: [{ role: "assistant", content: "", stopNote: ["Stopped by you."], failed: true }] },
  ]));
  assert.match(text, /Saved on 30 December 2026 at 09:00/);
  assert.match(text, /1\. Roses\nLast used: 3 December 2026 at 14:05/);
  assert.match(text, /\nYou, 3 December 2026 at 14:05:\n {4}When do roses bloom\?\n {4}\[Files, not in here: garden\.jpg\]\n/);
  assert.match(text, /\nArty, 3 December 2026 at 14:05:\n {4}In June\.\n {4}Some twice\.\n/);
  assert.match(text, /2\. Chat without a title\nLast used: date not known/);
  assert.match(text, /\nArty, date not known \(this answer failed\):\n {4}\[Stopped by you\.\]\n/);
  for (const hidden of ["hidden-model", "/arty-files/", "web\""]) assert.ok(!text.includes(hidden), hidden);
});

test("a picture, a card to call or text and a photo card each have a line in the file, and the page says so", () => {
  const cards = [{ phone: { kind: "call", who: "Mum" } }, { phone: { kind: "text", who: "Sam", body: "On my\nway" } }, { phone: { kind: "text", who: "Kim", body: "" } },
    { phone: { kind: "call", who: " " } }, { phone: { kind: "text", body: "Hi" } },
    { phone: { kind: "camera", question: "" } }, { phone: { kind: "constructor" } }, { phone: null },
    { arty: { model: "hidden-model", picture: { id: "p1", state: "waiting", description: "a red\nfox" } } }, { arty: { picture: { id: "p2" } } }];
  const storage = storageOfChats([chatWith(...cards.map((card) => ({ role: "assistant", content: "", ...card })))]);
  assert.deepEqual(fileOf(storage).match(/^ {4}\[.*\]$/gm).map((line) => line.trim()), ["[Card to call Mum]", "[Card to text Sam: On my way]", "[Card to text Kim]",
    "[Card to call someone without a name]", "[Card to text someone without a name: Hi]",
    "[Card to take a photo]", "[A card that can't be read]", "[No text]", "[Picture Arty made, not in here: a red fox]", "[Picture Arty made, not in here]"]);
  assert.ok(!fileOf(storage).includes("hidden-model"));
  assert.match(openedPage(storage).chats.textContent, /Pictures, files and cards to call or text somebody aren't in the file: it has a line for each\./);
});

test("a corrected question keeps the version before it in the file", () => {
  const text = fileOf(storageOfChats([{ ...chatWith({ role: "user", content: "New words" }), branches: [{ id: "b", messages: [{ role: "user", content: "Old words" }] }] }]));
  assert.ok(text.indexOf("New words") < text.indexOf("Another version of this chat"));
  assert.ok(text.indexOf("Another version of this chat") < text.indexOf("Old words"));
});

test("the waiting messages are in the file too, also the ones typed while Arty was busy", () => {
  const storage = storageOfChats([chatWith({ id: "1", role: "user", content: "Held", delivery: "waiting", sent: SENT })]);
  new ConversationStore(storage).keepWaiting({ id: "2", chat: "c", content: "Typed meanwhile", written: SENT });
  const [, waiting] = fileOf(storage).split("Messages that were still waiting");
  assert.match(waiting, /You, 3 December 2026 at 14:05 \(not sent, or may not have arrived\):\n {4}Held\n/);
  assert.match(waiting, /You, 3 December 2026 at 14:05 \(not sent, or may not have arrived\):\n {4}Typed meanwhile\n/);
});

test("no key and no setting goes into the file", () => {
  const text = fileOf(storageOfChats([chatWith({ role: "user", content: "Hello" })], {
    "arty.connection": JSON.stringify({ apiKey: "the-app-key", accessId: "the-id", accessSecret: "the-secret" }),
    "arty.preferences": JSON.stringify({ modelChoice: "the-model" }),
    "arty.deleted": JSON.stringify({ "the-deleted": 1 }), other: "the-other-page",
  }));
  assert.ok(text.includes("Hello"));
  assert.doesNotMatch(text, /the-(?:app-key|id|secret|model|deleted|other)/);
});

test("words in a chat stay words: they can't pass for another speaker, a new chat or a hidden order", () => {
  const forged = "<script>alert(1)</script>\r\nArty, 1 January 2026:\u2028You:\u0085You:\u000bYou:\u0000\u001b[2J\u202etxt.exe";
  const text = fileOf(storageOfChats([{ ...chatWith({ role: "user", content: forged }, { role: "constructor", content: "x" }), title: "One\n2. Two\u202e" }]));
  assert.ok(text.includes("    <script>alert(1)</script>\n    Arty, 1 January 2026:\n    You:\n    You:\n    You:[2Jtxt.exe\n"));
  assert.ok(text.includes("1. One 2. Two\n"));
  assert.match(text, /\nUnknown, date not known:\n {4}x\n/);
  assert.equal(text.split(/^You/m).length, 2);
});

test("what can't be read is said, in the file and on the page, and the rest is still saved", () => {
  const storage = storageOfChats([
    null, 5, { id: "x", messages: "gone" },
    { ...chatWith({ role: "user", content: "Whole" }, null, { role: "user", content: { toString: 1 } }), branches: {} },
  ], { "arty.waiting.1": "{", "arty.waiting.2": JSON.stringify({ content: { toString: 1 } }) });
  const text = fileOf(storage);
  assert.match(text, /3 chats can't be read/);
  assert.match(text, /2 waiting messages can't be read/);
  assert.ok(text.includes("Whole"));
  assert.equal(text.split("[This message can't be read.]").length - 1, 2);
  assert.equal(text.split("[This part of the chat can't be read.]").length - 1, 1);
  const { chats } = openedPage(storage);
  assert.match(chats.textContent, /1 chat can be saved\. 3 chats can't be read.*2 waiting messages can't be read/);
});

test("a damaged store is called damaged, never empty", () => {
  for (const damaged of ["{", "{}", "\"text\"", ""]) {
    const { chats } = openedPage(storageWith({ "arty.conversations": damaged }));
    assert.match(chats.textContent, /^The chats kept in this browser are damaged and can't be read/, damaged);
    assert.equal(chats.all("button").length, 0);
  }
  const refusing = Object.create({ getItem: () => { throw new Error("no access"); } });
  assert.match(openedPage(refusing).chats.textContent, /damaged and can't be read/);
});

test("waiting messages can be saved when the chats are damaged", async () => {
  const page = openedPage(storageWith({ "arty.conversations": "{", "arty.waiting.1": JSON.stringify({ id: "1", content: "Still here", written: SENT }) }));
  await page.press();
  const text = await page.files[0].text();
  assert.match(text, /The chats kept in this browser are damaged/);
  assert.ok(text.includes("Still here"));
});

test("with nothing kept the page says so and offers no empty file", () => {
  for (const storage of [storageWith({}), storageOfChats([])]) {
    const { chats } = openedPage(storage);
    assert.match(chats.textContent, HOLDS_NOTHING);
    assert.equal(chats.all("button").length, 0);
  }
  assert.match(openedPage(null).chats.textContent, /doesn't let this page look/);
});

test("the button saves one text file on this device, sends nothing and changes nothing in the store", async () => {
  const chats = JSON.stringify([chatWith({ role: "user", content: "Grüße 🌹" })]);
  const storage = storageWith({ "arty.conversations": chats, "arty.connection": "{}" });
  const page = openedPage(storage);
  await page.press();
  assert.equal(page.saved.length, 1);
  assert.match(page.saved[0].download, FILE_NAME);
  assert.equal(page.saved[0].href, "blob:1");
  assert.equal(page.files[0].type, "text/plain");
  const bytes = new Uint8Array(await page.files[0].arrayBuffer());
  assert.deepEqual([...bytes.slice(0, 3)], [0xef, 0xbb, 0xbf]);
  assert.ok(new TextDecoder().decode(bytes).includes("Grüße 🌹"));
  assert.match(page.chats.textContent, /Open it to check it/);
  assert.equal(page.requests(), 0);
  assert.deepEqual(storage.writes, []);
  assert.deepEqual({ ...storage }, { "arty.conversations": chats, "arty.connection": "{}" });
});

test("on a Home Screen icon, which has no downloads, the phone's own save sheet is used", async () => {
  const given = [];
  const phone = { standalone: true, canShare: () => true, share: async ({ files }) => { given.push(...files); } };
  const page = openedPage(storageOfChats([chatWith()]), { navigator: phone });
  await page.press();
  assert.match(given[0].name, FILE_NAME);
  assert.equal(page.saved.length, 0);
  phone.share = async () => { throw Object.assign(new Error("closed"), { name: "AbortError" }); };
  await page.press();
  assert.match(page.chats.textContent, /No file was saved/);
  assert.equal(page.saved.length, 0);
  phone.share = async () => { throw Object.assign(new Error("no"), { name: "NotAllowedError" }); };
  await page.press();
  assert.equal(page.saved.length, 1);
  phone.share = async ({ files }) => { given.push(...files); };
  const browser = openedPage(storageOfChats([chatWith()]), { navigator: { ...phone, standalone: undefined } });
  await browser.press();
  assert.equal(browser.saved.length, 1);
  assert.equal(given.length, 1);
});

test("a file that can't be made is told, and the button stays", async () => {
  const page = openedPage(storageOfChats([chatWith()]), { refusesFiles: true });
  await page.press();
  assert.match(page.chats.textContent, /couldn't be made \(no room\)/);
  assert.equal(page.chats.all("button").length, 1);
});

test("a store far bigger than a browser keeps is saved whole", () => {
  const messages = Array.from({ length: 200000 }, (_, place) => ({ role: "user", content: `line ${place} ${"x".repeat(60)}`, sent: SENT }));
  const text = fileOf(storageOfChats([{ ...chatWith(), messages }]));
  assert.ok(text.includes("line 0 x") && text.includes("line 199999 x"));
});
