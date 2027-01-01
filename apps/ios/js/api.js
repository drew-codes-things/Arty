export const MAX_UPLOAD_BYTES = 95 * 1024 * 1024;
const ARTY_FILE_PATH = /\/arty-files\/[A-Za-z0-9_-]+\/[A-Za-z0-9_-]+\/[^/?#]+$/;
export const CLIENT_NAME = "ios";
export const PICTURES_FEATURE = "pictures";
export const ANSWERED_VIA = "iphone";
export const POLL_MS = 1500;
export const SPOKEN_POLL_MS = 1000;
export const GIVE_UP_MS = 20 * 60 * 1000;
const SPOKEN_TURN = { arty_spoken: true, arty_quick_first: true, arty_busy_voice: true };
const ANSWER_KEPT_MS = 60 * 60 * 1000;

const REQUEST_TIMEOUT_MS = 45000;
const HELD_TIMEOUT_MS = 3000;
const UPLOAD_TIMEOUT_MS = 300000;
const SPEECH_TIMEOUT_MS = 10000;
const ANNOUNCEMENT_GRACE_SECONDS = 15;
const MAX_ANNOUNCEMENT_WAIT_SECONDS = 55;
const MAX_REMOTE_WAIT_SECONDS = 20;
const SESSION_ID = /^[0-9a-f]{16}$/;
const BYTES_PER_MEGABYTE = 1024 * 1024;
const MS_PER_SECOND = 1000;
const NOT_FOUND = 404;
const BAD_REQUEST = 400;
const CONFLICT = 409;
const MEMORY_VERSION_ID = /^\d{1,9}$/;
const FORBIDDEN = 403;
const GONE = 410;
const NETWORK_FAILURE = 0;
export const LOST_WHILE_WAITING = "Can't reach Arty just now. It carries on, and the answer shows here once the connection is back.";
const NOT_SENT_TO_THIS_SERVER = -1;
const TOO_MANY_REQUESTS = 429;
const SERVER_ERROR = 500;
const CLOUDFLARE_ORIGIN_ERRORS = [520, 521, 522, 523, 524, 525, 526, 527, 528, 529, 530];
const TUNNEL_BLIPS = new Set([NETWORK_FAILURE, TOO_MANY_REQUESTS, SERVER_ERROR, 502, 503, 504, ...CLOUDFLARE_ORIGIN_ERRORS]);
const REFUSED_BY_CLOUDFLARE = 403;

export const RESTARTED_MESSAGE = "Arty restarted before answering. Tap retry to ask again.";
export const TRACE_GONE_MESSAGE = "Arty no longer has the timing for this reply: it keeps it for an hour.";
const CHAT_ID_HEADER = "X-Arty-Chat-Id";
export const EXPIRED_MESSAGE = "That answer took too long and Arty cleared it. Tap retry to ask again.";
export const GAVE_UP_MESSAGE = "No answer after 20 minutes. Tap retry to ask again.";

export class ArtyError extends Error {
  constructor(status, message) {
    super(message);
    this.name = "ArtyError";
    this.status = status;
  }
}

function memoryVersionId(id) {
  const text = String(id ?? "");
  if (!MEMORY_VERSION_ID.test(text)) throw new ArtyError(-1, "That isn't a memory version.");
  return text;
}

export function artyFilePath(link) {
  const found = String(link ?? "").split(/[?#]/)[0].match(ARTY_FILE_PATH);
  return found ? found[0] : null;
}

export function sentTime(message) {
  return Number.isFinite(message.sent) && message.sent > 0 ? { time: Math.floor(message.sent / MS_PER_SECOND) } : {};
}

const TYPED_NOTE_TAG = /<(\s*\/?\s*(?:context|screen)\b[^<>]*)>/gi;

export function withTypedTagsEscaped(text) {
  return String(text ?? "").replace(TYPED_NOTE_TAG, "\u2039$1\u203A");
}

export function messageContent(message) {
  const content = message.role === "user" ? withTypedTagsEscaped(message.content) : message.content;
  const attachments = message.attachments ?? [];
  if (attachments.length === 0) return content;
  const parts = content.trim() ? [{ type: "text", text: content }] : [];
  for (const file of attachments) parts.push({ type: "file", file: { file_id: file.fileId, filename: file.name } });
  return parts;
}

export function errorMessage(status, text) {
  const fromBrain = brainErrorText(text);
  if (fromBrain) return fromBrain;
  if (status === 401 || status === 403) return "Access refused. The app's keys may have been changed.";
  if (status >= 502 && status <= 530) return "Arty's server isn't answering. The machine running its brain may be off.";
  return `Request failed (HTTP ${status}).`;
}

function parsedAnswer(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

function brainErrorText(text) {
  try {
    const parsed = JSON.parse(text);
    const message = parsed?.error?.message || parsed?.message;
    return typeof message === "string" && message.trim() ? message : null;
  } catch {
    return null;
  }
}

function realSleep(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}

export async function approvePage({ base = "", fetchImpl = (...args) => globalThis.fetch(...args) } = {}) {
  try {
    const response = await fetchImpl(`${base.replace(/\/+$/, "")}/v1/device/approver`, {
      method: "GET", headers: { Accept: "application/json" }, redirect: "manual", cache: "no-store",
    });
    if (response.status !== 200) return "";
    const answer = await response.json();
    return typeof answer?.approve_page === "string" ? answer.approve_page : "";
  } catch (error) {
    console.warn("Arty couldn't say where to approve this computer:", error?.message);
    return "";
  }
}

export class ArtyApi {
  constructor(settings, { base = "", fetchImpl = (...args) => globalThis.fetch(...args) } = {}) {
    this.settings = settings;
    this.base = base.replace(/\/+$/, "");
    this.fetchImpl = fetchImpl;
  }

  authHeaders() {
    if (this.settings.native && !this.settings.apiKey) return {};
    const headers = { Authorization: `Bearer ${this.settings.apiKey}` };
    if (this.settings.accessId) {
      headers["CF-Access-Client-Id"] = this.settings.accessId;
      headers["CF-Access-Client-Secret"] = this.settings.accessSecret;
    }
    return headers;
  }

  async exchange(method, path, { json, body, headers = {}, timeoutMs = REQUEST_TIMEOUT_MS, stopped = null } = {}) {
    const controller = new AbortController();
    stopped?.addEventListener("abort", () => controller.abort());
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    const sent = { ...this.authHeaders(), Accept: "application/json", ...headers };
    let payload = body;
    if (json !== undefined) {
      sent["Content-Type"] = "application/json";
      payload = JSON.stringify(json);
    }
    let response;
    try {
      response = await this.fetchImpl(this.base + path, {
        method, headers: sent, body: payload, signal: controller.signal, redirect: "manual", cache: "no-store",
      });
    } catch (error) {
      if (error?.refused) throw Object.assign(new ArtyError(NOT_SENT_TO_THIS_SERVER, error.message), { isAway: true, ...(error.neverSent ? { neverSent: true } : {}) });
      throw Object.assign(new ArtyError(NETWORK_FAILURE, `Can't reach Arty (${error?.message || "no connection"}). Check your connection.`),
        { timedOut: controller.signal.aborted, ...(error?.neverSent ? { neverSent: true } : {}) });
    } finally {
      clearTimeout(timer);
    }
    if (response.type === "opaqueredirect" || (response.status >= 300 && response.status < 400)) {
      throw Object.assign(new ArtyError(REFUSED_BY_CLOUDFLARE, "Cloudflare refused the access id or secret. Check them in Connection."), { cloudflare: true });
    }
    if (response.status >= 400) {
      const text = await response.text().catch(() => "");
      throw Object.assign(new ArtyError(response.status, errorMessage(response.status, text)), { answer: parsedAnswer(text) });
    }
    return response;
  }

  async request(method, path, json, timeoutMs) {
    const response = await this.exchange(method, path, { json, timeoutMs });
    const text = await response.text();
    if (!text.trim()) return {};
    try {
      return JSON.parse(text);
    } catch {
      throw new ArtyError(-1, "Arty sent a reply this app doesn't understand.");
    }
  }

  async models() {
    const reply = await this.request("GET", "/v1/models?remote=1");
    const listed = reply.auto ? [reply.auto, ...(reply.data ?? [])] : (reply.data ?? []);
    return listed.map((model) => ({
      id: model.id, name: model.name || model.id, model: model.model || "", description: model.description || "",
      available: model.available !== false, label: model.label || "", private: model.private === true,
      canWatch: model.can_watch !== false,
      canThink: typeof model.can_think === "boolean" ? model.can_think : null,
      tierWords: typeof model.tier_words === "string" ? model.tier_words : "",
      tierLabel: typeof model.tier_label === "string" ? model.tier_label : "",
    }));
  }

  async pendingDevice(code) {
    return this.request("GET", `/v1/device/pending?code=${encodeURIComponent(code)}`);
  }

  async answerDevice(code, approve) {
    return this.request("POST", "/v1/device/approve", { user_code: code, approve: Boolean(approve) });
  }

  async devices() {
    const answer = await this.request("GET", "/v1/devices");
    return answer.devices ?? [];
  }

  async revokeDevice(id) {
    return this.request("DELETE", `/v1/devices/${encodeURIComponent(id)}`);
  }

  async wakeWords() {
    return this.request("GET", "/v1/wake-words");
  }

  async saveWakeWords(words, version) {
    return this.request("PUT", "/v1/wake-words", { words, version });
  }

  async speakingVoice() {
    return this.request("GET", "/v1/speaking-voice");
  }

  async saveSpeakingVoice(voice) {
    return this.request("PUT", "/v1/speaking-voice", { voice });
  }

  async speech(text, answer, stopped) {
    const response = await this.exchange("POST", "/v1/speech", { json: { text, answer }, headers: { Accept: "audio/wav" }, timeoutMs: SPEECH_TIMEOUT_MS, stopped });
    return response.blob();
  }

  async quietHours() {
    return this.request("GET", "/v1/quiet-hours");
  }

  async saveQuietHours(settings) {
    return this.request("PUT", "/v1/quiet-hours", settings);
  }

  withKey(apiKey) {
    return new ArtyApi({ ...this.settings, apiKey }, { base: this.base, fetchImpl: this.fetchImpl });
  }

  async settingsOverview() {
    return this.request("GET", "/v1/settings");
  }

  async settingsGroup(group) {
    return this.request("GET", `/v1/settings/${encodeURIComponent(group)}`);
  }

  async saveSettings(group, change) {
    return this.request("PUT", `/v1/settings/${encodeURIComponent(group)}`, { ...change, via: ANSWERED_VIA });
  }

  async testConnection(id, provider, agreed) {
    return this.request("POST", "/v1/settings/connections/test", { id, provider, ...(agreed ? { agreed } : {}) });
  }

  async onlineModels() {
    return this.request("GET", "/v1/online-models");
  }

  async trustOnlineModel(provider, change) {
    return this.request("PUT", `/v1/online-models/${encodeURIComponent(provider)}/trust`, change);
  }

  async startCheckUp(model) {
    return this.request("POST", "/v1/models/check-up", { model });
  }

  async extraRuntimes(model) {
    return this.request("GET", `/v1/engine/extra-runtimes${model ? `?model=${encodeURIComponent(model)}` : ""}`);
  }

  async changeExtraRuntimes(change) {
    return this.request("POST", "/v1/engine/extra-runtimes", change);
  }

  async engineModels() {
    return this.request("GET", "/v1/engine/models");
  }

  async modelDownload() {
    return this.request("GET", "/v1/engine/models/download");
  }

  async changeEngineModels(change) {
    return this.request("POST", "/v1/engine/models", change);
  }

  async settingsVersions() {
    return (await this.request("GET", "/v1/settings/versions")).versions ?? [];
  }

  async checkSettingsUndo(id, keys) {
    return this.request("POST", `/v1/settings/versions/${encodeURIComponent(id)}/check`, { keys });
  }

  async undoSettings(id, change) {
    return this.request("POST", `/v1/settings/versions/${encodeURIComponent(id)}/undo`, { ...change, via: ANSWERED_VIA });
  }

  async personaImports() {
    return this.request("GET", "/v1/persona");
  }

  async exportPersona(memory) {
    return this.request("POST", "/v1/persona/export", { memory });
  }

  async previewPersona(file, memory) {
    return this.request("POST", "/v1/persona/preview", { file, memory });
  }

  async importPersona(file, memory, preview) {
    return this.request("POST", "/v1/persona/import", { file, memory, preview });
  }

  async undoPersona(id) {
    return this.request("POST", "/v1/persona/undo", { id });
  }

  async forgetPersonaMemory() {
    return this.request("POST", "/v1/persona/forget-memory", {});
  }

  async watchers() {
    return this.request("GET", "/v1/watchers");
  }

  async addWatcher(watcher) {
    return this.request("POST", "/v1/watchers", watcher);
  }

  async changeWatcher(id, changes) {
    return this.request("PUT", `/v1/watchers/${encodeURIComponent(id)}`, changes);
  }

  async deleteWatcher(id) {
    return this.request("DELETE", `/v1/watchers/${encodeURIComponent(id)}`);
  }

  async checkIns() {
    return this.request("GET", "/v1/check-ins");
  }

  async waitingCheckIns() {
    return (await this.request("GET", "/v1/check-ins/waiting")).waiting ?? [];
  }

  async checkInStep(id, step, body = {}) {
    return this.request("POST", `/v1/check-ins/${encodeURIComponent(id)}/${step}`, body);
  }

  async deleteCheckIn(id) {
    return this.request("DELETE", `/v1/check-ins/${encodeURIComponent(id)}`);
  }

  async setRemoteControl(id, allow) {
    return this.request("POST", `/v1/devices/${encodeURIComponent(id)}/remote-control`, { allow: Boolean(allow) });
  }

  remotePath(sessionId, action) {
    if (!SESSION_ID.test(String(sessionId ?? ""))) throw new ArtyError(-1, "That isn't an Arty CLI session.");
    return `/v1/remote/sessions/${sessionId}/${action}`;
  }

  async remoteSessions() {
    return (await this.request("GET", "/v1/remote/sessions")).sessions ?? [];
  }

  async remoteEvents(sessionId, after, waitSeconds = 0) {
    const wait = Math.min(Math.max(Number(waitSeconds) || 0, 0), MAX_REMOTE_WAIT_SECONDS);
    const path = `${this.remotePath(sessionId, "events")}?after=${Number(after) || 0}&wait=${wait}`;
    return this.request("GET", path, undefined, (wait + ANNOUNCEMENT_GRACE_SECONDS) * 1000);
  }

  async remoteMessage(sessionId, text) {
    return this.request("POST", this.remotePath(sessionId, "messages"), { text });
  }

  async remoteAnswer(sessionId, requestId, allow) {
    return this.request("POST", this.remotePath(sessionId, "answers"), { request_id: requestId, allow: Boolean(allow) });
  }

  async remoteInterrupt(sessionId) {
    return this.request("POST", this.remotePath(sessionId, "interrupt"), {});
  }

  chatBody(messages, model, chatId = "", thinking = null, confidence = null, turnId = "", fix = null, isAloud = false) {
    const history = messages.map((message) => ({ role: message.role, content: messageContent(message), ...sentTime(message) }));
    if (fix && history.at(-1)?.role === "user") history[history.length - 1] = { ...history.at(-1), fix };
    return { model, messages: history, client: CLIENT_NAME, features: [PICTURES_FEATURE], arty_named_model: true, arty_steps: true, ...(chatId ? { chat_id: chatId } : {}),
      ...(chatId && this.live?.chat === chatId ? { live_camera: this.live.session } : {}),
      ...(typeof thinking === "boolean" ? { arty_thinking: thinking } : {}),
      ...(Number.isInteger(confidence) ? { arty_confidence: confidence } : {}), ...(turnId ? { turn_id: turnId } : {}),
      ...(isAloud ? SPOKEN_TURN : {}) };
  }

  async startChat(...asked) {
    const reply = await this.request("POST", "/v1/chat/jobs", this.chatBody(...asked));
    return reply.id;
  }

  async compareModels() {
    return this.request("GET", "/v1/chat/compare");
  }

  async startCompare(messages, models, chatId = "") {
    const history = messages.map((message) => ({ ...message, content: message.role === "user" ? withTypedTagsEscaped(message.content) : message.content }));
    return this.request("POST", "/v1/chat/compare", { messages: history, models, ...(chatId ? { chat_id: chatId } : {}) });
  }

  async compareReport(id) {
    return this.request("GET", `/v1/chat/compare/${encodeURIComponent(id)}`);
  }

  async turnTrace(turnId, chatId = "") {
    return this.aboutTurn("GET", `${encodeURIComponent(turnId)}/trace`, chatId);
  }

  async turn(turnId, chatId = "") {
    return this.aboutTurn("GET", encodeURIComponent(turnId), chatId);
  }

  async stopTurn(turnId, chatId = "") {
    return this.aboutTurn("POST", `${encodeURIComponent(turnId)}/stop`, chatId, { json: {} });
  }

  async aboutTurn(method, path, chatId, options = {}) {
    const response = await this.exchange(method, `/v1/chat/turns/${path}`, { ...options, headers: chatId ? { [CHAT_ID_HEADER]: chatId } : {} });
    return response.json();
  }

  async chatJob(id) {
    const job = await this.request("GET", `/v1/chat/jobs/${encodeURIComponent(id)}`);
    return {
      id, status: job.status, answer: job.answer ?? null, toolsUsed: job.tools_used ?? [],
      error: job.error ?? null, partial: job.partial ?? null, arty: job.arty ?? null, wait: job.wait ?? null,
      speech: job.speech ?? "", busyLine: job.busy_line ?? null, results: job.result_cards ?? [],
    };
  }

  async waitForAnswer(id, { onPartial = () => {}, onPick = () => {}, onWait = () => {}, onSteps = () => {}, onAway = () => {}, onSpoken = () => {}, isCancelled = () => false, pollMs = POLL_MS, sleep = realSleep, now = Date.now } = {}) {
    const started = now();
    let awayMs = 0;
    while (now() - started - awayMs < GIVE_UP_MS && now() - started < ANSWER_KEPT_MS) {
      if (isCancelled()) return { cancelled: true };
      const asked = now();
      let job = null;
      try {
        job = await this.chatJob(id);
      } catch (error) {
        if (error.status === NOT_FOUND) return { failed: true, text: RESTARTED_MESSAGE };
        if (error.status === GONE) return { failed: true, text: EXPIRED_MESSAGE };
        if (error.isAway) {
          onAway(error.message);
          await sleep(POLL_MS);
          awayMs += now() - asked;
          continue;
        }
        if (!TUNNEL_BLIPS.has(error.status)) return { failed: true, text: error.message };
        if (error.status === NETWORK_FAILURE) onAway(LOST_WHILE_WAITING);
      }
      if (job && job.status === "done") {
        return { failed: false, text: job.answer ?? "", toolsUsed: job.toolsUsed, ...(job.arty ? { arty: job.arty } : {}),
          ...(job.speech ? { speech: job.speech } : {}), ...(job.results.length ? { results: job.results } : {}) };
      }
      if (job && job.status !== "running") return { failed: true, text: `Arty hit an error: ${job.error}` };
      if (job) onWait(job.wait);
      if (job?.arty) onPick(job.arty);
      if (job?.arty?.timeline) onSteps(job.arty.timeline);
      if (job?.partial) onPartial(job.partial);
      if (job) onSpoken(job);
      await sleep(pollMs);
    }
    return { failed: true, text: GAVE_UP_MESSAGE };
  }

  async pictureStatus() {
    return this.request("GET", "/v1/pictures/status");
  }

  async picture(id) {
    return this.request("GET", `/v1/pictures/${encodeURIComponent(id)}`);
  }

  async pictureImage(id) {
    const response = await this.exchange("GET", `/v1/pictures/${encodeURIComponent(id)}/image`, { headers: { Accept: "image/png" }, timeoutMs: UPLOAD_TIMEOUT_MS });
    return response.blob();
  }

  async stopPicture(id) {
    return this.request("POST", `/v1/pictures/${encodeURIComponent(id)}/stop`, {});
  }

  async upload(file) {
    if (file.size > MAX_UPLOAD_BYTES) {
      throw new ArtyError(413, `That file is too big: Arty takes up to ${MAX_UPLOAD_BYTES / BYTES_PER_MEGABYTE} MB.`);
    }
    const response = await this.exchange("POST", "/v1/files", {
      body: file,
      headers: { "Content-Type": file.type || "application/octet-stream", "X-Filename": encodeURIComponent(file.name) },
      timeoutMs: UPLOAD_TIMEOUT_MS,
    });
    const reply = await response.json();
    return {
      fileId: reply.id, name: reply.name || file.name, mime: reply.mime || file.type,
      kind: reply.kind || "other", size: reply.size ?? file.size,
    };
  }

  async download(link) {
    const path = artyFilePath(link);
    if (!path) throw new ArtyError(-1, "That isn't a file from Arty.");
    try {
      const response = await this.exchange("GET", path, { headers: { Accept: "*/*" }, timeoutMs: UPLOAD_TIMEOUT_MS });
      return await response.blob();
    } catch (error) {
      if (error.status === NOT_FOUND) throw new ArtyError(NOT_FOUND, "That file has expired: Arty keeps files for 24 hours.");
      throw error;
    }
  }

  async announcements(after, waitSeconds = 0) {
    const wait = Math.min(Math.max(waitSeconds, 0), MAX_ANNOUNCEMENT_WAIT_SECONDS);
    const reply = await this.request("GET", `/v1/announcements?after=${after}&wait=${wait}`, undefined,
      (wait + ANNOUNCEMENT_GRACE_SECONDS) * 1000);
    return { announcements: reply.announcements ?? [], last: reply.last ?? after };
  }

  async calendar(days = 30) {
    return (await this.request("GET", `/v1/calendar?days=${days}`)).events ?? [];
  }

  async addEvent(title, when, location = "") {
    return (await this.request("POST", "/v1/calendar", { title, when, location })).message ?? "";
  }

  async deleteEvent(id) {
    await this.request("DELETE", `/v1/calendar/${id}`);
  }

  async tasks(limit = 50) {
    return (await this.request("GET", `/v1/tasks?limit=${limit}`)).tasks ?? [];
  }

  async createTask(instructions, title = "") {
    return this.request("POST", "/v1/tasks", { instructions, title });
  }

  async decideTask(id, action, note = "", card = "") {
    return (await this.request("POST", `/v1/tasks/${id}/${encodeURIComponent(action)}`, { message: note, via: ANSWERED_VIA, ...(card ? { card } : {}) })).message ?? "";
  }

  async schedules() {
    return (await this.request("GET", "/v1/schedules")).schedules ?? [];
  }

  async createSchedule(instructions, when, title = "") {
    return (await this.request("POST", "/v1/schedules", { instructions, when, title })).message ?? "";
  }

  async cancelSchedule(id) {
    await this.request("DELETE", `/v1/schedules/${id}`);
  }

  async memory() {
    return (await this.request("GET", "/v1/memory")).entities ?? [];
  }

  async addMemory(entity, fact) {
    return this.request("POST", "/v1/memory/add", { entity, fact });
  }

  async editMemory(entity, old, fact) {
    return this.request("POST", "/v1/memory/edit", { entity, old, new: fact });
  }

  async deleteMemory(entity, fact) {
    return this.request("POST", "/v1/memory/delete", fact === undefined ? { entity } : { entity, fact });
  }

  async held() {
    return (await this.request("GET", "/v1/held", undefined, HELD_TIMEOUT_MS)).held ?? [];
  }

  async undoHeld(id) {
    return this.request("POST", `/v1/held/${encodeURIComponent(id)}/undo`, {});
  }

  async undoList() {
    const answer = await this.request("GET", "/v1/undo");
    return { items: answer.items ?? [] };
  }

  async undo(id) {
    return this.request("POST", `/v1/undo/${encodeURIComponent(id)}`, {});
  }

  async later() {
    const answer = await this.request("GET", "/v1/later");
    return { items: answer.items ?? [], jobs: answer.jobs ?? [] };
  }

  async answerNext(id) {
    return this.request("POST", `/v1/later/${encodeURIComponent(id)}/front`, {});
  }

  async cancelLater(id) {
    return this.request("DELETE", `/v1/later/${encodeURIComponent(id)}`);
  }

  async memoryText() {
    return this.request("GET", "/v1/memory/text");
  }

  async saveMemoryText(text, version, confirmLargeDelete = false) {
    return this.memoryTextChange("PUT", "/v1/memory/text", { text, version, ...(confirmLargeDelete ? { confirm_large_delete: true } : {}) });
  }

  async memoryVersions() {
    return (await this.request("GET", "/v1/memory/versions")).versions ?? [];
  }

  async memoryVersion(id) {
    return this.request("GET", `/v1/memory/versions/${memoryVersionId(id)}`);
  }

  async rollbackMemory(id, version) {
    return this.memoryTextChange("POST", `/v1/memory/versions/${memoryVersionId(id)}/rollback`, { version });
  }

  async memoryTextChange(method, path, body) {
    try {
      return { saved: true, ...(await this.request(method, path, body)) };
    } catch (error) {
      const answer = error.answer;
      if (error.status === CONFLICT && Number.isInteger(answer?.confirm_large_delete)) {
        return { confirmLargeDelete: answer.confirm_large_delete, message: error.message };
      }
      if (error.status === CONFLICT && typeof answer?.text === "string") {
        return { stale: true, message: error.message, text: answer.text, version: answer.version };
      }
      if (error.status === BAD_REQUEST && Array.isArray(answer?.error?.lines)) {
        return { refused: true, message: error.message, lines: answer.error.lines };
      }
      throw error;
    }
  }

  async shares() {
    return (await this.request("GET", "/v1/shares")).shares ?? [];
  }

  async createShare(kind, id, { hours, files = [] } = {}) {
    return this.request("POST", "/v1/shares", { kind, id, ...(Number.isInteger(hours) ? { hours } : {}), files });
  }

  async revokeShare(id) {
    return this.request("DELETE", `/v1/shares/${encodeURIComponent(id)}`);
  }

  async memoryFacts({ offset = 0, limit = 20 } = {}) {
    return this.request("GET", `/v1/memory/facts?offset=${offset}&limit=${limit}`);
  }

  async forgetRecent(minutes) {
    return this.request("POST", "/v1/memory/forget-recent", { minutes });
  }

  async forgetLearnedFacts(facts) {
    return this.request("POST", "/v1/memory/forget-learned", { facts });
  }

  async rate(rating) {
    try {
      return await this.request("POST", "/v1/ratings", rating);
    } catch (error) {
      if (!error.cloudflare && (error.status === FORBIDDEN || error.status === NOT_FOUND)) return { refused: true, status: error.status };
      throw error;
    }
  }

  async removeRating(id) {
    return this.request("DELETE", `/v1/ratings/${encodeURIComponent(id)}`);
  }

  async deleteConversation(chatId) {
    try {
      const answer = await this.request("DELETE", `/v1/conversations/${encodeURIComponent(chatId)}`);
      return { deleted: true, facts: Array.isArray(answer.facts_learned) ? answer.facts_learned : [] };
    } catch (error) {
      if (error.status === 404) return { deleted: false, facts: [] };
      throw error;
    }
  }

  async lectures() {
    return (await this.request("GET", "/v1/lectures")).lectures ?? [];
  }

  async lecture(id) {
    return this.request("GET", `/v1/lectures/${id}`);
  }

  async startLecture(fileId, title) {
    return this.request("POST", "/v1/lectures", { file_id: fileId, title });
  }
}

export function timingFailure(error) {
  return error?.status === NOT_FOUND ? TRACE_GONE_MESSAGE : error?.message ?? String(error);
}
