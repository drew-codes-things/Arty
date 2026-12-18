const MS_PER_HOUR = 3600 * 1000;
const MORNING_HOUR = 8;
const DAYS_IN_WEEK = 7;
const MAX_SNOOZE_DAYS = 366;
const MS_PER_DAY = 24 * MS_PER_HOUR;
const DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export const SNOOZE_CHOICES = [
  { key: "hour", label: "1 hour" },
  { key: "tomorrow", label: "Until tomorrow 8:00" },
  { key: "week", label: "1 week" },
  { key: "custom", label: "Pick a time" },
];

function onTheClock(now, days, hour) {
  const target = new Date(now);
  target.setDate(target.getDate() + days);
  if (hour !== undefined) target.setHours(hour, 0, 0, 0);
  return target.getTime();
}

function nextMorning(now) {
  const thisMorning = onTheClock(now, 0, MORNING_HOUR);
  return thisMorning > now ? thisMorning : onTheClock(now, 1, MORNING_HOUR);
}

function customTime(now, custom) {
  if (!Number.isFinite(custom)) throw new RangeError("Pick a time to snooze until.");
  if (custom <= now) throw new RangeError("Pick a time in the future.");
  if (custom - now > MAX_SNOOZE_DAYS * MS_PER_DAY) throw new RangeError("Pick a time within a year.");
  return custom;
}

export function snoozeUntil(choice, now, custom) {
  if (choice === "hour") return now + MS_PER_HOUR;
  if (choice === "tomorrow") return nextMorning(now);
  if (choice === "week") return onTheClock(now, DAYS_IN_WEEK);
  if (choice === "custom") return customTime(now, custom);
  throw new RangeError("That isn't a snooze choice.");
}

export function isSnoozed(conversation, now) {
  return Number.isFinite(conversation?.snoozedUntil) && conversation.snoozedUntil > now;
}

export function clearIfPast(conversation, now) {
  if (conversation.snoozedUntil === undefined || isSnoozed(conversation, now)) return conversation;
  const { snoozedUntil, ...awake } = conversation;
  return awake;
}

function calendarDaysBetween(from, to) {
  const start = new Date(from);
  const end = new Date(to);
  return Math.round((Date.UTC(end.getFullYear(), end.getMonth(), end.getDate()) - Date.UTC(start.getFullYear(), start.getMonth(), start.getDate())) / MS_PER_DAY);
}

const twoDigits = (value) => String(value).padStart(2, "0");

export function snoozeLabel(until, now) {
  const when = new Date(until);
  const clock = `${twoDigits(when.getHours())}:${twoDigits(when.getMinutes())}`;
  const sameDay = when.toDateString() === new Date(now).toDateString();
  if (sameDay) return `Snoozed until ${clock}`;
  if (calendarDaysBetween(now, until) >= DAYS_IN_WEEK) return `Snoozed until ${when.getDate()} ${MONTH_NAMES[when.getMonth()]} ${clock}`;
  return `Snoozed until ${DAY_NAMES[when.getDay()]} ${clock}`;
}
