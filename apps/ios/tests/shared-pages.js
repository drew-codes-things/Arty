import { FakeElement, installPage } from "./fake-page.js";
import { loadOldPage } from "./old-page.js";

installPage();
globalThis.requestAnimationFrame = () => {};
globalThis.window = {};
const { RESTARTED_MESSAGE } = await import("../js/api.js");
const { ChatView } = await import("../js/chat.js");
const { ChatView: OldChatView } = await loadOldPage();

const CHATS_KEY = "arty.conversations";
const START = 1_800_000_000_000;
const BEAT_MS = 21_000;
const ROUNDS_TO_CALM = 60;
const MOST_LETTERS = 500;
const nextTurnOfTheLoop = setImmediate;

export function seededRandom(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let mixed = Math.imul(state ^ (state >>> 15), state | 1);
    mixed ^= mixed + Math.imul(mixed ^ (mixed >>> 7), mixed | 61);
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 4294967296;
  };
}

export function withStoppedTimers(run) {
  const real = { now: Date.now, setTimeout: globalThis.setTimeout, setInterval: globalThis.setInterval };
  let now = START;
  Date.now = () => now;
  globalThis.setTimeout = () => 0;
  globalThis.setInterval = () => 0;
  return run((ms = BEAT_MS) => { now += ms; }).finally(() => {
    Date.now = real.now;
    Object.assign(globalThis, { setTimeout: real.setTimeout, setInterval: real.setInterval });
  });
}

const linesOf = (text) => text.split("\n");
const settled = () => new Promise((resolve) => { nextTurnOfTheLoop(resolve); });

class SharedStorage {
  constructor(onWrite) {
    Object.defineProperty(this, "onWrite", { value: onWrite, enumerable: false });
    Object.defineProperty(this, "room", { value: Infinity, enumerable: false, writable: true });
  }
  get used() { return Object.entries(this).reduce((sum, [key, value]) => sum + key.length + value.length, 0); }
  getItem(key) { return this[key] ?? null; }
  setItem(key, value) {
    const before = key in this ? key.length + this[key].length : 0;
    if (this.used - before + key.length + String(value).length > this.room) throw new Error("full");
    const isChanged = this[key] !== String(value);
    this[key] = String(value);
    if (isChanged) this.onWrite(key);
  }
  removeItem(key) {
    if (!(key in this)) return;
    delete this[key];
    this.onWrite(key);
  }
}

class Brain {
  constructor() {
    Object.assign(this, { jobs: new Map(), byTurn: new Map(), runs: [], made: 0 });
  }

  start(messages, turnId) {
    const known = this.jobs.get(this.byTurn.get(turnId));
    if (known && known.status !== "failed") return known;
    const { role, content } = messages.at(-1);
    this.made += 1;
    const job = { id: `job${this.made}`, words: role === "user" ? content : null, status: "running", isKept: false };
    this.jobs.set(job.id, job);
    this.byTurn.set(turnId, job.id);
    this.runs.push(job);
    return job;
  }

  finish(job, isError, text = `Answer ${this.made} to ${job.words}`) {
    Object.assign(job, isError ? { status: "failed", text: `Arty hit an error: ${job.words}` } : { status: "done", text });
  }

  running() { return [...this.jobs.values()].filter(({ status }) => status === "running"); }

  restart() {
    this.jobs.clear();
    this.byTurn.clear();
  }

  isReadyToTell(id) { return this.jobs.get(id)?.status !== "running"; }

  tell(id) {
    const job = this.jobs.get(id);
    if (!job) return { failed: true, text: RESTARTED_MESSAGE };
    return job.status === "failed" ? { failed: true, text: job.text } : { failed: false, text: job.text, toolsUsed: [], arty: {} };
  }
}

export class World {
  constructor() {
    this.trace = [];
    this.problems = [];
    this.pages = [];
    this.opened = 0;
    this.actor = null;
    this.isPressed = false;
    this.nextStart = "taken";
    this.brain = new Brain();
    this.storage = new SharedStorage((key) => this.tellTheOthers(key));
    this.presses = new Map();
    this.refusals = new Set();
    this.deleted = new Set();
    this.deletedForGood = new Set();
    this.deletedChats = new Set();
    this.wantedAgain = new Set();
    this.asked = [];
  }

  tellTheOthers(key) {
    for (const page of this.pages) {
      if (page === this.actor || page.isOld || page.mail.some((letter) => letter.key === key)) continue;
      page.mail.push({ key, isReady: () => true, open: () => page.view.hearOtherTab({ key }) });
    }
  }

  async open(kind, name = `${kind}${this.opened}`) {
    this.opened += 1;
    const page = { name, isOld: kind === "old", isAwake: true, mail: [] };
    const View = page.isOld ? OldChatView : ChatView;
    page.view = new View({ api: this.apiFor(page), storage: this.storage, container: new FakeElement("div"), titleElement: new FakeElement("h1"), onConversationsChanged() {} });
    page.view.held = { setTurnActive() {}, refresh() {} };
    page.view.render = () => {};
    page.view.renderComposer = () => {};
    page.view.renderQueued = () => {};
    page.view.renderPending = () => {};
    this.watchForErrors(page);
    this.pages.push(page);
    await this.act(page, "opens", () => page.view.start());
    if (page.view.current) return page;
    if (!page.isOld) this.problems.push(`${name} doesn't start`);
    this.pages.splice(this.pages.indexOf(page), 1);
    return page;
  }

  watchForErrors(page) {
    for (const name of ["startTurn", "awaitReply"]) {
      const run = page.view[name].bind(page.view);
      page.view[name] = (...given) => run(...given).catch((error) => { if (!page.isOld) this.problems.push(`${page.name} broke in ${name}: ${error.stack}`); });
    }
  }

  apiFor(page) {
    const byMail = (isReady, open) => page.mail.push({ isReady, open });
    return {
      held: async () => [], models: () => new Promise(() => {}), compareModels: async () => ({ available: false }),
      turn: async () => ({ steps: [], pending: [] }), stopTurn: async () => ({ stopped: true }),
      startChat: (messages, _model, _chat, _thinks, _confidence, turnId) => new Promise((resolve, reject) => {
        const how = this.nextStart;
        this.nextStart = "taken";
        const words = messages.at(-1).content;
        const wasDeleted = linesOf(words).some((line) => this.deleted.has(line) && !this.wantedAgain.has(line));
        if (this.isPressed) for (const line of linesOf(words)) this.wantedAgain.add(line);
        else if (wasDeleted) this.problems.push(`${page.name} sent ${words} after it was deleted`);
        if (this.isPressed) this.presses.set(words, (this.presses.get(words) ?? 0) + 1);
        const job = how === "taken" || how === "lost" ? this.brain.start(messages, turnId) : null;
        this.trace.push(`${page.name} asks ${words} with ${turnId?.slice(0, 4)}: ${how}${job ? ` ${job.id}` : ""}`);
        if (how !== "taken") this.refusals.add(`${how} ${words}`);
        byMail(() => true, () => {
          if (how === "lost") return reject(Object.assign(new Error(`lost ${words}`), { status: 0 }));
          if (how === "neverSent") return reject(Object.assign(new Error(`neverSent ${words}`), { status: 0, neverSent: true }));
          if (how === "busy") return reject(Object.assign(new Error(`busy ${words}`), { status: 503 }));
          if (how === "refused") return reject(Object.assign(new Error(`refused ${words}`), { status: 401 }));
          job.isKept ||= this.storage.room === Infinity;
          return resolve(job.id);
        });
      }),
      waitForAnswer: (id) => new Promise((resolve) => { byMail(() => this.brain.isReadyToTell(id), () => resolve(this.brain.tell(id))); }),
    };
  }

  async act(page, what, action) {
    this.trace.push(`${page.name} ${what}`);
    this.actor = page;
    try {
      action();
    } catch (error) {
      if (error.message !== "full") this.problems.push(`${page.name} broke when it ${what}: ${error.stack}`);
    }
    await settled();
    this.actor = null;
  }

  letters(page) { return page.isAwake ? page.mail.filter((letter) => letter.isReady()) : []; }

  async read(page, letter) {
    page.mail.splice(page.mail.indexOf(letter), 1);
    await this.act(page, letter.key ? `hears of ${letter.key}` : "gets a reply", letter.open);
  }

  async hear(page) {
    for (let [letter] = this.letters(page); letter; [letter] = this.letters(page)) await this.read(page, letter);
  }

  async readAll() {
    for (let read = 0; read < MOST_LETTERS; read += 1) {
      const page = this.pages.find((known) => this.letters(known).length > 0);
      if (!page) return;
      await this.read(page, this.letters(page)[0]);
    }
    throw new Error("the pages ask the brain without end");
  }

  async tellTheNewPages() {
    for (const page of this.pages) {
      for (const letter of this.letters(page).filter(({ key }) => key)) await this.read(page, letter);
    }
  }

  async say(page, words) {
    page.view.textInput.value = words;
    await this.act(page, `says ${words}`, () => page.view.send());
    if (page.view.textInput.value === "") this.asked.push(words);
    if (this.deletedChats.has(page.view.current.id)) this.deletedForGood.add(words);
    page.view.textInput.value = "";
  }

  async pressRetry(page) {
    const { view } = page;
    const last = view.current.messages.at(-1);
    if (view.turn || !last) return;
    const words = view.current.messages.findLast(({ role }) => role === "user")?.content;
    if (!last.failed && !["unsure", "waiting"].includes(last.delivery)) return;
    await this.act(page, `presses Retry for ${words}`, () => {
      this.isPressed = true;
      try {
        if (last.failed) view.retry();
        else view.retryHeld();
      } finally {
        this.isPressed = false;
      }
    });
  }

  shownChat(page) {
    const { view } = page;
    return page.isOld ? view.current : view.store.get(view.current.id) ?? view.current;
  }

  noteDeleted(page, contents) {
    for (const line of contents.flatMap(linesOf)) {
      this.deleted.add(line);
      this.wantedAgain.delete(line);
      if (!page.isOld) this.deletedForGood.add(line);
    }
  }

  async pressDelete(page) {
    const held = this.shownChat(page).messages.filter(({ delivery }) => delivery === "waiting" || delivery === "unsure").map(({ content }) => content);
    if (held.length === 0) return;
    await this.act(page, `deletes ${held}`, () => {
      this.noteDeleted(page, held);
      page.view.deleteHeld();
    });
  }

  async deleteChat(page) {
    const { id, messages } = this.shownChat(page);
    if (messages.length === 0) return;
    const stored = this.chats().find((chat) => chat.id === id)?.messages ?? [];
    const said = [...new Set([...messages, ...stored].filter(({ role }) => role === "user").map(({ content }) => content))];
    const queued = Object.keys(this.storage).filter((key) => key.startsWith("arty.waiting.")).map((key) => JSON.parse(this.storage[key])).filter(({ chat }) => chat === id);
    await this.act(page, `deletes the chat with ${said}`, () => {
      this.noteDeleted(page, [...said, ...queued.map(({ content }) => content)]);
      if (!page.isOld) this.deletedChats.add(id);
      page.view.remove(id);
    });
  }

  async close(page) {
    if (!page.isOld) await this.act(page, "leaves", () => page.view.leave());
    this.pages.splice(this.pages.indexOf(page), 1);
  }

  fallAsleep(page) {
    this.trace.push(`${page.name} falls asleep`);
    page.isAwake = false;
  }

  async wake(page, isTold) {
    page.isAwake = true;
    this.trace.push(`${page.name} wakes`);
    if (isTold && !page.isOld) await this.act(page, "comes back", () => page.view.catchUp());
  }

  async letTimersRun(page) {
    await this.act(page, "runs its timers", () => {
      if (!page.isOld) page.view.tendWaiting();
      page.view.flushOutbox(false);
    });
  }

  fill() {
    this.trace.push("the storage is full");
    this.storage.room = this.storage.used;
  }

  makeRoom() {
    this.trace.push("there is room again");
    this.storage.room = Infinity;
  }

  restart() {
    this.trace.push("the brain restarts");
    this.brain.restart();
  }

  finish(job, isError = false, text = undefined) {
    this.trace.push(`the brain ends ${job.id} for ${job.words}${isError ? " with an error" : ""}`);
    this.brain.finish(job, isError, text);
  }

  async calmDown(passTime) {
    try {
      await this.bringToRest(passTime);
    } catch (error) {
      this.problems.push(error.message);
    }
  }

  async bringToRest(passTime) {
    this.makeRoom();
    for (const page of this.pages) await this.wake(page, true);
    await this.round(passTime);
    await this.round(passTime);
    await this.open("new", "last");
    let before = "";
    for (let round = 0; round < ROUNDS_TO_CALM; round += 1) {
      await this.round(passTime);
      const now = `${this.storage.getItem(CHATS_KEY)}${this.brain.made}${Object.keys(this.storage).length}`;
      if (now === before && this.pages.every(({ mail }) => mail.length === 0)) return;
      before = now;
    }
    this.problems.push("the pages never come to rest");
  }

  async round(passTime) {
    await this.readAll();
    for (const job of this.brain.running()) this.finish(job);
    await this.readAll();
    passTime();
    for (const page of [...this.pages]) await this.letTimersRun(page);
    await this.readAll();
  }

  chats() { return JSON.parse(this.storage.getItem(CHATS_KEY) ?? "[]"); }

  faults() {
    const faults = [...this.problems];
    const chats = this.chats();
    for (const { name, isOld, view } of this.pages) {
      if (!isOld && JSON.stringify(view.store.readAll()) !== JSON.stringify(chats)) faults.push(`${name} sees other chats than the storage has`);
      if (!isOld && view.turn) faults.push(`${name} still waits for an answer`);
    }
    for (const words of this.asked) faults.push(...this.faultsOf(words, chats));
    for (const { words } of this.brain.runs) if (words && !linesOf(words).every((line) => this.asked.includes(line))) faults.push(`${words} was never written`);
    return faults;
  }

  faultsOf(words, chats) {
    const places = chats.flatMap(({ messages }) => messages.flatMap((message, index) => (message.role === "user" && linesOf(message.content).includes(words) ? [{ messages, index }] : [])));
    const isInTheBox = Object.keys(this.storage).filter((key) => key.startsWith("arty.waiting.")).some((key) => linesOf(JSON.parse(this.storage[key]).content).includes(words));
    const runs = this.brain.runs.filter((run) => run.words && linesOf(run.words).includes(words));
    const sent = runs.at(0)?.words ?? words;
    const allowed = 1 + (this.presses.get(sent) ?? 0);
    if (this.deletedForGood.has(words)) return places.length || isInTheBox ? [`${words} is back after a new page deleted it`] : [];
    const faults = runs.length > allowed ? [`${words} was sent ${runs.length} times, ${allowed} allowed`] : [];
    if (this.deleted.has(words) && places.length === 0) return faults;
    if (isInTheBox && places.length === 0) return faults;
    if (isInTheBox || places.length !== 1) return [...faults, `${words} is there ${places.length} times${isInTheBox ? " and in the box" : ""}`];
    const [{ messages, index }] = places;
    const end = messages.findIndex(({ role }, place) => place > index && role === "user");
    const replies = messages.slice(index + 1, end < 0 ? messages.length : end);
    return [...faults, ...this.faultsOfReplies(messages[index].content, messages[index], replies, runs)];
  }

  faultsOfReplies(words, question, replies, runs) {
    if (replies.length > 1) return [`${words} has ${replies.length} replies`];
    const [reply] = replies;
    const newest = runs.at(-1);
    const mustBeAnswered = Boolean(newest?.isKept) && this.brain.jobs.get(newest.id)?.status === "done";
    if (mustBeAnswered && (!reply || reply.failed)) return [`${words} has an answer that nobody shows: ${reply?.content ?? question.delivery}`];
    if (!reply) return question.delivery === "unsure" ? [] : [`${words} stays ${question.delivery ?? "without a word"}`];
    if (question.delivery) return [`${words} is ${question.delivery} and has a reply`];
    const isOwn = runs.some(({ text }) => text === reply.content) || (reply.failed && [...this.refusals].some((text) => text === reply.content && text.endsWith(` ${words}`)));
    return isOwn ? [] : [`${words} shows ${reply.content}`];
  }
}
