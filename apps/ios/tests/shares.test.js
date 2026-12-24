import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import { ArtyApi, ArtyError } from "../js/api.js";

class FakeElement {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.listeners = {};
    this.attributes = {};
    this.textContent = "";
    this.hidden = false;
    this.disabled = false;
    this.isConnected = true;
    this.classList = { add() {}, remove() {} };
    this.dataset = {};
    this.className = "";
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children = children; }
  closest() { return null; }
  get innerHTML() { return this.html ?? ""; }
  set innerHTML(value) { this.html = value; }
}

const toast = new FakeElement("div");

function installPage() {
  globalThis.Node = FakeElement;
  globalThis.document = {
    createElement: (tag) => new FakeElement(tag),
    getElementById: () => toast,
    visibilityState: "visible",
    addEventListener() {},
  };
}

function allText(element) {
  return element.children.flatMap((child) => (typeof child === "string" ? [child] : [element.textContent, ...allText(child)])).filter(Boolean);
}

function findAll(element, wanted) {
  return element.children.flatMap((child) => (typeof child === "string" ? [] : [...(wanted(child) ? [child] : []), ...findAll(child, wanted)]));
}

function button(element, label) {
  return findAll(element, (child) => child.tag === "button" && allText(child).includes(label))[0];
}

const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

function reply(status, body) {
  const text = JSON.stringify(body);
  return { status, type: "basic", text: async () => text, json: async () => JSON.parse(text) };
}

function fakeFetch(...replies) {
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push({ url, ...options });
    return replies.shift();
  };
  return { calls, fetchImpl };
}

const MADE = { id: 7, kind: "task", source_id: 3, title: "Backup guides", created: 1000, expires: 605800,
  files: [], path: "/shared/abc", url: "https://arty.example/shared/abc", reach: "home" };
const FILE_RESULT = "Report: [report.txt](https://arty.example/arty-files/0123456789abcdef01/tok3n/report%20one.txt) and again "
  + "/arty-files/0123456789abcdef01/tok3n/report%20one.txt and [pic](/arty-files/fedcba9876543210fe/t2/pic.png)";

test("the api makes, lists and revokes share links on the brain's routes", async () => {
  const { calls, fetchImpl } = fakeFetch(reply(201, MADE), reply(200, { shares: [MADE] }), reply(200, { ok: true }));
  const api = new ArtyApi({ apiKey: "k", accessId: "", accessSecret: "" }, { base: "https://arty.example/", fetchImpl });
  assert.equal((await api.createShare("task", 3, { hours: 24, files: ["0123456789abcdef01"] })).url, MADE.url);
  assert.deepEqual(await api.shares(), [MADE]);
  await api.revokeShare(7);
  assert.deepEqual(calls.map((call) => [call.method, call.url]), [
    ["POST", "https://arty.example/v1/shares"], ["GET", "https://arty.example/v1/shares"],
    ["DELETE", "https://arty.example/v1/shares/7"]]);
  assert.deepEqual(JSON.parse(calls[0].body), { kind: "task", id: 3, hours: 24, files: ["0123456789abcdef01"] });
});

test("a length that isn't a whole number is left for the brain's default", async () => {
  const { calls, fetchImpl } = fakeFetch(reply(201, MADE));
  await new ArtyApi({ apiKey: "k" }, { fetchImpl }).createShare("later", 2, { hours: Number.NaN });
  assert.deepEqual(JSON.parse(calls[0].body), { kind: "later", id: 2, files: [] });
});

test("files the result links to are offered once each with their plain names", async () => {
  installPage();
  const { linkedFiles } = await import("../js/shares.js");
  assert.deepEqual(linkedFiles(FILE_RESULT), [
    { id: "0123456789abcdef01", name: "report one.txt" }, { id: "fedcba9876543210fe", name: "pic.png" }]);
  assert.deepEqual(linkedFiles(null), []);
  assert.deepEqual(linkedFiles("/arty-files/0123456789abcdef01/t/%E0%A4%A.txt")[0].name, "%E0%A4%A.txt");
});

test("the reach note says in one plain line where a link opens", async () => {
  installPage();
  const { reachNote } = await import("../js/shares.js");
  assert.equal(reachNote("anywhere"), "Works anywhere");
  assert.equal(reachNote("home"), "Only opens on your home network");
  assert.equal(reachNote("public"), "Only opens on your home network");
  assert.equal(reachNote(undefined), "Only opens on your home network");
});

test("a link made on a brain with a public address says it works anywhere", async () => {
  installPage();
  const { shareBox } = await import("../js/shares.js");
  const api = { createShare: async () => ({ ...MADE, reach: "anywhere" }), revokeShare: async () => {} };
  const box = shareBox(api, "task", 3, "plain answer", () => {});
  button(box, "Make link").listeners.click();
  await settle();
  assert.ok(allText(box).includes("Works anywhere"));
  assert.ok(!allText(box).some((text) => /home network/.test(text)));
});

test("each refusal reads as plain words", async () => {
  installPage();
  const { shareFailure } = await import("../js/shares.js");
  assert.equal(shareFailure(new ArtyError(409, "x")), "Only a finished result can be shared.");
  assert.equal(shareFailure(new ArtyError(429, "x")), "Too many share links are live. Revoke some first.");
  assert.equal(shareFailure(new ArtyError(413, "x")), "That is too big to share.");
  assert.equal(shareFailure(new ArtyError(404, "x")), "That result or file is gone.");
  assert.equal(shareFailure(new ArtyError(500, "The brain broke")), "The brain broke");
});

test("sharing shows the link, when it stops working and Revoke, with only the ticked files sent", async () => {
  installPage();
  const { shareBox } = await import("../js/shares.js");
  const sent = [];
  const revoked = [];
  const api = {
    createShare: async (kind, id, options) => { sent.push([kind, id, options]); return MADE; },
    revokeShare: async (id) => { revoked.push(id); },
  };
  let changes = 0;
  const box = shareBox(api, "task", 3, FILE_RESULT, () => { changes += 1; });
  const ticks = findAll(box, (child) => child.tag === "input" && child.attributes.type === "checkbox");
  assert.equal(ticks.length, 2);
  ticks[1].checked = true;
  findAll(box, (child) => child.tag === "select")[0].value = "24";
  button(box, "Make link").listeners.click();
  await settle();
  assert.deepEqual(sent, [["task", 3, { hours: 24, files: ["fedcba9876543210fe"] }]]);
  const shown = findAll(box, (child) => child.tag === "input" && child.value === MADE.url);
  assert.equal(shown.length, 1);
  assert.ok(allText(box).some((text) => text.startsWith("Works until ")));
  assert.ok(allText(box).includes("Only opens on your home network"));
  const revoke = button(box, "Revoke");
  await revoke.listeners.click();
  await revoke.listeners.click();
  await settle();
  assert.deepEqual(revoked, [7]);
  assert.ok(allText(box).includes("Link revoked."));
  assert.equal(changes, 2);
});

test("a refused share says why and shows no link", async () => {
  installPage();
  const { shareBox } = await import("../js/shares.js");
  const api = { createShare: async () => { throw new ArtyError(409, "only a finished result can be shared"); } };
  const box = shareBox(api, "later", 2, "plain answer", () => {});
  button(box, "Make link").listeners.click();
  await settle();
  assert.equal(toast.textContent, "Only a finished result can be shared.");
  assert.ok(button(box, "Make link"));
});

test("the shared links list shows each live link with its end and a Revoke", async () => {
  installPage();
  const { renderShares } = await import("../js/shares.js");
  const container = new FakeElement("section");
  const revoked = [];
  const api = { shares: async () => [MADE, { ...MADE, id: 8, title: "<b>Other</b>" }], revokeShare: async (id) => { revoked.push(id); } };
  await renderShares(container, api);
  assert.ok(allText(container).includes("<b>Other</b>"));
  assert.equal(findAll(container, (child) => child.tag === "button" && allText(child).includes("Revoke")).length, 2);
  const empty = new FakeElement("section");
  await renderShares(empty, { shares: async () => [] });
  assert.ok(allText(empty).includes("No live share links."));
  const broken = new FakeElement("section");
  await renderShares(broken, { shares: async () => { throw new Error("offline"); } });
  assert.ok(allText(broken).includes("offline"));
});

test("only finished tasks and answered later items get a Share button", async () => {
  installPage();
  const { renderTasks } = await import("../js/manage.js");
  const { renderLater } = await import("../js/laterpage.js");
  const tasks = new FakeElement("div");
  await renderTasks(tasks, {
    tasks: async () => [{ id: 1, status: "done", title: "Done", result: "All done", updated: 1 },
      { id: 2, status: "running", title: "Going", result: null, updated: 1 }],
    shares: async () => [],
  });
  assert.equal(findAll(tasks, (child) => child.tag === "button" && allText(child).includes("Share")).length, 1);
  const later = new FakeElement("div");
  await renderLater(later, {
    later: async () => ({ items: [{ id: 4, status: "done", message: "Q", answer: "A", created: 1 },
      { id: 5, status: "waiting", message: "Q2", answer: null, created: 1 }], jobs: [] }),
    shares: async () => [],
  }, { schedule: () => 0, cancel: () => {} });
  assert.equal(findAll(later, (child) => child.tag === "button" && allText(child).includes("Share")).length, 1);
});

test("the offline cache moved to a new version for the share files", () => {
  const worker = readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  assert.match(worker, /"js\/shares\.js"/);
});
