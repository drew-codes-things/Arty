export class FakeElement {
  constructor(tag) {
    Object.assign(this, { tag, children: [], attributes: {}, listeners: {}, dataset: {}, className: "", hidden: false, disabled: false, isConnected: true, value: "" });
    const names = new Set();
    this.classList = { add: (name) => names.add(name), remove: (name) => names.delete(name), contains: (name) => names.has(name),
      toggle: (name, on) => (on ? names.add(name) : names.delete(name)) };
    this.style = { setProperty() {} };
  }
  get textContent() { return this.children.map((child) => (typeof child === "string" ? child : child.textContent)).join(""); }
  set textContent(value) { this.children = value === "" ? [] : [String(value)]; }
  get innerHTML() { return this.html ?? ""; }
  set innerHTML(value) { this.html = value; }
  setAttribute(name, value) {
    this.attributes[name] = value;
    if (name === "hidden" || name === "disabled") this[name] = true;
  }
  removeAttribute(name) { delete this.attributes[name]; }
  addEventListener(type, listener) { this.listeners[type] = listener; }
  append(...children) { this.children.push(...children); }
  remove() {}
  replaceChildren(...children) { this.children = children; }
  closest() { return null; }
  contains(other) { return other === this || all(this).includes(other); }
  querySelectorAll(tag) { return all(this).filter((child) => child.tag === tag); }
  querySelector(tag) { return this.querySelectorAll(tag)[0] ?? null; }
  focus() { globalThis.document.activeElement = this; }
  click() { return this.listeners.click(); }
}

export function all(element) {
  return element.children.flatMap((child) => (typeof child === "string" ? [] : [child, ...all(child)]));
}

export function installPage() {
  const toast = new FakeElement("div");
  globalThis.Node = FakeElement;
  globalThis.document = { createElement: (tag) => new FakeElement(tag), getElementById: () => toast, visibilityState: "visible",
    addEventListener() {}, activeElement: null };
  return { container: new FakeElement("div"), toast };
}

export function button(container, name) {
  return all(container).find((child) => child.tag === "button" && !child.hidden && (child.attributes["aria-label"] ?? child.textContent) === name);
}

export function settle() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}
