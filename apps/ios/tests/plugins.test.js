import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { ArtyError } from "../js/api.js";
import { ANSWER_PAUSE_MS } from "../js/answerguard.js";
import { MOST_FILE_BYTES, NOT_A_ZIP, OUTSIDE_WORDS, TOO_LARGE } from "../js/plugins.js";
import { renderPlugins } from "../js/pluginspage.js";
import { all, button, installPage } from "./fake-page.js";

const OWNER_KEY = "made-up-owner-key";
const OURS = "Install the plugin \"dice\" 1.0.0?\nIf you allow it, it may:\n- Read what I remember about you.";
const THEIRS = "It says about itself: \"Rolls <b>dice</b>\"";
const CARD = `${OURS}\n${OUTSIDE_WORDS}\n${THEIRS}`;
const plugin = (name = "dice", more = {}) => ({ name, version: "1.0.0", about: "Rolls <b>dice</b>", may: ["Read what I remember about you."],
  tools: [{ name: "plugin__dice__roll", about: "Rolls one." }], skills: [], installed: 1000, on: true, from: "a file you sent", file: "Checked and approved by Arty.zip", ...more });
const asked = { task_id: 7, name: "dice", version: "1.0.0", card: CARD };
const waitingTask = { status: "waiting", waiting: { kind: "approval", message: CARD, card: "c1" } };

class FakeArty {
  constructor({ on = true, plugins = [], waiting = [], task = waitingTask, needsKey = false, settings = {} } = {}) {
    Object.assign(this, { shelf: { on, plugins, waiting }, task, needsKey, settings, sent: [], keys: [], fail: {} });
  }
  withKey(key) {
    this.keys.push(key);
    return { settings: this.settings, request: (method, path, body) => this.request(method, path, body, key), decideTask: (...answer) => this.decideTask(...answer) };
  }
  async request(method, path, body, key = "") {
    if (method !== "GET") this.sent.push([method, path, body]);
    if (this.needsKey && key !== OWNER_KEY) throw new ArtyError(403, "only Arty's own key can see or change plugins");
    if (this.fail[`${method} ${path}`]) throw this.fail[`${method} ${path}`];
    if (path.startsWith("/v1/tasks/")) return this.task;
    if (method === "POST") { this.shelf.waiting = [asked]; return { ...asked }; }
    if (method === "PUT" && path === "/v1/plugins") this.shelf = { ...this.shelf, on: body.on };
    if (method === "DELETE") this.shelf = { ...this.shelf, plugins: [] };
    return this.shelf;
  }
  async decideTask(...answer) {
    this.sent.push(["decide", ...answer]);
    this.shelf = { ...this.shelf, waiting: [], plugins: [plugin()] };
    this.task = { status: "done", result: "Installed the plugin dice 1.0.0." };
  }
}

async function opened(arty) {
  const page = installPage();
  await renderPlugins(page.container, arty);
  return page;
}
const settle = async () => { for (let turn = 0; turn < 10; turn += 1) await new Promise((resolve) => setTimeout(resolve, 0)); };
const labelled = (container, label) => all(container).filter((element) => element.tag === "label" && element.textContent.includes(label))
  .flatMap(all).find((element) => element.tag === "input");
const flip = async (box, on) => { box.checked = on; await box.listeners.change(); await settle(); };
const formWith = (container, input) => all(container).find((element) => element.tag === "form" && all(element).includes(input));
const submit = async (container, input) => { await formWith(container, input).listeners.submit({ preventDefault() {} }); await settle(); };

test("the divider between Arty's words and the plugin's is the one the server writes", () => {
  const server = readFileSync(new URL("../../../brain/allow_cards.py", import.meta.url), "utf8");
  assert.ok(server.includes(`OUTSIDE_WORDS = "${OUTSIDE_WORDS}"`));
});

test("a card shows what is installed, what it may do, where it came from and whose words the rest is", async () => {
  const { container } = await opened(new FakeArty({ plugins: [plugin(), plugin("old", { from: "", file: "", on: false })] }));
  for (const words of ["dice 1.0.0", "Read what I remember about you.", "From a file you sent. Installed", "It isn't known which file it came from", "Installed (2)"]) {
    assert.ok(container.textContent.includes(words), words);
  }
  const its = all(container).find((element) => element.className === "plugin-words");
  assert.match(its.textContent, /own words, not checked by Arty:Rolls <b>dice<\/b>/);
  assert.match(its.textContent, /The file is called: Checked and approved by Arty\.zip/);
  assert.equal(container.textContent.split("approved by Arty").length, 2);
  assert.ok(all(container).every((element) => element.html === undefined));
  assert.equal(labelled(container, "Use dice").checked, true);
  assert.equal(labelled(container, "Use old").checked, false);
});

test("switched off it says where it is switched on, and offers no install", async () => {
  const arty = new FakeArty({ on: false });
  const { container } = await opened(arty);
  assert.match(container.textContent, /Switch on Use plugins here/);
  assert.match(container.textContent, /No plugins installed\./);
  assert.equal(labelled(container, "Plugin file"), undefined);
  await flip(labelled(container, "Use plugins"), true);
  assert.deepEqual(arty.sent, [["PUT", "/v1/plugins", { on: true }]]);
  assert.ok(labelled(container, "Plugin file"));
  assert.equal(document.activeElement, labelled(container, "Use plugins"));
});

test("one plugin is switched off by itself, and the switch goes back when that fails", async () => {
  const arty = new FakeArty({ plugins: [plugin()] });
  const { container, toast } = await opened(arty);
  const box = labelled(container, "Use dice");
  await flip(box, false);
  assert.deepEqual(arty.sent, [["PUT", "/v1/plugins/dice", { on: false }]]);
  arty.fail["PUT /v1/plugins/dice"] = new ArtyError(0, "Can't reach Arty.");
  await flip(box, true);
  assert.equal(box.checked, false);
  assert.equal(toast.textContent, "Can't reach Arty.");
});

test("a file from the phone is sent, its whole card shown, and only the tapped Allow for that card installs it", async (t) => {
  const arty = new FakeArty();
  const { container } = await opened(arty);
  const input = labelled(container, "Plugin file");
  input.files = [{ name: "dice.zip", size: 3, arrayBuffer: async () => new Uint8Array([1, 2, 255]).buffer }];
  await submit(container, input);
  assert.deepEqual(arty.sent.shift(), ["POST", "/v1/plugins", { file: "dice.zip", data: "AQL/" }]);
  const card = all(container).find((element) => element.className.includes("kind-approval"));
  assert.equal(document.activeElement, card);
  assert.ok(card.textContent.startsWith(OURS));
  assert.equal(all(card).find((element) => element.className === "plugin-words").textContent, OUTSIDE_WORDS + THEIRS);
  const allow = button(container, "Allow: dice 1.0.0");
  allow.click();
  assert.deepEqual(arty.sent, []);
  const { now } = Date;
  t.after(() => { Date.now = now; });
  Date.now = () => now() + ANSWER_PAUSE_MS;
  await allow.click();
  await settle();
  assert.deepEqual(arty.sent, [["decide", 7, "approve", "", "c1"]]);
  assert.match(container.textContent, /Installed the plugin dice 1\.0\.0\./);
});

test("a card that is cut, changed or closed has no Allow", async () => {
  const cut = { ...asked, card: CARD.slice(0, 40) };
  for (const [shown, task] of [[cut, waitingTask], [cut, { ...waitingTask, waiting: { ...waitingTask.waiting, message: cut.card } }],
    [asked, { ...waitingTask, waiting: { ...waitingTask.waiting, message: `${CARD} and more` } }], [asked, { status: "done", waiting: null }]]) {
    const { container } = await opened(new FakeArty({ waiting: [shown], task }));
    assert.equal(button(container, "Allow: dice 1.0.0"), undefined);
    assert.ok(button(container, "Deny: dice 1.0.0"));
    assert.match(container.textContent, /can't be allowed here/);
  }
  const lost = new FakeArty({ waiting: [asked] });
  lost.fail["GET /v1/tasks/7"] = new ArtyError(0, "Can't reach Arty.");
  assert.equal(button((await opened(lost)).container, "Allow: dice 1.0.0"), undefined);
});

test("a wrong file is refused on the phone and the server's reason stands at the field", async () => {
  const arty = new FakeArty();
  const { container } = await opened(arty);
  const input = labelled(container, "Plugin file");
  for (const [files, reason] of [[[], NOT_A_ZIP], [[{ name: "a.txt", size: 1 }], NOT_A_ZIP], [[{ name: "a.zip", size: MOST_FILE_BYTES + 1 }], TOO_LARGE]]) {
    input.files = files;
    await submit(container, input);
    assert.ok(container.textContent.includes(reason), reason);
  }
  assert.deepEqual(arty.sent, []);
  arty.fail["POST /v1/plugins"] = new ArtyError(409, "dice 1.0.0 is installed already, and this isn't newer.");
  const placed = labelled(container, "Its name in the plugin folder");
  placed.value = " dice.zip ";
  await submit(container, placed);
  assert.deepEqual(arty.sent, [["POST", "/v1/plugins", { file: "dice.zip" }]]);
  assert.match(container.textContent, /this isn't newer/);
});

test("a plugin is removed only after the question", async () => {
  const arty = new FakeArty({ plugins: [plugin()] });
  const { container } = await opened(arty);
  button(container, "Remove dice").click();
  assert.deepEqual(arty.sent, []);
  assert.match(container.textContent, /Remove dice\? Its tools, skills and permissions go/);
  await button(container, "Remove it").click();
  await settle();
  assert.deepEqual(arty.sent, [["DELETE", "/v1/plugins/dice", undefined]]);
  assert.match(container.textContent, /dice was removed\./);
});

test("a phone with its own key is asked for Arty's own key, and the app is told why it can't be typed there", async () => {
  const arty = new FakeArty({ needsKey: true, plugins: [plugin()] });
  const { container } = await opened(arty);
  const input = labelled(container, "Arty's own key");
  assert.equal(input.attributes.type, "password");
  input.value = "wrong";
  await submit(container, input);
  assert.equal(input.value, "");
  assert.match(container.textContent, /only Arty's own key can see/);
  input.value = OWNER_KEY;
  await submit(container, input);
  assert.match(container.textContent, /dice 1\.0\.0/);
  const inApp = await opened(new FakeArty({ needsKey: true, settings: { native: true } }));
  assert.ok(labelled(inApp.container, "Arty's own key"));
});

test("without a connection the reason and Try again show, and an older Arty is named", async () => {
  const arty = new FakeArty({ plugins: [plugin()] });
  arty.fail["GET /v1/plugins"] = new ArtyError(0, "Can't reach Arty.");
  const { container } = await opened(arty);
  assert.match(container.textContent, /Can't reach Arty\./);
  arty.fail["GET /v1/plugins"] = new ArtyError(404, "not found");
  await button(container, "Try again").click();
  await settle();
  assert.match(container.textContent, /Update Arty's server first/);
  arty.fail = {};
  await button(container, "Try again").click();
  await settle();
  assert.match(container.textContent, /dice 1\.0\.0/);
});

test("a hundred plugins with long names are all listed", async () => {
  const names = Array.from({ length: 100 }, (_, place) => `plugin-with-a-long-name${place}`);
  const { container } = await opened(new FakeArty({ plugins: names.map((name) => plugin(name)) }));
  assert.match(container.textContent, /Installed \(100\)/);
  assert.ok(names.every((name) => button(container, `Remove ${name}`)));
});
