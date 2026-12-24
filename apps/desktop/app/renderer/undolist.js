'use strict';

const UNDO_REFRESH_MS = 2000;
const UNDO_NOT_FOUND = 404;
const UNDO_EMPTY = 'Nothing to undo. What Arty adds for you shows up here for two hours.';
const UNDO_TOO_OLD = 'This Arty can\'t list what can be undone yet. Update Arty\'s server first.';
const UNDO_OFFLINE = 'Couldn’t reach the local Arty service.';
const UNDO_FAILED = 'Couldn’t reach Arty.';

function undoStateText(item) {
  if (!Number.isFinite(item.seconds_left)) return item.state;
  const left = Math.ceil(item.seconds_left);
  return `${item.state}, goes ahead in ${left} ${left === 1 ? 'second' : 'seconds'}`;
}

function undoFailureText(status, answer) {
  return answer?.error?.message || (status === UNDO_NOT_FOUND ? UNDO_TOO_OLD : UNDO_FAILED);
}

function undoTextLine(className, text) {
  const line = document.createElement('div');
  line.className = className;
  line.textContent = text;
  return line;
}

function undoItemCard(item, undo) {
  const card = document.createElement('div');
  card.className = 'later-card';
  const added = item.created ? new Date(item.created * 1000).toLocaleString('en-GB', { dateStyle: 'short', timeStyle: 'short' }) : '';
  card.append(undoTextLine('later-question', item.what), undoTextLine('later-state', [undoStateText(item), added].filter(Boolean).join(' · ')));
  if (!item.can_undo) return card;
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'text-button';
  button.textContent = 'Undo';
  button.dataset.undo = item.id;
  button.setAttribute('aria-label', `Undo: ${item.what}`);
  button.addEventListener('click', () => undo(item, button));
  card.append(button);
  return card;
}

function createUndoPage({ api, status, list, isOpen, isHidden, setTimer, clearTimer }) {
  let counting = false;
  let round = 0;

  function say(text, isError = false) {
    status.textContent = text;
    status.hidden = !text;
    status.classList.toggle('error', isError);
  }

  function show(items) {
    const focused = list.contains(document.activeElement) ? document.activeElement.dataset.undo : undefined;
    list.replaceChildren(...(items.length ? items.map((item) => undoItemCard(item, undo)) : [undoTextLine('empty', UNDO_EMPTY)]));
    if (focused !== undefined) [...list.querySelectorAll('button')].find((button) => button.dataset.undo === focused)?.focus();
  }

  async function load() {
    round += 1;
    const mine = round;
    const response = await api('/undo');
    const answer = await response.json().catch(() => ({}));
    if (mine !== round || !isOpen()) return;
    if (!response.ok) {
      counting = false;
      say(response.status === UNDO_NOT_FOUND ? UNDO_TOO_OLD : undoFailureText(response.status, answer), true);
      return;
    }
    const items = answer.items ?? [];
    counting = items.some((item) => Number.isFinite(item.seconds_left));
    show(items);
  }

  const poller = createPoller({
    tick: load, keepGoing: () => counting && isOpen() && !isHidden(), onError: () => { counting = false; say(UNDO_OFFLINE, true); },
    everyMs: UNDO_REFRESH_MS, setTimer, clearTimer,
  });

  async function undo(item, button) {
    button.disabled = true;
    poller.stop();
    try {
      const response = await api(`/undo/${encodeURIComponent(item.id)}`, { method: 'POST' });
      const answer = await response.json().catch(() => ({}));
      if (!isOpen()) return;
      say(response.ok ? answer.message : undoFailureText(response.status, answer), !response.ok);
    } catch {
      say(UNDO_OFFLINE, true);
    }
    await load().catch(() => say(UNDO_OFFLINE, true));
    if (counting) poller.start();
    status.focus();
  }

  return {
    open() { say(''); return poller.start(); },
    resume() { if (isOpen() && counting) poller.start(); },
    clear() { round += 1; counting = false; poller.stop(); say(''); list.replaceChildren(); },
  };
}
