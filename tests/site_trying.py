import json
import re
from dataclasses import dataclass, field

from site_browser import SLOW_SECONDS

REACT_SECONDS = 3
LOOK_AGAIN_SECONDS = 0.1
LONGER_WITHOUT_ACTING = 1
AFTER_CLICK_SECONDS = 0.4
FILLED_IN = "every field filled in"
PAGE_KEY, OUTSIDE_KEY, QUIET_KEY = "page", "outside", "state quiet"
MOST_SECONDS_LATE = 30
MOVING_NUMBERS = re.compile(r"-?\d+(?:\.\d+)?")

PAGE_HELPERS = r"""
window.__path = element => {
  const parts = [];
  while (element && element.nodeType === 1 && element !== document.documentElement) {
    const index = Array.prototype.indexOf.call(element.parentElement.children, element) + 1;
    parts.unshift(element.tagName.toLowerCase() + ':nth-child(' + index + ')');
    element = element.parentElement;
  }
  return ['html', ...parts].join('>');
};
window.__shown = element => {
  const box = element.getBoundingClientRect();
  if (box.width < 1 || box.height < 1 || box.right <= 0 || box.bottom + scrollY <= 0) return false;
  return element.checkVisibility({opacityProperty: true, visibilityProperty: true});
};
window.__name = element => (element.getAttribute('aria-label') || element.innerText || element.value || element.name
  || element.id || element.tagName).trim().replace(/\s+/g, ' ').slice(0, 40);
"""

FILL = r"""(form => {
  const values = {email: 'sam@example.com', number: '3', tel: '07000000000', url: 'https://example.com', date: '2027-01-12',
    time: '10:30', 'datetime-local': '2027-01-12T10:30', month: '2027-01', week: '2027-W02', password: 'made-up-pass-123',
    color: '#336699', range: '3', search: 'bread', text: 'Alex'};
  for (const field of form.elements) {
    if (field.tagName === 'SELECT') field.selectedIndex = field.options.length - 1;
    else if (field.type === 'checkbox' || field.type === 'radio') field.checked = true;
    else if (field.tagName === 'TEXTAREA') field.value = 'A short made-up message.';
    else if (field.tagName === 'INPUT' && field.type in values) field.value = values[field.type];
    else continue;
    field.dispatchEvent(new Event('input', {bubbles: true}));
    field.dispatchEvent(new Event('change', {bubbles: true}));
  }
  return form.checkValidity();
})"""
FILL_THE_PAGE = f"{FILL}({{elements: document.querySelectorAll('input,select,textarea'), checkValidity: () => true}})"

WATCH = r"""(() => {
  const log = window.__log = {events: [], acted: 0, actedAt: __age(), waiting: false, state: null};
  log.note = (key, value) => { if (log.events.length < 3000) log.events.push([__age(), key, String(value).slice(0, 2000)]); };
  window.__quiet.clear();
  const distinct = list => {
    const seen = new Map();
    return list.filter(change => {
      const what = change.type + ' ' + change.attributeName;
      if (!seen.has(change.target)) seen.set(change.target, new Set());
      return !seen.get(change.target).has(what) && seen.get(change.target).add(what);
    });
  };
  window.__observer = new MutationObserver(list => distinct(list).forEach(change => {
    const node = change.target.nodeType === 1 ? change.target : change.target.parentElement;
    if (!node || log.events.length >= 3000) return;
    const value = change.type === 'childList' ? node.innerHTML
      : change.type === 'attributes' ? node.getAttribute(change.attributeName) : change.target.data;
    log.note(__path(node) + ' ' + change.type + ' ' + (change.attributeName || ''), value);
  }));
  window.__observer.observe(document.documentElement, {subtree: true, childList: true, attributes: true, characterData: true});
})()"""

SAMPLE = r"""(() => {
  const log = window.__log;
  if (!log) return null;
  const fields = Array.from(document.querySelectorAll('input,select,textarea'))
    .map(field => [field.value, field.checked, field.selectedIndex]);
  const canvases = Array.from(document.querySelectorAll('canvas')).map(canvas => {
    try { return canvas.toDataURL(); } catch (error) { return ''; }
  });
  const now = {hash: location.hash, scroll: scrollX + ' ' + scrollY, title: document.title, fields: JSON.stringify(fields),
    canvases: canvases.join(), stored: JSON.stringify([localStorage, sessionStorage]) + document.cookie,
    effects: window.__effects.filter(effect => effect !== 'submit').join(), quiet: Array.from(window.__quiet).sort().join()};
  for (const name in now) if (log.state && log.state[name] !== now[name]) log.note('state ' + name, now[name]);
  log.state = now;
  return {age: __age(), actedAt: log.actedAt, keys: log.events.slice(log.acted).map(event => event[1])};
})()"""

ABOUT_TO_ACT = "Object.assign(window.__log, {acted: window.__log.events.length, actedAt: __age(), waiting: true})"


@dataclass
class Outcome:
    events: list = field(default_factory=list)
    acted_at: float = 0.0
    ended_at: float = 0.0
    watched_it_all: bool = False
    was_kept_waiting: bool = False
    landed: str = ""
    scrolled_to: int = 0

    def values(self, key: str, since: float = 0.0, until: float = float("inf")) -> list:
        return [value for age, name, value in self.events if name == key and since <= age <= until]


def text_field(tag: str, kind: str) -> bool:
    return tag == "textarea" or tag == "input" and kind in ("text", "email", "search", "password", "tel", "url", "number", "")


def reach(browser, path: str):
    for _ in range(round(REACT_SECONDS / LOOK_AGAIN_SECONDS)):
        if point := point_of(browser, path):
            return point
        browser.wait(LOOK_AGAIN_SECONDS)
    return None


def point_of(browser, path: str):
    return browser.run(f"""(() => {{
      const element = document.querySelector({json.dumps(path)});
      if (!element || !__shown(element)) return null;
      element.scrollIntoView({{block: 'center', inline: 'center', behavior: 'instant'}});
      for (const box of element.getClientRects()) {{
        const [x, y] = [box.left + box.width / 2, box.top + box.height / 2];
        const top = document.elementFromPoint(x, y);
        if (top && (element === top || element.contains(top) || top.closest('label') && top.closest('label').control === element))
          return [x, y];
      }}
      return null;
    }})()""")


def fresh(browser, page: str, steps: tuple = ()) -> None:
    browser.open(page)
    browser.run(PAGE_HELPERS)
    for step in steps:
        if step == FILLED_IN:
            browser.run_page_code(FILL_THE_PAGE)
        elif point := reach(browser, step):
            browser.click(*point)
        browser.wait(AFTER_CLICK_SECONDS)


def observe(browser, page: str, steps: tuple, path: str, act=None, prepare: str = "", ignoring: tuple = (), whole: bool = False,
            until: float = 0.0) -> Outcome:
    fresh(browser, page, steps)
    browser.run(WATCH)
    browser.run(SAMPLE)
    point = reach(browser, path) if path else None
    if prepare:
        browser.run_page_code(prepare)
    browser.run(SAMPLE)
    outcome = Outcome(scrolled_to=browser.run("Math.round(scrollY)"))
    outside, effects, late_before = len(browser.outside), len(browser.effects), browser.lateness()
    if act:
        browser.run(ABOUT_TO_ACT)
        act(point)
    while True:
        browser.wait(LOOK_AGAIN_SECONDS)
        seen = browser.run(SAMPLE)
        reactions = [(OUTSIDE_KEY, url) for url in browser.outside[outside:]] + [("effect", name) for name in browser.effects[effects:]]
        if seen is None:
            outcome.landed = str(browser.run("location.pathname"))
            reactions.append((PAGE_KEY, outcome.landed))
            break
        outcome.acted_at, outcome.ended_at = seen["actedAt"], seen["age"]
        late = browser.lateness() - late_before
        outcome.was_kept_waiting = late >= SLOW_SECONDS
        outcome.watched_it_all = bool(act) and seen["age"] - seen["actedAt"] >= (REACT_SECONDS + min(late, MOST_SECONDS_LATE)) * 1000
        noticed = act and not whole and (reactions or any(key not in (*ignoring, QUIET_KEY) for key in seen["keys"]))
        if outcome.watched_it_all or noticed or not act and seen["age"] >= until:
            break
    if seen is not None:
        outcome.events = browser.run("window.__log.events.slice(window.__log.acted)") or []
    outcome.events += [(outcome.ended_at, key, value) for key, value in reactions]
    return outcome


def without_repeats(values: list) -> list:
    return [value for index, value in enumerate(values) if not index or value != values[index - 1]]


def follows(one: list, other: list) -> bool:
    return any(len(one) - start >= min(2, len(one), len(other)) and all(a == b for a, b in zip(one[start:], other))
               for start in range(len(one)))


def same_course(one: list, other: list) -> bool:
    return follows(one, other) or follows(other, one)


def is_new(values: list, idle_runs: list) -> bool:
    if not any(idle_runs):
        return True
    for shown in (str, lambda value: MOVING_NUMBERS.sub("#", value)):
        courses = [without_repeats([shown(value) for value in run]) for run in idle_runs]
        known = {value for course in courses for value in course}
        if same_course(*courses) and any(shown(value) not in known for value in values):
            return True
    return False


def effects_of(outcome: Outcome, idles: list, ignoring: tuple = ()) -> set:
    found = {key for key in dict.fromkeys(name for _, name, _ in outcome.events)
             if key not in ignoring and is_new(outcome.values(key), [idle.values(key) for idle in idles])}
    if outcome.watched_it_all:
        window = (outcome.acted_at, outcome.ended_at)
        moving = {name for _, name, _ in idles[0].events if all(len(idle.values(name, *window)) > 1 for idle in idles)}
        found |= {f"{key} stopped" for key in moving if key not in ignoring and not outcome.values(key)}
    return found


class Bench:
    def __init__(self, browser, page: str):
        self.browser = browser
        self.page = page
        self.idle_runs: dict = {}

    def idles(self, steps: tuple, path: str, scrolled_to: int, until: float) -> list:
        key = (steps, scrolled_to)
        if key not in self.idle_runs or self.idle_runs[key][0] < until:
            runs = [observe(self.browser, self.page, steps, path, until=until)]
            runs.append(observe(self.browser, self.page, steps, path, until=until) if runs[0].events else runs[0])
            self.idle_runs[key] = (until, runs)
        return self.idle_runs[key][1]

    def effects(self, steps: tuple, path: str, act, prepare: str = "", ignoring: tuple = ()) -> tuple[set, Outcome]:
        for whole in (False, True):
            outcome = observe(self.browser, self.page, steps, path, act, prepare, ignoring, whole)
            until = outcome.ended_at + LONGER_WITHOUT_ACTING * 1000
            found = effects_of(outcome, self.idles(steps, path, outcome.scrolled_to, until), ignoring)
            if found or outcome.watched_it_all or outcome.landed:
                break
        return found, outcome
