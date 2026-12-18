import assert from "node:assert/strict";
import { afterEach, test } from "node:test";
import { SNOOZE_CHOICES, clearIfPast, isSnoozed, snoozeLabel, snoozeUntil } from "../js/snooze.js";

const originalZone = process.env.TZ;
afterEach(() => {
  if (originalZone === undefined) delete process.env.TZ;
  else process.env.TZ = originalZone;
});

function inZone(zone, work) {
  process.env.TZ = zone;
  return work();
}

const iso = (ms) => new Date(ms).toISOString();

test("the choices are an hour, tomorrow morning, a week and a time of your own", () => {
  assert.deepEqual(SNOOZE_CHOICES.map((choice) => choice.label), ["1 hour", "Until tomorrow 8:00", "1 week", "Pick a time"]);
});

test("an hour is an hour of real time, even across the clocks going forward", () => {
  inZone("Europe/London", () => {
    const now = Date.parse("2027-03-28T00:30:00Z");
    assert.equal(iso(snoozeUntil("hour", now)), "2027-03-28T01:30:00.000Z");
  });
});

test("tomorrow 8:00 is 8:00 on the clock tomorrow, whatever the time zone does overnight", () => {
  inZone("Europe/London", () => {
    assert.equal(iso(snoozeUntil("tomorrow", Date.parse("2027-03-27T20:00:00Z"))), "2027-03-28T07:00:00.000Z");
    assert.equal(iso(snoozeUntil("tomorrow", Date.parse("2026-10-24T20:00:00Z"))), "2026-10-25T08:00:00.000Z");
  });
  inZone("America/New_York", () => {
    assert.equal(iso(snoozeUntil("tomorrow", Date.parse("2027-03-13T23:00:00Z"))), "2027-03-14T12:00:00.000Z");
  });
  inZone("Asia/Kolkata", () => {
    assert.equal(iso(snoozeUntil("tomorrow", Date.parse("2026-12-17T08:00:00Z"))), "2026-12-18T02:30:00.000Z");
  });
});

test("just after midnight, tomorrow 8:00 is the coming 8:00 and not a day later", () => {
  inZone("UTC", () => {
    assert.equal(iso(snoozeUntil("tomorrow", Date.parse("2026-12-17T00:05:00Z"))), "2026-12-17T08:00:00.000Z");
    assert.equal(iso(snoozeUntil("tomorrow", Date.parse("2026-12-17T07:59:59Z"))), "2026-12-17T08:00:00.000Z");
    assert.equal(iso(snoozeUntil("tomorrow", Date.parse("2026-12-17T08:00:00Z"))), "2026-12-18T08:00:00.000Z");
  });
  inZone("Europe/London", () => {
    assert.equal(iso(snoozeUntil("tomorrow", Date.parse("2027-03-28T00:30:00Z"))), "2027-03-28T07:00:00.000Z");
  });
});

test("a week across the clocks going forward is still labelled with its date", () => {
  inZone("Europe/London", () => {
    const now = Date.parse("2027-03-24T12:00:00Z");
    assert.equal(snoozeLabel(snoozeUntil("week", now), now), "Snoozed until 31 Mar 12:00");
  });
});

test("tomorrow 8:00 across a month and a year end", () => {
  inZone("UTC", () => {
    assert.equal(iso(snoozeUntil("tomorrow", Date.parse("2026-12-31T23:59:00Z"))), "2027-01-01T08:00:00.000Z");
    assert.equal(iso(snoozeUntil("tomorrow", Date.parse("2028-02-28T10:00:00Z"))), "2028-02-29T08:00:00.000Z");
  });
});

test("a week keeps the same time on the clock, so it is 167 or 169 hours across a change", () => {
  inZone("Europe/London", () => {
    assert.equal(iso(snoozeUntil("week", Date.parse("2027-03-24T12:00:00Z"))), "2027-03-31T11:00:00.000Z");
    assert.equal(iso(snoozeUntil("week", Date.parse("2026-10-21T12:00:00Z"))), "2026-10-28T13:00:00.000Z");
  });
});

test("a time of your own must be ahead and within a year", () => {
  const now = Date.parse("2026-12-17T10:00:00Z");
  assert.equal(snoozeUntil("custom", now, now + 60_000), now + 60_000);
  assert.throws(() => snoozeUntil("custom", now, now), /future/i);
  assert.throws(() => snoozeUntil("custom", now, now - 1), /future/i);
  assert.throws(() => snoozeUntil("custom", now, Number.NaN), /time/i);
  assert.throws(() => snoozeUntil("custom", now, undefined), /time/i);
  assert.throws(() => snoozeUntil("custom", now, now + 400 * 24 * 3600 * 1000), /year/i);
});

test("an unknown choice is refused", () => {
  assert.throws(() => snoozeUntil("fortnight", 0), /choice/i);
});

test("a chat is snoozed until the moment passes and not a moment longer", () => {
  assert.equal(isSnoozed({ snoozedUntil: 5000 }, 4999), true);
  assert.equal(isSnoozed({ snoozedUntil: 5000 }, 5000), false);
  assert.equal(isSnoozed({}, 5000), false);
  assert.equal(isSnoozed({ snoozedUntil: "soon" }, 5000), false);
});

test("opening a chat clears a snooze that is over and keeps one that is not", () => {
  const over = clearIfPast({ id: "a", snoozedUntil: 5000 }, 6000);
  assert.equal("snoozedUntil" in over, false);
  const live = { id: "a", snoozedUntil: 7000 };
  assert.equal(clearIfPast(live, 6000), live);
  const plain = { id: "b" };
  assert.equal(clearIfPast(plain, 6000), plain);
});

test("the label says the weekday and clock, or the date when it is more than a week away", () => {
  inZone("UTC", () => {
    const now = Date.parse("2026-12-17T10:00:00Z");
    assert.equal(snoozeLabel(Date.parse("2026-12-18T08:00:00Z"), now), "Snoozed until Fri 08:00");
    assert.equal(snoozeLabel(Date.parse("2026-12-17T11:05:00Z"), now), "Snoozed until 11:05");
    assert.equal(snoozeLabel(Date.parse("2026-12-24T10:00:00Z"), now), "Snoozed until 24 Dec 10:00");
  });
});
