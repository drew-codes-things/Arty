'use strict';

const WATCH_STATE_WORDS = { ok: 'fine', failing: 'failing', unknown: 'not checked yet' };

function quietHoursBody({ enabled, timezone, days, start, end }) {
  const windows = days.length ? [{ days, start, end }] : [];
  return { enabled: Boolean(enabled), timezone: String(timezone ?? '').trim(), windows };
}

function newWatcherBody({ kind, name, target, interval, threshold, urgent }) {
  const body = { kind, name: String(name ?? '').trim(), urgent: Boolean(urgent) };
  if (String(target ?? '').trim()) body.target = String(target).trim();
  if (String(interval ?? '').trim()) body.interval_minutes = Number(interval);
  if (String(threshold ?? '').trim()) body.threshold = Number(threshold);
  return body;
}

function watcherStateLine(watcher) {
  const word = WATCH_STATE_WORDS[watcher.state] || WATCH_STATE_WORDS.unknown;
  const detail = watcher.detail ? `: ${watcher.detail}` : '';
  return `${watcher.enabled ? word : 'paused'}${detail}`;
}

function watchSettingsProblem(status, answer) {
  return answer?.error?.message || `Arty's local service answered ${status}`;
}
