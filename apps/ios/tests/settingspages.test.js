import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const OWNER_KEY = "made-up-owner-key";
const SERVICE_KEY = "made-up-service-key";
const SENTENCE = "Arty would stop asking you on example.com.";
const GROUPS = [{ id: "models", label: "Models" }, { id: "rules", label: "Rules" }, { id: "connections", label: "Connections" }];

class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, children: [], listeners: {}, attributes: {}, textContent: "", value: "", checked: false, hidden: false,
      disabled: false, dataset: {}, classList: { add() {}, remove() {} } });
  }
  get id() { return this.attributes.id ?? ""; }
  setAttribute(name, value) {
    this.attributes[name] = value;
    if (name === "hidden" || name === "disabled") this[name] = true;
  }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(child) { this.children.push(child); }
  replaceChildren(...children) { this.children = children; }
  focus() { globalThis.document.focused = this; }
  scrollIntoView() { globalThis.document.broughtUp = this; }
  get innerHTML() { throw new Error("settings must not go through innerHTML"); }
  set innerHTML(value) { throw new Error("settings must not go through innerHTML"); }
}

function fakePage() {
  const toast = new FakeElement("div");
  globalThis.Node = FakeElement;
  globalThis.document = { focused: null, createElement: (tag) => new FakeElement(tag), getElementById: () => toast };
  return { container: new FakeElement("div"), toast };
}

const inside = (element) => element.children.filter((child) => typeof child !== "string").flatMap((child) => [child, ...inside(child)]);
const wordsOf = (element) => [element.textContent, ...element.children.map((child) => (typeof child === "string" ? child : wordsOf(child)))].join("");
const settle = async () => { for (let turn = 0; turn < 6; turn += 1) await new Promise((resolve) => setTimeout(resolve, 0)); };
const button = (container, label) => inside(container).find((element) => element.tag === "button" && wordsOf(element).includes(label));
const labelled = (container, label) => {
  const found = inside(container).find((element) => element.tag === "label" && wordsOf(element).includes(label));
  return inside(found).find((element) => ["input", "textarea", "select"].includes(element.tag));
};
const press = async (container, label) => { button(container, label).listeners.click(); await settle(); };
const submit = async (container, place = 0) => {
  inside(container).filter((element) => element.tag === "form").at(place).listeners.submit({ preventDefault() {} });
  await settle();
};

const setting = (name, kind, value, more = {}) => ({ name, label: `Label of ${name}`, help: `Help of ${name}`, kind, value, is_set: true, limits: {}, fixed: [], ...more });
const rulesView = (revision = "r1", more = {}) => ({ group: "rules", revision, can_change: true, why_not: "", engine_answers: true, models: [], settings: [
  setting("approval.always", "names", ["workspace__gmail_send"], { fixed: ["workspace__gmail_send"] }),
  setting("approval.domains", "names", ["example.com", "bank.example"]),
  setting("max_tool_rounds", "number", 12, { limits: { low: 1, high: 50, unit: "steps" } }),
  setting("split_reader.enabled", "switch", false),
], ...more });
const SAVED_PROVIDER = { name: "Acme", address: "https://api.example.com/v1", style: "chat", models: [{ model: "big", label: "", input_price: null, output_price: null }],
  monthly_cap: null, timeout_seconds: 60, reply_limit_field: "max_tokens", has_key: true, header_names: [] };
const connectionsView = (value = { acme: SAVED_PROVIDER }) => ({ group: "connections", revision: "c1", can_change: true, why_not: "",
  styles: ["chat", "messages"], reply_limit_fields: ["max_tokens"], settings: [setting("providers", "connections", value), setting("auto_model", "online_model", "")] });

async function refusal(status, answer) {
  const { ArtyError } = await import("../js/api.js");
  return Object.assign(new ArtyError(status, answer.error?.message ?? "refused"), { answer });
}

class FakeArty {
  constructor(views, { answers = [], versions = [], canChange = true } = {}) {
    Object.assign(this, { views, answers, versions, canChange, sent: [], keys: [] });
  }
  withKey(key) { this.keys.push(key); return this; }
  async settingsOverview() {
    if (this.refuse && this.keys.at(-1) !== OWNER_KEY) throw await refusal(403, this.refuse);
    return { groups: GROUPS, can_change: this.canChange, why_not: this.canChange ? "" : "Switched off here.", safety_floors: ["Floors stay."],
      file_only: [{ name: "user_name", label: "Your name", needs_restart: true }], services: [{ name: "X", label: "Voice", is_set: true }] };
  }
  async settingsGroup(group) { return this.views[group]; }
  async next(call) {
    this.sent.push(call);
    const answer = this.answers.shift();
    if (answer?.status) throw await refusal(answer.status, answer.answer);
    return answer;
  }
  async saveSettings(group, change) { return this.next({ group, ...change }); }
  async testConnection(id, provider, agreed) { return this.next({ id, provider, agreed }); }
  async settingsVersions() { return this.versions; }
  async checkSettingsUndo(id, keys) {
    this.sent.push({ check: id, keys });
    if (this.lostKey && !keys.acme) throw await refusal(400, { problems: { "providers/acme": "Send the key." } });
    return { revision: "u1" };
  }
  async undoSettings(id, change) { return this.next({ undo: id, ...change }); }
}

async function opened(arty, group) {
  const page = fakePage();
  const { renderSettingsHome } = await import("../js/settingspages.js");
  await renderSettingsHome(page.container, arty);
  if (group) await press(page.container, group);
  return page;
}

test("the API sends each settings call to its own path, with where it comes from", async () => {
  const { ArtyApi } = await import("../js/api.js");
  const calls = [];
  const fetchImpl = async (url, options) => {
    calls.push([options.method, url.replace("https://arty.example", ""), options.body && JSON.parse(options.body), options.headers]);
    return { status: 200, type: "basic", text: async () => "{}" };
  };
  const api = new ArtyApi({ apiKey: "phone-key", accessId: "id", accessSecret: "secret" }, { fetchImpl, base: "https://arty.example" });
  await api.settingsOverview();
  await api.withKey(OWNER_KEY).saveSettings("rules", { revision: "r", values: { a: 1 } });
  await api.testConnection("acme", { name: "Acme" });
  await api.checkSettingsUndo(4, {});
  await api.undoSettings(4, { revision: "r", keys: {} });
  assert.deepEqual(calls.map(([method, path, body]) => [method, path, body]), [
    ["GET", "/v1/settings", undefined], ["PUT", "/v1/settings/rules", { revision: "r", values: { a: 1 }, via: "iphone" }],
    ["POST", "/v1/settings/connections/test", { id: "acme", provider: { name: "Acme" } }],
    ["POST", "/v1/settings/versions/4/check", { keys: {} }], ["POST", "/v1/settings/versions/4/undo", { revision: "r", keys: {}, via: "iphone" }]]);
  assert.equal(calls[1][3].Authorization, `Bearer ${OWNER_KEY}`);
  assert.equal(calls[1][3]["CF-Access-Client-Id"], "id");
  assert.equal(calls[2][3].Authorization, "Bearer phone-key");
});

test("the first page lists the groups, what stays on and what only the server can change", async () => {
  const { container } = await opened(new FakeArty({}, { canChange: false }));
  const shown = wordsOf(container);
  for (const part of ["Switched off here.", "Models", "Rules", "Connections", "Earlier changes", "Floors stay.", "Your name (user_name), needs a restart", "Voice: set"]) {
    assert.ok(shown.includes(part), part);
  }
});

test("a phone with its own key is asked for Arty's own key, which is used and not kept", async () => {
  const arty = new FakeArty({});
  arty.refuse = { error: { message: "only Arty's own key can see or change these settings" } };
  const { container } = await opened(arty);
  const input = labelled(container, "Arty's own key");
  assert.equal(input.attributes.type, "password");
  input.value = "wrong";
  await submit(container);
  assert.match(wordsOf(container), /only Arty's own key can see/);
  assert.equal(input.value, "");
  input.value = OWNER_KEY;
  await submit(container);
  assert.ok(button(container, "Rules"));
  assert.deepEqual(arty.keys, ["wrong", OWNER_KEY]);
});

test("only what was changed is sent, with the revision the page was opened with", async () => {
  const arty = new FakeArty({ rules: rulesView() }, { answers: [rulesView("r2", { warning: "" })] });
  const { container, toast } = await opened(arty, "Rules");
  assert.match(wordsOf(container), /Always on this list: workspace__gmail_send/);
  await submit(container);
  assert.match(toast.textContent, /Nothing was changed/);
  labelled(container, "max_tool_rounds").value = "20";
  labelled(container, "approval.domains").value = "example.com\n\n shop.example ";
  labelled(container, "approval.always").value = "workspace__calendar_add";
  labelled(container, "split_reader").checked = true;
  await submit(container);
  assert.deepEqual(arty.sent, [{ group: "rules", revision: "r1",
    values: { "approval.always": ["workspace__gmail_send", "workspace__calendar_add"], "approval.domains": ["example.com", "shop.example"], max_tool_rounds: 20, "split_reader.enabled": true } }]);
  assert.match(toast.textContent, /Saved/);
});

test("a refusal stands beside its field, is read out and gets the focus", async () => {
  const arty = new FakeArty({ rules: rulesView() }, { answers: [{ status: 400, answer: { problems: { max_tool_rounds: "This must be from 1 to 50.", version: "Other" } } }] });
  const { container } = await opened(arty, "Rules");
  const input = labelled(container, "max_tool_rounds");
  input.value = "many";
  await submit(container);
  assert.equal(arty.sent[0].values.max_tool_rounds, "many");
  assert.equal(input.attributes["aria-invalid"], "true");
  const line = inside(container).find((element) => element.id && input.attributes["aria-describedby"].split(" ").includes(element.id) && element.textContent);
  assert.deepEqual([line.textContent, line.hidden, line.attributes.role], ["This must be from 1 to 50.", false, "alert"]);
  assert.equal(globalThis.document.focused, input);
  assert.match(wordsOf(container), /Other/);
  assert.equal(input.value, "many");
});

test("a risky change shows its sentence and is sent again only with a yes and the typed key", async () => {
  const asks = [{ setting: "approval.domains", sentence: SENTENCE }];
  const arty = new FakeArty({ rules: rulesView() }, { answers: [{ status: 409, answer: { type: "needs_yes", asks } },
    { status: 403, answer: { type: "needs_key", asks, error: { message: "That isn't Arty's own key." } } }, rulesView("r2")] });
  const { container, toast } = await opened(arty, "Rules");
  labelled(container, "approval.domains").value = "bank.example";
  await submit(container);
  assert.ok(wordsOf(container).includes(SENTENCE));
  assert.equal(arty.sent.length, 1);
  assert.equal(arty.sent[0].agreed, undefined);
  const key = labelled(container, "Type Arty's own key");
  assert.equal(globalThis.document.focused, key);
  key.value = "wrong";
  await submit(container, 1);
  assert.match(wordsOf(container), /That isn't Arty's own key/);
  key.value = OWNER_KEY;
  await submit(container, 1);
  assert.deepEqual([arty.sent[2].agreed, arty.sent[2].owner_key, arty.sent[2].values], [[SENTENCE], OWNER_KEY, { "approval.domains": ["bank.example"] }]);
  assert.match(toast.textContent, /Saved/);
});

test("saying no to a risky change sends nothing more", async () => {
  const arty = new FakeArty({ rules: rulesView() }, { answers: [{ status: 409, answer: { type: "needs_yes", asks: [{ sentence: SENTENCE }] } }] });
  const { container } = await opened(arty, "Rules");
  labelled(container, "approval.domains").value = "";
  await submit(container);
  await press(container, "No, leave it");
  assert.equal(arty.sent.length, 1);
  assert.ok(!wordsOf(container).includes(SENTENCE));
});

test("a change made on another device is said, and the typed values stay until the latest is shown", async () => {
  const arty = new FakeArty({ rules: rulesView() }, { answers: [{ status: 409, answer: { type: "changed_elsewhere", error: { message: "Changed somewhere else." } } }] });
  const { container } = await opened(arty, "Rules");
  labelled(container, "max_tool_rounds").value = "20";
  await submit(container);
  assert.match(wordsOf(container), /Changed somewhere else/);
  assert.equal(labelled(container, "max_tool_rounds").value, "20");
  await press(container, "Show the latest");
  assert.equal(labelled(container, "max_tool_rounds").value, "12");
});

test("while changing is switched off the page reads but does not save", async () => {
  const arty = new FakeArty({ rules: rulesView("r1", { can_change: false, why_not: "Switched off here." }) });
  const { container } = await opened(arty, "Rules");
  assert.equal(button(container, "Save").disabled, true);
  labelled(container, "max_tool_rounds").value = "20";
  await submit(container);
  assert.deepEqual(arty.sent, []);
  assert.match(wordsOf(container), /Switched off here/);
});

test("the models page says the tier of the main model, starts its check-up and marks a chat only model in the list", async () => {
  const models = [{ name: "tiny:1b", label: "Tiny", tier_label: "Chat only: too small for tools" }, { name: "big:27b", label: "big:27b", tier_label: "" }];
  const view = { ...rulesView(), group: "models", models, settings: [setting("model", "model", "tiny:1b", { limits: { required: true } })],
    main_model: { model: "tiny:1b", label: "Tiny", tier_words: "chat only, because it is too small for tools." } };
  const arty = new FakeArty({ models: view });
  const asked = [];
  arty.startCheckUp = async (model) => { asked.push(model); if (asked.length > 1) throw await refusal(409, { error: { message: "The card is busy." } }); };
  const { container } = await opened(arty, "Models");
  assert.match(wordsOf(container), /Tiny: chat only, because it is too small for tools\./);
  assert.match(wordsOf(container), /Tiny \(tiny:1b\)\. Chat only: too small for tools/);
  assert.doesNotMatch(wordsOf(container), /big:27b\./);
  await press(container, "Run the model check-up");
  assert.deepEqual(asked, ["tiny:1b"]);
  assert.match(wordsOf(container), /The check-up has started\. It takes up to three minutes, or just over six when a result is close/);
  await press(container, "Run the model check-up");
  assert.match(wordsOf(container), /The card is busy\./);
});

test("the models page keeps numbers it doesn't show and drops an emptied one", async () => {
  const models = [{ name: "home:14b", label: "Home" }, { name: "looker:7b", label: "looker:7b" }];
  const view = { ...rulesView(), group: "models", models, settings: [
    setting("model", "model", "home:14b", { limits: { required: true } }), setting("arty_models", "models", ["home:14b", "gone:1b"]),
    setting("model_windows.num_ctx", "model_numbers", { "home:14b": 8192 }),
    setting("agent_options.models", "model_sampling", { "home:14b": { temperature: 0.4, without_thinking: { top_k: 5 } } }, { limits: { fields: { temperature: [0, 2] } } })] };
  const arty = new FakeArty({ models: view }, { answers: [{ status: 400, answer: { problems: { "model_windows.num_ctx/looker:7b": "Too small." } } }] });
  const { container } = await opened(arty, "Models");
  const parts = inside(container).filter((element) => element.tag === "fieldset");
  labelled(parts[0], "looker:7b").checked = true;
  labelled(parts[1], "Home").value = "";
  labelled(parts[1], "looker:7b").value = "10";
  labelled(parts[2], "temperature").value = "0,7";
  await submit(container);
  assert.deepEqual(arty.sent[0].values, { arty_models: ["home:14b", "gone:1b", "looker:7b"], "model_windows.num_ctx": { "looker:7b": 10 },
    "agent_options.models": { "home:14b": { temperature: 0.7, without_thinking: { top_k: 5 } } } });
  assert.equal(labelled(parts[1], "looker:7b").attributes["aria-invalid"], "true");
  assert.equal(labelled(parts[1], "Home").attributes["aria-invalid"], "false");
});

test("a new connection is tested before it is saved, and its key is typed in a password field", async () => {
  const arty = new FakeArty({ connections: connectionsView() }, { answers: [{ works: true, message: "Big answered in 0.4 seconds." }, connectionsView()] });
  const { container } = await opened(arty, "Connections");
  await press(container, "Add a connection");
  const card = inside(container).filter((element) => element.tag === "details").at(-1);
  await press(card, "Test this connection");
  assert.match(wordsOf(card), /short name first/);
  assert.deepEqual(arty.sent, []);
  const typed = { "Short name": "beta", "Address": "https://beta.example/v1", "Model name": "small", "Extra headers": "X-Team: a:b" };
  for (const [label, value] of Object.entries(typed)) labelled(card, label).value = value;
  const key = inside(card).find((element) => element.attributes.type === "password");
  key.value = SERVICE_KEY;
  await press(card, "Test this connection");
  assert.deepEqual([arty.sent[0].id, arty.sent[0].provider.key, arty.sent[0].provider.headers], ["beta", SERVICE_KEY, { "X-Team": "a:b" }]);
  assert.match(wordsOf(card), /Big answered in 0.4 seconds/);
  await submit(container);
  assert.deepEqual(Object.keys(arty.sent[1].values.providers), ["acme", "beta"]);
  assert.deepEqual(arty.sent[1].values.providers.acme, SAVED_PROVIDER);
  assert.equal(arty.sent[1].values.providers.beta.models[0].model, "small");
});

test("a test of an address at home shows what it would do and goes on only after a yes", async () => {
  const asks = [{ setting: "providers", sentence: SENTENCE }];
  const arty = new FakeArty({ connections: connectionsView() }, { answers: [{ status: 409, answer: { type: "needs_yes", asks } }, { message: "Acme answered." }] });
  const { container } = await opened(arty, "Connections");
  await press(container, "Test this connection");
  assert.ok(wordsOf(container).includes(SENTENCE));
  assert.deepEqual(arty.sent.map((sent) => sent.agreed), [undefined]);
  await press(container, "Yes, test it");
  assert.deepEqual(arty.sent[1].agreed, [SENTENCE]);
  assert.match(wordsOf(container), /Acme answered/);
  assert.equal(button(container, "Yes, test it"), undefined);
});

test("an edited connection is sent without a key unless one was typed", async () => {
  const arty = new FakeArty({ connections: connectionsView() }, { answers: [connectionsView()] });
  const { container } = await opened(arty, "Connections");
  assert.match(inside(container).find((element) => element.attributes.type === "password").attributes.placeholder, /leave empty to keep it/);
  labelled(container, "Most it may cost").value = "5";
  await submit(container);
  const { key, has_key: hasKey, monthly_cap: cap } = arty.sent[0].values.providers.acme;
  assert.deepEqual([key, hasKey, cap], [undefined, undefined, 5]);
});

test("two connections with one short name are not sent", async () => {
  const arty = new FakeArty({ connections: connectionsView() });
  const { container } = await opened(arty, "Connections");
  await press(container, "Add a connection");
  labelled(container, "Short name").value = "acme";
  await submit(container);
  assert.deepEqual(arty.sent, []);
  assert.match(wordsOf(container), /already has this short name/);
});

test("earlier changes say who, when and what, and an undo asks for a lost key", async () => {
  const version = { id: 7, time: 1_766_000_000, who: "the iPhone app", group: "connections", group_label: "Connections", changes: [
    { setting: "providers", label: "Online model services", item: "acme", before: SAVED_PROVIDER, after: null }] };
  const arty = new FakeArty({}, { versions: [version], answers: [{ saved: true, warning: "" }] });
  arty.lostKey = true;
  const { container, toast } = await opened(arty, "Earlier changes");
  assert.match(wordsOf(container), /Connections, the iPhone app.*Online model services, acme: took out Acme/);
  await press(container, "Undo");
  labelled(container, "Key of Acme").value = SERVICE_KEY;
  await submit(container);
  assert.deepEqual(arty.sent.at(-1), { undo: 7, revision: "u1", keys: { acme: SERVICE_KEY } });
  assert.match(toast.textContent, /Undone/);
});

test("a change is told in words", async () => {
  const { changeWords } = await import("../js/settingspages.js");
  assert.equal(changeWords({ label: "Sites", added: ["a"], removed: ["b", "c"] }), "Sites: added a; took out b, c");
  assert.equal(changeWords({ label: "Steps", before: null, after: 20 }), "Steps: not set \u2192 20");
  assert.equal(changeWords({ label: "Names", item: "home", before: null, after: "Home" }), "Names, home: added Home");
  assert.equal(changeWords({ label: "Reader", before: false, after: true }), "Reader: off \u2192 on");
  assert.equal(changeWords({ label: "Services", item: "acme", new_key: true }), "Services, acme: new key");
});

test("More opens the settings and the worker caches the new scripts under the new name", () => {
  const app = readFileSync(new URL("../js/app.js", import.meta.url), "utf8");
  const worker = readFileSync(new URL("../sw.js", import.meta.url), "utf8");
  assert.match(app, /settings: renderSettingsHome/);
  assert.match(app, /page\("settings", "Arty's settings"\)/);
  for (const name of ["settingspages", "settingsfields", "connectionfields", "extraruntimes", "homedevices"]) assert.ok(worker.includes(`"js/${name}.js"`), name);
  assert.match(worker, /const CACHE = "arty-ios-v56";/);
});

const TRUST = "Trusted online models";
const NOTE = "If you trust Big, everything a reply of it needs goes to Acme at https://api.example.com/v1: this chat. Acme may keep it.";
const listing = (trusted) => ({ providers: [{ id: "acme", name: "Acme", models: [{ model: "big", label: "Big", trusted }, { model: "small", label: "", trusted: false }] }] });
const asksForTrust = (message = NOTE, agree = "code1") => ({ status: 409, answer: { error: { message, type: "needs_approval", agree } } });

class ArtyWithModels extends FakeArty {
  constructor(trusted, answers) {
    super({}, { answers });
    this.models = listing(trusted);
  }
  async onlineModels() { return this.models; }
  async trustOnlineModel(provider, change) { return this.next({ provider, ...change }); }
}

const switches = (container) => inside(container).filter((element) => element.attributes.type === "checkbox");
const flip = async (container, place = 0) => { switches(container)[place].listeners.change(); await settle(); };

test("trusting a model shows the server's own words first and needs the key typed again", async () => {
  const arty = new ArtyWithModels(false, [asksForTrust(), listing(true)]);
  const { container } = await opened(arty, TRUST);
  assert.match(wordsOf(container), /Big.*Acme.*small/);
  await flip(container);
  assert.deepEqual(arty.sent, [{ provider: "acme", model: "big", trusted: true }]);
  assert.ok(wordsOf(container).includes(NOTE));
  assert.equal(switches(container)[0].checked, false);
  assert.match(wordsOf(document.broughtUp), /^Are you sure\?If you trust Big/);
  labelled(container, "Type Arty's own key").value = OWNER_KEY;
  await submit(container);
  assert.deepEqual(arty.sent[1], { provider: "acme", model: "big", trusted: true, agreed: "code1", owner_key: OWNER_KEY });
  assert.equal(switches(container)[0].attributes.checked, "");
  assert.ok(!wordsOf(container).includes(NOTE));
});

test("a wrong key is told at the field, and words that changed are shown anew", async () => {
  const wrong = { status: 403, answer: { type: "needs_key", asks: [], error: { message: "That isn't Arty's own key." } } };
  const arty = new ArtyWithModels(false, [asksForTrust(), wrong, asksForTrust("Another address.", "code2"), listing(true)]);
  const { container } = await opened(arty, TRUST);
  await flip(container);
  labelled(container, "Type Arty's own key").value = "wrong";
  await submit(container);
  assert.ok(wordsOf(container).includes(NOTE));
  assert.match(wordsOf(container), /That isn't Arty's own key/);
  labelled(container, "Type Arty's own key").value = OWNER_KEY;
  await submit(container);
  assert.match(wordsOf(container), /Another address\./);
  assert.ok(!wordsOf(container).includes(NOTE));
  labelled(container, "Type Arty's own key").value = OWNER_KEY;
  await submit(container);
  assert.equal(arty.sent.at(-1).agreed, "code2");
});

test("taking the trust back is one tap", async () => {
  const arty = new ArtyWithModels(true, [listing(false)]);
  const { container } = await opened(arty, TRUST);
  await flip(container);
  assert.deepEqual(arty.sent, [{ provider: "acme", model: "big", trusted: false }]);
  assert.equal(switches(container)[0].attributes.checked, undefined);
});

test("saying no to the words changes nothing", async () => {
  const arty = new ArtyWithModels(false, [asksForTrust()]);
  const { container } = await opened(arty, TRUST);
  await flip(container);
  await press(container, "No, leave it");
  assert.equal(arty.sent.length, 1);
  assert.ok(!wordsOf(container).includes(NOTE));
});

test("without an online model the page says where to add one", async () => {
  const arty = new ArtyWithModels(false, []);
  arty.models = { providers: [] };
  const { container } = await opened(arty, TRUST);
  assert.match(wordsOf(container), /Connections/);
});

test("the trust goes to the server's own address", async () => {
  const { ArtyApi } = await import("../js/api.js");
  const calls = [];
  const api = new ArtyApi({ apiKey: "k" }, { fetchImpl: async (url, { method, body }) => {
    calls.push([method, url, body && JSON.parse(body)]);
    return new Response("{}");
  } });
  await api.onlineModels();
  await api.trustOnlineModel("acme", { model: "big", trusted: false });
  assert.deepEqual(calls, [["GET", "/v1/online-models", undefined], ["PUT", "/v1/online-models/acme/trust", { model: "big", trusted: false }]]);
});

test("the README names the switch that trusts an online model", () => {
  const readme = readFileSync(new URL("../README.md", import.meta.url), "utf8");
  assert.match(readme, /\*\*Arty's settings\*\* \([^)]*a switch to trust an online model/);
});
