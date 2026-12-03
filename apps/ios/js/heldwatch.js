import { heldToShow } from "./live.js";

export const TURN_POLL_MS = 5000;
export const HOLDS_POLL_MS = 1000;
export const GRACE_MS = 5000;
export const WAITING_HOLD_MS = 30000;
const MS_PER_SECOND = 1000;

export class HeldWatcher {
  constructor({ api, onChange, schedule = (work, delay) => setTimeout(work, delay), cancel = (timer) => clearTimeout(timer), now = () => performance.now() }) {
    this.api = api;
    this.onChange = onChange;
    this.schedule = schedule;
    this.cancel = cancel;
    this.now = now;
    this.turnActive = false;
    this.items = [];
    this.timer = null;
    this.round = 0;
  }

  async setTurnActive(active) {
    this.turnActive = active;
    await this.refresh();
  }

  async refresh() {
    this.cancel(this.timer);
    this.timer = null;
    this.round += 1;
    const round = this.round;
    const items = await this.read();
    if (round !== this.round) return;
    this.items = items;
    this.onChange(items);
    const delay = items.length ? HOLDS_POLL_MS : this.turnActive ? TURN_POLL_MS : null;
    if (delay !== null) this.timer = this.schedule(() => this.refresh(), delay);
  }

  async read() {
    try {
      const receivedAt = this.now();
      return heldToShow(await this.api.held()).map((item) => ({ ...item, receivedAt }));
    } catch {
      return this.items.filter((item) => !this.expired(item));
    }
  }

  expired(item) {
    const allowed = Number.isFinite(item.seconds_left) ? item.seconds_left * MS_PER_SECOND : WAITING_HOLD_MS;
    return this.now() - item.receivedAt > allowed + GRACE_MS;
  }
}
