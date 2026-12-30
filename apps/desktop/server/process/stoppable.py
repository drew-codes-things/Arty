import queue
import threading

STOP_CHECK_SECONDS = 0.1
_END = object()
NOT_DONE = "not done: you pressed Stop first."
_here = threading.local()


class Stopped(Exception):
    pass


def is_stopped():
    work = getattr(_here, "work", None)
    return work is not None and work.is_stopped()


class AllowedStep:
    def __init__(self, label):
        self.label = label
        self.result = ""
        self.has_begun = False
        self.is_over = threading.Event()

    def run(self, act):
        self.has_begun = True
        self.result = act()
        self.is_over.set()
        return self.result


def allowed_step(label):
    step = AllowedStep(label)
    if work := getattr(_here, "work", None):
        work.allowed.append(step)
    return step


class StoppableWork:
    def __init__(self, is_stopped):
        self._was_stopped = is_stopped
        self._is_over = threading.Event()
        self.allowed = []
        self._asked = queue.SimpleQueue()
        self._answers = queue.SimpleQueue()
        threading.Thread(target=self._work, name="reply", daemon=True).start()

    def is_stopped(self):
        return self._is_over.is_set() or self._was_stopped()

    def _work(self):
        _here.work = self
        for step in iter(self._asked.get, None):
            try:
                self._answers.put((step(), None))
            except Exception as error:
                self._answers.put((None, error))

    def do(self, step):
        self._asked.put(step)
        while True:
            try:
                answer, error = self._answers.get(timeout=STOP_CHECK_SECONDS)
            except queue.Empty:
                if self.is_stopped():
                    raise Stopped from None
                continue
            if self.is_stopped():
                raise Stopped
            if error is not None:
                raise error
            return answer

    def each(self, pieces):
        while (piece := self.do(lambda: next(pieces, _END))) is not _END:
            yield piece

    def finish(self, last_step):
        self._is_over.set()
        self._asked.put(last_step)
        self._asked.put(None)
