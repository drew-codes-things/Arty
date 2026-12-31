import json
import time

FIELD = "arty_steps"
MAX_STEPS = 60
MAX_PAGES = 8
LABEL_CHARS = 80
DETAIL_CHARS = 120
URL_CHARS = 500
MAX_STORED_CHARS = 12000
LARGEST_NUMBER = 2 ** 53
ROUND_SPAN = 1_000_000
UNNUMBERED_FROM = ROUND_SPAN // 2
MS_PER_SECOND = 1000
RUNNING, DONE, FAILED, WAITING = "running", "done", "failed", "waiting"
STATES = (RUNNING, DONE, FAILED, WAITING)
MODEL_KINDS = ("thinking", "writing")


def _text(value, most):
    if not isinstance(value, str):
        return ""
    return value[:most].encode("utf-8", "ignore").decode("utf-8")


def _number(value):
    is_a_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    return round(value) if is_a_number and 0 <= value <= LARGEST_NUMBER else None


def _page(page):
    if not isinstance(page, dict):
        return None
    shown = {"title": _text(page.get("title"), LABEL_CHARS), "site": _text(page.get("site"), LABEL_CHARS)}
    url = page.get("url")
    if isinstance(url, str) and len(url) <= URL_CHARS:
        shown["url"] = _text(url, URL_CHARS)
    return shown if any(shown.values()) else None


def _lost_its_words(step):
    return not step.get("label") and isinstance(step.get("kind"), str)


def _step(step):
    if not isinstance(step, dict):
        return None
    label = _text(step.get("label"), LABEL_CHARS)
    state = step.get("state")
    if state not in STATES or not (label.strip() or _lost_its_words(step)):
        return None
    shown = {"kind": _text(step.get("kind"), LABEL_CHARS), "label": label, "state": state,
             "ms": _number(step.get("ms"))}
    if detail := _text(step.get("detail"), DETAIL_CHARS):
        shown["detail"] = detail
    if (count := _number(step.get("count"))) is not None:
        shown["count"] = count
    if (results := _number(step.get("results"))) is not None:
        shown["results"] = results
    pages = step.get("pages")
    if found := [page for page in map(_page, pages[:MAX_PAGES] if isinstance(pages, list) else []) if page]:
        shown["pages"] = found
    return shown


def _settled(step):
    return {**step, "state": DONE if step["kind"] in MODEL_KINDS else FAILED}


class ReplySteps:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.began = clock()
        self.round = 0
        self.steps = {}
        self.unnumbered = {}

    def take(self, step):
        shown = _step(step)
        if shown is None:
            return None
        key = self._id_of(step, shown)
        known = self.steps.get(key)
        if known is None and len(self.steps) >= MAX_STEPS:
            return None
        shown["id"] = key
        if shown == known:
            return None
        self.steps[key] = shown
        return shown

    def _id_of(self, step, shown):
        number = _number(step.get("id"))
        if number is None or number >= UNNUMBERED_FROM:
            likeness = (self.round, shown["kind"], shown["label"], _number(step.get("start_ms")))
            number = self.unnumbered.setdefault(likeness, UNNUMBERED_FROM + len(self.unnumbered))
        return self.round * ROUND_SPAN + number

    def end_round(self, timeline):
        steps = timeline.get("steps") if isinstance(timeline, dict) else None
        final = [self.take(step) for step in steps[:MAX_STEPS]] if isinstance(steps, list) else []
        changed = {step["id"]: step for step in [*filter(None, final), *self._settle()]}
        self.round += 1
        return list(changed.values())

    def _settle(self):
        unfinished = [_settled(step) for step in self.steps.values() if step["state"] == RUNNING]
        self.steps.update({step["id"]: step for step in unfinished})
        return unfinished

    def finished(self):
        self._settle()
        if not self.steps:
            return None
        ms = _number((self.clock() - self.began) * MS_PER_SECOND) or 0
        timeline = {"steps": [self.steps[key] for key in sorted(self.steps)], "ms": ms}
        for bulky in ("pages", "detail"):
            if len(json.dumps(timeline, ensure_ascii=False)) <= MAX_STORED_CHARS:
                break
            timeline["steps"] = [{name: value for name, value in step.items() if name != bulky} for step in timeline["steps"]]
        return timeline
