export class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, children: [], listeners: {}, attributes: {}, own: "", value: "", disabled: false, className: "" });
  }
  set textContent(text) { this.own = String(text); this.children = []; }
  get textContent() { return this.own + this.children.map((child) => (typeof child === "string" ? child : child.textContent)).join(""); }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(child) { this.children.push(child); }
  replaceChildren(...children) { this.own = ""; this.children = children; }
  focus() { FakeElement.focused = this; }
  querySelector(tag) { return this.all(tag)[0] ?? null; }
  all(tag) { return this.children.filter((child) => child instanceof FakeElement).flatMap((child) => [...(child.tag === tag ? [child] : []), ...child.all(tag)]); }
}

export function fakeStorage(entries = {}) {
  const kept = new Map(Object.entries(entries));
  return { kept, getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, value) };
}

export const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

export function reply(status, body, type = "basic") {
  return { status, ok: status >= 200 && status < 300, type, json: async () => JSON.parse(typeof body === "string" ? body : JSON.stringify(body)) };
}

export function openPage(address, { saved, answers }) {
  const elements = Object.fromEntries(["title", "status", "content"].map((id) => [id, new FakeElement(id)]));
  globalThis.document = { title: "", getElementById: (id) => elements[id], createElement: (tag) => new FakeElement(tag) };
  globalThis.FormData = class {
    constructor(form) { this.fields = form.all("input").map((input) => [input.attributes.name, input.value]); }
    [Symbol.iterator]() { return this.fields[Symbol.iterator](); }
  };
  const calls = [];
  globalThis.fetch = async (path, options) => {
    if (path === "/v1/device/approver") return reply(200, { approve_page: answers.approver ?? "" });
    calls.push({ path, ...options });
    const next = answers.queue.shift();
    if (next instanceof Error) throw next;
    return next;
  };
  const storage = fakeStorage(saved ? { "arty.connection": JSON.stringify(saved) } : {});
  const replaced = [];
  const page = { storage, location: new URL(address), history: { replaceState: (state, title, path) => replaced.push(path) } };
  const button = (label) => elements.content.all("button").find((found) => found.textContent === label);
  const submit = async () => {
    await elements.content.all("form")[0].listeners.submit({ preventDefault() {} });
    await settle();
  };
  const press = async (label) => {
    await button(label).listeners.click();
    await settle();
  };
  return { ...elements, calls, storage, replaced, page, button, submit, press, inputs: () => elements.content.all("input") };
}
