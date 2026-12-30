import contextlib
import time

MS_PER_SECOND = 1000
MOST_KEPT = 20
CAPTURE, SENDING, WAITING, MODEL_LOAD, READING, ANSWER, TOTAL = (
    "capture", "sending", "waiting", "model_load", "reading", "answer", "total")
FROM_THE_BRAIN = {MODEL_LOAD: "model_load", READING: "prompt_eval", ANSWER: "writing"}

_kept = []
_asked = {}


def _ms(seconds):
    return max(0, round(seconds * MS_PER_SECOND))


def _whole(value):
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def stages(capture_seconds, asked_seconds=None, report=None):
    captured = _ms(capture_seconds)
    if asked_seconds is None:
        return {CAPTURE: captured, TOTAL: captured}
    asked = _ms(asked_seconds)
    told = report.get("look_ms") if isinstance(report, dict) else None
    told = told if isinstance(told, dict) else {}
    on_the_brain = _whole(told.get("total"))
    engine = {name: _whole(told.get(source)) for name, source in FROM_THE_BRAIN.items()}
    measured = {CAPTURE: captured, SENDING: None if on_the_brain is None else max(0, asked - on_the_brain),
                WAITING: None if on_the_brain is None or None in engine.values() else max(0, on_the_brain - sum(engine.values())),
                **engine, TOTAL: captured + asked}
    return {name: taken for name, taken in measured.items() if taken is not None}


@contextlib.contextmanager
def asking():
    started = time.monotonic()
    answer = {"report": None}
    try:
        yield answer
    finally:
        _asked.update(seconds=time.monotonic() - started, report=answer["report"])


def keep(capture_seconds):
    measured = stages(capture_seconds, _asked.get("seconds"), _asked.get("report"))
    _asked.clear()
    _kept.append(measured)
    del _kept[:-MOST_KEPT]
    return measured


def start():
    _asked.clear()


def forget():
    _kept.clear()


def taken():
    looks = list(_kept)
    _kept.clear()
    return looks


def in_words(measured):
    return ", ".join(f"{name} {ms} ms" for name, ms in measured.items())
