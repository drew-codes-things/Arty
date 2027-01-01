'use strict';
// Arty Desktop's window. Everything goes through the local service on 127.0.0.1:8765
// (server/arty_server.py), which talks to Arty's brain and runs things on this computer.

const HEALTH_EVERY_MS = 15000;
const CALL_CHECK_TIMEOUT_MS = 5000;
const WAKE_TIMEOUT_S = 120;
const MS_PER_SECOND = 1000;
const STAMP_REFRESH_MS = 60000;
const SCROLL_SLACK_PX = 40;
const SERVICE_AWAY = 'Can’t reach the local Arty service. It restarts by itself; try again in a moment.';
const VOICE_NAMES = { british: 'British', american: 'American' };
const MESSAGE_KEPT = 'Can’t reach the local Arty service, so your message wasn’t sent. It is still in the box: send it again in a moment.';

const $ = (id) => document.getElementById(id);
const orb = $('orb');
const stateLabel = $('state');
const log = $('log');
const input = $('input');
const mic = $('mic');
const send = $('send');

// The stream in progress: a reply, the mic, or the wake word waiting for "Arty".
// kind is 'chat' | 'listen' | 'wake'; engaged turns true once a wake stream heard its name.
let current = null;
let serviceAnswered = false;
let wakeOn = readSetting('wake', false);
let readOn = readSetting('read', false);
let lastNotification = null;
let thinkingTimer = null;

const speech = { queue: [], playing: null, playingBusyLine: false, played: 0 };
const CALL_TURN_GAP_MS = 400;
const callState = { on: false, muted: false, startedAt: 0, timer: null };
const presentation = createPresentation({
  initial: readSetting(PRESENTING_STORAGE_KEY, false),
  save: (value) => saveSetting(PRESENTING_STORAGE_KEY, value),
  root: document.documentElement,
  changed: showPresenting,
});

const replyMode = createReplyMode({
  initial: readText(REPLY_MODE_STORAGE_KEY),
  save: (value) => saveSetting(REPLY_MODE_STORAGE_KEY, value),
  changed: showReplyMode,
});

function readText(key) {
  try { return localStorage.getItem(key); } catch { return null; }
}

function readSetting(key, fallback) {
  try {
    const value = localStorage.getItem(key);
    return value === null ? fallback : value === 'true';
  } catch { return fallback; }
}

function saveSetting(key, value) {
  try { localStorage.setItem(key, String(value)); } catch { /* private storage off: fine */ }
}

// ---------- the orb and status ----------

function showStateLabel(label) {
  stateLabel.textContent = label;
  if ($('state-said').textContent !== label) $('state-said').textContent = label;
}

function setState(state, label) {
  orb.dataset.state = state;
  showStateLabel(label);
  clearInterval(thinkingTimer);
  thinkingTimer = null;
  if (state === 'thinking') {
    const since = Date.now();
    thinkingTimer = setInterval(() => {
      stateLabel.textContent = `${label} ${Math.round((Date.now() - since) / 1000)}s`;
    }, 500);
  }
}

function settle() {
  mic.classList.remove('live');
  if (speech.playing || speech.queue.length) return;
  if (!serviceAnswered) {
    setState('idle', 'Starting…');
    return;
  }
  if (callState.on) {
    setState('idle', callState.muted ? 'On a call · muted' : 'On a call');
    queueCallTurn();
    return;
  }
  if (wakeOn) setState('waking', 'Say “Arty, …”');
  else setState('idle', 'Ready');
}

// ---------- the conversation ----------

let lastPlace = { isTheEnd: true, width: 0, height: 0 };

const isAtTheEnd = () => log.scrollHeight - log.scrollTop - log.clientHeight <= SCROLL_SLACK_PX;
const isResized = () => lastPlace.height > 0 && (log.clientWidth !== lastPlace.width || log.clientHeight !== lastPlace.height);
const followsTheEnd = () => (isResized() ? lastPlace.isTheEnd : isAtTheEnd());

function notePlace(isTheEnd) {
  lastPlace = { isTheEnd, width: log.clientWidth, height: log.clientHeight };
}

function scrollDown() {
  log.scrollTop = log.scrollHeight;
  notePlace(true);
}

function keepPlace(change) {
  const isFollowing = followsTheEnd();
  change();
  if (isFollowing) scrollDown();
  else notePlace(false);
}

log.addEventListener('scroll', () => { if (!isResized()) notePlace(isAtTheEnd()); });
new ResizeObserver(() => keepPlace(() => {})).observe(log);

function add(kind, text) {
  log.querySelector('.empty')?.remove();
  const element = document.createElement('div');
  element.className = `msg ${kind}`;
  if (kind === 'arty') replyText.show(element, text);
  else element.textContent = kind === 'error' ? forAudience(text) : text;
  log.append(element);
  scrollDown();
  return element;
}

function forAudience(text) {
  return presentation.on ? scrubAddresses(text) : text;
}

function markPastMessages() {
  for (const element of log.children) {
    if (!element.classList.contains('empty')) element.classList.add('past');
  }
}

function hideWhatTheAudienceMustNotSee() {
  if (!$('memory').hidden || !$('updates').hidden || !$('later').hidden || !$('undo').hidden) showView(null);
  leaveConnectForm();
  hideTrayPages();
  $('memory-list').replaceChildren();
  $('memory-recent').replaceChildren();
  $('update-list').replaceChildren();
  $('later-list').replaceChildren();
  $('later-shares').replaceChildren();
  laterShown = '';
  undoPage.clear();
  $('memory-search').value = '';
  memoryEntities = [];
  openShares.clear();
  closeMemoryText();
  stepsView.close();
  markPastMessages();
}

const REPLY_MODE_BUTTONS = Object.freeze({ instant: 'reply-instant', thinking: 'reply-thinking' });

function showReplyMode(mode, available = true) {
  for (const [name, id] of Object.entries(REPLY_MODE_BUTTONS)) {
    const button = $(id);
    const blocked = !available && REPLY_MODES[name].thinking;
    const description = blocked ? `${REPLY_MODES[name].label}: ${CANT_THINK_NOTE}` : REPLY_MODES[name].description;
    button.title = description;
    button.setAttribute('aria-label', description);
    button.setAttribute('aria-disabled', String(blocked));
    button.classList.toggle('unavailable', blocked);
    button.setAttribute('aria-checked', String(name === mode));
    button.tabIndex = name === mode ? 0 : -1;
    button.classList.toggle('chosen', name === mode);
  }
  $('reply-mode-note').textContent = CANT_THINK_NOTE;
  $('reply-mode-note').hidden = available;
}

function moveReplyMode(event) {
  if (!replyMode.available) return;
  const next = nextReplyMode(replyMode.mode, event.key);
  if (!next) return;
  event.preventDefault();
  replyMode.set(next);
  $(REPLY_MODE_BUTTONS[next]).focus();
}

function showPresenting(on) {
  $('present').classList.toggle('on', on);
  $('present').title = presentTooltip(on);
  $('present').setAttribute('aria-pressed', String(on));
  toggleModelMenu(false);
  holdWatch.refreshRows();
  showPcHolder();
  if (serviceAnswered) checkIns.changed();
  if (on) hideWhatTheAudienceMustNotSee();
  else for (const element of log.querySelectorAll('.past')) element.classList.remove('past');
  if (!on && log.querySelector('.msg')) log.querySelector('.empty')?.remove();
  showEmpty();
  modelsLoaded = false;
  loadModels();
  refreshHealth();
}

function whenNotPresenting(handler) {
  return (...args) => {
    if (firstConnectionIsOpen()) return undefined;
    if (!presentation.on) return handler(...args);
    addActivity('Turn off presentation mode first', 'Presenting');
    return undefined;
  };
}

const MEDIA_LINK = /(!?)\[([^\]]*)\]\((https?:\/\/[^)\s]+\/arty-files\/[^)\s]+)\)/g;
const VIDEO_FILE = /\.(mp4|webm|mov|mkv)$/i;
const PICTURE_FILE = /\.(png|jpe?g|webp|gif|bmp|avif)$/i;

function mediaKind(link, markedPicture) {
  const path = link.split('?')[0];
  if (VIDEO_FILE.test(path)) return 'video';
  if (markedPicture || PICTURE_FILE.test(path)) return 'picture';
  return null;
}

async function loadMedia(figure, name, link, kind) {
  const caption = figure.querySelector('figcaption');
  try {
    const response = await api(`/media?link=${encodeURIComponent(link)}`);
    if (!response.ok) throw new Error((await response.json().catch(() => ({}))).error || `HTTP ${response.status}`);
    const address = URL.createObjectURL(await response.blob());
    const shown = document.createElement(kind === 'video' ? 'video' : 'img');
    shown.src = address;
    if (kind === 'video') shown.controls = true;
    else {
      shown.alt = name;
      shown.addEventListener('click', () => figure.classList.toggle('full'));
    }
    shown.addEventListener(kind === 'video' ? 'loadedmetadata' : 'load', scrollDown, { once: true });
    const save = document.createElement('a');
    save.href = address;
    save.download = name;
    save.textContent = 'Save';
    figure.querySelector('.media-wait').replaceWith(shown);
    caption.append(save);
  } catch (error) {
    figure.querySelector('.media-wait').textContent = `Couldn't load ${name}: ${error.message}`;
  }
}

function showMedia(element) {
  if (!element) return;
  const written = replyText.written(element);
  if (!element.dataset.reply) element.dataset.reply = written;
  const found = [];
  const text = written.replace(MEDIA_LINK, (whole, mark, name, link) => {
    const kind = mediaKind(link, mark === '!');
    if (!kind) return whole;
    found.push({ name: name || 'file', link, kind });
    return '';
  });
  if (!found.length) return;
  replyText.show(element, text);
  for (const { name, link, kind } of found) {
    const figure = document.createElement('figure');
    figure.className = 'media';
    const waiting = document.createElement('div');
    waiting.className = 'media-wait';
    waiting.textContent = 'Loading…';
    const caption = document.createElement('figcaption');
    const label = document.createElement('span');
    label.textContent = name;
    caption.append(label);
    figure.append(waiting, caption);
    element.append(figure);
    loadMedia(figure, name, link, kind);
  }
  scrollDown();
}

const ACTION_TAGS = [
  [/^look|screen/i, 'Look'], [/click/i, 'Click'], [/typ/i, 'Type'], [/press|key/i, 'Keys'],
  [/scroll/i, 'Scroll'], [/open/i, 'Open'], [/run|command/i, 'Run'], [/read/i, 'Read'],
  [/writ|sav|edit/i, 'Write'], [/list|files|folder/i, 'Files'], [/clipboard/i, 'Clipboard'],
];

const resultCards = createResultCards({
  append(element) {
    log.querySelector('.empty')?.remove();
    log.append(element);
    scrollDown();
  },
});

const pictureCards = createPictureCards({
  request: api,
  scrollDown,
  wait: (callback, ms) => setTimeout(callback, ms),
});

const stepsView = createStepsView({
  doc: document,
  now: () => performance.now(),
  setTimer: (callback, ms) => setTimeout(callback, ms),
  clearTimer: (timer) => clearTimeout(timer),
  openPage: (url) => window.arty?.openPage(url),
  clean: forAudience,
});

async function copyText(text) {
  try {
    await globalThis.navigator?.clipboard?.writeText(text);
    return true;
  } catch {
    return false;
  }
}

const replyText = createReplyText({
  doc: document,
  openPage: (url) => window.arty?.openPage(url),
  copy: copyText,
  hidesAddresses: () => presentation.on,
  now: () => performance.now(),
  later: (callback) => setTimeout(callback, 0),
  keepPlace,
});

function writtenChunk(event, isFirst) {
  if (typeof event.text === 'string') return event.text;
  if (isFirst) return event.reply;
  return `${event.quoted ? '\n\n' : ' '}${event.reply}`;
}

function addToReply(stream, event) {
  const isFirst = !stream.reply;
  stream.reply ??= add('arty', '');
  replyText.add(stream.reply, writtenChunk(event, isFirst));
}

function showStep(stream, step) {
  if (stream.steps) {
    stepsView.take(stream.steps, step);
    return;
  }
  stream.steps = stepsView.start(stream.startedAt, step);
  if (!stream.steps) return;
  log.querySelector('.empty')?.remove();
  log.append(stream.steps.element);
  scrollDown();
}

function finishSteps(stream, timeline) {
  if (stream.steps) stepsView.finish(stream.steps, timeline);
}

function placeStepsAbove(reply, line) {
  if (reply && line) reply.before(line.element);
}

function addActivity(text, fixedTag) {
  const tag = fixedTag || (ACTION_TAGS.find(([pattern]) => pattern.test(text)) || [null, 'Doing'])[1];
  const row = document.createElement('div');
  row.className = 'act';
  const label = document.createElement('b');
  label.textContent = tag;
  const words = document.createElement('span');
  words.textContent = text;
  row.append(label, words);
  log.append(row);
  scrollDown();
}

function addQuestion(id, text) {
  stepsView.close();
  setState('asking', 'Waiting for your OK');
  log.append(stepQuestionCard(text, async (ok) => {
    setState('thinking', 'Working…');
    try {
      const reply = await (await api(`/confirm`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id, ok }) })).json();
      return reply.withdrawn !== true;
    } catch {
      add('error', 'Couldn’t send your answer to the local service.');
      return true;
    }
  }));
  scrollDown();
}

// ---------- speech ----------

function enqueueSpeech(audio, isBusyLine = false) {
  speech.queue.push({ audio, isBusyLine });
  if (!speech.playing) playNext();
}

function speakBusyLine(stream, audio) {
  if (!stream.reply && !stream.hungUp && !stream.isSilenced) enqueueSpeech(audio, true);
}

function dropBusyLines() {
  speech.queue = speech.queue.filter((waiting) => !waiting.isBusyLine);
}

function playNext() {
  const next = speech.queue.shift();
  if (!next) {
    speech.playing = null;
    if (!current || current.finished) settle();
    else if (speech.playingBusyLine && orb.dataset.state === 'speaking') setState('thinking', 'Working…');
    return;
  }
  setState('speaking', 'Speaking · tap to stop');
  const player = new Audio(`data:audio/wav;base64,${next.audio}`);
  speech.playing = player;
  speech.playingBusyLine = next.isBusyLine;
  const advance = () => {
    if (!next.isBusyLine) speech.played += 1;
    playNext();
  };
  player.addEventListener('ended', advance);
  player.addEventListener('error', advance);
  player.play().catch(advance);
}

function shareOfSentencePlayed(player) {
  if (!player || !Number.isFinite(player.duration) || player.duration <= 0) return 0;
  return Math.min(1, Math.max(0, player.currentTime / player.duration));
}

async function stopSpeaking() {
  speech.queue = [];
  if (isReplying()) current.isSilenced = true;
  const share = speech.playingBusyLine ? 0 : shareOfSentencePlayed(speech.playing);
  if (speech.playing) {
    speech.playing.pause();
    speech.playing = null;
  }
  await api(`/interrupt`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ chunks: speech.played, share }),
  }).catch(() => {});
  withdrawOpenQuestions();
  if (isReplying()) {
    stopWaiting();
    setState('thinking', 'Stopping…');
    return;
  }
  settle();
}

// ---------- streams ----------

async function readNdjson(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let newline;
    while ((newline = buffer.indexOf('\n')) >= 0) {
      const line = buffer.slice(0, newline).trim();
      buffer = buffer.slice(newline + 1);
      if (line) onEvent(JSON.parse(line));
    }
  }
}

function handle(event, stream) {
  switch (event.type) {
    case 'armed':
      if (stream.kind === 'wake') setState('waking', 'Say “Arty, …”');
      else { setState('listening', 'Listening…'); mic.classList.add('live'); }
      break;
    case 'wake':
      stream.engaged = true;
      setState('listening', 'Yes?');
      break;
    case 'speech':
      if (stream.kind !== 'wake' || stream.engaged) setState('listening', 'Hearing you…');
      break;
    case 'transcribing':
      setState('thinking', 'Catching that…');
      break;
    case 'transcript':
      stream.engaged = true;
      mic.classList.remove('live');
      add('you', event.text);
      break;
    case 'start':
      stream.replying = true;
      stream.isSilenced = false;
      stream.startedAt = performance.now();
      speech.played = 0;
      setState('thinking', 'Thinking…');
      waitingForReply = true;
      waitWatch.start();
      holdWatch.beginTurn();
      resultCards.beginTurn();
      break;
    case 'activity':
      addActivity(event.text);
      setState('thinking', 'Working…');
      break;
    case 'confirm':
      addQuestion(event.id, event.text);
      break;
    case 'result_card':
      resultCards.show(event.card);
      break;
    case 'step':
      showStep(stream, event.step);
      break;
    case 'timeline':
      finishSteps(stream, event.timeline);
      break;
    case 'busy':
      speakBusyLine(stream, event.audio);
      break;
    case 'chunk':
      stopWaiting();
      dropBusyLines();
      addToReply(stream, event);
      if (event.audio && !stream.hungUp && !stream.isSilenced) enqueueSpeech(event.audio);
      if (event.error && !stream.voiceFailed) add('error', event.error);
      stream.voiceFailed ||= Boolean(event.error);
      break;
    case 'lesson':
      showLesson(event);
      break;
    case 'lesson_over':
      stream.lessonNote = event.note;
      break;
    case 'cancelled':
      stopWaiting();
      stream.replying = false;
      if (stream.kind !== 'wake' && event.message) showStateLabel(forAudience(event.message));
      break;
    case 'error':
      stopWaiting();
      stream.replying = false;
      add('error', event.message);
      if (callState.on) hangUp();
      break;
    case 'numbers':
      stream.numbers = event.arty;
      pictureCards.show(event.arty?.picture, log);
      if (movesThePicker(event.arty)) loadModels();
      break;
    case 'done':
      stopWaiting();
      stream.replying = false;
      if (stream.reply && event.rate_text) stream.reply.dataset.reply = event.rate_text;
      showMedia(stream.reply);
      placeStepsAbove(stream.reply, stream.steps);
      labelReply(stream.reply, stream.numbers, Date.now(), stream.askedThinking);
      addRatingButtons(stream.reply, stream.numbers);
      if (event.reply) notifyIfAway(event.reply);
      refreshStatus();
      break;
    case 'interrupted':
      stopWaiting();
      stream.replying = false;
      placeStepsAbove(stream.reply, stream.steps);
      labelReply(stream.reply, stream.numbers, Date.now());
      refreshStatus();
      break;
    default:
      break;
  }
}

const REPLY_PREVIEW_CHARS = 60;

/** The reply's first few words, ending "…" when there's more. */
function replyPreview(reply) {
  const plain = reply.replace(/[*_`#>]/g, '').replace(/\s+/g, ' ').trim();
  if (plain.length <= REPLY_PREVIEW_CHARS) return plain;
  const space = plain.lastIndexOf(' ', REPLY_PREVIEW_CHARS);
  return `${plain.slice(0, space > REPLY_PREVIEW_CHARS / 2 ? space : REPLY_PREVIEW_CHARS).replace(/[,.;:\s]+$/, '')}…`;
}

let replyNotification = null;

/** "Arty has replied" on the desktop when the window isn't in front; clicking it brings the window up. */
function notifyIfAway(reply) {
  if (presentation.on || (document.hasFocus() && !document.hidden)) return;
  replyNotification?.close(); // one at a time: the newest reply replaces it
  replyNotification = new Notification('Arty has replied', { body: replyPreview(reply), silent: true });
  replyNotification.onclick = () => window.arty?.show();
}

window.addEventListener('focus', () => replyNotification?.close());

function showLinkQuestion(note) {
  stepsView.close();
  log.append(linkQuestionCard(note.summary, async (ok) => {
    try {
      const reply = await (await api('/confirm', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: note.ask, ok }) })).json();
      return reply.ok === true;
    } catch (error) {
      add('error', 'Couldn’t send your answer to the local service.');
      return false;
    }
  }));
  scrollDown();
  notifyLinkQuestion();
}

function notifyLinkQuestion() {
  if (document.hasFocus() && !document.hidden) return;
  const asking = new Notification('Arty needs your OK', { body: 'A linked app is asking to use this computer.', silent: true });
  asking.onclick = () => window.arty?.show();
}

/** Runs one stream from the local service. Only one at a time; a waiting wake-word stream gives way. */
async function run(kind, path, options = {}, keepMessage = null) {
  if (current && current.kind === 'wake' && !current.engaged) current.controller.abort();
  else if (current) return;
  const stream = { kind, controller: new AbortController(), engaged: kind !== 'wake', replying: false, reply: null, finished: false, askedThinking: replyMode.thinking, steps: null, startedAt: null };
  current = stream;
  input.disabled = kind !== 'wake';
  send.disabled = kind !== 'wake';
  try {
    const response = await api(`${path}`, { ...options, signal: stream.controller.signal });
    if (keepMessage && !response.ok) throw new Error(`the local service answered ${response.status}`);
    await readNdjson(response, (event) => handle(event, stream));
  } catch (error) {
    if (error.name !== 'AbortError') {
      if (keepMessage && stream.startedAt === null) keepMessage();
      else add('error', SERVICE_AWAY);
      if (callState.on) hangUp();
    }
  } finally {
    stream.finished = true;
    if (stream.reply) replyText.finish(stream.reply);
    finishSteps(stream);
    if (current === stream) current = null;
    stopWaiting();
    if (stream.engaged) holdWatch.start();
    if (!current) { // an interrupted wake listener mustn't unlock the box while a reply is running
      input.disabled = false;
      send.disabled = false;
    }
    if (!speech.playing) settle();
    if (kind !== 'wake' || stream.engaged) input.focus();
    if (wakeOn) setTimeout(listenForWake, kind === 'wake' && !stream.engaged ? 0 : 500);
  }
}

function sendText(text, look = false) {
  const message = text.trim();
  if (!message || (current && current.engaged)) return;
  log.querySelector('.kept-note')?.remove();
  const bubble = add('you', look ? `(about my screen) ${message}` : message);
  input.value = '';
  autosize();
  run('chat', '/chat/stream', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text: message, speak: true, look, thinking: replyMode.thinking }),
  }, () => {
    bubble.remove();
    input.value = message;
    autosize();
    add('error', MESSAGE_KEPT).classList.add('kept-note');
  });
}

const EXPLAIN_PREVIEW_CHARS = 80;

/** "Explain what I copied": the bubble shows the start of it; Arty gets all of it. */
function explainCopied(copied) {
  if (!copied) {
    add('error', 'Copy (or highlight) something first, then press Ctrl+Alt+E.');
    return;
  }
  if (current && current.engaged) {
    add('error', 'Arty is busy; try again in a moment.');
    return;
  }
  if (speech.playing) stopSpeaking();
  const preview = copied.length > EXPLAIN_PREVIEW_CHARS ? `${copied.slice(0, EXPLAIN_PREVIEW_CHARS)}…` : copied;
  add('you', `(explain what I copied) ${preview}`);
  const text = `Explain this, which I've just copied. If it's an error, say what's wrong and how to fix it; if it's code, what it does.\n\n"""\n${copied}\n"""`;
  run('chat', '/chat/stream', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ text, speak: true, thinking: REPLY_MODES.instant.thinking, copied: true }),
  });
}

/** Screen awareness: a typed question is sent about the screen; otherwise Arty listens for one. */
function askAboutScreen() {
  if (speech.playing) stopSpeaking();
  if (current && current.engaged) return;
  if (input.value.trim()) return sendText(input.value, true);
  run('listen', listenPath(replyMode, true));
}

function talk() {
  if (speech.playing || isReplying()) return stopSpeaking();
  if (current && current.kind === 'listen') {
    api(`/listen/finish`, { method: 'POST' }).catch(() => {});
    return;
  }
  if (current && current.engaged) return;
  run('listen', listenPath(replyMode));
}

function listenForWake() {
  if (!wakeOn || callState.on || current || speech.playing) return;
  run('wake', `/wake/listen?timeout=${WAKE_TIMEOUT_S}`);
}

function canTakeCallTurn() {
  return callState.on && !callState.muted && !current && !speech.playing && !speech.queue.length;
}

function queueCallTurn() {
  setTimeout(() => {
    if (canTakeCallTurn()) run('listen', listenPath(REPLY_MODES.instant));
  }, CALL_TURN_GAP_MS);
}

function callDuration() {
  const seconds = Math.floor((Date.now() - callState.startedAt) / 1000);
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`;
}

function showCallBar(on) {
  $('call-bar').hidden = !on;
  $('call').classList.toggle('on', on);
  $('call-mute').classList.toggle('on', callState.muted);
  $('call-mute').textContent = callState.muted ? 'Unmute' : 'Mute';
  $('call-time').textContent = on ? callDuration() : '0:00';
}

function stopListeningForCall() {
  if (current && current.kind === 'listen') current.controller.abort();
}

function isReplying() {
  return Boolean(current && current.replying);
}

async function endCallLeftOpen() {
  try {
    const response = await api('/call', { signal: AbortSignal.timeout(CALL_CHECK_TIMEOUT_MS) });
    if (!response.ok) throw new Error(`the service answered ${response.status} when asked about the call`);
    const status = await response.json();
    if (!status.on || callState.on) return false;
    const ended = await api('/call/end', { method: 'POST', signal: AbortSignal.timeout(CALL_CHECK_TIMEOUT_MS) });
    if (!ended.ok) throw new Error(`the service answered ${ended.status} when asked to end it`);
    return true;
  } catch (error) {
    console.error(`Arty: couldn't check for a call left open: ${error.message}`);
    return false;
  }
}

function beginCall(line) {
  Object.assign(callState, { on: true, muted: false, startedAt: Date.now() });
  callState.timer = setInterval(() => { $('call-time').textContent = callDuration(); }, 1000);
  showCallBar(true);
  addActivity(line, 'Call');
  checkIns.changed();
}

async function startCall() {
  if (callState.on) return hangUp();
  if (current && current.engaged) return;
  if (speech.playing) await stopSpeaking();
  beginCall('Calling Arty');
  run('chat', '/call/start', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ speak: true }),
  });
}

async function hangUp() {
  if (!callState.on) return;
  const lasted = callDuration();
  callState.on = false;
  clearInterval(callState.timer);
  showCallBar(false);
  const replying = isReplying();
  if (current && current.kind !== 'wake') current.hungUp = true;
  if (!replying) stopListeningForCall();
  if (replying || speech.playing || speech.queue.length) await stopSpeaking();
  liveCamera.stop();
  await api(`/call/end`, { method: 'POST' }).catch(() => {});
  addActivity(`Call ended after ${lasted}`, 'Call');
  checkIns.changed();
  settle();
  listenForWake();
}

function toggleMute() {
  if (!callState.on) return;
  callState.muted = !callState.muted;
  if (callState.muted) stopListeningForCall();
  showCallBar(true);
  settle();
}

$('call').addEventListener('click', startCall);
$('call-end').addEventListener('click', hangUp);
$('call-mute').addEventListener('click', toggleMute);

// ---------- header controls ----------

let modelsLoaded = false;
let listedModels = [];
let pickedModelId = '';

function modelOption(model, current) {
  const option = document.createElement('button');
  option.className = 'model-option';
  option.setAttribute('role', 'option');
  option.setAttribute('aria-selected', String(model.id === current));
  const text = document.createElement('span');
  text.className = 'model-text';
  const title = document.createElement('span');
  title.className = 'model-title';
  title.textContent = model.name;
  if (model.id === MAIN_MODEL_ID) {
    const tag = document.createElement('span');
    tag.className = 'model-tag';
    tag.textContent = 'Default';
    title.append(tag);
  }
  const detail = document.createElement('span');
  detail.className = 'model-detail';
  detail.textContent = model.description || model.model || model.name;
  text.append(title, ...(model.tier_label ? [modelNote('model-detail', model.tier_label, 'span')] : []), detail);
  const tick = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  tick.setAttribute('viewBox', '0 0 24 24');
  tick.classList.add('model-tick');
  tick.innerHTML = '<path d="M5 12.5l4.5 4.5L19 7.5"/>';
  option.append(text, tick);
  option.addEventListener('click', () => chooseModel(model));
  return option;
}

const AUTO_MODEL_ID = 'auto';
const MAIN_MODEL_ID = 'Arty';
let pickerTab = null;

function showModel(model, id) {
  const name = modelNameForAudience(model, presentation.on);
  $('model-name').textContent = name ?? (id === AUTO_MODEL_ID ? AUTO_MODEL_NAME : id || MAIN_MODEL_ID);
}

function modelTabs(tabs, shown) {
  const row = document.createElement('div');
  row.className = 'model-tabs';
  row.setAttribute('role', 'tablist');
  drawnPickerTabs(tabs).forEach((tab) => {
    const button = document.createElement('button');
    button.className = 'model-tab';
    button.setAttribute('role', 'tab');
    button.setAttribute('aria-selected', String(tab.index === shown));
    button.textContent = tab.name;
    button.addEventListener('click', (event) => {
      event.stopPropagation();
      pickerTab = tab.index;
      loadModels();
    });
    row.append(button);
  });
  return row;
}

function modelNote(className, text, tag = 'p') {
  const note = document.createElement(tag);
  note.className = className;
  note.textContent = text;
  return note;
}

function modelMenuItems(models, current) {
  const { tabs, remote, remoteName } = pickerSections(models);
  const shown = pickerTab ?? pickerTabFor(models, current);
  const choices = tabs[shown].models.map((model) => modelOption(model, current));
  const empty = choices.length ? [] : [modelNote('model-empty', pickerEmptyNote())];
  const remoteItems = remote.length ? [modelNote('model-section', remoteName), ...remote.map((model) => modelOption(model, current))] : [];
  return [modelTabs(tabs, shown), ...choices, ...empty, ...remoteItems];
}

async function loadModels() {
  try {
    const { models, current } = await (await api(`/models`)).json();
    listedModels = models;
    pickedModelId = current;
    replyMode.setAvailable(thinkingAvailable(models, current));
    showLiveOffer();
    showModel(models.find((model) => model.id === current), current);
    const shown = modelsForAudience(models, presentation.on);
    if (!shown.length) return;
    $('model-menu').replaceChildren(...modelMenuItems(shown, current));
    modelsLoaded = true;
  } catch { /* shown as offline by refreshHealth */ }
}

function toggleModelMenu(open) {
  $('model-menu').hidden = !open;
  $('model').setAttribute('aria-expanded', String(open));
  pickerTab = null;
  if (open) loadModels();
}

async function chooseModel(model) {
  closeModelMenu();
  showModel(model);
  await api(`/model`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: model.id }) })
    .then(loadModels)
    .catch(() => add('error', 'Couldn’t switch model: the local service isn’t answering.'));
}

$('model').addEventListener('click', () => toggleModelMenu($('model-menu').hidden));
document.addEventListener('click', (event) => {
  if (!$('model-menu').hidden && !event.target.closest('.model-picker')) toggleModelMenu(false);
});

function closeModelMenu() {
  toggleModelMenu(false);
  $('model').focus();
}

function escape() {
  if (!$('model-menu').hidden) closeModelMenu();
  else if (speech.playing || isReplying()) stopSpeaking();
}

function noteServiceAnswered() {
  if (serviceAnswered) return;
  serviceAnswered = true;
  if (!current) settle();
}

async function refreshHealth() {
  const picker = $('model');
  try {
    const health = await (await api(`/health`)).json();
    picker.classList.remove('offline');
    noteServiceAnswered();
    picker.title = presentation.on ? 'Which model Arty thinks with' : `Which model Arty thinks with (brain at ${new URL(health.brain).host})`;
    if (!modelsLoaded) loadModels();
    $('hands').classList.toggle('on', !!health.computer?.enabled);
    $('hands').title = health.computer?.enabled ? 'Arty can use this computer (click to stop)' : 'Let Arty use this computer';
  } catch {
    picker.classList.add('offline');
    picker.title = 'The local service is starting…';
  }
}

$('hands').addEventListener('click', async () => {
  const enabled = !$('hands').classList.contains('on');
  await api(`/computer`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }) })
    .catch(() => add('error', 'Couldn’t change that: the local service isn’t answering.'));
  refreshHealth();
});

$('wake').addEventListener('click', () => {
  wakeOn = !wakeOn;
  saveSetting('wake', wakeOn);
  $('wake').classList.toggle('on', wakeOn);
  if (wakeOn) listenForWake();
  else if (current && current.kind === 'wake' && !current.engaged) current.controller.abort();
  settle();
});

$('read').addEventListener('click', () => {
  readOn = !readOn;
  saveSetting('read', readOn);
  $('read').classList.toggle('on', readOn);
});

/** Buttons for a paused background task, answered through the local service to Arty's brain. */
function addTaskButtons(taskId, actions, container = log, question = '') {
  container.append(taskAnswerCard(actions, async (action, result) => {
    try {
      const answer = await (await api(`/task/${taskId}/${action}?card=${encodeURIComponent(question)}`, { method: 'POST' })).json();
      result.textContent = answer.message || answer.error || 'Done.';
    } catch {
      result.textContent = 'Couldn’t reach the local service.';
    }
  }));
  if (container === log) scrollDown();
}

async function say(text) {
  const { audio } = await (await api(`/say`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }),
  })).json();
  if (audio) enqueueSpeech(audio);
}

// New notifications from other apps: shown in the log, and read out when READ is on and Arty is free.
async function watchNotifications() {
  for (;;) {
    try {
      const after = lastNotification ?? 0;
      const wait = lastNotification === null ? 0 : 55; // the first call only learns where "now" is
      const { notifications, last } = await (await api(`/events?after=${after}&timeout=${wait}`)).json();
      const isFirstPoll = lastNotification === null;
      lastNotification = last;
      if (isFirstPoll) continue; // older ones are history, not news
      notifications.filter((note) => note.kind === 'link_ask').forEach(showLinkQuestion);
      if (notifications.some((note) => note.update_kind === CHECK_IN_KIND)) checkIns.refresh();
      if (presentation.on) continue;
      for (const note of notifications) {
        if (note.kind === 'link_ask') continue;
        if (note.kind === 'notice') {
          if (!callState.on && !speech.playing && !(current && current.engaged)) {
            run('chat', '/notice/reply', {
              method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: note.notice, speak: true }),
            });
          }
          continue;
        }
        if (note.kind === 'arty') {
          // Arty speaking up by itself: a reminder, briefing, finished job, homelab alert or approval request.
          // It goes to Updates, not the conversation; it's still said out loud.
          newUpdate(note);
          if (note.update_kind !== CHECK_IN_KIND && !callState.on && !speech.playing && !(current && current.engaged)) await say(note.body || note.summary);
          continue;
        }
        addActivity(`${note.app}: ${note.summary}`, 'Note');
        if (readOn && !callState.on && !speech.playing && !(current && current.engaged)) await say(`${note.app}: ${note.summary}`);
      }
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 5000)); // the service is restarting
    }
  }
}

// ---------- calendar ----------

function dayHeading(isoDay) {
  const day = new Date(`${isoDay}T12:00:00`);
  const today = new Date();
  const tomorrow = new Date(Date.now() + 86400000);
  if (day.toDateString() === today.toDateString()) return 'Today';
  if (day.toDateString() === tomorrow.toDateString()) return 'Tomorrow';
  return day.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' });
}

async function showCalendar() {
  const list = $('events');
  list.replaceChildren();
  let events = [];
  let error = '';
  try {
    ({ events = [], error = '' } = await (await api('/calendar?days=60')).json());
  } catch {
    list.textContent = 'Couldn’t load the calendar.';
    return;
  }
  if (error) {
    list.textContent = error.message ?? error;
    return;
  }
  if (!events.length) {
    const empty = document.createElement('div');
    empty.className = 'empty';
    empty.textContent = 'Nothing in the next 60 days. Add something above, or ask Arty.';
    list.append(empty);
    return;
  }
  let lastDay = '';
  for (const event of events) {
    const day = event.start.slice(0, 10);
    if (day !== lastDay) {
      const heading = document.createElement('div');
      heading.className = 'day';
      heading.textContent = dayHeading(day);
      list.append(heading);
      lastDay = day;
    }
    const row = document.createElement('div');
    row.className = `event${event.calendar !== 'Arty' ? ' google' : ''}`;
    const when = document.createElement('span');
    when.className = 'when';
    when.textContent = event.all_day ? 'all day' : `${event.start.slice(11, 16)}`;
    const what = document.createElement('span');
    what.className = 'what';
    what.textContent = event.title;
    const more = document.createElement('span');
    more.className = 'more';
    more.textContent = [event.location, event.repeats ? 'repeats' : '', event.calendar !== 'Arty' ? event.calendar : ''].filter(Boolean).join(' · ');
    row.append(when, what, more);
    if (event.id) {
      const remove = document.createElement('button');
      remove.className = 'icon-button';
      remove.title = event.repeats ? `Remove ${event.title} (stops it repeating)` : `Remove ${event.title}`;
      remove.textContent = '×';
      remove.addEventListener('click', async () => {
        const removed = await api(`/calendar/${event.id}`, { method: 'DELETE' }).then((r) => r.ok).catch(() => false);
        $('event-status').textContent = removed ? '' : `Couldn’t remove ${event.title}.`;
        $('event-status').hidden = removed;
        showCalendar();
      });
      row.append(remove);
    }
    list.append(row);
  }
}

const INBOX_VIEWS = ['updates', 'later', 'undo'];

/** One view at a time: the conversation (null), 'updates' or 'calendar'. */
function showView(view) {
  if (!audienceMaySee(view, presentation.on)) return;
  $('updates').hidden = view !== 'updates';
  $('calendar').hidden = view !== 'calendar';
  $('memory').hidden = view !== 'memory';
  $('later').hidden = view !== 'later';
  $('undo').hidden = view !== 'undo';
  log.hidden = view !== null;
  $('cal').classList.toggle('on', view === 'calendar');
  $('mem').classList.toggle('on', view === 'memory');
  $('upd').classList.toggle('on', INBOX_VIEWS.includes(view));
  $('inbox-tabs').hidden = !INBOX_VIEWS.includes(view);
  $('tab-updates').setAttribute('aria-pressed', String(view === 'updates'));
  $('tab-later').setAttribute('aria-pressed', String(view === 'later'));
  $('tab-undo').setAttribute('aria-pressed', String(view === 'undo'));
  if (view === 'undo') undoPage.open();
  else undoPage.clear();
  if (view === 'later') showLater();
  if (view === 'updates') showUpdates();
  if (view === 'calendar') showCalendar();
  if (view === 'memory') showMemory();
}

$('cal').addEventListener('click', () => showView($('calendar').hidden ? 'calendar' : null));
$('upd').addEventListener('click', () => showView(INBOX_VIEWS.every((view) => $(view).hidden) ? 'updates' : null));
$('mem').addEventListener('click', () => showView($('memory').hidden ? 'memory' : null));
$('tab-updates').addEventListener('click', () => showView('updates'));
$('tab-later').addEventListener('click', () => showView('later'));
$('tab-undo').addEventListener('click', () => showView('undo'));

const undoPage = createUndoPage({
  api,
  status: $('undo-status'),
  list: $('undo-list'),
  isOpen: () => !$('undo').hidden,
  isHidden: () => document.hidden,
  setTimer: (callback, ms) => setTimeout(callback, ms),
  clearTimer: (timer) => clearTimeout(timer),
});

const CONFIRM_MS = 3000;
const MAX_FACT_CHARS = 300;
let memoryEntities = [];
let factOrigins = new Map();
let memoryRound = 0;

function memoryStatus(text) {
  $('memory-status').textContent = text;
  $('memory-status').hidden = !text;
}

async function changeMemory(action, change) {
  try {
    const response = await api(`/memory/${action}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(change),
    });
    const answer = await response.json().catch(() => ({}));
    memoryStatus(response.ok ? withMemoryWarning('', answer) : answer.error?.message || 'Arty couldn’t change its memory.');
    return response.ok;
  } catch {
    memoryStatus('Couldn’t reach the local Arty service.');
    return false;
  } finally {
    await showMemory();
  }
}

function textButton(label, onClick) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'text-button';
  button.textContent = label;
  button.addEventListener('click', onClick);
  return button;
}

function confirmingButton(label, confirmLabel, onConfirm) {
  let armed = false;
  const button = textButton(label, () => {
    if (armed) { onConfirm(); return; }
    armed = true;
    button.textContent = confirmLabel;
    button.classList.add('confirm');
    setTimeout(() => { armed = false; button.textContent = label; button.classList.remove('confirm'); }, CONFIRM_MS);
  });
  return button;
}

function factEditor(entity, fact) {
  const form = document.createElement('form');
  form.className = 'memory-edit';
  const box = document.createElement('input');
  box.value = fact;
  box.maxLength = MAX_FACT_CHARS;
  box.setAttribute('aria-label', `Edit what Arty remembers about ${entity.name}`);
  const save = document.createElement('button');
  save.type = 'submit';
  save.className = 'text-button';
  save.textContent = 'Save';
  form.append(box, save, textButton('Cancel', () => renderMemory()));
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    changeMemory('edit', { entity: entity.name, old: fact, new: box.value.trim() });
  });
  return form;
}

function factRow(entity, fact) {
  const item = document.createElement('li');
  item.className = 'memory-fact';
  const text = document.createElement('span');
  text.textContent = fact;
  const actions = document.createElement('span');
  actions.className = 'fact-actions';
  const forget = forgetButton('Forget', `Forget: ${fact}`, forgetFactQuestion(entity.name, fact), () => changeMemory('delete', { entity: entity.name, fact }));
  actions.append(textButton('Edit', () => { item.replaceChildren(factEditor(entity, fact)); item.querySelector('input').focus(); }), forget.open);
  const origin = document.createElement('span');
  origin.className = 'fact-origin';
  origin.dataset.fact = originKey(entity.name, fact);
  showOrigin(origin);
  item.append(text, actions, origin, forget.slot);
  return item;
}

function showOrigin(origin) {
  origin.textContent = factOrigins.has(origin.dataset.fact) ? originSentence(factOrigins.get(origin.dataset.fact)) : '';
}

function memoryCard(entity) {
  const card = document.createElement('div');
  card.className = 'memory-card';
  const head = document.createElement('div');
  head.className = 'memory-head';
  const name = document.createElement('span');
  name.className = 'what';
  name.textContent = entity.name;
  const kind = document.createElement('span');
  kind.className = 'more';
  kind.textContent = entity.entityType || '';
  const forget = forgetButton('Forget all', `Forget all about ${entity.name}`, forgetNameQuestion(entity.name, (entity.observations ?? []).length),
    () => changeMemory('delete', { entity: entity.name }));
  head.append(name, kind, forget.open);
  const facts = document.createElement('ul');
  facts.append(...(entity.observations ?? []).map((fact) => factRow(entity, fact)));
  card.append(head, forget.slot, facts);
  return card;
}

let memoryWasRead = true;

function renderMemory() {
  const shown = matchingEntities(memoryEntities, $('memory-search').value);
  if (shown.length) {
    $('memory-list').replaceChildren(...shown.map(memoryCard));
    return;
  }
  if (!memoryWasRead) {
    $('memory-list').replaceChildren();
    return;
  }
  const empty = document.createElement('div');
  empty.className = 'empty';
  empty.textContent = memoryEntities.length ? 'Nothing matches.' : 'Arty hasn’t remembered anything yet. Add something above.';
  $('memory-list').replaceChildren(empty);
}

async function loadRecentFacts() {
  try {
    const response = await api(`/memory/facts?limit=${RECENT_FACTS_SHOWN}`);
    if (!response.ok) return [];
    return recentlyLearned((await response.json()).facts);
  } catch {
    return [];
  }
}

function recentFactRow(item) {
  const row = document.createElement('li');
  row.className = 'memory-fact';
  const text = document.createElement('span');
  text.textContent = `${item.entity}: ${item.fact}`;
  const when = document.createElement('span');
  when.className = 'recent-when';
  when.textContent = [learnedAgo(item.learned, Date.now() / MS_PER_SECOND), sourceLabel(item.source)].filter(Boolean).join(' · ');
  const actions = document.createElement('span');
  actions.className = 'fact-actions';
  const forget = forgetButton('Forget', `Forget: ${item.fact}`, forgetFactQuestion(item.entity, item.fact), () => changeMemory('delete', { entity: item.entity, fact: item.fact }));
  actions.append(forget.open);
  row.append(text, when, actions, forget.slot);
  return row;
}

async function forgetRecentMemory() {
  try {
    const response = await api('/memory/forget-recent', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(forgetRecentRequest()),
    });
    if (!response.ok) {
      memoryStatus(forgetFailureText(response.status));
      return;
    }
    const result = await response.json();
    await showMemory();
    memoryStatus(withMemoryWarning(forgetSummary(result), result));
  } catch {
    memoryStatus('Couldn’t reach the local Arty service.');
  }
}

function renderRecentMemory(facts) {
  const box = $('memory-recent');
  box.hidden = !facts.length;
  if (!facts.length) return;
  const head = document.createElement('div');
  head.className = 'recent-head';
  const title = document.createElement('span');
  title.className = 'what';
  title.textContent = 'Recently learned';
  const forgetLabel = `Forget the last ${FORGET_RECENT_MINUTES} minutes`;
  const forget = forgetButton(forgetLabel, forgetLabel, forgetRecentQuestion(FORGET_RECENT_MINUTES), forgetRecentMemory);
  head.append(title, forget.open);
  const list = document.createElement('ul');
  list.append(...facts.map(recentFactRow));
  box.replaceChildren(head, forget.slot, list);
}

async function showMemory() {
  memoryRound += 1;
  const mine = memoryRound;
  const isWanted = () => mine === memoryRound && !$('memory').hidden;
  try {
    const answer = await (await api('/memory')).json();
    memoryEntities = answer.entities ?? [];
    memoryWasRead = !answer.error;
    if (answer.error) memoryStatus(answer.error);
  } catch {
    memoryWasRead = false;
    memoryStatus('Couldn’t load Arty’s memory.');
  }
  if (!isWanted()) return;
  factOrigins = new Map();
  if (!$('memory-about').value) $('memory-about').value = likelyOwner(memoryEntities);
  renderMemory();
  readOrigins(readFromBrain, factOrigins, () => $('memory-list').querySelectorAll('.fact-origin').forEach(showOrigin), isWanted).catch(() => {});
  const recent = await loadRecentFacts();
  if (isWanted()) renderRecentMemory(recent);
}

$('memory-search').addEventListener('input', renderMemory);
$('memory-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const fact = $('memory-fact').value.trim();
  if (await changeMemory('add', { entity: $('memory-about').value.trim(), fact })) $('memory-fact').value = '';
});

let memoryTextVersion = '';

function memoryTextStatus(text, isError = false) {
  $('memory-text-status').textContent = text;
  $('memory-text-status').hidden = !text;
  $('memory-text-status').classList.toggle('error', isError);
}

function closeMemoryText() {
  $('memory-text').hidden = true;
  $('memory-text-box').value = '';
  $('memory-text-unsaved-box').value = '';
  $('memory-text-unsaved').hidden = true;
  $('memory-text-versions').replaceChildren();
  clearLargeMemoryDelete();
  memoryTextStatus('');
  memoryTextVersion = '';
}

function showLatestMemoryText(outcome) {
  $('memory-text-box').value = outcome.text ?? '';
  memoryTextVersion = outcome.version ?? '';
}

async function memoryTextAnswer(response) {
  return memoryTextOutcome(response.status, await response.json().catch(() => ({})));
}

function askLargeMemoryDelete(question, sent) {
  $('memory-text-confirm').replaceChildren(textButton('Remove them', () => {
    clearLargeMemoryDelete();
    const next = memoryConfirmedSave(sent, $('memory-text-box').value);
    saveMemoryText(next.confirm, next.text);
  }));
  $('memory-text-confirm').hidden = false;
  memoryTextStatus(question, true);
}

function clearLargeMemoryDelete() {
  $('memory-text-confirm').replaceChildren();
  $('memory-text-confirm').hidden = true;
}

function showMemoryTextOutcome(outcome, sent) {
  clearLargeMemoryDelete();
  if (outcome.kind === 'confirm') {
    askLargeMemoryDelete(outcome.message, sent);
    return;
  }
  if (outcome.kind === 'stale') {
    $('memory-text-unsaved-box').value = $('memory-text-box').value;
    $('memory-text-unsaved').hidden = false;
    showLatestMemoryText(outcome);
  }
  if (outcome.kind === 'saved') {
    $('memory-text-unsaved').hidden = true;
    showLatestMemoryText(outcome);
  }
  memoryTextStatus(outcome.message, outcome.kind !== 'saved');
}

async function openMemoryText() {
  closeMemoryText();
  $('memory-text').hidden = false;
  try {
    const response = await api('/memory/text');
    const answer = await response.json().catch(() => ({}));
    if (!response.ok) {
      memoryTextStatus(answer.error?.message || 'Couldn’t read Arty’s memory.', true);
      return;
    }
    showLatestMemoryText(answer);
  } catch {
    memoryTextStatus('Couldn’t reach the local Arty service.', true);
  }
}

async function sendMemoryText(path, method, body) {
  try {
    const response = await api(path, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    showMemoryTextOutcome(await memoryTextAnswer(response), body.text);
  } catch {
    memoryTextStatus('Couldn’t reach the local Arty service.', true);
  }
}

async function saveMemoryText(confirmed = false, text = $('memory-text-box').value) {
  $('memory-text-save').disabled = true;
  try {
    const body = { text, version: memoryTextVersion };
    await sendMemoryText('/memory/text', 'PUT', confirmed === true ? { ...body, confirm_large_delete: true } : body);
  } finally {
    $('memory-text-save').disabled = false;
  }
}

async function rollBackMemory(version) {
  const body = memoryTextVersion ? { version: memoryTextVersion } : {};
  await sendMemoryText(`/memory/versions/${Number(version.id)}/rollback`, 'POST', body);
  if (!$('memory-text-unsaved').hidden) return;
  $('memory-text-versions').replaceChildren();
}

async function viewMemoryVersion(version, row) {
  try {
    const response = await api(`/memory/versions/${Number(version.id)}`);
    const answer = await response.json().catch(() => ({}));
    if (!response.ok) {
      memoryTextStatus(answer.error?.message || 'Couldn’t read that version.', true);
      return;
    }
    const shown = document.createElement('pre');
    shown.className = 'memory-version-text';
    shown.textContent = answer.text || '(empty)';
    row.querySelector('.memory-version-shown').replaceChildren(shown, confirmingButton('Roll back', 'Roll back to this?', () => rollBackMemory(version)));
  } catch {
    memoryTextStatus('Couldn’t reach the local Arty service.', true);
  }
}

function memoryVersionRow(version) {
  const row = document.createElement('li');
  row.className = 'memory-fact';
  const text = document.createElement('span');
  text.textContent = memoryVersionSummary(version);
  const when = document.createElement('span');
  when.className = 'recent-when';
  when.textContent = new Date(version.time * MS_PER_SECOND).toLocaleString();
  const shown = document.createElement('div');
  shown.className = 'memory-version-shown';
  row.append(text, when, textButton('View', () => viewMemoryVersion(version, row)), shown);
  return row;
}

async function showMemoryHistory() {
  try {
    const response = await api('/memory/versions');
    const answer = await response.json().catch(() => ({}));
    if (!response.ok) {
      memoryTextStatus(answer.error?.message || 'Couldn’t read Arty’s memory history.', true);
      return;
    }
    const versions = answer.versions ?? [];
    $('memory-text-versions').replaceChildren(...versions.map(memoryVersionRow));
    if (!versions.length) memoryTextStatus('No versions yet.');
  } catch {
    memoryTextStatus('Couldn’t reach the local Arty service.', true);
  }
}

$('memory-text-open').addEventListener('click', openMemoryText);
$('memory-text-save').addEventListener('click', saveMemoryText);
$('memory-text-history').addEventListener('click', showMemoryHistory);
$('memory-text-close').addEventListener('click', closeMemoryText);

function laterStatus(text) {
  $('later-status').textContent = text;
  $('later-status').hidden = !text;
}

async function cancelLater(item) {
  try {
    const response = await api(`/later/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
    await showLater();
    laterStatus(response.ok ? 'Cancelled.' : laterFailureText(response.status));
  } catch {
    laterStatus('Couldn’t reach the local Arty service.');
  }
}

async function answerNext(item) {
  try {
    const response = await api(`/later/${encodeURIComponent(item.id)}/front`, { method: 'POST' });
    await showLater();
    laterStatus(response.ok ? 'Moved to the front.' : laterFailureText(response.status));
  } catch {
    laterStatus('Couldn’t reach the local Arty service.');
  }
}

async function cancelJob(job) {
  try {
    const response = await api(`/task/${encodeURIComponent(job.id)}/cancel`, { method: 'POST' });
    const { message, error } = await response.json().catch(() => ({}));
    await showLater();
    laterStatus(message || error || (response.ok ? '' : laterFailureText(response.status)));
  } catch {
    laterStatus('Couldn’t reach the local Arty service.');
  }
}

const openAnswers = new Set();

function answerToOpen(key, text) {
  const details = document.createElement('details');
  details.className = 'later-open';
  details.open = openAnswers.has(key);
  details.addEventListener('toggle', () => (details.open ? openAnswers.add(key) : openAnswers.delete(key)));
  const summary = document.createElement('summary');
  summary.textContent = 'Open the answer';
  const answer = document.createElement('div');
  answer.className = 'later-answer';
  replyText.show(answer, text);
  details.append(summary, answer);
  return details;
}

function jobCard(job) {
  const card = document.createElement('div');
  card.className = 'later-card';
  const title = document.createElement('div');
  title.className = 'later-question';
  title.textContent = job.title;
  card.append(title, shareNote(job.state_words || job.status));
  if (job.answer) card.append(answerToOpen(`job-${job.id}`, job.answer));
  if (canCancelJob(job)) card.append(confirmingButton('Cancel', 'Click again to cancel', () => cancelJob(job)));
  return card;
}

function laterCard(item) {
  const card = document.createElement('div');
  card.className = 'later-card';
  const question = document.createElement('div');
  question.className = 'later-question';
  question.textContent = item.message;
  const state = document.createElement('div');
  state.className = 'later-state';
  state.textContent = laterStateLine(item);
  card.append(question, state);
  if (item.answer) card.append(answerToOpen(`question-${item.id}`, item.answer));
  if (canAnswerNext(item)) {
    const next = textButton('Answer next', () => answerNext(item));
    next.setAttribute('aria-label', `Answer next: ${item.message}`);
    card.append(next);
  }
  if (canCancelLater(item)) card.append(textButton('Cancel', () => cancelLater(item)));
  if (canShareLater(item)) card.append(textButton('Share', () => openShare(card, item)));
  if (openShares.has(item.id)) card.append(openShares.get(item.id));
  return card;
}

function shareLengthPicker() {
  const picker = document.createElement('select');
  picker.setAttribute('aria-label', 'How long the link works');
  for (const { label, hours } of SHARE_LENGTHS) {
    const option = document.createElement('option');
    option.value = String(hours);
    option.textContent = label;
    picker.append(option);
  }
  picker.value = String(DEFAULT_SHARE_HOURS);
  return picker;
}

function shareNote(text) {
  const note = document.createElement('div');
  note.className = 'later-state';
  note.textContent = text;
  return note;
}

const openShares = new Map();

function openShare(card, item) {
  if (openShares.has(item.id)) return;
  card.querySelector('.later-share')?.remove();
  const panel = document.createElement('div');
  panel.className = 'later-share';
  const picker = shareLengthPicker();
  panel.append(shareNote('Only this answer is shared: no chat, memory or files.'), picker,
    textButton('Make link', () => makeShare(panel, item, Number(picker.value))));
  card.append(panel);
  openShares.set(item.id, panel);
}

function closeShare(itemId, panel) {
  if (openShares.get(itemId) === panel) openShares.delete(itemId);
}

async function readShares() {
  const withLinks = [...openShares].filter(([, panel]) => panel.dataset.share);
  const response = await api('/shares');
  const { shares } = await response.json().catch(() => ({}));
  if (!shares) return [];
  const live = new Set(shares.map((share) => String(share.id)));
  for (const [itemId, panel] of withLinks) {
    if (live.has(panel.dataset.share)) continue;
    closeShare(itemId, panel);
    panel.remove();
  }
  return shares;
}

async function makeShare(panel, item, hours) {
  try {
    const response = await api('/shares', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(shareRequest(item, hours)) });
    const made = await response.json().catch(() => ({}));
    if (!response.ok) { laterStatus(shareFailureText(response.status)); return; }
    laterStatus('');
    showMadeShare(panel, made, () => closeShare(item.id, panel));
  } catch {
    laterStatus('Couldn’t reach the local Arty service.');
  }
  await showShares();
}

async function copyShareLink(url) {
  laterStatus(await copyText(url) ? 'Link copied.' : 'Couldn’t copy the link; select it and copy it instead.');
}

function showMadeShare(panel, made, forgetPanel) {
  const link = document.createElement('input');
  link.className = 'share-url';
  link.readOnly = true;
  link.value = made.url;
  link.setAttribute('aria-label', 'Share link');
  panel.dataset.share = String(made.id);
  panel.replaceChildren(link, textButton('Copy', () => copyShareLink(made.url)),
    confirmingButton('Revoke', 'Click again to revoke', () => revokeShare(made, () => { forgetPanel(); panel.replaceChildren(shareNote('Link revoked.')); })),
    shareNote(shareUntilText(made.expires)), shareNote(shareReachText(made.reach)),
    shareNote('Copy it now: Arty keeps only a fingerprint of the link, so it can’t show it again.'));
}

async function revokeShare(share, afterRevoke) {
  try {
    const response = await api(`/shares/${encodeURIComponent(share.id)}`, { method: 'DELETE' });
    const isGone = response.ok || response.status === SHARE_ALREADY_GONE;
    if (isGone) afterRevoke();
    laterStatus(isGone ? '' : laterFailureText(response.status));
  } catch {
    laterStatus('Couldn’t reach the local Arty service.');
  }
  await showShares();
}

function sharedCard(share) {
  const card = document.createElement('div');
  card.className = 'later-card';
  const title = document.createElement('div');
  title.className = 'later-question';
  title.textContent = share.title;
  card.append(title, shareNote(shareUntilText(share.expires)),
    confirmingButton('Revoke', 'Click again to revoke', () => revokeShare(share, () => {})));
  return card;
}

async function showShares() {
  try {
    const shares = await readShares();
    const parts = [laterHeading('Shared links')];
    if (shares.length) parts.push(...shares.map(sharedCard));
    else parts.push(shareNote('No live share links.'));
    $('later-shares').replaceChildren(...parts);
  } catch {
    $('later-shares').replaceChildren();
  }
}

function laterHeading(text) {
  const heading = document.createElement('div');
  heading.className = 'later-heading';
  heading.textContent = text;
  return heading;
}

function renderLater(items, jobs = []) {
  const { waiting, answered } = laterSections(items);
  const parts = [];
  if (waiting.length) parts.push(laterHeading('Waiting'), ...waiting.map(laterCard));
  if (answered.length) parts.push(laterHeading('Answered'), ...answered.map(laterCard));
  const ended = laterEnded(items);
  if (ended.length) parts.push(laterHeading('Not answered'), ...ended.map(laterCard));
  if (jobs.length) parts.push(laterHeading('Jobs'), ...jobs.map(jobCard));
  if (!parts.length) {
    const empty = document.createElement('div');
    empty.className = 'empty';
    empty.textContent = laterEmptyText();
    parts.push(empty);
  }
  $('later-list').replaceChildren(...parts);
}

let laterShown = '';
let laterGoing = false;

async function loadLater() {
  const response = await api('/later');
  const answer = await response.json().catch(() => ({}));
  if ($('later').hidden) return;
  if (openShares.size) readShares().catch(() => {});
  laterGoing = response.ok && laterStillGoing(answer);
  if (!response.ok) laterStatus(laterFailureText(response.status, answer));
  const now = JSON.stringify([response.ok, answer.items, answer.jobs]);
  if (now === laterShown) return;
  laterShown = now;
  if (response.ok) renderLater(answer.items, answer.jobs);
  else $('later-list').replaceChildren();
}

const laterWatch = createPoller({
  tick: loadLater,
  keepGoing: () => laterGoing && !$('later').hidden && !document.hidden,
  onError: () => laterStatus('Couldn’t reach the local Arty service.'),
  everyMs: LATER_REFRESH_MS,
  setTimer: (callback, ms) => setTimeout(callback, ms),
  clearTimer: (timer) => clearTimeout(timer),
});

async function showLater() {
  laterStatus('');
  laterShown = '';
  await laterWatch.start();
  await showShares();
}

const HOLD_NOTE_MS = 4000;
let holdNote = '';
let holdNoteTimer = null;
let waitingForReply = false;

function showHoldNote(text) {
  holdNote = text;
  clearTimeout(holdNoteTimer);
  holdNoteTimer = setTimeout(() => { holdNote = ''; holdWatch.refreshRows(); }, HOLD_NOTE_MS);
  holdWatch.refreshRows();
}

async function undoFromBar(ids) {
  const { outcome, stopped, total } = await holdWatch.undo(ids);
  showHoldNote(undoNote(outcome, stopped, total));
}

function holdRow(row) {
  const line = document.createElement('div');
  line.className = 'hold-row';
  const text = document.createElement('span');
  text.className = 'hold-text';
  text.textContent = row.text;
  const undo = document.createElement('button');
  undo.type = 'button';
  undo.className = 'hold-undo';
  undo.textContent = 'Undo';
  undo.addEventListener('click', () => undoFromBar([row.id]));
  line.append(text, undo);
  return line;
}

function showHolds(rows, failing) {
  const bar = $('hold-bar');
  const parts = rows.map(holdRow);
  const ownIds = rows.filter((row) => row.own).map((row) => row.id);
  if (ownIds.length > 1) {
    const all = textButton('Undo all of these', () => undoFromBar(ownIds));
    all.classList.add('hold-undo-all');
    parts.push(all);
  }
  const note = failing && rows.length ? 'Couldn’t update this.' : holdNote;
  if (note) {
    const line = document.createElement('div');
    line.className = 'hold-note';
    line.textContent = note;
    parts.push(line);
  }
  bar.replaceChildren(...parts);
  bar.hidden = parts.length === 0;
}

async function readFromBrain(path) {
  const response = await api(path);
  if (!response.ok) throw new Error(`${path} answered ${response.status}`);
  return response.json();
}

const holdWatch = createHoldWatch({
  fetchHeld: async () => (await readFromBrain('/held')).held ?? [],
  undoHeld: async (id) => {
    try {
      const response = await api(`/held/${encodeURIComponent(id)}/undo`, { method: 'POST' });
      return { status: response.status, body: await response.json().catch(() => ({})) };
    } catch {
      return { status: 0, body: {} };
    }
  },
  turnActive: () => Boolean(current && current.engaged),
  isHidden: () => document.hidden,
  hideDetails: () => presentation.on,
  now: Date.now,
  show: showHolds,
  setTimer: (callback, ms) => setTimeout(callback, ms),
  clearTimer: (timer) => clearTimeout(timer),
});

function showWaitNote(line) {
  $('wait-note').textContent = line;
  $('wait-note').hidden = !line;
}

const waitWatch = createWaitWatch({
  fetchWait: () => readFromBrain('/wait'),
  waiting: () => waitingForReply,
  isHidden: () => document.hidden,
  show: showWaitNote,
  setTimer: (callback, ms) => setTimeout(callback, ms),
  clearTimer: (timer) => clearTimeout(timer),
});

document.addEventListener('visibilitychange', () => {
  if (document.hidden) return;
  holdWatch.start();
  undoPage.resume();
  if (!$('later').hidden) laterWatch.start();
  if (waitingForReply && current && current.engaged) waitWatch.start();
});

function stopWaiting() {
  waitingForReply = false;
  waitWatch.stop();
}

const THUMB_PATHS = {
  up: '<path d="M7 11v9H4v-9zM7 11l4-7a2 2 0 0 1 2 2v4h5a2 2 0 0 1 2 2l-1 6a2 2 0 0 1-2 2H7"/>',
  down: '<path d="M7 13V4H4v9zM7 13l4 7a2 2 0 0 0 2-2v-4h5a2 2 0 0 0 2-2l-1-6a2 2 0 0 0-2-2H7"/>',
};
const THUMB_LABELS = { up: 'Good reply', down: 'Bad reply' };

const replyRater = createRater({
  send: async (body) => {
    const response = await api('/rating', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
    });
    return { status: response.status, body: await response.json().catch(() => ({})) };
  },
  remove: async (id) => (await api(`/rating/${encodeURIComponent(id)}`, { method: 'DELETE' })).status,
});

function messageBefore(reply) {
  for (let element = reply.previousElementSibling; element; element = element.previousElementSibling) {
    if (element.classList.contains('you')) return element.textContent;
  }
  return '';
}

function thumbButton(rating, row, reply) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'icon-button';
  button.title = THUMB_LABELS[rating];
  button.setAttribute('aria-label', THUMB_LABELS[rating]);
  button.setAttribute('aria-pressed', 'false');
  const icon = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  icon.setAttribute('viewBox', '0 0 24 24');
  icon.innerHTML = THUMB_PATHS[rating];
  button.append(icon);
  button.addEventListener('click', () => rateReply(rating, row, reply));
  return button;
}

function showRatingNote(row, note) {
  row.querySelector('.rate-note')?.remove();
  if (!note) return;
  const text = document.createElement('span');
  text.className = 'rate-note';
  text.textContent = note;
  row.append(text);
}

function closeReason(row) {
  const next = row.nextElementSibling;
  if (next?.classList.contains('rate-reason')) next.remove();
}

function askForReason(rating, row, request) {
  const form = reasonForm(rating, {
    skip: () => closeReason(row),
    send: async (note) => {
      const { outcome } = await replyRater.rate({ ...request, note });
      showRatingNote(row, outcome === 'saved' ? 'Thanks, Arty kept your reason.' : ratingNote(outcome === 'refused' ? 'missing' : outcome));
      if (outcome !== 'failed') closeReason(row);
    },
  });
  row.after(form);
}

async function rateReply(rating, row, reply) {
  if (row.dataset.busy) return;
  closeReason(row);
  row.dataset.busy = 'true';
  const buttons = [...row.querySelectorAll('button')];
  buttons.forEach((button) => { button.disabled = true; });
  try {
    const pressed = buttons.find((button) => button.getAttribute('aria-pressed') === 'true');
    const clicked = buttons.find((button) => button.title === THUMB_LABELS[rating]);
    if (pressed === clicked && row.dataset.ratingId) {
      const removed = await replyRater.unrate(row.dataset.ratingId);
      if (removed === 'removed') {
        clicked.setAttribute('aria-pressed', 'false');
        delete row.dataset.ratingId;
      }
      showRatingNote(row, removed === 'removed' ? '' : ratingNote('failed'));
      return;
    }
    const request = { reply: reply.dataset.reply ?? reply.textContent, message: messageBefore(reply), rating };
    const { outcome, id } = await replyRater.rate(request);
    if (outcome === 'refused') {
      for (const shown of replyRater.off() ? log.querySelectorAll('.msg-rate') : [row]) shown.remove();
      return;
    }
    buttons.forEach((button) => button.setAttribute('aria-pressed', String(outcome === 'saved' && button === clicked)));
    if (outcome === 'saved' && id !== null) row.dataset.ratingId = String(id);
    else delete row.dataset.ratingId;
    showRatingNote(row, ratingNote(outcome));
    if (outcome === 'saved') askForReason(rating, row, request);
  } finally {
    delete row.dataset.busy;
    buttons.forEach((button) => { button.disabled = false; });
  }
}

function addRatingButtons(reply, arty) {
  if (!reply || replyRater.off() || !canRate(arty, listedModels, pickedModelId)) return;
  const row = document.createElement('div');
  row.className = 'msg-rate';
  row.append(thumbButton('up', row, reply), thumbButton('down', row, reply));
  reply.after(row);
}

// ---------- updates ----------

const UPDATE_KINDS = { alert: 'Alert', approval: 'Approval', answered: 'Answered', reminder: 'Reminder', message: 'Update', check_in: 'Check-in' };
let unseenUpdates = 0;
const ANSWERED_LATER_TITLE = 'Arty got back to you';
let updateNotification = null;

function setUnseen(count) {
  unseenUpdates = count;
  $('upd').dataset.count = count ? String(Math.min(count, 99)) : '';
  $('upd').classList.toggle('unseen', count > 0);
}

function updateCard(update, waiting) {
  const card = document.createElement('div');
  card.className = `update ${update.kind || 'message'}`;
  const meta = document.createElement('div');
  meta.className = 'meta';
  const kind = document.createElement('span');
  kind.textContent = UPDATE_KINDS[update.kind] || 'Update';
  const when = document.createElement('span');
  when.textContent = update.created ? new Date(update.created * 1000).toLocaleString('en-GB', { dateStyle: 'short', timeStyle: 'short' }) : '';
  meta.append(kind, when);
  const title = document.createElement('div');
  title.className = 'title';
  title.textContent = update.title;
  card.append(meta, title);
  if (update.message) {
    const body = document.createElement('div');
    body.className = 'body';
    replyText.show(body, update.message);
    card.append(body);
  }
  if (update.task_id && update.actions?.length && waiting.includes(update.task_id)) addTaskButtons(update.task_id, update.actions, card, update.card);
  const checkIn = update.kind === CHECK_IN_KIND && checkIns.waiting.find((entry) => entry.id === update.check_in);
  if (checkIn) card.append(h('div', { class: 'check-in-row' }, checkInButtons(checkIn, actOnCheckIn, 'check-in-button')));
  return card;
}

async function showUpdates() {
  const list = $('update-list');
  setUnseen(0);
  let updates = [];
  let waiting = [];
  let error = '';
  try {
    ({ updates = [], waiting = [], error = '' } = await (await api('/updates')).json());
  } catch {
    list.textContent = 'Couldn’t load updates: the local service isn’t answering.';
    return;
  }
  list.replaceChildren();
  if (error) {
    list.textContent = error;
    return;
  }
  if (!updates.length) {
    const empty = document.createElement('div');
    empty.className = 'empty';
    empty.textContent = 'Nothing yet. Reminders, briefings, results and alerts from Arty land here.';
    list.append(empty);
    return;
  }
  for (const update of updates.slice().reverse()) list.append(updateCard(update, waiting));
}

/** Something new from Arty: into Updates (refreshed if open, counted if not), and a desktop notification when the window isn't in front. */
function newUpdate(note) {
  if (presentation.on) return;
  if (!$('updates').hidden) showUpdates();
  else setUnseen(unseenUpdates + 1);
  if (document.hasFocus()) return;
  updateNotification?.close();
  const answeredLater = note.summary === ANSWERED_LATER_TITLE;
  const body = answeredLater ? 'Open Later to read the answer.' : (note.body || '').slice(0, 160);
  updateNotification = new Notification(note.summary || 'Arty', { body, silent: true });
  updateNotification.onclick = () => { window.arty?.show(); showView(answeredLater ? 'later' : 'updates'); };
}

$('event-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const title = $('event-title').value.trim();
  const when = $('event-when').value.trim();
  if (!title || !when) return;
  let message = '';
  try {
    ({ message = '' } = await (await api('/calendar', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title, when }),
    })).json());
  } catch {
    message = 'Couldn’t reach the calendar.';
  }
  const added = message.startsWith('Added');
  if (added) {
    $('event-title').value = '';
    $('event-when').value = '';
  }
  $('event-status').textContent = added ? '' : (message || 'Couldn’t add that.');
  $('event-status').hidden = added;
  showCalendar();
});

$('forget').addEventListener('click', async () => {
  if (current && current.engaged) return;
  await liveCamera.stop();
  await api(`/reset`, { method: 'POST' }).catch(() => {});
  clearConversation();
});

function clearConversation() {
  liveCamera.keepTo('');
  pictureCards.forget();
  log.replaceChildren();
  showEmpty();
  showStatus([]);
}

$('hide').addEventListener('click', () => window.arty?.hide());

// ---------- composer ----------

function autosize() {
  input.style.height = 'auto';
  input.style.height = `${Math.min(input.scrollHeight, 120)}px`;
}

input.addEventListener('input', autosize);
input.addEventListener('keydown', (event) => {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault();
    sendText(input.value);
  }
});
$('composer').addEventListener('submit', (event) => {
  event.preventDefault();
  sendText(input.value);
});
mic.addEventListener('click', talk);
$('reply-instant').addEventListener('click', () => replyMode.set('instant'));
$('reply-thinking').addEventListener('click', () => replyMode.set('thinking'));
$('reply-mode').addEventListener('keydown', moveReplyMode);
$('look').addEventListener('click', askAboutScreen);
$('live').addEventListener('click', () => withBusy($('live'), () => liveCamera.ask(THIS_CHAT)).then(showLiveOffer));
orb.addEventListener('click', talk);
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') escape();
  if (isPresentShortcut(event)) {
    event.preventDefault();
    presentation.toggle();
  }
});
$('present').addEventListener('click', () => presentation.toggle());
window.arty?.onListen(talk);
window.arty?.onLook(askAboutScreen);
window.arty?.onExplain(explainCopied);
window.arty?.onTransparency((solidity) => {
  document.documentElement.style.setProperty('--glass', String(solidity));
  document.body.classList.toggle('see-through', solidity < 1);
});

function replyTagText(sentAt, label) {
  return [stampLabel(sentAt), label].filter(Boolean).join(' · ');
}

function labelReply(element, numbers, sentAt, askedThinking = false) {
  const label = [replyModelLabel(numbers, listedModels), thinkingNotUsed(numbers, askedThinking) ? THINKING_NOT_USED_NOTE : ''].filter(Boolean).join(' · ');
  const text = replyTagText(sentAt, label);
  if (!element || !text) return;
  const tag = document.createElement('div');
  tag.className = 'msg-model';
  tag.dataset.sentAt = String(sentAt);
  tag.dataset.label = label;
  tag.textContent = text;
  element.before(tag);
}

function refreshReplyStamps() {
  for (const tag of log.querySelectorAll('.msg-model')) {
    tag.textContent = replyTagText(Number(tag.dataset.sentAt), tag.dataset.label);
  }
}

setInterval(refreshReplyStamps, STAMP_REFRESH_MS);

function showStatus(messages) {
  const stats = chatStats(messages);
  $('status-bar').hidden = stats.turns === 0;
  $('status-text').textContent = statusLine(stats);
  const ring = $('status-ring');
  const used = stats.contextUsed;
  ring.hidden = !Number.isInteger(used);
  if (ring.hidden) return;
  ring.className = `context-ring ${contextLevel(used)}`;
  ring.title = `Context window ${used}% full`;
  ring.setAttribute('aria-label', ring.title);
  ring.querySelector('.ring').style.setProperty('--used', String(used));
  $('status-ring-text').textContent = `${used}%`;
}

async function refreshStatus() {
  const answer = await api(`/history`).then((response) => response.json()).catch(() => null);
  if (answer) showStatus(answer.messages ?? []);
}

// ---------- start ----------

function showEmpty() {
  if (log.querySelector('.empty, .msg:not(.past)')) return;
  const empty = document.createElement('div');
  empty.className = 'empty';
  empty.textContent = 'Ask anything, or tell Arty to do something on this computer.';
  log.append(empty);
}

async function loadHistory() {
  try {
    const { messages } = await (await api(`/history`)).json();
    for (const message of messages) {
      if (typeof message.content !== 'string' || !message.content) continue;
      const element = add(message.role === 'user' ? 'you' : 'arty', message.content);
      if (message.role !== 'user' && message.rate_text) element.dataset.reply = message.rate_text;
      if (message.role !== 'user') showMedia(element);
      if (message.role !== 'user') placeStepsAbove(element, stepsView.stored(message.timeline));
      if (message.role !== 'user') labelReply(element, message.arty, message.time * MS_PER_SECOND);
      if (message.role !== 'user') addRatingButtons(element, message.arty);
      if (message.role !== 'user') pictureCards.show(message.arty?.picture, log);
    }
    showStatus(messages);
    if (presentation.on) markPastMessages();
    showEmpty();
    return true;
  } catch {
    return false;
  }
}

const CONNECT_FIELDS = {
  base_url: 'connect-base', api_key: 'connect-key', remote_url: 'connect-remote',
  access_client_id: 'connect-id', access_client_secret: 'connect-secret',
};
const SERVICE_WAIT_ATTEMPTS = 60;
const SERVICE_RETRY_MS = 1000;
const RESTART_PAUSE_MS = 1500;

const pause = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function readConnection() {
  try {
    const response = await api('/connection');
    return response.ok ? await response.json() : null;
  } catch {
    return null;
  }
}

async function waitForConnection() {
  for (let attempt = 0; attempt < SERVICE_WAIT_ATTEMPTS; attempt += 1) {
    const known = await readConnection();
    if (known) return known;
    await pause(SERVICE_RETRY_MS);
  }
  return null;
}

function connectStatus(text, problem = false) {
  const status = $('connect-status');
  status.textContent = text;
  status.classList.toggle('problem', problem);
}

function firstConnectionIsOpen() {
  return !$('connect').hidden && $('connect-cancel').hidden;
}

function leaveConnectForm() {
  if (!$('connect-cancel').hidden) hideConnect();
}

function hideTrayPages() {
  hidePhoneCode();
  hideChromeSites();
  hideStarfireLink();
  hideWakeWords();
  hideWatchSettings();
  hideArtyPage();
}

function showConnect(known, canCancel) {
  hideTrayPages();
  $('panel').classList.add('connecting');
  $('connect').hidden = false;
  $('connect-cancel').hidden = !canCancel;
  $('connect-base').value = known?.base_url || '';
  $('connect-remote').value = known?.remote_url || '';
  $('connect-key').value = '';
  $('connect-id').value = '';
  $('connect-secret').value = '';
  connectStatus('');
  $('connect-base').focus();
}

function hideConnect() {
  $('panel').classList.remove('connecting');
  $('connect').hidden = true;
}

function enteredConnection() {
  return Object.fromEntries(Object.entries(CONNECT_FIELDS).map(([name, id]) => [name, $(id).value.trim()]));
}

async function saveConnection(event) {
  event.preventDefault();
  const button = $('connect-save');
  button.disabled = true;
  connectStatus('Checking…');
  try {
    const response = await api('/connection', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(enteredConnection()),
    });
    const answer = await response.json().catch(() => ({}));
    if (!response.ok) {
      connectStatus(answer.error || `Arty's local service answered ${response.status}.`, true);
      return;
    }
    connectStatus(`Connected to ${answer.reached}. Restarting…`);
    await pause(RESTART_PAUSE_MS);
    location.reload();
  } catch (error) {
    connectStatus(`Couldn't reach Arty's local service: ${error.message}`, true);
  } finally {
    button.disabled = false;
  }
}

const SECONDS_PER_MINUTE = 60;
const MILLISECONDS_PER_SECOND = 1000;
const PHONE_LINK_CHECK_MILLISECONDS = 2000;
let phoneCodeTimer = null;
let phoneLinkWatch = null;

function phoneCodeStatus(text, problem = false) {
  const status = $('phone-code-status');
  status.textContent = text;
  status.classList.toggle('problem', problem);
}

function stopWatchingPhoneLink() {
  clearInterval(phoneLinkWatch);
  phoneLinkWatch = null;
  clearTimeout(phoneCodeTimer);
  $('phone-code-image').removeAttribute('src');
}

function hidePhoneCode() {
  stopWatchingPhoneLink();
  $('panel').classList.remove('showing-code');
  $('phone-code').hidden = true;
}

async function showLinkedPhones() {
  try {
    const { phones } = await answerOf(await api('/linked-phones'));
    fillPhoneList($('phone-list'), phones, removeLinkedPhone);
  } catch (error) {
    phoneCodeStatus(`Couldn't list the linked phones: ${error.message}`, true);
  }
}

async function removeLinkedPhone(phone) {
  try {
    const { phones } = await answerOf(await api('/linked-phones/remove', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: phone.id }),
    }));
    fillPhoneList($('phone-list'), phones, removeLinkedPhone);
    phoneCodeStatus(`Removed ${phone.name}. It can't use Arty any more.`);
  } catch (error) {
    phoneCodeStatus(`Couldn't remove ${phone.name}: ${error.message}`, true);
  }
}

async function checkPhoneLink(offer) {
  try {
    const state = await answerOf(await api(`/phone-link/${encodeURIComponent(offer)}`));
    if (state.state === 'waiting') return;
    stopWatchingPhoneLink();
    phoneCodeStatus(phoneLinkLine(state), state.state !== 'linked');
    if (state.state === 'linked') showLinkedPhones();
  } catch (error) {
    phoneCodeStatus(`Couldn't check the code: ${error.message}`, true);
  }
}

function endPhoneCode() {
  stopWatchingPhoneLink();
  phoneCodeStatus(phoneLinkLine({ state: 'gone' }), true);
}

async function makePhoneCode() {
  stopWatchingPhoneLink();
  phoneCodeStatus('Making the code…');
  try {
    const answer = await answerOf(await api('/phone-setup-code'));
    $('phone-code-image').src = answer.image;
    phoneCodeStatus(`For ${answer.address}. It stops working after ${Math.round(answer.seconds / SECONDS_PER_MINUTE)} minutes or once a phone uses it.`);
    phoneCodeTimer = setTimeout(endPhoneCode, answer.seconds * MILLISECONDS_PER_SECOND);
    phoneLinkWatch = setInterval(() => checkPhoneLink(answer.offer), PHONE_LINK_CHECK_MILLISECONDS);
  } catch (error) {
    phoneCodeStatus(error.message, true);
  }
}

async function showPhoneCode() {
  leaveConnectForm();
  hideWatchSettings();
  hideArtyPage();
  hidePhoneCode();
  hideChromeSites();
  hideStarfireLink();
  hideWakeWords();
  $('panel').classList.add('showing-code');
  $('phone-code').hidden = false;
  await makePhoneCode();
  showLinkedPhones();
}

$('phone-code-close').addEventListener('click', hidePhoneCode);
$('phone-code-new').addEventListener('click', makePhoneCode);
window.arty?.onPhoneCode(whenNotPresenting(showPhoneCode));

function chromeSitesStatus(text, problem = false) {
  const status = $('chrome-sites-status');
  status.textContent = text;
  status.classList.toggle('problem', problem);
}

function hideChromeSites() {
  $('panel').classList.remove('showing-sites');
  $('chrome-sites').hidden = true;
  $('pairing-code').textContent = '';
}

async function answerOf(response) {
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(answer.error || `Arty's local service answered ${response.status}`);
  return answer;
}

async function forgetChromeSite(site) {
  try {
    const { sites } = await answerOf(await api('/browser/sites/forget', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ site }),
    }));
    fillSiteList($('site-list'), sites, forgetChromeSite);
    chromeSitesStatus(`Forgot ${site}.`);
  } catch (error) {
    chromeSitesStatus(`Couldn't forget ${site}: ${error.message}`, true);
  }
}

async function forgetProject(folder) {
  try {
    const { projects } = await answerOf(await api('/projects/allowed/forget', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ folder }),
    }));
    fillSiteList($('project-list'), projects, forgetProject, NO_PROJECTS);
    chromeSitesStatus(`Forgot ${folder}.`);
  } catch (error) {
    chromeSitesStatus(`Couldn't forget ${folder}: ${error.message}`, true);
  }
}

async function connectBrowser(name) {
  try {
    showBrowsers(await answerOf(await api('/browser/found/connect', { method: 'POST' })));
    chromeSitesStatus(`Set up ${name} to connect by itself. If it is open, it connects within half a minute.`);
  } catch (error) {
    chromeSitesStatus(`Couldn't connect ${name}: ${error.message}`, true);
  }
}

function showBrowsers(found) {
  fillBrowserList($('browser-list'), found.browsers || [], connectBrowser);
  const button = $('browsers-automatic');
  button.textContent = automaticButtonLabel(found.automatic === true);
  button.dataset.automatic = found.automatic === true ? 'on' : 'off';
}

async function switchAutomaticBrowsers() {
  const enabled = $('browsers-automatic').dataset.automatic !== 'on';
  try {
    showBrowsers(await answerOf(await api('/browser/found/automatic', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }),
    })));
    chromeSitesStatus(enabled ? 'Browsers with the extension now connect by themselves.' : 'Browsers now need the pairing code.');
  } catch (error) {
    chromeSitesStatus(`Couldn't change that: ${error.message}`, true);
  }
}

async function showChromeSites() {
  leaveConnectForm();
  hideWatchSettings();
  hideArtyPage();
  hidePhoneCode();
  hideStarfireLink();
  hideWakeWords();
  $('panel').classList.add('showing-sites');
  $('chrome-sites').hidden = false;
  chromeSitesStatus('Loading…');
  try {
    const [{ sites }, { code }, found, { projects }] = await Promise.all([answerOf(await api('/browser/sites')), answerOf(await api('/browser/pairing')),
      answerOf(await api('/browser/found')), answerOf(await api('/projects/allowed'))]);
    fillSiteList($('site-list'), sites, forgetChromeSite);
    fillSiteList($('project-list'), projects, forgetProject, NO_PROJECTS);
    showBrowsers(found);
    $('pairing-code').textContent = code;
    chromeSitesStatus('');
  } catch (error) {
    chromeSitesStatus(`Couldn't reach Arty's local service: ${error.message}`, true);
  }
}

$('chrome-sites-close').addEventListener('click', hideChromeSites);
$('browsers-automatic').addEventListener('click', switchAutomaticBrowsers);
window.arty?.onChromeSites(whenNotPresenting(showChromeSites));
$('connect-form').addEventListener('submit', saveConnection);
$('connect-cancel').addEventListener('click', hideConnect);
window.arty?.onConnect(whenNotPresenting(async () => showConnect(await readConnection(), true)));

let wakeWordsVersion = null;

function wakeWordsStatus(text, problem = false) {
  const status = $('wake-words-status');
  status.textContent = text;
  status.classList.toggle('problem', problem);
}

function hideWakeWords() {
  $('panel').classList.remove('showing-wake');
  $('wake-words').hidden = true;
}

function fillWakeWords(state) {
  wakeWordsVersion = state.version ?? null;
  $('wake-words-input').value = wakeWordsText(state.words);
  $('wake-words-save').disabled = false;
}

async function loadWakeWords() {
  const response = await api('/wake/words');
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(wakeWordsProblem(response.status, answer));
  fillWakeWords(answer);
  return answer;
}

function finishedSpeakingStatus(text, problem = false) {
  const status = $('finished-speaking-status');
  status.textContent = text;
  status.classList.toggle('problem', problem);
}

async function syncFinishedSpeaking(options = undefined) {
  const picker = $('finished-speaking');
  picker.disabled = true;
  try {
    const state = await answerOf(await api('/listen/finished-speaking', options));
    picker.value = state.choice;
    picker.dataset.saved = state.choice;
    finishedSpeakingStatus(state.line);
  } catch (error) {
    picker.value = picker.dataset.saved || picker.value;
    finishedSpeakingStatus(`Couldn't reach that setting: ${error.message}`, true);
  }
  picker.disabled = !picker.dataset.saved;
}

function showSpeakingVoice(state) {
  const picker = $('speaking-voice');
  picker.replaceChildren(...state.choices.map((voice) => {
    const option = document.createElement('option');
    option.value = voice;
    option.textContent = VOICE_NAMES[voice] || voice;
    return option;
  }));
  picker.value = state.voice;
  $('speaking-voice-part').hidden = !state.choices.length;
}

async function syncSpeakingVoice(options = undefined) {
  const picker = $('speaking-voice');
  const status = $('speaking-voice-status');
  picker.disabled = true;
  try {
    const state = await answerOf(await api('/speaking-voice', options));
    showSpeakingVoice(state);
    status.textContent = options ? 'Saved. Arty uses it from the next answer on.' : '';
    status.classList.toggle('problem', false);
  } catch (error) {
    if (!options) $('speaking-voice-part').hidden = true;
    status.textContent = `Couldn't reach that setting: ${error.message}`;
    status.classList.toggle('problem', true);
  }
  picker.disabled = false;
}

function saveSpeakingVoice() {
  return syncSpeakingVoice({
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ voice: $('speaking-voice').value }),
  });
}

function saveFinishedSpeaking() {
  return syncFinishedSpeaking({
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ choice: $('finished-speaking').value }),
  });
}

function myVoiceStatus(text, problem = false) {
  const status = $('my-voice-status');
  status.textContent = text;
  status.classList.toggle('problem', problem);
}

function showMyVoice(voice) {
  $('my-voice-only').checked = voice.on;
  $('my-voice-only').disabled = !voice.on && (!voice.available || !voice.taught);
  $('my-voice-teach').disabled = !voice.available;
  $('my-voice-forget').disabled = !voice.kept;
  const missing = voice.available ? '' : ` Its files go in ${voice.folder}.`;
  myVoiceStatus(voice.note ? `${voice.note}${missing}` : `Arty knows your voice. The voice check is ${voice.on ? 'on' : 'off'}.`);
}

async function syncMyVoice(wish = null) {
  try {
    showMyVoice(await answerOf(await api('/listen/my-voice', wish ? {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ wish }),
    } : undefined)));
  } catch (error) {
    if (wish) $('my-voice-only').checked = !$('my-voice-only').checked;
    myVoiceStatus(`Couldn't reach that setting: ${error.message}`, true);
  }
}

function showLesson({ sentence, number, of, note }) {
  $('my-voice-sentence').hidden = false;
  $('my-voice-sentence').textContent = `Read this out loud (${number} of ${of}): ${sentence}`;
  myVoiceStatus(note);
}

async function teachMyVoice() {
  if (current?.kind === 'teach') {
    current.controller.abort();
    return;
  }
  if (current?.engaged || speech.playing) {
    myVoiceStatus('Arty is busy; try again in a moment.', true);
    return;
  }
  $('my-voice-teach').textContent = 'Stop teaching';
  const lesson = run('teach', '/listen/my-voice/teach');
  const stream = current;
  await lesson;
  $('my-voice-teach').textContent = 'Teach my voice';
  $('my-voice-sentence').hidden = true;
  await syncMyVoice();
  myVoiceStatus(stream.lessonNote || 'The voice lesson stopped. Nothing changed.');
}

async function showWakeWords() {
  leaveConnectForm();
  hideWatchSettings();
  hideArtyPage();
  hidePhoneCode();
  hideChromeSites();
  hideStarfireLink();
  $('panel').classList.add('showing-wake');
  $('wake-words').hidden = false;
  $('wake-words-save').disabled = true;
  wakeWordsStatus('Loading…');
  syncFinishedSpeaking();
  syncSpeakingVoice();
  if (current?.kind !== 'teach') syncMyVoice();
  try {
    wakeWordsStatus(wakeWordsSourceLine(await loadWakeWords()));
  } catch (error) {
    wakeWordsStatus(`Couldn't reach Arty's local service: ${error.message}`, true);
  }
}

async function saveWakeWords(event) {
  event.preventDefault();
  const words = parseWakeWords($('wake-words-input').value);
  if (!words.length) {
    wakeWordsStatus('Keep at least one name.', true);
    return;
  }
  $('wake-words-save').disabled = true;
  wakeWordsStatus('Saving…');
  try {
    const response = await api('/wake/words', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ words, version: wakeWordsVersion }),
    });
    const answer = await response.json().catch(() => ({}));
    if (response.ok) {
      fillWakeWords(answer);
      wakeWordsStatus('Saved. Every device that listens for a wake word picks it up within a minute.');
      return;
    }
    const problem = wakeWordsProblem(response.status, answer);
    if (answer.current) fillWakeWords(answer.current);
    wakeWordsStatus(problem, true);
  } catch (error) {
    wakeWordsStatus(`Couldn't save: ${error.message}`, true);
  } finally {
    $('wake-words-save').disabled = false;
  }
}

$('wake-words-form').addEventListener('submit', saveWakeWords);
$('finished-speaking').addEventListener('change', saveFinishedSpeaking);
$('speaking-voice').addEventListener('change', saveSpeakingVoice);
$('my-voice-only').addEventListener('change', () => syncMyVoice($('my-voice-only').checked ? 'on' : 'off'));
$('my-voice-teach').addEventListener('click', teachMyVoice);
$('my-voice-forget').addEventListener('click', () => syncMyVoice('forget'));
$('wake-words-close').addEventListener('click', hideWakeWords);
window.arty?.onWakeWords(whenNotPresenting(showWakeWords));

const WATCH_DAYS = [['mon', 'Mon'], ['tue', 'Tue'], ['wed', 'Wed'], ['thu', 'Thu'], ['fri', 'Fri'], ['sat', 'Sat'], ['sun', 'Sun']];
const DELETE_CONFIRM_MS = 4000;

function watchStatus(text, problem = false, line = 'watch-status') {
  const status = $(line);
  status.textContent = text;
  status.classList.toggle('problem', problem);
}

function hideWatchSettings() {
  $('panel').classList.remove('showing-watch');
  $('watch-settings').hidden = true;
}

async function watchJson(route, method = 'GET', body = undefined) {
  const options = body === undefined ? { method } : { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  const response = await api(route, options).catch(() => { throw new Error(SERVICE_AWAY); });
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(watchSettingsProblem(response.status, answer));
  return answer;
}

function dayBoxes(chosen) {
  $('quiet-days').replaceChildren(...WATCH_DAYS.map(([key, label]) => {
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.value = key;
    box.checked = chosen.includes(key);
    const holder = document.createElement('label');
    holder.append(box, ` ${label} `);
    return holder;
  }));
}

function fillQuietHours(state) {
  const window = state.windows?.[0] || { days: WATCH_DAYS.map(([key]) => key), start: '22:00', end: '07:00' };
  $('quiet-enabled').checked = Boolean(state.enabled);
  $('quiet-zone').value = state.enabled ? state.timezone : Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  $('quiet-start').value = window.start;
  $('quiet-end').value = window.end;
  dayBoxes(window.days);
  $('quiet-urgent').replaceChildren(...state.urgent.map((item) => {
    const line = document.createElement('li');
    line.textContent = item.label;
    return line;
  }));
  $('quiet-held').textContent = state.held ? `${state.held} held right now. They arrive as one summary when quiet hours end.` : 'Nothing is being held right now.';
}

function watcherButton(label, onClick) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'cancel';
  button.textContent = label;
  button.addEventListener('click', onClick);
  return button;
}

function deleteButton(watcher) {
  const label = 'Delete';
  const button = watcherButton(label, async () => {
    if (button.dataset.armed !== 'yes') {
      button.dataset.armed = 'yes';
      button.textContent = 'Tap again to delete';
      setTimeout(() => { button.dataset.armed = 'no'; button.textContent = label; }, DELETE_CONFIRM_MS);
      return;
    }
    await changeWatchers(() => watchJson(`/watchers/${watcher.id}`, 'DELETE'));
  });
  return button;
}

function fillWatchers(listing) {
  $('watch-list').replaceChildren(...listing.watchers.map((watcher) => {
    const row = document.createElement('li');
    const name = document.createElement('strong');
    name.textContent = watcher.name;
    const state = document.createElement('span');
    state.textContent = ` ${watcherStateLine(watcher)} `;
    const toggle = watcherButton(watcher.enabled ? 'Pause' : 'Resume',
      () => changeWatchers(() => watchJson(`/watchers/${watcher.id}`, 'PUT', { enabled: !watcher.enabled })));
    row.append(name, state, toggle, deleteButton(watcher));
    return row;
  }));
  const kinds = $('watch-kind');
  if (!kinds.children.length) {
    kinds.replaceChildren(...Object.entries(listing.kinds).map(([key, kind]) => {
      const option = document.createElement('option');
      option.value = key;
      option.textContent = kind.label;
      return option;
    }));
  }
}

async function changeWatchers(work) {
  try {
    await work();
    fillWatchers(await watchJson('/watchers'));
    watchStatus('Saved.');
  } catch (error) {
    watchStatus(error.message, true);
  }
}

async function showWatchSettings() {
  leaveConnectForm();
  hidePhoneCode();
  hideChromeSites();
  hideStarfireLink();
  hideWakeWords();
  hideArtyPage();
  $('panel').classList.add('showing-watch');
  $('watch-settings').hidden = false;
  watchStatus('Loading…');
  watchStatus('', false, 'quiet-status');
  pictureCards.status().then((words) => { $('picture-status').textContent = words; });
  try {
    fillQuietHours(await watchJson('/quiet-hours'));
    fillWatchers(await watchJson('/watchers'));
    watchStatus('');
  } catch (error) {
    watchStatus(error.message, true);
  }
}

async function saveQuietHours(event) {
  event.preventDefault();
  const days = [...$('quiet-days').querySelectorAll('input')].filter((box) => box.checked).map((box) => box.value);
  const body = quietHoursBody({ enabled: $('quiet-enabled').checked, timezone: $('quiet-zone').value, days,
    start: $('quiet-start').value, end: $('quiet-end').value });
  try {
    await watchJson('/quiet-hours', 'PUT', body);
    fillQuietHours(await watchJson('/quiet-hours'));
    watchStatus('Saved. Quiet hours apply to every app.', false, 'quiet-status');
  } catch (error) {
    watchStatus(error.message, true, 'quiet-status');
  }
}

function emptyWatcherForm() {
  for (const id of ['watch-name', 'watch-target', 'watch-interval', 'watch-threshold']) $(id).value = '';
  $('watch-urgent').checked = false;
}

async function addWatcher(event) {
  event.preventDefault();
  const body = newWatcherBody({ kind: $('watch-kind').value, name: $('watch-name').value, target: $('watch-target').value,
    interval: $('watch-interval').value, threshold: $('watch-threshold').value, urgent: $('watch-urgent').checked });
  let said = '';
  try {
    const added = await watchJson('/watchers', 'POST', body);
    said = `Added “${added.name || body.name || 'the watcher'}”.`;
    emptyWatcherForm();
    fillWatchers(await watchJson('/watchers'));
    watchStatus(said);
  } catch (error) {
    watchStatus(said ? `${said} The list couldn’t be read again: ${error.message}` : error.message, true);
  }
}

$('quiet-form').addEventListener('submit', saveQuietHours);
$('watch-form').addEventListener('submit', addWatcher);
$('watch-close').addEventListener('click', hideWatchSettings);
window.arty?.onWatchSettings(whenNotPresenting(showWatchSettings));

function hideArtyPage() {
  $('panel').classList.remove('showing-arty');
  $('arty-page').hidden = true;
  $('arty-page-body').replaceChildren();
}

function showArtyPage(render) {
  hideTrayPages();
  leaveConnectForm();
  const page = document.createElement('div');
  $('arty-page-body').replaceChildren(page);
  $('panel').classList.add('showing-arty');
  $('arty-page').hidden = false;
  return render(page, new BrainPages());
}

const showOwnPc = () => showArtyPage(renderOwnPc);
const showArtySettings = () => showArtyPage(renderSettingsHome);

$('arty-page-body').addEventListener('keydown', (event) => {
  if (event.defaultPrevented && !isPresentShortcut(event)) event.stopPropagation();
});
$('arty-page-close').addEventListener('click', hideArtyPage);
window.arty?.onOwnPc(whenNotPresenting(showOwnPc));
window.arty?.onArtySettings(whenNotPresenting(showArtySettings));

const THIS_CHAT = 'here';
const liveCamera = new LiveCamera({ api: new BrainPages(), onSaid: (text) => add('arty', text) });
window.arty?.onScreenLocked(() => liveCamera.stop());

async function offerLiveCamera() {
  const view = await liveCamera.view().catch(() => null);
  $('live').hidden = view?.enabled !== true;
  showLiveOffer();
}

function showLiveOffer() {
  const canWatch = listedModels?.find((model) => model.id === pickedModelId)?.can_watch !== false;
  $('live').disabled = !canWatch;
  $('live-note').textContent = canWatch ? '' : MODEL_CANT_SEE;
  $('live-note').hidden = canWatch || $('live').hidden;
  liveCamera.keepToModel(canWatch);
}

const checkInAnswers = new BrainPages();
let ringPlayer = null;
let ringQuietTimer = null;

function quietRing() {
  clearTimeout(ringQuietTimer);
  ringPlayer?.pause();
  ringPlayer = null;
}

function soundRing() {
  quietRing();
  ringPlayer = new Audio(ringSound());
  ringPlayer.loop = true;
  ringPlayer.play()?.catch((error) => console.warn(`the ring made no sound: ${error.message}`));
  ringQuietTimer = setTimeout(quietRing, RING_SOUND_MS);
}

function drawRing(entry) {
  $('check-in-ring').hidden = !entry;
  $('check-in-ring-text').textContent = entry ? entry.title : '';
  if (!entry) {
    quietRing();
    return;
  }
  soundRing();
  if (document.hidden) window.arty?.show();
}

function drawWaitingCheckIns(waiting) {
  $('check-in-bar').hidden = !waiting.length;
  $('check-in-bar').replaceChildren(...checkInRows(waiting, actOnCheckIn, showCheckIns));
}

const checkIns = new CheckInWatch({
  ask: (method, path, body) => checkInAnswers.request(method, path, body),
  drawWaiting: drawWaitingCheckIns,
  drawRing,
  ringsHere: () => readSetting(CHECK_IN_RINGS_STORAGE_KEY, false),
  isPresenting: () => presentation.on,
  isInCall: () => callState.on,
  isBusy: () => Boolean(speech.playing || (current && current.engaged)),
  now: () => Date.now(),
  setTimer: (callback, ms) => setTimeout(callback, ms),
  clearTimer: (timer) => clearTimeout(timer),
});

async function startCheckIn(entry, by) {
  if (callState.on) throw new Error('You are in a call with Arty. Hang up first.');
  if (current && current.engaged) throw new Error('Arty is still answering. Start it when that is done.');
  if (speech.playing) await stopSpeaking();
  await liveCamera.stop();
  const { opening, audio } = await checkInAnswers.request('POST', `/check-ins/${entry.id}/start`, { ...(entry.due ? { due: entry.due } : {}), by });
  hideTrayPages();
  showView(null);
  clearConversation();
  if (by === 'call') beginCall('Arty called');
  if (audio) enqueueSpeech(audio);
  if (current && current.kind === 'wake') current.controller.abort();
  add('arty', opening);
  if (!audio) settle();
  input.focus();
}

async function carryOutCheckIn(entry, step) {
  if (step === 'start' || step === 'start-now') await startCheckIn(entry, 'chat');
  else if (step === 'delete') await checkInAnswers.request('DELETE', `/check-ins/${entry.id}`);
  else await checkInAnswers.request('POST', `/check-ins/${entry.id}/${step}`, step === 'skip' ? { due: entry.due } : {});
}

async function actOnCheckIn(entry, step) {
  try {
    await carryOutCheckIn(entry, step);
  } catch (error) {
    showToast(error.message);
  }
  await checkIns.refresh();
  if (!$('arty-page').hidden && $('arty-page-body').querySelector('.check-ins')) await showCheckIns();
  if (!$('updates').hidden) await showUpdates();
}

async function answerRing() {
  const entry = checkIns.ringing;
  if (!entry) return;
  checkIns.done.add(checkInKey(entry));
  checkIns.stopRinging();
  try {
    await startCheckIn(entry, 'call');
  } catch (error) {
    showToast(error.message);
  }
  await checkIns.refresh();
}

async function renderCheckIns(container) {
  container.classList.add('check-ins');
  const ring = { isOn: readSetting(CHECK_IN_RINGS_STORAGE_KEY, false), onChange: (isOn) => {
    saveSetting(CHECK_IN_RINGS_STORAGE_KEY, isOn);
    checkIns.changed();
  } };
  try {
    const { check_ins: listed = [] } = await checkInAnswers.request('GET', '/check-ins');
    drawCheckIns(container, listed, actOnCheckIn, ring);
  } catch (error) {
    container.replaceChildren(h('h2', {}, 'Check-ins'), h('p', { class: 'error-text', role: 'alert' }, error.message));
  }
}

const showCheckIns = () => showArtyPage(renderCheckIns);

$('check-in-answer').addEventListener('click', answerRing);
$('check-in-decline').addEventListener('click', () => checkIns.endRing('declined').catch((error) => showToast(error.message)));
window.arty?.onCheckIns(whenNotPresenting(showCheckIns));

let pcView = {};

function showPcHolder(view = pcView) {
  pcView = view;
  const line = presentation.on ? '' : holderLine(view);
  const banner = $('pc-holder');
  banner.hidden = !line;
  banner.replaceChildren(...(line ? [h('span', { class: 'update-text' }, line),
    h('button', { type: 'button', class: 'update-open', onclick: showOwnPc }, 'Open')] : []));
}

const holderFeed = new HolderFeed(new BrainPages(), showPcHolder);

function followPcHolder() {
  if (document.hidden) holderFeed.stop();
  else holderFeed.start();
}

async function start() {
  presentation.start();
  replyMode.start();
  $('wake').classList.toggle('on', wakeOn);
  $('read').classList.toggle('on', readOn);
  settle();
  showEmpty();
  const known = await waitForConnection();
  if (known) noteServiceAnswered();
  else add('error', SERVICE_AWAY);
  const staleCallCheck = known ? endCallLeftOpen() : Promise.resolve(false);
  if (known && !known.configured) {
    showConnect(known, false);
    return;
  }
  followPcHolder();
  checkIns.start();
  offerLiveCamera();
  document.addEventListener('visibilitychange', followPcHolder);
  await loadModels();
  for (let attempt = 0; attempt < SERVICE_WAIT_ATTEMPTS && !(await loadHistory()); attempt += 1) {
    await pause(SERVICE_RETRY_MS);
  }
  showEmpty();
  if (await staleCallCheck) addActivity('A call was still open from before the window reloaded, so it was ended', 'Call');
  refreshHealth();
  setInterval(refreshHealth, HEALTH_EVERY_MS);
  listenForWake();
  watchNotifications();
}

let linkCodeTimer = null;

function linkStatus(text, problem = false) {
  const status = $('link-state');
  status.textContent = text;
  status.classList.toggle('problem', problem);
}

function hideStarfireLink() {
  clearTimeout(linkCodeTimer);
  $('panel').classList.remove('showing-link');
  $('starfire-link').hidden = true;
  $('link-code').textContent = '';
}

function groupedCode(code) {
  const half = Math.ceil(code.length / 2);
  return `${code.slice(0, half)} ${code.slice(half)}`;
}

async function refreshLink() {
  const state = await answerOf(await api('/link'));
  $('link-unlink').hidden = !state.linked;
  const automatic = $('link-automatic');
  automatic.textContent = linkAutomaticLabel(state.links_by_itself === true);
  automatic.dataset.automatic = state.links_by_itself === true ? 'on' : 'off';
  linkStatus(linkStateLine(state));
}

async function switchAutomaticLink() {
  const enabled = $('link-automatic').dataset.automatic !== 'on';
  try {
    await answerOf(await api('/link/automatic', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }),
    }));
    await refreshLink();
  } catch (error) {
    linkStatus(`Couldn't change that: ${error.message}`, true);
  }
}

async function showStarfireLink() {
  leaveConnectForm();
  hideWatchSettings();
  hideArtyPage();
  hidePhoneCode();
  hideChromeSites();
  hideWakeWords();
  $('panel').classList.add('showing-link');
  $('starfire-link').hidden = false;
  $('link-code').textContent = '';
  linkStatus('Loading…');
  try {
    await refreshLink();
  } catch (error) {
    linkStatus(`Couldn't reach Arty's local service: ${error.message}`, true);
  }
}

async function makeLinkCode() {
  try {
    const { code, expires_in } = await answerOf(await api('/link/pairing/start', { method: 'POST' }));
    $('link-code').textContent = groupedCode(code);
    clearTimeout(linkCodeTimer);
    linkCodeTimer = setTimeout(() => { $('link-code').textContent = ''; linkStatus('The code ran out. Make a new one.'); }, expires_in * MILLISECONDS_PER_SECOND);
    linkStatus(`Type this into starfire Desktop within ${Math.round(expires_in / SECONDS_PER_MINUTE)} minutes. It works once.`);
  } catch (error) {
    linkStatus(`Couldn't make a code: ${error.message}`, true);
  }
}

async function unlinkStarfire() {
  try {
    await answerOf(await api('/link/unlink', { method: 'POST' }));
    await refreshLink();
  } catch (error) {
    linkStatus(`Couldn't unlink: ${error.message}`, true);
  }
}

$('link-make').addEventListener('click', makeLinkCode);
$('link-automatic').addEventListener('click', switchAutomaticLink);
$('link-unlink').addEventListener('click', unlinkStarfire);
$('link-close').addEventListener('click', hideStarfireLink);
window.arty?.onStarfireLink(whenNotPresenting(showStarfireLink));

let updateShown = null;

function showUpdateNotice(notice) {
  updateShown = notice && typeof notice.version === 'string' ? notice : null;
  $('update-text').textContent = updateShown ? updateShown.text : '';
  $('update-notice').hidden = !updateShown;
}

$('update-open').addEventListener('click', () => window.arty?.openReleasePage());
$('update-dismiss').addEventListener('click', () => {
  if (updateShown) window.arty?.dismissUpdate(updateShown.version);
  showUpdateNotice(null);
});
window.arty?.onUpdateNotice(showUpdateNotice);

start();
