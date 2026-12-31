'use strict';

const LABELS = { debian: 'Debian', windows: 'Windows' };
const $ = id => document.getElementById(id);

function detectSystem() {
  const platform = (navigator.userAgentData && navigator.userAgentData.platform) || navigator.userAgent;
  return /win/i.test(platform) ? 'windows' : 'debian';
}

function chooseSystem(system) {
  const other = system === 'windows' ? 'debian' : 'windows';
  $('system').value = system;
  $('downloadBtn').textContent = `Download for ${LABELS[system]}`;
  $('otherLink').textContent = `Download for ${LABELS[other]} instead`;
  $('otherLink').onclick = event => { event.preventDefault(); chooseSystem(other); };
  $(`${system}Steps`).open = true;
  $(`${other}Steps`).open = false;
}

function timeAgo(seconds) {
  if (!seconds) return 'never connected';
  const minutes = Math.round((Date.now() / 1000 - seconds) / 60);
  if (minutes < 2) return 'online now';
  if (minutes < 60) return `seen ${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  return hours < 48 ? `seen ${hours} h ago` : `seen ${Math.round(hours / 24)} days ago`;
}

async function revokeDevice(device) {
  if (!window.confirm(`Remove ${device.name}? It stops working straight away.`)) return;
  const response = await fetch(`/devices/${encodeURIComponent(device.id)}/revoke`, { method: 'POST' });
  if (!response.ok) window.alert(`Couldn't remove it: ${await response.text()}`);
  loadStatus();
}

function renderDevices(devices) {
  const list = $('devices');
  list.replaceChildren();
  for (const device of devices) {
    const item = document.createElement('li');
    const label = document.createElement('span');
    const dot = document.createElement('span');
    const seen = timeAgo(device.last_seen);
    dot.className = 'dot' + (seen === 'online now' ? ' on' : '');
    label.append(dot, `${device.name} · ${device.system} · ${seen}`);
    item.append(label);
    if (device.role === 'pc') {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = 'Remove';
      button.onclick = () => revokeDevice(device);
      item.append(button);
    }
    list.append(item);
  }
}

async function loadStatus() {
  const response = await fetch('/api/status');
  if (response.status === 401 || response.redirected) { window.location.href = '/login'; return; }
  if (!response.ok) throw new Error(`hub said ${response.status}`);
  const status = await response.json();
  const mic = status.mic_error ? `mic problem: ${status.mic_error}` :
    `mic in use by ${status.mic_listeners} listener(s)`;
  $('status').textContent = `${mic} · ${status.speaker_listeners} device(s) playing Arty's voice`;
  renderDevices(status.devices);
  showWake(status.wake_enabled);
  showVoiceCheck(status.voice_check);
  showLiveVoice(status.live_voice);
}

const VOICE_CHECK_IS_ON = 'On: Arty follows only that voice. A voice program from another maker can still allow a risky step with a spoken yes. '
  + 'To stop that, set only_named_apps_approve to true under approval in brain.json on Arty\'s server. '
  + 'Then a yes from a program that doesn\'t say its name, such as a browser chat or a Wyoming speaker, no longer counts either.';
const OLDER_HUB = {
  available: false, on: false, teaching: false, kept: false, taught: 0, note: 'The voice hub is older than this page: update and restart it.',
};

function showVoiceCheck(voice = OLDER_HUB) {
  const known = voice.taught ? `Arty knows your voice since ${new Date(voice.taught * 1000).toLocaleDateString()}.` : 'Arty hasn\'t learned your voice yet.';
  $('voiceToggle').checked = voice.on;
  $('voiceToggle').disabled = !voice.on && !voice.taught;
  $('voiceTeach').textContent = voice.teaching ? 'Stop teaching' : 'Teach my voice';
  $('voiceTeach').dataset.wish = voice.teaching ? 'stop_teaching' : 'teach';
  $('voiceTeach').disabled = !voice.available;
  $('voiceForget').disabled = !voice.kept;
  $('voiceNote').textContent = voice.note || `${known} ${voice.on ? VOICE_CHECK_IS_ON : 'Off: Arty follows every voice.'}`;
}

async function wishForVoiceCheck(wish) {
  try {
    const response = await fetch('/api/voice-check', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ wish }),
    });
    if (!response.ok) throw new Error(await response.text());
    setTimeout(() => loadStatus().catch(() => {}), 1000);
  } catch (error) {
    $('voiceNote').textContent = `Couldn't do that: ${error.message}`;
  }
}

function showLiveVoice(live = { available: false, ready: false, on: false }) {
  $('liveCard').hidden &&= !live.available && !live.on;
  $('liveToggle').checked = live.on;
  $('liveToggle').disabled = false;
  if (!live.on) $('liveNote').textContent = 'Off: Arty answers with the normal voice.';
  else if (!live.available) $('liveNote').textContent = `On, but not used now: ${live.note || "The live voice isn't there."} Arty answers with the normal voice.`;
  else if (!live.ready) $('liveNote').textContent = 'Getting ready. Until then Arty answers with the normal voice.';
  else $('liveNote').textContent = 'On: after "Hey Arty" you can both talk at once. What it says is only talk. Say "stop" to end it.';
}

async function setLiveVoice(enabled) {
  $('liveToggle').disabled = true;
  try {
    const response = await fetch('/api/live-voice', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }),
    });
    if (!response.ok) throw new Error(await response.text());
    showLiveVoice((await response.json()).live_voice);
  } catch (error) {
    $('liveNote').textContent = `Couldn't switch it: ${error.message}`;
    $('liveToggle').checked = !enabled;
    $('liveToggle').disabled = false;
  }
}

function showWake(enabled) {
  $('wakeToggle').checked = enabled;
  $('wakeToggle').disabled = false;
  $('wakeNote').textContent = enabled ? 'On: Arty answers to "Hey Arty".' : 'Off: Arty ignores "Hey Arty" until you say "Arty on".';
}

async function setWake(enabled) {
  $('wakeToggle').disabled = true;
  try {
    const response = await fetch('/api/wake', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ enabled }),
    });
    if (!response.ok) throw new Error(await response.text());
    showWake((await response.json()).wake_enabled);
  } catch (error) {
    $('wakeNote').textContent = `Couldn't switch it: ${error.message}`;
    $('wakeToggle').checked = !enabled;
    $('wakeToggle').disabled = false;
  }
}

$('wakeToggle').addEventListener('change', event => setWake(event.target.checked));
$('voiceToggle').addEventListener('change', event => wishForVoiceCheck(event.target.checked ? 'on' : 'off'));
$('liveToggle').addEventListener('change', event => setLiveVoice(event.target.checked));
$('voiceTeach').addEventListener('click', event => wishForVoiceCheck(event.target.dataset.wish));
$('voiceForget').addEventListener('click', () => {
  if (window.confirm('Forget your voice? Arty then follows every voice again.')) wishForVoiceCheck('forget');
});
const detected = detectSystem();
$('detected').textContent = LABELS[detected];
chooseSystem(detected);
$('downloadForm').addEventListener('submit', () => {
  $('downloadBtn').disabled = true;
  setTimeout(() => { $('downloadBtn').disabled = false; loadStatus(); }, 2500);
});
loadStatus().catch(error => { $('status').textContent = `Couldn't load the status: ${error.message}`; });
setInterval(() => loadStatus().catch(() => {}), 15000);
