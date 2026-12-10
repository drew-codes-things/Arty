'use strict';

const RECENT_FACTS_SHOWN = 8;
const FORGET_RECENT_MINUTES = 10;
const RECENT_SECONDS_PER_MINUTE = 60;
const RECENT_MINUTES_PER_HOUR = 60;
const RECENT_HOURS_PER_DAY = 24;
const RECENT_SOURCE_LABELS = { chat: 'from a chat', tool: 'saved by Arty', app: 'added in an app' };
const FORGET_FAILURES = {
  503: 'Arty can’t read when it learned things right now, so nothing was forgotten.',
  404: 'This Arty server can’t forget by time yet.',
  504: 'Arty is still working on it. Open Memory again in a moment to check.',
};

function recentlyLearned(facts) {
  return (facts ?? []).filter((item) => typeof item.learned === 'number' && item.fact).slice(0, RECENT_FACTS_SHOWN);
}

function learnedAgo(learned, now) {
  const minutes = Math.floor((now - learned) / RECENT_SECONDS_PER_MINUTE);
  if (minutes < 1) return 'just now';
  if (minutes < RECENT_MINUTES_PER_HOUR) return `${minutes} min ago`;
  const hours = Math.floor(minutes / RECENT_MINUTES_PER_HOUR);
  if (hours < RECENT_HOURS_PER_DAY) return `${hours} h ago`;
  return `${Math.floor(hours / RECENT_HOURS_PER_DAY)} days ago`;
}

function sourceLabel(source) {
  return RECENT_SOURCE_LABELS[source] ?? '';
}

function forgetRecentRequest() {
  return { minutes: FORGET_RECENT_MINUTES };
}

function forgetSummary(answer) {
  const minutes = answer.minutes ?? FORGET_RECENT_MINUTES;
  if (!answer.removed) return `Nothing was learned in the last ${minutes} minutes.`;
  const things = answer.removed === 1 ? 'thing' : 'things';
  return `Forgot ${answer.removed} ${things} from the last ${minutes} minutes.`;
}

function withMemoryWarning(text, answer) {
  const warning = typeof answer?.warning === 'string' ? answer.warning.trim() : '';
  return [text, warning].filter(Boolean).join(' ');
}

function forgetFailureText(status) {
  return FORGET_FAILURES[status] ?? 'Couldn’t reach Arty.';
}
