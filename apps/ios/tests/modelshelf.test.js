import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { beforeEach, mock, test } from "node:test";

import { FakeElement } from "./fake-page.js";

const PAGE = "Download and remove models";
const QUESTION = 'Remove "spare:7b" (4.0 GB) from the engine\'s disk?';
const OFFER = { name: "some-model:8b", why: "it is the best", bytes: 5e9, is_estimated: true, fits: "fits", why_not: "" };
const SECOND = { ...OFFER, name: "second:4b", why: "", bytes: 3e9, is_estimated: false, fits: "partly" };
const UNSIZED = { ...OFFER, name: "experts:8x7b", bytes: 0, fits: "unknown", why_not: "The engine can't tell its size." };
const CARDS = [{ id: "GPU-aaaa", name: "Big Card", bytes: 24e9, free_bytes: 20e9 }, { id: "", name: "Small Card", bytes: 12e9, free_bytes: null }];
const inside = (element) => element.children.filter((child) => child instanceof Object).flatMap((child) => [child, ...inside(child)]);
const wordsOf = (element) => element.textContent;
const settle = async () => { for (let turn = 0; turn < 6; turn += 1) await new Promise((resolve) => setImmediate(resolve)); };
const button = (container, label) => inside(container).find((element) => element.tag === "button" && wordsOf(element) === label);
const cardOf = (container, name) => inside(container).find((element) => element.tag === "section" && wordsOf(element.children[0]) === name);
const press = async (container, label) => {
  const found = button(container, label);
  assert.ok(found && !found.disabled, label);
  found.listeners.click();
  await settle();
};
const model = (name, more = {}) => ({ name, label: name, bytes: 4e9, fits: true, in_use: "", ...more });
const listing = (more = {}) => ({ can_change: true, why_not: "", card_bytes: 11.5e9, free_bytes: 50e9, only_lists: false, offers: [OFFER, SECOND, UNSIZED],
  left_out: [{ name: "giant:120b", why: "it needs too much" }], offer_note: "", cards: [CARDS[0]], cards_note: "", cards_how: "",
  downloading: null, last_download: null, limits: ["Seeing the disk."],
  models: [model("home:14b", { bytes: 9e9, in_use: "Main model" }), model("spare:7b"), model("huge:70b", { bytes: 40e9, fits: false }), model("odd:1b", { bytes: 0, fits: null })], ...more });

beforeEach(() => {
  mock.timers.reset();
  mock.timers.enable({ apis: ["setTimeout"] });
});

async function refusal(status, error) {
  const { ArtyError } = await import("../js/api.js");
  return Object.assign(new ArtyError(status, error.message), { answer: { error } });
}

const given = async (list) => {
  const found = list.length > 1 ? list.shift() : list[0];
  if (found instanceof Error) throw found;
  return found;
};

class FakeArty {
  constructor({ lists = [listing()], answers = [], progress = [] } = {}) { Object.assign(this, { lists, answers, progress, sent: [], looks: 0 }); }
  async settingsOverview() { return { groups: [], can_change: true, why_not: "", safety_floors: [], file_only: [], services: [] }; }
  async engineModels() { return given(this.lists); }
  async modelDownload() {
    this.looks += 1;
    return given(this.progress);
  }
  async changeEngineModels(change) {
    this.sent.push(change);
    const answer = this.answers.shift();
    if (answer instanceof Error) throw answer;
    return answer;
  }
}

async function opened(arty) {
  const toast = new FakeElement("div");
  globalThis.Node = FakeElement;
  globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: () => toast };
  const container = new FakeElement("div");
  const { renderSettingsHome } = await import("../js/settingspages.js");
  await renderSettingsHome(container, arty);
  await press(container, PAGE);
  return container;
}

test("each model says its size, whether it fits the card and what it is used for", async () => {
  const container = await opened(new FakeArty());
  assert.match(wordsOf(cardOf(container, "home:14b")), /On disk: 9\.0 GB.*Fits the 11\.5 GB of graphics memory.*In use: Main model/);
  assert.match(wordsOf(cardOf(container, "huge:70b")), /Doesn't fit the 11\.5 GB/);
  assert.match(wordsOf(cardOf(container, "odd:1b")), /On disk: size not known/);
  assert.equal(button(cardOf(container, "home:14b"), "Remove").disabled, true);
  assert.equal(button(cardOf(container, "spare:7b"), "Remove").disabled, false);
  assert.match(wordsOf(container), /What isn't possible here yet.*Seeing the disk\./);
});

test("nothing can be typed in on the page", async () => {
  const container = await opened(new FakeArty());
  assert.deepEqual(inside(container).filter(({ tag }) => ["input", "textarea", "select", "form"].includes(tag)), []);
});

test("removing asks with the server's question and sends its code only after yes", async () => {
  const asks = await refusal(409, { type: "needs_approval", message: QUESTION, agree: "one-time" });
  const arty = new FakeArty({ lists: [listing(), listing({ models: [] })], answers: [asks, { done: true }] });
  const container = await opened(arty);
  await press(cardOf(container, "spare:7b"), "Remove");
  assert.ok(wordsOf(container).includes(QUESTION));
  assert.deepEqual(arty.sent, [{ action: "remove", model: "spare:7b" }]);
  await press(container, "Yes, remove it");
  assert.deepEqual(arty.sent[1], { action: "remove", model: "spare:7b", agreed: "one-time" });
  assert.match(wordsOf(container), /The engine has no model yet/);
});

test("no leaves the model, and a refusal stands on its card", async () => {
  const asks = await refusal(409, { type: "needs_approval", message: QUESTION, agree: "one-time" });
  const arty = new FakeArty({ answers: [asks, await refusal(409, { message: "It is in use." })] });
  const container = await opened(arty);
  await press(cardOf(container, "spare:7b"), "Remove");
  await press(container, "No, leave it");
  assert.ok(!wordsOf(container).includes(QUESTION));
  assert.equal(arty.sent.length, 1);
  await press(cardOf(container, "spare:7b"), "Remove");
  assert.match(wordsOf(cardOf(container, "spare:7b")), /It is in use\./);
});

test("the engine's suggestion is downloaded by its name after a yes", async () => {
  const asks = await refusal(409, { type: "needs_approval", message: "Download it?", agree: "c1" });
  const running = listing({ downloading: { name: OFFER.name, total: 5e9, completed: 1e9 } });
  const arty = new FakeArty({ lists: [listing(), running], answers: [asks, { done: true }] });
  const container = await opened(arty);
  assert.match(wordsOf(container), /Free on the engine's disk: 50\.0 GB/);
  assert.match(wordsOf(cardOf(container, OFFER.name)), /Download: about 5\.0 GBFits this machineThe engine says: "it is the best"/);
  await press(cardOf(container, OFFER.name), "Download");
  await press(container, "Yes, download it");
  assert.deepEqual(arty.sent, [{ action: "download", model: OFFER.name }, { action: "download", model: OFFER.name, agreed: "c1" }]);
  assert.match(wordsOf(container), /some-model:8b is being downloaded: 1\.0 GB of 5\.0 GB, 20%/);
  assert.equal(button(container, "Download"), undefined);
});

test("every model that fits is offered in the engine's order, the others only with the reason", async () => {
  const container = await opened(new FakeArty());
  const names = inside(container).filter(({ tag }) => tag === "h3").map(wordsOf);
  assert.deepEqual(names.slice(-3), [OFFER.name, SECOND.name, UNSIZED.name]);
  assert.match(wordsOf(cardOf(container, SECOND.name)), /Download: 3\.0 GBFits partly/);
  assert.equal(button(cardOf(container, SECOND.name), "Download").disabled, false);
  assert.match(wordsOf(cardOf(container, UNSIZED.name)), /size not known.*The engine can't tell its size\./);
  assert.equal(button(cardOf(container, UNSIZED.name), "Download"), undefined);
  assert.match(wordsOf(container), /Left out by the enginegiant:120b: it needs too much/);
  assert.equal(cardOf(container, "giant:120b"), undefined);
});

test("a disk that can't be seen is said beside the models to download", async () => {
  const container = await opened(new FakeArty({ lists: [listing({ free_bytes: null, limits: [] })] }));
  assert.match(wordsOf(container), /Arty can't see how much room the engine's disk has/);
  assert.doesNotMatch(wordsOf(container), /What isn't possible here yet/);
});

test("more than one graphics card is shown with what each model uses and how it is set, without a button", async () => {
  const uses = { now: "chosen automatically", suggested: "Card 1", why: "it fits there" };
  const more = { cards: CARDS, cards_note: "One has no id.", cards_how: "Only the engine's own file can set it.", models: [model("home:14b", { card: uses }), model("spare:7b", { card: null })] };
  const container = await opened(new FakeArty({ lists: [listing(more)] }));
  const shown = cardOf(container, "Graphics cards");
  assert.match(wordsOf(shown), /Card 1: Big Card, 24\.0 GB, 20\.0 GB free\. Id: GPU-aaaa.*Card 2: Small Card, 12\.0 GB, free memory not known\. It has no id.*One has no id\..*Only the engine's own file/);
  assert.equal(inside(shown).some(({ tag }) => tag === "button"), false);
  assert.match(wordsOf(cardOf(container, "home:14b")), /Graphics card: chosen automaticallyThe engine suggests: Card 1The engine says: "it fits there"/);
  assert.doesNotMatch(wordsOf(cardOf(container, "spare:7b")), /Graphics card/);
});

test("the card the engine would choose too is not suggested again", async () => {
  const uses = { now: "Card 1", suggested: "Card 1", why: "it fits there" };
  const container = await opened(new FakeArty({ lists: [listing({ cards: CARDS, models: [model("home:14b", { card: uses })] })] }));
  assert.match(wordsOf(cardOf(container, "home:14b")), /Graphics card: Card 1The engine says: "it fits there"/);
  assert.doesNotMatch(wordsOf(container), /The engine suggests/);
});

test("one graphics card is not worth a word", async () => {
  const container = await opened(new FakeArty({ lists: [listing({ models: [model("home:14b", { card: { now: "Card 1", suggested: "Card 1", why: "" } })] })] }));
  assert.doesNotMatch(wordsOf(container), /Graphics card|Big Card/);
});

const choice = (card, words, isNow = false) => ({ card, words, is_now: isNow });
const CHOICES = [choice("auto", "Automatic", true), choice("GPU-aaaa", "Card 1: Big Card"), choice("GPU-bbbb", "Card 2: Small Card")];
const PLACED = { now: "chosen automatically", suggested: "Card 1", why: "it fits there", set_by: "nobody, so it is automatic", note: "", fits: true, fits_why: "it needs 9000 MiB", waits: false, choices: CHOICES };
const twoCards = (use, more = {}) => listing({ cards: CARDS, cards_how: "It counts from the next load.", no_card_choice: "", models: [model("home:14b", { card: { ...PLACED, ...use } })], ...more });

test("a model says who set its card, whether it fits there and what waits", async () => {
  const card = wordsOf(cardOf(await opened(new FakeArty({ lists: [twoCards()] })), "home:14b"));
  assert.match(card, /Graphics card: chosen automaticallySet by: nobody, so it is automaticFits there when nothing else is loaded: it needs 9000 MiBThe engine suggests: Card 1/);
  assert.doesNotMatch(card, /moves the next time/);
  const waiting = { fits: false, waits: true, note: "the choice is not used" };
  assert.match(wordsOf(cardOf(await opened(new FakeArty({ lists: [twoCards(waiting)] })), "home:14b")), /Doesn't fit there: .*moves the next time it is loaded.*The engine says: "the choice is not used"/);
  assert.match(wordsOf(cardOf(await opened(new FakeArty({ lists: [twoCards({ fits: null, fits_why: "" })] })), "home:14b")), /Not known whether it fits there/);
});

test("a card is chosen with the server's question, its code and the app's name, and the page shows it", async () => {
  const asks = await refusal(409, { type: "needs_approval", message: "Use Card 2 (Small Card)?", agree: "c1" });
  const arty = new FakeArty({ lists: [twoCards(), twoCards({ now: "Card 2", set_by: "an app" })], answers: [asks, { done: true, warning: "" }] });
  const container = await opened(arty);
  await press(cardOf(container, "home:14b"), "Card 2: Small Card");
  assert.match(wordsOf(cardOf(container, "home:14b")), /Use Card 2 \(Small Card\)\?/);
  await press(container, "Yes, change it");
  const sent = { action: "choose_card", model: "home:14b", card: "GPU-bbbb", via: "iphone" };
  assert.deepEqual(arty.sent, [sent, { ...sent, agreed: "c1" }]);
  assert.match(wordsOf(cardOf(container, "home:14b")), /Graphics card: Card 2Set by: an app/);
  assert.match(globalThis.document.getElementById("toast").textContent, /undo it under Earlier changes/);
});

test("a refusal of the engine stands on the model's card, and a warning after a change is told", async () => {
  const gone = 'Nothing was changed. The engine says: "the card is gone"';
  const arty = new FakeArty({ lists: [twoCards()], answers: [await refusal(409, { message: gone }), { done: true, warning: "It couldn't be noted." }] });
  const container = await opened(arty);
  await press(cardOf(container, "home:14b"), "Card 1: Big Card");
  assert.ok(inside(cardOf(container, "home:14b")).some((element) => element.attributes.role === "alert" && wordsOf(element) === gone));
  await press(cardOf(container, "home:14b"), "Card 1: Big Card");
  assert.equal(globalThis.document.getElementById("toast").textContent, "It couldn't be noted.");
});

test("a screen reader hears whose card is chosen and which one is set, and the buttons wrap on a narrow screen", async () => {
  const container = await opened(new FakeArty({ lists: [twoCards()] }));
  const group = inside(cardOf(container, "home:14b")).find((element) => element.attributes.role === "group");
  assert.equal(group.attributes["aria-label"], "Graphics card of home:14b");
  const buttons = inside(group).filter(({ tag }) => tag === "button");
  assert.deepEqual(buttons.map(({ attributes, disabled }) => [attributes["aria-label"], attributes["aria-pressed"], disabled]),
    [["Automatic, for home:14b", "true", true], ["Card 1: Big Card, for home:14b", "false", false], ["Card 2: Small Card, for home:14b", "false", false]]);
  assert.equal(inside(group).find((element) => element.children.includes(buttons[0])).className, "row");
  const styles = readFileSync(new URL("../app.css", import.meta.url), "utf8");
  assert.match(styles, /^\.row \{[^}]*flex-wrap: wrap;/m);
});

test("without the owner's switch the cards can be read and not chosen", async () => {
  const container = await opened(new FakeArty({ lists: [twoCards({}, { can_change: false, why_not: "Switched off." })] }));
  assert.equal(button(cardOf(container, "home:14b"), "Card 1: Big Card").disabled, true);
});

test("an engine without a choice, and one without a card, say so in one sentence without a button", async () => {
  const older = { now: "Card 1", suggested: "Card 1", why: "" };
  const page = await opened(new FakeArty({ lists: [listing({ cards: CARDS, cards_how: "This engine takes no choice.", models: [model("home:14b", { card: older })] })] }));
  assert.match(wordsOf(cardOf(page, "Graphics cards")), /This engine takes no choice\./);
  assert.doesNotMatch(wordsOf(page), /Set by|Set the graphics card|undefined/);
  const none = await opened(new FakeArty({ lists: [listing({ cards: [], no_card_choice: "There is nothing to choose.", models: [model("home:14b", { card: { ...PLACED, choices: [] } })] })] }));
  assert.equal(wordsOf(none).split("There is nothing to choose.").length, 2);
  assert.doesNotMatch(wordsOf(none), /Graphics card|Set the graphics card/);
});

test("one card without a stored choice shows nothing new", async () => {
  const plain = wordsOf(await opened(new FakeArty({ lists: [listing({ models: [model("home:14b")] })] })));
  const single = listing({ no_card_choice: "There is nothing to choose.", models: [model("home:14b", { card: { ...PLACED, choices: [] } })] });
  assert.equal(wordsOf(await opened(new FakeArty({ lists: [single] }))), plain);
});

test("a chosen card that is gone is told and can be taken back with one card or none", async () => {
  const choices = [choice("auto", "Automatic"), choice("file", "The engine's own file")];
  const gone = { ...PLACED, now: "a card that isn't there now (GPU-bbbb)", suggested: "Card 1", set_by: "an app", fits: null, fits_why: "", choices };
  for (const cards of [[CARDS[0]], []]) {
    const asks = await refusal(409, { type: "needs_approval", message: "Go back to the engine's own file?", agree: "c1" });
    const arty = new FakeArty({ lists: [listing({ cards, no_card_choice: "", models: [model("home:14b", { card: gone }), model("spare:7b", { card: { ...PLACED, choices: [] } })] })], answers: [asks, { done: true, warning: "" }] });
    const container = await opened(arty);
    assert.match(wordsOf(cardOf(container, "home:14b")), /Graphics card: a card that isn't there now \(GPU-bbbb\)Set by: an app/);
    assert.doesNotMatch(wordsOf(cardOf(container, "spare:7b")), /Graphics card|Set the graphics card/);
    assert.equal(button(container, "Automatic").disabled, false);
    await press(cardOf(container, "home:14b"), "The engine's own file");
    await press(container, "Yes, change it");
    assert.deepEqual(arty.sent[1], { action: "choose_card", model: "home:14b", card: "file", via: "iphone", agreed: "c1" });
  }
});

test("the progress goes on by itself, survives a lost connection and ends with the new list", async () => {
  const at = (completed) => ({ downloading: { name: OFFER.name, total: 4e9, completed }, last_download: null });
  const done = listing({ offers: [], last_download: { name: OFFER.name, ok: true, cancelled: false, message: "" } });
  const arty = new FakeArty({ lists: [listing({ downloading: at(0).downloading }), done],
    progress: [at(2e9), new Error("offline"), at(3e9), { downloading: null, last_download: null }] });
  const container = await opened(arty);
  assert.match(wordsOf(container), /0 MB of 4\.0 GB, 0%/);
  for (const expected of [/2\.0 GB of 4\.0 GB, 50%/, /can't be reached/, /75%/, /some-model:8b was downloaded/]) {
    mock.timers.tick(2000);
    await settle();
    assert.match(wordsOf(container), expected);
  }
  mock.timers.tick(20000);
  await settle();
  assert.equal(arty.looks, 4);
});

test("a page that was left stops asking", async () => {
  const arty = new FakeArty({ lists: [listing({ downloading: { name: OFFER.name, total: 0, completed: 0 } })], progress: [{ downloading: null }] });
  const container = await opened(arty);
  assert.match(wordsOf(container), /hasn't told a size yet/);
  for (const element of inside(container)) element.isConnected = false;
  mock.timers.tick(20000);
  await settle();
  assert.equal(arty.looks, 0);
});

test("a download is cancelled by name, and how the last one ended is told", async () => {
  const running = listing({ downloading: { name: OFFER.name, total: 5e9, completed: 1e9 } });
  const ended = (cancelled, message) => listing({ last_download: { name: OFFER.name, ok: false, cancelled, message } });
  const arty = new FakeArty({ lists: [running, ended(true, "You cancelled it.")], answers: [{ done: true }] });
  const container = await opened(arty);
  await press(container, "Cancel the download");
  assert.deepEqual(arty.sent, [{ action: "cancel", model: OFFER.name }]);
  assert.match(wordsOf(container), /was not downloaded\. You cancelled it\./);
  const broken = await opened(new FakeArty({ lists: [ended(false, "Arty was restarted in the middle of it.")] }));
  assert.ok(inside(broken).some((element) => element.attributes.role === "alert" && /restarted/.test(wordsOf(element))));
});

test("while changing is off, or the engine only lists, nothing can be pressed and the reason is there", async () => {
  const off = await opened(new FakeArty({ lists: [listing({ can_change: false, why_not: "Switched off." })] }));
  assert.match(wordsOf(off), /Switched off\./);
  assert.equal(button(cardOf(off, OFFER.name), "Download").disabled, true);
  assert.equal(button(cardOf(off, "spare:7b"), "Remove").disabled, true);
  const listed = await opened(new FakeArty({ lists: [listing({ offers: [], left_out: [], offer_note: "This engine only lists.", only_lists: true })] }));
  assert.match(wordsOf(listed), /This engine only lists\./);
  assert.equal(button(cardOf(listed, "spare:7b"), "Remove").disabled, true);
});

test("a silent engine is told with a way to try again", async () => {
  const container = await opened(new FakeArty({ lists: [await refusal(503, { message: "The engine isn't answering." }), listing()] }));
  assert.match(wordsOf(container), /isn't answering/);
  await press(container, "Try again");
  assert.ok(cardOf(container, "spare:7b"));
});

const LOST_WORDS = "Arty's answer got lost, so it may have worked or still be going on: check the list on this page.";

async function answeredYes(answer) {
  const asks = await refusal(409, { type: "needs_approval", message: QUESTION, agree: "one-time" });
  const arty = new FakeArty({ lists: [listing(), listing({ models: [] })], answers: [asks, answer] });
  const toast = new FakeElement("div");
  const container = await opened(arty);
  globalThis.document.getElementById = () => toast;
  await press(cardOf(container, "spare:7b"), "Remove");
  await press(container, "Yes, remove it");
  return { container, said: wordsOf(toast) };
}

test("when the answer to a yes is lost the page says that it may have worked and is read again", async () => {
  const { ArtyError } = await import("../js/api.js");
  const failed = (status, more = {}) => Object.assign(new ArtyError(status, "failed"), more);
  const lost = [failed(0), failed(-1), failed(500), failed(502), failed(504), failed(520), failed(524), failed(527), failed(528), failed(529),
    new TypeError("the connection broke")];
  for (const error of lost) {
    const { container, said } = await answeredYes(error);
    assert.equal(said, LOST_WORDS, String(error.status));
    assert.match(wordsOf(container), /The engine has no model yet/, String(error.status));
  }
});

test("a yes that never left, and a refusal of the brain, are told as they are", async () => {
  const { ArtyError } = await import("../js/api.js");
  const failed = (status, more = {}) => Object.assign(new ArtyError(status, "failed"), more);
  const told = [failed(0, { neverSent: true }), failed(-1, { isAway: true }), failed(503), await refusal(409, { message: "failed" }),
    await refusal(500, { message: "failed" })];
  for (const error of told) {
    const { container, said } = await answeredYes(error);
    assert.equal(said, "", String(error.status));
    assert.match(wordsOf(cardOf(container, "spare:7b")), /failed/, String(error.status));
  }
});

test("a lost answer before any yes is only the error", async () => {
  const { ArtyError } = await import("../js/api.js");
  const arty = new FakeArty({ answers: [new ArtyError(0, "no connection")] });
  const container = await opened(arty);
  await press(cardOf(container, "spare:7b"), "Remove");
  assert.match(wordsOf(cardOf(container, "spare:7b")), /no connection/);
});

const RUNNING_DOWNLOAD = { name: "some:8b", total: 5e9, completed: 1e9 };

async function cancelled(answer) {
  const arty = new FakeArty({ lists: [listing({ downloading: RUNNING_DOWNLOAD }), listing({ models: [] })], answers: [answer] });
  const toast = new FakeElement("div");
  const container = await opened(arty);
  globalThis.document.getElementById = () => toast;
  await press(container, "Cancel the download");
  return { container, said: wordsOf(toast) };
}

test("when the answer to a cancel is lost the page says that it may have worked and is read again", async () => {
  const { ArtyError } = await import("../js/api.js");
  for (const status of [0, -1, 500, 502]) {
    const { container, said } = await cancelled(new ArtyError(status, "failed"));
    assert.equal(said, LOST_WORDS, String(status));
    assert.match(wordsOf(container), /The engine has no model yet/, String(status));
  }
});

test("a refused cancel is told as it is", async () => {
  const { container, said } = await cancelled(await refusal(409, { message: "Nothing is being downloaded." }));
  assert.equal(said, "");
  assert.match(wordsOf(container), /Nothing is being downloaded\./);
  assert.doesNotMatch(wordsOf(container), /wasn't sent/);
});

test("a yes or a cancel that never left says that it wasn't sent", async () => {
  const { ArtyError } = await import("../js/api.js");
  const unsent = () => Object.assign(new ArtyError(0, "No way there."), { neverSent: true });
  for (const { container, said } of [await answeredYes(unsent()), await cancelled(unsent())]) {
    assert.equal(said, "");
    assert.match(wordsOf(container), /That wasn't sent, so nothing changed\. No way there\./);
  }
});

async function lostAfterLeaving(press_first) {
  const { ArtyError } = await import("../js/api.js");
  const asks = await refusal(409, { type: "needs_approval", message: QUESTION, agree: "one-time" });
  const arty = new FakeArty({ lists: [listing({ downloading: press_first ? null : RUNNING_DOWNLOAD }), listing({ models: [] })], answers: [asks] });
  let reads = 0;
  const read = arty.engineModels.bind(arty);
  arty.engineModels = () => { reads += 1; return read(); };
  const toast = new FakeElement("div");
  const container = await opened(arty);
  globalThis.document.getElementById = () => toast;
  let lose;
  const pending = new Promise((_, reject) => { lose = reject; });
  const answered = arty.changeEngineModels.bind(arty);
  if (press_first) await press(cardOf(container, "spare:7b"), "Remove");
  arty.changeEngineModels = () => pending;
  await press(container, press_first ? "Yes, remove it" : "Cancel the download");
  for (const element of inside(container)) element.isConnected = false;
  lose(new ArtyError(0, "failed"));
  await settle();
  arty.changeEngineModels = answered;
  return { said: wordsOf(toast), reads };
}

test("an answer lost after the page was left is said there, and nobody is pulled back", async () => {
  for (const pressFirst of [true, false]) {
    assert.deepEqual(await lostAfterLeaving(pressFirst), { said: LOST_WORDS, reads: 1 }, String(pressFirst));
  }
});

test("a first press that never left shows only why", async () => {
  const { ArtyError } = await import("../js/api.js");
  const arty = new FakeArty({ answers: [Object.assign(new ArtyError(0, "No way there."), { neverSent: true })] });
  const container = await opened(arty);
  await press(cardOf(container, "spare:7b"), "Remove");
  assert.match(wordsOf(cardOf(container, "spare:7b")), /No way there\./);
  assert.doesNotMatch(wordsOf(container), /wasn't sent/);
});
