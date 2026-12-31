import json
import types


EVERYWHERE = """((wanted) => {
  const below = (root) => [...root.querySelectorAll(wanted), ...Array.from(root.querySelectorAll('*')).filter(it => it.shadowRoot).flatMap(it => below(it.shadowRoot))];
  return below(document);
})"""


class Found:
    def __init__(self, page, selector):
        self.page, self.selector = page, selector

    @property
    def first(self):
        return self

    def or_(self, other):
        return self

    def count(self):
        return self.page.browser.run(f"{EVERYWHERE}({json.dumps(self.selector)}).length")

    def evaluate(self, script, *given):
        arguments = "".join(f", {json.dumps(value)}" for value in given)
        return self.page.browser.run(f"({script.strip()})({EVERYWHERE}({json.dumps(self.selector)})[0]{arguments})")

    def get_attribute(self, name):
        return self.evaluate("(el, name) => el.getAttribute(name)", name)

    def set_input_files(self, path):
        self.page.uploaded.append(path)

    def fill(self, text):
        self.evaluate("(el, text) => { el.value = text; }", text)

    def click(self, trial=False):
        if not trial:
            self.page.pressed.append(self.evaluate("(el) => { el.click(); return el.textContent; }"))


class RealPage:
    def __init__(self, browser):
        self.browser, self.pressed, self.typed, self.uploaded = browser, [], [], []
        self.keyboard = types.SimpleNamespace(type=lambda text, delay: self.typed.append(text), press=self.typed.append)
        self.frames = [self]
        self.context = types.SimpleNamespace(new_cdp_session=lambda page: types.SimpleNamespace(send=self.browser.call))

    @property
    def url(self):
        return self.browser.run("location.href")

    def title(self):
        return self.browser.run("document.title")

    def inner_text(self, selector):
        return self.browser.run("document.body.innerText")

    def evaluate(self, script, *given):
        return self.browser.run(f"({script.strip()})({', '.join(map(json.dumps, given))})")

    def locator(self, selector):
        return Found(self, selector)

    def named(self, words, selector="button, a, input, textarea"):
        self.browser.run(f"""{{ const words = {json.dumps(words.lower())};
          {EVERYWHERE}('[data-found]').forEach(it => it.removeAttribute('data-found'));
          const found = {EVERYWHERE}({json.dumps(selector)}).find(it => [it.textContent, it.ariaLabel].some(name => (name || '').toLowerCase().includes(words)));
          if (found) found.setAttribute('data-found', ''); }}""")
        return Found(self, "[data-found]")

    def get_by_role(self, role, name):
        return self.named(name)

    get_by_label = get_by_placeholder = named

    def get_by_text(self, words):
        return self.named(words, "button, a, input, textarea, span")

    def wait_for_timeout(self, milliseconds):
        pass

    def wait_for_load_state(self, state):
        pass
