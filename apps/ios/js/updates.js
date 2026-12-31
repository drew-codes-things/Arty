import { answerGuard, flashNewQuestion } from "./answerguard.js";
import { waitingButtons } from "./checkins.js";
import { fill, formatMoment, fromUnixSeconds, h, sectionHead, showToast, withBusy } from "./dom.js";
import { hiddenNote, marked } from "./hiddentext.js";
import { isAlerting } from "./notifications.js";
import { loadPreferences, savePreferences } from "./settings.js";
import { approvalButtons } from "./tasks.js";

const LONG_POLL_SECONDS = 50;
const MIN_BACKOFF_MS = 5000;
const MAX_BACKOFF_MS = 300000;
const KEEP_UPDATES = 100;
const CHECK_IN = "check_in";
const NOTHING_WAITS = "Nothing is waiting for you here any more.";

export class UpdatesFeed {
  constructor({ api, storage, container, badge, isShowing, checkIns }) {
    this.api = api;
    this.storage = storage;
    this.container = container;
    this.badge = badge;
    this.isShowing = isShowing;
    this.items = [];
    this.checkIns = checkIns;
    this.waitingTaskIds = new Set();
    this.waitingCheckIns = null;
    this.last = 0;
    this.backoff = MIN_BACKOFF_MS;
    this.running = false;
    this.generation = 0;
  }

  async start() {
    if (this.running) return;
    this.running = true;
    const generation = ++this.generation;
    try {
      const first = await this.api.announcements(0, 0);
      this.items = first.announcements.reverse();
      this.last = first.last;
      await this.refreshWaitingTasks();
      await this.refreshCheckIns();
      this.render();
    } catch (error) {
      this.renderError(error);
    }
    this.poll(generation);
  }

  stop() {
    this.running = false;
    this.generation += 1;
  }

  async poll(generation) {
    while (this.running && generation === this.generation) {
      try {
        const feed = await this.api.announcements(this.last, LONG_POLL_SECONDS);
        if (generation !== this.generation) return;
        this.backoff = MIN_BACKOFF_MS;
        this.last = feed.last;
        if (feed.announcements.length) this.receive(feed.announcements);
      } catch {
        await new Promise((resolve) => setTimeout(resolve, this.backoff));
        this.backoff = Math.min(this.backoff * 2, MAX_BACKOFF_MS);
      }
    }
  }

  async receive(announcements) {
    this.items = [...announcements.slice().reverse(), ...this.items].slice(0, KEEP_UPDATES);
    if (announcements.some((item) => item.task_id != null)) await this.refreshWaitingTasks();
    if (announcements.some((item) => item.kind === CHECK_IN)) await this.refreshCheckIns();
    const { quietCategories } = loadPreferences(this.storage);
    const newest = announcements.filter((item) => isAlerting(item, quietCategories)).at(-1);
    if (newest && !this.isShowing()) showToast(marked(`${newest.title || "Arty"}: ${newest.message}`).slice(0, 160));
    this.render();
  }

  async refreshWaitingTasks() {
    try {
      const tasks = await this.api.tasks();
      this.waitingTaskIds = new Set(tasks.filter((task) => task.status === "waiting").map((task) => task.id));
    } catch {
      this.waitingTaskIds = new Set();
    }
  }

  async refreshCheckIns() {
    if (!this.items.some((item) => item.kind === CHECK_IN)) return;
    try {
      this.waitingCheckIns = await this.api.waitingCheckIns();
    } catch {
      this.waitingCheckIns = null;
    }
  }

  checkInCard(item) {
    const isNewest = this.items.find((other) => other.kind === CHECK_IN && other.check_in === item.check_in) === item;
    const waiting = isNewest ? this.waitingCheckIns?.find((one) => one.id === item.check_in) : null;
    const refresh = async () => {
      await this.refreshCheckIns();
      this.render();
    };
    const isOpen = item.check_in === null && isNewest && this.waitingCheckIns?.length > 0;
    const buttons = waiting ? waitingButtons(this.api, waiting, { onStarted: this.checkIns.open, refresh })
      : isOpen ? [h("button", { type: "button", class: "button small", onclick: this.checkIns.show }, "Open")] : [];
    const isOver = this.waitingCheckIns !== null && buttons.length === 0;
    return this.plainCard({ ...item, kind: "check-in", title: waiting?.title ?? item.title, message: isOver ? NOTHING_WAITS : item.message }, buttons);
  }

  unseenCount() {
    const { lastSeenUpdate, quietCategories } = loadPreferences(this.storage);
    return this.items.filter((item) => item.id > lastSeenUpdate && isAlerting(item, quietCategories)).length;
  }

  markSeen() {
    const newest = this.items[0]?.id ?? 0;
    if (newest > loadPreferences(this.storage).lastSeenUpdate) savePreferences(this.storage, { lastSeenUpdate: newest });
    this.renderBadge();
  }

  renderBadge() {
    const unseen = this.unseenCount();
    this.badge.hidden = unseen === 0;
    this.badge.textContent = unseen > 99 ? "99+" : String(unseen);
  }

  renderError(error) {
    fill(this.container, sectionHead("Updates"), h("p", { class: "notice error-text" }, error.message));
  }

  render() {
    if (this.isShowing()) this.markSeen();
    this.renderBadge();
    const cards = this.items.map((item) => this.card(item));
    fill(this.container, sectionHead("Updates"),
      h("p", { class: "notice" }, "Reminders, briefings, task results and alerts from Arty. They arrive here while the app is open."),
      cards.length ? cards : h("p", { class: "notice" }, "Nothing yet."));
  }

  card(item) {
    if (item.kind === CHECK_IN) return this.checkInCard(item);
    const guard = answerGuard();
    const buttons = approvalButtons(item, this.waitingTaskIds).map(({ action, label }) => h("button", {
      type: "button", class: `button small${action === "approve" ? " primary" : ""}`,
      onclick: (event) => {
        if (!guard.isReady()) return undefined;
        return withBusy(event.currentTarget, async () => {
          try {
            showToast(await this.api.decideTask(item.task_id, action, "", item.card) || `${label}: sent`);
          } finally {
            this.waitingTaskIds.delete(item.task_id);
            await this.refreshWaitingTasks();
            this.render();
          }
        });
      },
    }, label));
    const card = this.plainCard(item, buttons);
    return buttons.length ? flashNewQuestion(card, buttons, guard) : card;
  }

  plainCard(item, buttons) {
    return h("article", { class: `card kind-${item.kind}` },
      h("div", { class: "card-meta" }, h("span", {}, item.kind), h("span", {}, formatMoment(fromUnixSeconds(item.created)))),
      item.title ? h("div", { class: "card-title" }, marked(item.title)) : null,
      hiddenNote(item.title, item.message),
      h("div", { class: "card-body" }, marked(item.message)),
      buttons.length ? h("div", { class: "row" }, buttons) : null);
  }
}
