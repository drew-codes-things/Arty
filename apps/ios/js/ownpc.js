import { ANSWERED_VIA } from "./api.js";

const ROOT = "/v1/own-pc";
const SESSION_HEADER = "X-Arty-Pc-Session";
const MARK_HEADER = "X-Arty-Pc-Picture";
const NOT_CHANGED = 204;
const SESSION_IS_OVER = [401, 403, 410];
const NO_CONNECTION = 0;
const FRAME_TIMEOUT_MS = 15000;
const TAKE_TIMEOUT_MS = 60000;
const INPUT_TIMEOUT_MS = 12000;
const STATE_WAIT_SECONDS = 20;
const RETRY_MS = 1000;
const STATE_RETRY_MS = 10000;
const MOST_FAILURES = 5;
const MOST_EVENTS = 40;
const MOST_REPEATS = 3;
export const MOST_TEXT = 500;
export const TAKING = "taking";
export const HELD = "held";
export const PAUSED = "paused";
export const FREE = "free";

const sleepFor = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));

export function holderLine(view) {
  const name = String(view?.holder ?? "").trim() || "One of your devices";
  if (view?.state === TAKING) return `${name} is taking over Arty's PC. Arty is finishing one step first.`;
  if (view?.state === HELD) return view.here ? "You have Arty's PC. Arty does nothing there until you hand it back." : `${name} has Arty's PC. Arty does nothing there until it is handed back.`;
  if (view?.state === PAUSED) return "Arty's PC is paused after a takeover. Arty waits until you hand it back.";
  return "";
}

export function readState(api, seen = "", wait = 0) {
  const query = new URLSearchParams({ via: ANSWERED_VIA, seen: String(seen), wait: String(wait) });
  return api.request("GET", `${ROOT}?${query}`);
}

export function handBack(api) {
  return api.request("POST", `${ROOT}/hand-back`, { via: ANSWERED_VIA });
}

export class PcSession {
  constructor(api, { sleep = sleepFor } = {}) {
    this.api = api;
    this.sleep = sleep;
    this.id = "";
    this.mark = "";
    this.number = 0;
    this.waiting = [];
    this.repeats = new WeakSet();
    this.sending = null;
  }

  async send(method, path, json, timeoutMs) {
    return this.api.exchange(method, ROOT + path, { json, timeoutMs, headers: { [SESSION_HEADER]: this.id } });
  }

  async open() {
    const { ticket } = await this.api.request("POST", `${ROOT}/tickets`, { via: ANSWERED_VIA });
    const opened = await this.api.request("POST", `${ROOT}/sessions`, { ticket, via: ANSWERED_VIA });
    this.id = opened.session;
  }

  isOpen() {
    return this.id !== "";
  }

  async nextPicture() {
    const response = await this.send("GET", `/frame?after=${encodeURIComponent(this.mark)}`, undefined, FRAME_TIMEOUT_MS);
    if (response.status === NOT_CHANGED) return null;
    const picture = await response.blob();
    this.mark = response.headers.get(MARK_HEADER) ?? "";
    return picture;
  }

  async watch(show, isShown = () => true) {
    let failures = 0;
    while (this.isOpen()) {
      if (!isShown()) return this.leave();
      try {
        const picture = await this.nextPicture();
        failures = 0;
        if (picture && this.isOpen()) show(picture);
      } catch (error) {
        if (!this.isOpen()) return undefined;
        failures += 1;
        if (SESSION_IS_OVER.includes(error.status) || failures >= MOST_FAILURES) {
          this.id = "";
          throw error;
        }
        await this.sleep(RETRY_MS);
      }
    }
    return undefined;
  }

  async take(tell) {
    while (this.isOpen()) {
      const view = await (await this.send("POST", "/take", {}, TAKE_TIMEOUT_MS)).json();
      tell(view);
      if (view.state !== TAKING) return view;
      await this.sleep(RETRY_MS);
    }
    return null;
  }

  hasEnoughRepeats() {
    return this.waiting.filter((event) => this.repeats.has(event)).length >= MOST_REPEATS;
  }

  dropRepeats() {
    this.waiting = this.waiting.filter((event) => !this.repeats.has(event));
  }

  dropOldMoves() {
    this.waiting = this.waiting.filter((event, place) => event.type !== "move" || this.waiting[place + 1]?.type === "up");
  }

  queue(event, isRepeat) {
    if (isRepeat && this.hasEnoughRepeats()) return;
    if (isRepeat) this.repeats.add(event);
    if (event.type === "move") this.dropOldMoves();
    this.waiting.push(event);
  }

  add(event, isRepeat = false) {
    this.queue(event, isRepeat);
    this.sending ??= this.sendWaiting().finally(() => { this.sending = null; });
    return this.sending;
  }

  async sendWaiting() {
    while (this.isOpen() && this.waiting.length) {
      const events = this.waiting.splice(0, MOST_EVENTS);
      this.number += 1;
      try {
        await this.sendBatch({ n: this.number, events });
      } catch (error) {
        this.waiting = [];
        throw error;
      }
    }
  }

  async sendBatch(batch, isAgain = false) {
    try {
      await this.send("POST", "/input", batch, INPUT_TIMEOUT_MS);
    } catch (error) {
      if (isAgain || error.status !== NO_CONNECTION) throw error;
      await this.sendBatch(batch, true);
    }
  }

  async letGo() {
    this.waiting = [];
    if (this.isOpen()) await this.send("POST", "/release", {}, INPUT_TIMEOUT_MS);
  }

  async leave() {
    if (!this.isOpen()) return;
    const leaving = this.send("POST", "/leave", {}, INPUT_TIMEOUT_MS);
    this.id = "";
    this.waiting = [];
    await leaving;
  }
}

export class HolderFeed {
  constructor(api, tell, { sleep = sleepFor } = {}) {
    this.api = api;
    this.tell = tell;
    this.sleep = sleep;
    this.turn = 0;
  }

  stop() {
    this.turn += 1;
  }

  async start() {
    this.turn += 1;
    const turn = this.turn;
    let seen = "";
    while (turn === this.turn) {
      try {
        const view = await readState(this.api, seen, seen === "" ? 0 : STATE_WAIT_SECONDS);
        if (turn !== this.turn) return;
        const isAnswer = view.seen !== undefined;
        this.tell(isAnswer ? view : {});
        seen = isAnswer ? String(view.seen) : "";
        if (!isAnswer || (!view.enabled && view.state === FREE)) await this.sleep(STATE_RETRY_MS);
      } catch (error) {
        console.warn("couldn't ask who has Arty's PC:", error?.message);
        await this.sleep(STATE_RETRY_MS);
      }
    }
  }
}
