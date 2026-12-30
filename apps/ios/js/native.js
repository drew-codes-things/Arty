const HANDLER_NAME = "arty";
const APP_PROTOCOL = "arty-app:";
const BODY_PIECE_BYTES = 3 * 128 * 1024;
const CHARACTERS_AT_ONCE = 0x8000;
const STATUSES_WITHOUT_BODY = new Set([204, 205, 304]);
const KEY_REFUSED_STATUS = 401;
const UNREACHABLE = "unreachable";
const OK = "ok";
const LOAD_ID_BYTES = 8;
const KEY_SCHEME = "Bearer ";

export const NATIVE_SETTINGS = Object.freeze({ native: true });

function toBase64(bytes) {
  let binary = "";
  for (let start = 0; start < bytes.length; start += CHARACTERS_AT_ONCE) {
    binary += String.fromCharCode(...bytes.subarray(start, start + CHARACTERS_AT_ONCE));
  }
  return btoa(binary);
}

function fromBase64(text) {
  return Uint8Array.from(atob(text), (character) => character.charCodeAt(0));
}

function newLoadId() {
  return [...crypto.getRandomValues(new Uint8Array(LOAD_ID_BYTES))].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

function stopped() {
  return new DOMException("The request was stopped.", "AbortError");
}

function failureOf({ message, neverSent, reason }) {
  return Object.assign(new Error(message || "no connection"), {
    status: 0, neverSent: neverSent === true, refused: Boolean(reason) && reason !== UNREACHABLE,
  });
}

class NativeRequest {
  constructor(hasTypedKey) {
    this.hasTypedKey = hasTypedKey;
    this.stream = null;
    this.isOver = false;
    this.answer = new Promise((resolve, reject) => {
      this.resolve = resolve;
      this.reject = reject;
    });
    this.answer.catch(() => {});
  }

  head({ status, headers }) {
    const body = STATUSES_WITHOUT_BODY.has(status) ? null : new ReadableStream({ start: (controller) => { this.stream = controller; } });
    this.resolve(new Response(body, { status, headers }));
  }

  chunk({ data }) {
    this.stream?.enqueue(fromBase64(data));
  }

  end() {
    this.isOver = true;
    this.stream?.close();
  }

  fail(error) {
    if (this.isOver) return;
    this.isOver = true;
    this.reject(error);
    this.stream?.error(error);
  }
}

export class NativeApp {
  constructor(handler) {
    this.handler = handler;
    this.requests = new Map();
    this.listeners = new Map();
    this.idPrefix = `r${newLoadId()}-`;
    this.lastId = 0;
    this.fetch = this.fetch.bind(this);
  }

  async post(message) {
    return this.handler.postMessage(message);
  }

  on(kind, listener) {
    const listeners = this.listeners.get(kind) ?? new Set();
    this.listeners.set(kind, listeners.add(listener));
    return () => listeners.delete(listener);
  }

  tell(event) {
    for (const listener of this.listeners.get(event.kind) ?? []) listener(event);
  }

  receive(event) {
    if (event.id !== undefined && !event.id.startsWith(this.idPrefix)) return undefined;
    const request = this.requests.get(event.id);
    if (event.kind === "head") {
      this.tell({ kind: "connection", reason: event.status === KEY_REFUSED_STATUS && !request?.hasTypedKey ? "refused" : OK });
      return request?.head(event);
    }
    if (event.kind === "chunk") return request?.chunk(event);
    if (event.kind === "end") {
      this.requests.delete(event.id);
      return request?.end();
    }
    if (event.kind === "failed") {
      this.requests.delete(event.id);
      this.tell({ kind: "connection", reason: event.reason || UNREACHABLE, message: event.message });
      return request?.fail(failureOf(event));
    }
    return this.tell(event);
  }

  nextId() {
    this.lastId += 1;
    return `${this.idPrefix}${this.lastId}`;
  }

  async handOverBody(id, blob, signal) {
    for (let start = 0; start === 0 || start < blob.size; start += BODY_PIECE_BYTES) {
      if (signal?.aborted) throw stopped();
      const piece = new Uint8Array(await blob.slice(start, start + BODY_PIECE_BYTES).arrayBuffer());
      await this.post({ kind: "body", id, data: toBase64(piece) });
    }
  }

  async fetch(path, { method = "GET", headers = {}, body, signal } = {}) {
    if (signal?.aborted) throw stopped();
    const id = this.nextId();
    const { Authorization: typed, ...others } = headers;
    const request = new NativeRequest(Boolean(typed));
    this.requests.set(id, request);
    signal?.addEventListener("abort", () => {
      if (request.isOver) return;
      this.requests.delete(id);
      request.fail(stopped());
      this.post({ kind: "cancel", id }).catch(() => {});
    }, { once: true });
    this.handOver(id, { method, path, headers: others, ...(typed ? { typedKey: typed.slice(KEY_SCHEME.length) } : {}) }, body, signal).catch((error) => {
      this.requests.delete(id);
      request.fail(error);
    });
    return request.answer;
  }

  async handOver(id, request, body, signal) {
    const hasBody = body instanceof Blob;
    if (hasBody) await this.handOverBody(id, body, signal);
    if (signal?.aborted) return;
    await this.post({ kind: "request", id, ...request, hasBody, ...(typeof body === "string" ? { text: body } : {}) });
  }

  async shareFile(blob, name) {
    const id = this.nextId();
    await this.handOverBody(id, blob);
    await this.post({ kind: "shareFile", id, name });
  }
}

export function nativeApp(scope = globalThis) {
  const handler = scope.webkit?.messageHandlers?.[HANDLER_NAME];
  if (!handler || scope.location?.protocol !== APP_PROTOCOL) return null;
  scope.artyNative ??= new NativeApp(handler);
  return scope.artyNative;
}
