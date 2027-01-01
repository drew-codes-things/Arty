import { ANSWERED_VIA } from "./api.js";
import { h, showToast } from "./dom.js";

const ROOT = "/v1/live-camera";
const HAS_TWO_SIDES = ANSWERED_VIA === "iphone";
const FRONT = "user";
const BACK = "environment";
const TICK_MS = 1000;
const ALIVE_EVERY_MS = 5000;
const FRAME_EVERY_MS = 4500;
const SILENT_MS = 15000;
const ANSWER_TIMEOUT_MS = 10000;
const MOST_SIDE = 768;
const JPEG_QUALITY = 0.7;
const JPEG_TYPE = "image/jpeg";
const SMALL_WIDTH = 32;
const SMALL_HEIGHT = 24;
const PIXEL_PARTS = 4;
const PIXEL_CHANGE = 20;
const CHANGED_SHARE = 0.06;
const MS_PER_SECOND = 1000;
const SECONDS_PER_MINUTE = 60;
const ON_CLASS = "live-on";
const SIGN_HEIGHT = "--live-sign";
export const TITLE = "Let Arty watch through this iPhone's camera?";
const STARTED_NO = "Not now";
const STARTED_YES = "Yes, start watching";
const NO_CAMERA = "Arty can't use the camera here. Allow camera access for Arty in Settings.";
const OVER_BY_ITSELF = "The live camera ended by itself. Press Live to start it again.";
const LOST = "The live camera ended because Arty couldn't be reached.";
const TAKEN_AWAY = "The live camera ended because something else took the camera.";
export const MODEL_CANT_SEE = "This model can't see, so the live camera doesn't work with it.";
const CANT_LOOK = "The AI model on Arty's server can't look at pictures, so the live camera can't start.";

export function questionLines(view) {
  return [
    "Arty gets a small picture every few seconds when something changes, and answers with it in mind. It hears nothing through this.",
    view.goes_online
      ? "Only the AI model on your own server sees the pictures. An online model you allowed for the camera gets a short description, never a picture."
      : "Only the AI model on your own server sees the pictures.",
    "The pictures are not saved. Arty notes only that you used this, when and for how long.",
    `A red sign with a Stop button stays at the top the whole time. It ends when you press Stop, ${HAS_TWO_SIDES ? "start" : "end"} a call, leave this chat or leave Arty, and by itself after ${view.minutes} minutes.`,
    "If other people are in view, ask them first.",
  ];
}

export function timeLeft(seconds) {
  const whole = Math.max(0, Math.ceil(seconds));
  return `${Math.floor(whole / SECONDS_PER_MINUTE)}:${String(whole % SECONDS_PER_MINUTE).padStart(2, "0")}`;
}

export function hasChangedEnough(before, now) {
  if (!before || before.length !== now.length) return true;
  const changed = now.reduce((count, value, index) => count + (Math.abs(value - before[index]) > PIXEL_CHANGE), 0);
  return changed / now.length >= CHANGED_SHARE;
}

export function greysOf({ data }) {
  return Array.from({ length: data.length / PIXEL_PARTS }, (_, index) => {
    const at = index * PIXEL_PARTS;
    return Math.round((data[at] + data[at + 1] + data[at + 2]) / 3);
  });
}

export function smallSize(width, height) {
  const scale = Math.min(1, MOST_SIDE / Math.max(width, height));
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

export class LiveCamera {
  constructor({ api, onSaid, now = () => Date.now(), devices = globalThis.navigator?.mediaDevices }) {
    Object.assign(this, { api, onSaid, now, devices });
    this.run = null;
    this.asking = null;
    this.wanted = null;
    this.whenHidden = () => { if (document.visibilityState === "hidden") this.stop(); };
    this.whenGone = () => this.stop();
    this.whenResized = () => this.makeRoom();
  }

  isOn() {
    return this.run !== null;
  }

  async view() {
    return this.api.request("GET", ROOT);
  }

  async ask(chat) {
    if (this.isOn() || this.asking) return;
    const wanted = { chat };
    this.wanted = wanted;
    const view = await this.view();
    if (this.wanted !== wanted || this.isOn() || this.asking) return;
    if (!view.can_look) throw new Error(CANT_LOOK);
    if (await this.isAgreed(view)) await this.start(chat);
  }

  isAgreed(view) {
    return new Promise((resolve) => {
      const answered = (isYes) => {
        document.removeEventListener("keydown", byKey);
        this.asking?.remove();
        this.asking = null;
        resolve(isYes);
      };
      const byKey = (event) => { if (event.key === "Escape") answered(false); };
      const no = h("button", { type: "button", class: "button", onclick: () => answered(false) }, STARTED_NO);
      const yes = h("button", { type: "button", class: "button primary", onclick: () => answered(true) }, STARTED_YES);
      const box = h("div", { class: "live-question-box" }, h("h2", { id: "live-question-title" }, TITLE),
        questionLines(view).map((line) => h("p", {}, line)), h("div", { class: "live-question-buttons" }, no, yes));
      box.addEventListener("keydown", (event) => {
        if (event.key !== "Tab") return;
        event.preventDefault();
        (document.activeElement === no ? yes : no).focus();
      });
      this.asking = h("div", { class: "live-question", role: "dialog", "aria-modal": "true", "aria-labelledby": "live-question-title" }, box);
      this.dismiss = () => answered(false);
      document.addEventListener("keydown", byKey);
      document.body.append(this.asking);
      no.focus();
    });
  }

  async start(chat) {
    const run = { chat, session: "", side: HAS_TWO_SIDES ? BACK : "", stream: null, seen: null, sentAt: 0, heardAt: this.now(), endsAt: 0, isSending: false };
    this.run = run;
    this.listen();
    this.showSign(run);
    try {
      if (!await this.openCamera(run)) return;
      const begun = await this.api.request("POST", ROOT, { agreed: true, chat_id: chat, via: ANSWERED_VIA }, ANSWER_TIMEOUT_MS);
      run.session = begun.session;
      if (this.run !== run) {
        this.tellStopped(run);
        return;
      }
      run.endsAt = this.now() + begun.seconds_left * MS_PER_SECOND;
      run.heardAt = this.now();
      this.api.live = { chat, session: run.session };
      run.timer = setInterval(() => this.tick(run), TICK_MS);
      this.showTime(run);
    } catch (error) {
      if (this.run === run) this.stop(error.message);
    }
  }

  async openCamera(run) {
    const wanted = run.side ? { facingMode: run.side } : run.device ? { deviceId: { exact: run.device } } : {};
    let stream;
    try {
      stream = await this.devices.getUserMedia({ video: { ...wanted, width: { ideal: MOST_SIDE } }, audio: false });
    } catch (error) {
      throw new Error(`${NO_CAMERA} (${error.name})`);
    }
    if (this.run !== run) {
      stream.getTracks().forEach((track) => track.stop());
      return false;
    }
    run.stream = stream;
    for (const track of stream.getTracks()) {
      for (const change of ["ended", "mute"]) track.addEventListener(change, () => { if (run.stream === stream && this.run === run) this.stop(TAKEN_AWAY); });
    }
    this.video.srcObject = stream;
    this.video.play()?.catch?.(() => {});
    await this.showSwitch(run);
    return this.run === run;
  }

  closeCamera(run) {
    const { stream } = run;
    run.stream = null;
    stream?.getTracks().forEach((track) => track.stop());
    if (this.video) this.video.srcObject = null;
  }

  async cameras() {
    return (await this.devices.enumerateDevices()).filter((device) => device.kind === "videoinput");
  }

  async showSwitch(run) {
    const count = (await this.cameras().catch(() => [])).length;
    if (this.run === run) this.switchButton.hidden = count < 2;
  }

  async switchCamera() {
    const { run } = this;
    if (!run?.stream || run.isSwitching) return;
    run.isSwitching = true;
    try {
      const used = run.stream.getVideoTracks()[0]?.getSettings?.().deviceId;
      this.closeCamera(run);
      run.seen = null;
      if (run.side) run.side = run.side === BACK ? FRONT : BACK;
      else {
        const all = await this.cameras();
        if (this.run !== run) return;
        run.device = all[(all.findIndex((device) => device.deviceId === used) + 1) % all.length]?.deviceId;
      }
      await this.openCamera(run);
    } catch (error) {
      if (this.run === run) this.stop(error.message);
    } finally {
      run.isSwitching = false;
    }
  }

  listen() {
    document.addEventListener("visibilitychange", this.whenHidden);
    globalThis.addEventListener?.("pagehide", this.whenGone);
    globalThis.addEventListener?.("resize", this.whenResized);
  }

  stopListening() {
    document.removeEventListener("visibilitychange", this.whenHidden);
    globalThis.removeEventListener?.("pagehide", this.whenGone);
    globalThis.removeEventListener?.("resize", this.whenResized);
  }

  showSign(run) {
    this.time = h("span", { class: "live-time" }, "Starting");
    this.video = h("video", { class: "live-preview", playsinline: true, muted: true, autoplay: true, "aria-label": "What the camera sees" });
    this.video.muted = true;
    this.switchButton = h("button", { type: "button", class: "live-switch", "aria-label": "Use the other camera", hidden: true, onclick: () => this.switchCamera() });
    this.switchButton.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 9a8 8 0 0 1 14-3l2 2M20 4v4h-4M20 15a8 8 0 0 1-14 3l-2-2M4 20v-4h4"/></svg>';
    const stop = h("button", { type: "button", class: "live-stop", onclick: () => this.stop() }, "Stop");
    this.sign = h("div", { class: "live-sign", role: "region", "aria-label": "Live camera" }, this.video,
      h("p", { class: "live-words" }, h("strong", { role: "status" }, "Arty is watching"), this.time), this.switchButton, stop);
    document.body.append(this.sign);
    document.body.classList.add(ON_CLASS);
    this.makeRoom();
    run.canvas = document.createElement("canvas");
  }

  makeRoom() {
    if (this.sign) document.body.style.setProperty(SIGN_HEIGHT, `${this.sign.offsetHeight}px`);
  }

  showTime(run) {
    this.time.textContent = `${timeLeft((run.endsAt - this.now()) / MS_PER_SECOND)} left`;
  }

  tick(run) {
    if (this.run !== run) return;
    const now = this.now();
    if (now >= run.endsAt) {
      this.stop(OVER_BY_ITSELF);
      return;
    }
    if (now - run.heardAt >= SILENT_MS) {
      this.stop(LOST);
      return;
    }
    this.showTime(run);
    if (run.isSending) return;
    const greys = now - run.sentAt >= FRAME_EVERY_MS ? this.greys(run) : null;
    if (greys && hasChangedEnough(run.seen, greys)) this.sendFrame(run, greys);
    else if (now - run.sentAt >= ALIVE_EVERY_MS) this.send(run, "/alive", {});
  }

  drawn(run, width, height) {
    Object.assign(run.canvas, { width, height });
    const context = run.canvas.getContext("2d", { willReadFrequently: true });
    context.drawImage(this.video, 0, 0, width, height);
    return context;
  }

  greys(run) {
    if (!run.stream || !this.video.videoWidth) return null;
    return greysOf(this.drawn(run, SMALL_WIDTH, SMALL_HEIGHT).getImageData(0, 0, SMALL_WIDTH, SMALL_HEIGHT));
  }

  async sendFrame(run, greys) {
    const { width, height } = smallSize(this.video.videoWidth, this.video.videoHeight);
    this.drawn(run, width, height);
    const picture = run.canvas.toDataURL(JPEG_TYPE, JPEG_QUALITY).split(",")[1];
    const answer = await this.send(run, "/frame", { picture });
    if (answer?.taken) run.seen = greys;
  }

  async send(run, step, more) {
    run.isSending = true;
    run.sentAt = this.now();
    try {
      const answer = await this.api.request("POST", ROOT + step, { session: run.session, chat_id: run.chat, via: ANSWERED_VIA, ...more }, ANSWER_TIMEOUT_MS);
      if (this.run !== run) return null;
      run.heardAt = this.now();
      run.endsAt = Math.min(run.endsAt, this.now() + answer.seconds_left * MS_PER_SECOND);
      if (answer.send_again) run.seen = null;
      if (answer.said) this.onSaid(answer.said, run.chat);
      return answer;
    } catch (error) {
      if (this.run === run && error.status > 0) this.stop(error.message);
      return null;
    } finally {
      run.isSending = false;
    }
  }

  keepTo(chat) {
    if (this.wanted?.chat !== chat) this.wanted = null;
    if (this.isOn() && this.run.chat !== chat) this.stop();
    if (this.asking) this.dismiss();
  }

  keepToModel(canWatch) {
    if (!canWatch) this.stop(MODEL_CANT_SEE);
  }

  async tellStopped(run) {
    if (run.session) await this.api.request("POST", `${ROOT}/stop`, { session: run.session, chat_id: run.chat, via: ANSWERED_VIA }, ANSWER_TIMEOUT_MS).catch(() => {});
  }

  async stop(why = "") {
    const { run } = this;
    this.wanted = null;
    if (this.asking) this.dismiss();
    if (!run) return;
    this.run = null;
    this.closeCamera(run);
    clearInterval(run.timer);
    this.api.live = null;
    this.stopListening();
    this.sign.remove();
    this.sign = null;
    document.body.classList.remove(ON_CLASS);
    if (why) showToast(why);
    await this.tellStopped(run);
  }
}
