'use strict';

const CHECK_IN_KIND = 'check_in';
const CHECK_IN_RINGS_STORAGE_KEY = 'checkInRings';
const MOST_CHECK_IN_ROWS = 2;
const LOOK_AGAIN_MS = 60000;
const LOOK_AGAIN_FOR_A_RING_MS = 5000;
const TELL_ARTY_MS = 60 * 60 * 1000;
const TELL_ARTY_IN_CALL_MS = 4 * 60 * 1000;
const RING_SOUND_MS = 60000;
const RING_RATE = 8000;
const RING_SECONDS = 3;
const RING_TONE_SECONDS = 1;
const RING_TONES = [440, 480];
const RING_LOUDNESS = 5000;
const WAV_HEADER_BYTES = 44;
const CHECK_IN_WAYS = { message: 'As a message', call: 'As a voice call' };

function writeText(view, at, text) {
  [...text].forEach((letter, place) => view.setUint8(at + place, letter.charCodeAt(0)));
}

function ringSound() {
  const samples = RING_RATE * RING_SECONDS;
  const view = new DataView(new ArrayBuffer(WAV_HEADER_BYTES + samples * 2));
  writeText(view, 0, 'RIFF');
  view.setUint32(4, WAV_HEADER_BYTES - 8 + samples * 2, true);
  writeText(view, 8, 'WAVEfmt ');
  [[16, 16, 4], [20, 1, 2], [22, 1, 2], [24, RING_RATE, 4], [28, RING_RATE * 2, 4], [32, 2, 2], [34, 16, 2], [40, samples * 2, 4]]
    .forEach(([at, value, bytes]) => (bytes === 2 ? view.setUint16(at, value, true) : view.setUint32(at, value, true)));
  writeText(view, 36, 'data');
  for (let place = 0; place < RING_RATE * RING_TONE_SECONDS; place += 1) {
    const wave = RING_TONES.reduce((sum, tone) => sum + Math.sin((2 * Math.PI * tone * place) / RING_RATE), 0);
    view.setInt16(WAV_HEADER_BYTES + place * 2, wave * RING_LOUDNESS, true);
  }
  const bytes = Array.from(new Uint8Array(view.buffer), (byte) => String.fromCharCode(byte));
  return `data:audio/wav;base64,${btoa(bytes.join(''))}`;
}

function checkInKey(entry) {
  return `${entry.id}:${entry.due}`;
}

class CheckInWatch {
  constructor({ ask, drawWaiting, drawRing, ringsHere, isPresenting, isInCall, isBusy, now, setTimer, clearTimer }) {
    Object.assign(this, { ask, drawWaiting, drawRing, ringsHere, isPresenting, isInCall, isBusy, now, setTimer, clearTimer });
    this.waiting = [];
    this.ringing = null;
    this.done = new Set();
    this.turn = 0;
  }

  start() {
    this.tellArty();
    return this.refresh();
  }

  changed() {
    this.settle();
    this.tellArty();
  }

  mayRing() {
    return this.ringsHere() && !this.isPresenting();
  }

  async tellArty() {
    this.clearTimer(this.tellTimer);
    const inCall = this.isInCall();
    this.tellTimer = this.setTimer(() => { this.tellArty(); this.refresh(); }, inCall ? TELL_ARTY_IN_CALL_MS : TELL_ARTY_MS);
    try {
      await this.ask('POST', '/check-ins/app', { calls: this.mayRing(), in_call: inCall });
    } catch (error) {
      console.warn(`Arty wasn't told whether this computer can ring: ${error.message}`);
    }
  }

  async refresh() {
    this.turn += 1;
    const turn = this.turn;
    this.clearTimer(this.lookTimer);
    try {
      const { waiting = [] } = await this.ask('GET', '/check-ins/waiting');
      if (turn !== this.turn) return;
      this.waiting = waiting;
    } catch (error) {
      console.warn(`couldn't see which check-ins wait: ${error.message}`);
      if (turn !== this.turn) return;
    }
    this.settle();
    if (!this.waiting.length) return;
    this.lookTimer = this.setTimer(() => this.refresh(), this.waiting.some((entry) => this.wantsToRing(entry)) ? LOOK_AGAIN_FOR_A_RING_MS : LOOK_AGAIN_MS);
  }

  wantsToRing(entry) {
    return this.mayRing() && entry.phase === 'ready' && entry.way === 'call' && entry.until * 1000 > this.now() && !this.done.has(checkInKey(entry));
  }

  settle() {
    const ringing = this.ringing && this.waiting.find((entry) => checkInKey(entry) === checkInKey(this.ringing));
    if (this.ringing && (!ringing || !this.wantsToRing(ringing) || this.isInCall())) this.stopRinging();
    if (!this.ringing && !this.isInCall() && !this.isBusy()) this.ring(this.waiting.find((entry) => this.wantsToRing(entry)));
    this.drawWaiting(this.isPresenting() ? [] : this.waiting.filter((entry) => entry !== this.ringing));
  }

  ring(entry) {
    if (!entry) return;
    this.ringing = entry;
    this.endTimer = this.setTimer(() => this.endRing('missed'), entry.until * 1000 - this.now());
    this.drawRing(entry);
  }

  stopRinging() {
    this.clearTimer(this.endTimer);
    this.ringing = null;
    this.drawRing(null);
  }

  async endRing(how) {
    const entry = this.ringing;
    if (!entry) return;
    this.done.add(checkInKey(entry));
    this.stopRinging();
    await this.step(entry, how);
  }

  async step(entry, step) {
    try {
      await this.ask('POST', `/check-ins/${entry.id}/${step}`, { due: entry.due });
    } finally {
      await this.refresh();
    }
  }
}

function checkInButtons(entry, act, className) {
  const button = (label, step) => h('button', { type: 'button', class: className, onclick: () => act(entry, step) }, label);
  const more = entry.asks_to_go_on ? [button('Go on', 'go-on'), button('Pause', 'pause'), twoStepButton('Delete', 'Tap again to delete', () => act(entry, 'delete'), className)] : [];
  return h('div', { class: 'check-in-buttons' }, button('Start', 'start'), button('Skip', 'skip'), more);
}

function checkInRows(waiting, act, openPage) {
  if (waiting.length > MOST_CHECK_IN_ROWS) {
    return [h('div', { class: 'check-in-row' }, h('span', { class: 'check-in-text' }, `${waiting.length} check-ins wait for you`),
      h('button', { type: 'button', class: 'check-in-button', onclick: openPage }, 'Open'))];
  }
  return waiting.map((entry) => h('div', { class: 'check-in-row' }, h('span', { class: 'check-in-text' }, entry.title), checkInButtons(entry, act, 'check-in-button')));
}

function checkInTime(checkIn) {
  if (checkIn.paused) return 'Paused';
  return checkIn.next ? `Next: ${formatMoment(fromUnixSeconds(checkIn.next))}` : '';
}

function checkInCard(checkIn, act) {
  const button = (label, step) => h('button', { type: 'button', class: 'button', onclick: () => act(checkIn, step) }, label);
  const own = checkIn.paused ? [button('Resume', 'resume')] : [button('Start now', 'start-now'), button('Pause', 'pause')];
  return h('div', { class: 'card' }, h('h3', {}, checkIn.about || 'How you are'),
    h('p', { class: 'notice' }, [checkIn.when, CHECK_IN_WAYS[checkIn.way], checkInTime(checkIn)].filter(Boolean).join(' · ')),
    checkIn.once_a_week_for_now ? h('p', { class: 'notice' }, 'Once a week for now, because you missed the last three.') : null,
    checkIn.waiting ? h('p', { class: 'notice' }, checkIn.waiting.title) : null,
    h('div', { class: 'row' }, checkIn.waiting ? checkInButtons(checkIn.waiting, act, 'button') : own));
}

function ringSwitch(isOn, onChange) {
  const box = h('input', { type: 'checkbox' });
  box.checked = isOn;
  box.addEventListener('change', () => onChange(box.checked));
  return h('div', { class: 'form' }, h('label', { class: 'toggle' }, h('span', {}, 'Let Arty ring on this computer'), box),
    h('p', { class: 'notice' }, 'Only for a check-in you asked for as a voice call. It never rings while you present or are in a call with Arty.'));
}

function drawCheckIns(container, checkIns, act, ring) {
  container.replaceChildren(h('h2', {}, 'Check-ins'),
    h('p', { class: 'notice' }, 'Chats that Arty starts at a time you picked, with one question. Make, move or delete one in the chat.'), ringSwitch(ring.isOn, ring.onChange),
    ...(checkIns.length ? checkIns.map((checkIn) => checkInCard(checkIn, act))
      : [h('p', { class: 'notice' }, 'You have none yet. Say this in the chat: “check in with me every evening at 8 and ask how my day was”.')]));
}
