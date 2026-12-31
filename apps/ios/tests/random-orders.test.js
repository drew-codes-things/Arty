import assert from "node:assert/strict";
import { test } from "node:test";
import { World, seededRandom, withStoppedTimers } from "./shared-pages.js";

const ORDERS = 3000;
const STEPS = 28;
const FIRST_SEED = 20261229;
const TIME_LIMIT_MS = 60_000;
const SECOND_MS = 1000;
const PAGES = [["new", "new", "old"], ["new", "old", "old"], ["new", "new", "old", "old"], ["new", "new", "new"]];
const STARTS = ["neverSent", "busy", "lost", "refused"];

const SAME_WORDS = "Yes.";

class Order {
  constructor(seed, passTime) {
    this.passTime = passTime;
    this.random = seededRandom(seed);
    this.world = new World();
    this.said = 0;
  }

  chance(share) { return this.random() < share; }
  pick(list) { return list[Math.floor(this.random() * list.length)]; }

  hasSomeoneWhoKnows(page) { return !page.isOld || this.world.pages.some((other) => other !== page && !other.isOld && other.isAwake); }

  async step() {
    const { world } = this;
    this.passTime(1 + Math.floor(this.random() * SECOND_MS));
    const awake = world.pages.filter(({ isAwake }) => isAwake);
    const page = awake.length ? this.pick(awake) : null;
    const deed = this.random();
    if (deed < 0.45) return this.readALetter();
    if (deed < 0.6) return this.endAJob();
    if (deed < 0.75 && page) return this.useThePage(page);
    if (deed < 0.82) return this.sleepOrWake(this.pick(world.pages));
    if (deed < 0.88) return this.reload(this.pick(world.pages));
    if (deed < 0.91) return world.restart();
    if (deed < 0.94) return world.storage.room === Infinity ? world.fill() : world.makeRoom();
    this.passTime();
    return page ? world.letTimersRun(page) : undefined;
  }

  async readALetter() {
    const page = this.pick(this.world.pages.filter((known) => this.world.letters(known).length > 0));
    if (page) await this.world.read(page, this.pick(this.world.letters(page)));
  }

  endAJob() {
    const job = this.pick(this.world.brain.running());
    if (job) this.world.finish(job, this.chance(0.25), this.chance(0.1) ? SAME_WORDS : undefined);
  }

  async useThePage(page) {
    const { world } = this;
    if (!this.hasSomeoneWhoKnows(page)) return;
    if (page.isOld) await world.tellTheNewPages();
    await this.press(page);
    if (page.isOld) await world.tellTheNewPages();
  }

  async press(page) {
    const { world } = this;
    if (this.chance(0.2)) world.nextStart = this.pick(STARTS);
    const deed = this.random();
    if (deed < 0.45) return this.say(page);
    if (deed < 0.7) return world.pressRetry(page);
    if (deed < 0.8) return world.pressDelete(page);
    if (deed < 0.85) return world.deleteChat(page);
    if (deed < 0.9) return world.act(page, "picks a model", () => page.view.chooseModel("other"));
    return this.changeChat(page);
  }

  async say(page) {
    this.said += 1;
    await this.world.say(page, `Q${this.said}.`);
  }

  async changeChat(page) {
    const others = page.view.store.list().filter(({ id }) => id !== page.view.current.id);
    if (others.length) return this.world.act(page, "opens the other chat", () => page.view.open(this.pick(others).id));
    if (this.world.chats().length < 2) await this.world.act(page, "begins a chat", () => page.view.newChat());
  }

  async sleepOrWake(page) {
    if (!page) return undefined;
    if (page.isAwake) return this.world.fallAsleep(page);
    return this.world.wake(page, this.chance(0.5));
  }

  async reload(page) {
    if (!page) return;
    await this.world.close(page);
    await this.world.open(page.isOld ? "old" : "new");
  }

  async run() {
    for (const kind of this.pick(PAGES)) await this.world.open(kind);
    await this.say(this.world.pages[0]);
    for (let step = 0; step < STEPS; step += 1) await this.step();
    await this.world.calmDown(() => this.passTime());
    return this.world.faults();
  }
}

test("in every order each question is answered once and under itself, or shown as not sent, none goes out twice, and none after it was deleted", async () => {
  const began = performance.now();
  const only = process.env.ORDER_SEED;
  const seeds = only ? [Number(only)] : Array.from({ length: Number(process.env.ORDERS ?? ORDERS) }, (_, index) => Number(process.env.FROM ?? FIRST_SEED) + index);
  const broken = [];
  await withStoppedTimers(async (passTime) => {
    for (const seed of seeds) {
      const order = new Order(seed, passTime);
      const faults = await order.run();
      if (faults.length) broken.push({ seed, faults, trace: order.world.trace });
    }
  });
  const kinds = broken.map(({ seed, faults }) => `seed ${seed}: ${faults.join(", ")}`).join("\n");
  const report = broken.length ? `${broken.length} of ${seeds.length} orders end wrong:\n${kinds}\nThe first of them:\n${broken[0].trace.join("\n")}` : "";
  assert.equal(broken.length, 0, report);
  assert.ok(performance.now() - began < TIME_LIMIT_MS, `${seeds.length} orders took too long`);
});
