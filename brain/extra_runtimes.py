import logging
import secrets
import threading
import time
from dataclasses import dataclass, field

import engine_extras
import engine_key
import settings_routes

from engine_extras import OK, Place, Trouble
from settings import ARTY_ENGINE_URL

log = logging.getLogger("brain")

ROUTE = ["v1", "engine", "extra-runtimes"]
CHECK, INSTALL, USE, NORMAL = "check", "install", "use", "normal"
AGREED = "agreed"
CHECK_SECONDS, CHANGE_SECONDS = 15, 15
INSTALL_SECONDS = 3 * 60 * 60
SHORT_WAIT_SECONDS = 2
QUESTION_SECONDS = 15 * 60
MOST_QUESTIONS = 8
MOST_MODEL_CHARS = 300
ASKS_FIRST = 428

NEEDS_MAIN_KEY = "only Arty's own key can see or change the engine's extra runtimes"
NO_SUCH_RUNTIME = "The engine doesn't list that runtime any more. Press Check again."
STILL_INSTALLING = "Another install is still running. Wait until it is done."
QUESTION_IS_OLD = "The engine wants to ask again before it installs this. Press Install again."
NOT_KNOWN_WHETHER = "The engine's answer can't be read, so Arty doesn't know whether it was installed. Press Check again."
STOPPED_EARLY = "The install stopped because of an error in Arty. Press Check again to see whether the engine finished it."
TERMS_NOT_TOLD = "The engine doesn't say how large the download is or which licence it has, so Arty won't install it."
VERSION_NOT_TOLD = "The engine doesn't give a plain version number for it, so Arty won't install it."
NOT_READY = "It isn't ready yet."
BAD_ACTION = "action must be check, install, use or normal"
BAD_ID = "id must be the id of a runtime on the list"
BAD_MODEL = "model must be the name of a model"


class NeedsYes(Exception):
    def __init__(self, message: str, agree: str):
        super().__init__(message)
        self.agree = agree


@dataclass(frozen=True)
class Question:
    id: str
    name: str
    words: str
    terms: str
    asked: float = field(default_factory=time.monotonic)


def the_engine() -> Place:
    return Place(ARTY_ENGINE_URL, engine_key.headers(ARTY_ENGINE_URL))


def outcome_of(question: Question) -> str:
    try:
        body = {"action": INSTALL, "id": question.id, AGREED: True, engine_extras.TERMS: question.terms}
        status, data = engine_extras.exchange(the_engine(), "POST", INSTALL_SECONDS, body)
    except Trouble as trouble:
        return str(trouble)
    if status == ASKS_FIRST:
        return QUESTION_IS_OLD
    if status >= 400:
        return str(engine_extras.refusal_of(status, data))
    try:
        answer = engine_extras.parsed(data) if status == OK else {}
    except Trouble:
        answer = {}
    return "" if answer.get("id") == question.id and answer.get("installed") is True else NOT_KNOWN_WHETHER


class Installs:
    def __init__(self):
        self.lock = threading.Lock()
        self.questions: dict[str, Question] = {}
        self.running: dict | None = None
        self.last: dict | None = None

    def refuse_a_second(self) -> None:
        with self.lock:
            if self.running:
                raise Trouble(409, STILL_INSTALLING)

    def ask(self, question: Question) -> str:
        token = secrets.token_urlsafe()
        with self.lock:
            self.questions[token] = question
            while len(self.questions) > MOST_QUESTIONS:
                self.questions.pop(next(iter(self.questions)))
        return token

    def answered(self, token, wanted: str) -> Question | None:
        with self.lock:
            question = self.questions.get(token) if isinstance(token, str) else None
            if question is None or question.id != wanted:
                return None
            del self.questions[token]
        return question if time.monotonic() - question.asked <= QUESTION_SECONDS else None

    def start(self, question: Question) -> bool:
        with self.lock:
            if self.running:
                raise Trouble(409, STILL_INSTALLING)
            self.running = {"id": question.id, "name": question.name}
        worker = threading.Thread(target=self.carry_out, args=(question,), name="extra-runtime", daemon=True)
        worker.start()
        worker.join(SHORT_WAIT_SECONDS)
        return not worker.is_alive()

    def carry_out(self, question: Question) -> None:
        message = STOPPED_EARLY
        try:
            message = outcome_of(question)
        finally:
            log.info("installing the extra runtime %s: %s", question.id, message or "done")
            with self.lock:
                self.running, self.last = None, {"id": question.id, "name": question.name, "ok": not message, "message": message}

    def shown(self) -> dict:
        with self.lock:
            return {"installing": self.running, "last_install": self.last}


installs = Installs()


def shown_models() -> list[dict]:
    return [{"name": model["name"], "label": model["label"]} for model in settings_routes.engine_view()["models"] if model["chats"]]


def without_terms(entry: dict) -> dict:
    return {name: value for name, value in entry.items() if name != engine_extras.TERMS}


def with_our_part(found: dict) -> dict:
    return {**found, "runtimes": [without_terms(entry) for entry in found["runtimes"]], **installs.shown(), "models": shown_models()}


def listing(model: str = "") -> dict:
    return with_our_part(engine_extras.runtimes_at(the_engine(), model))


def checked_again(model: str) -> dict:
    found = engine_extras.shown_list(*engine_extras.exchange(the_engine(), "POST", CHECK_SECONDS, {"action": CHECK}))
    return listing(model) if model else with_our_part(found)


def size_words(megabytes: int) -> str:
    return f"{megabytes} MB" if megabytes else "less than 1 MB"


def question_words(entry: dict) -> str:
    if entry["download_mb"] is None or not entry["licence"]:
        raise Trouble(409, TERMS_NOT_TOLD)
    if not entry["version"]:
        raise Trouble(409, VERSION_NOT_TOLD)
    told = [f'Install "{entry["name"]}" {entry["version"]}?',
            f'The engine says the download is {size_words(entry["download_mb"])} and its licence is "{entry["licence"]}".',
            f"It comes from {entry['official_project']}." if entry["official_project"] else "",
            *(engine_extras.in_its_words(note) for note in (entry["licence_notice"], entry["start_note"]) if note),
            "Nothing is installed until you say yes."]
    return " ".join(filter(None, told))


def pickable(wanted: str, model: str = "") -> dict:
    found = engine_extras.runtimes_at(the_engine(), model)
    if not found["switched_on"]:
        note = found["switch_note"]
        raise Trouble(409, f"{engine_extras.SWITCHED_OFF} {engine_extras.in_its_words(note)}" if note else engine_extras.SWITCHED_OFF)
    entry = next((entry for entry in found["runtimes"] if entry["id"] == wanted), None)
    if entry is None:
        raise Trouble(404, NO_SUCH_RUNTIME)
    if entry["greyed_out"]:
        raise Trouble(409, engine_extras.in_its_words(entry["why_not"]) if entry["why_not"] else engine_extras.A_LINE_IS_NOT_MET)
    return entry


def installable(wanted: str) -> dict:
    entry = pickable(wanted)
    if not entry["can_be_installed"]:
        raise Trouble(409, f"{NOT_READY} {engine_extras.in_its_words(entry['install_note'])}")
    return entry


def ask_first(entry: dict, words: str) -> None:
    status, data = engine_extras.exchange(the_engine(), "POST", CHANGE_SECONDS, {"action": INSTALL, "id": entry["id"]})
    if status == OK:
        raise Trouble(503, NOT_KNOWN_WHETHER)
    if status != ASKS_FIRST:
        raise engine_extras.refusal_of(status, data)
    raise NeedsYes(words, installs.ask(Question(entry["id"], entry["name"], words, entry[engine_extras.TERMS])))


def install(wanted: str, agreed) -> dict:
    installs.refuse_a_second()
    question = installs.answered(agreed, wanted)
    entry = installable(wanted)
    words = question_words(entry)
    if question is None or (question.words, question.terms) != (words, entry[engine_extras.TERMS]):
        ask_first(entry, words)
    return {"done": installs.start(question)}


def told_the_engine(body: dict, runtime: str) -> dict:
    status, data = engine_extras.exchange(the_engine(), "POST", CHANGE_SECONDS, body)
    if status != OK:
        raise engine_extras.refusal_of(status, data)
    if engine_extras.parsed(data).get("runtime") != runtime:
        raise Trouble(503, engine_extras.ANOTHER_PROGRAM)
    return {"done": True}


def use(wanted: str, model: str) -> dict:
    pickable(wanted, model)
    return told_the_engine({"action": USE, "id": wanted, "model": model}, wanted)


def model_in(raw, is_needed: bool) -> str:
    if raw in (None, "") and not is_needed:
        return ""
    if not isinstance(raw, str) or not raw.strip() or not raw.isprintable() or len(raw) > MOST_MODEL_CHARS:
        raise Trouble(400, BAD_MODEL)
    return raw


def id_in(raw) -> str:
    if not isinstance(raw, str) or not engine_extras.USABLE_ID.fullmatch(raw):
        raise Trouble(400, BAD_ID)
    return raw


def changed(body: dict) -> dict:
    action = body.get("action")
    if action == CHECK:
        return checked_again(model_in(body.get("model"), False))
    if action == INSTALL:
        return install(id_in(body.get("id")), body.get(AGREED))
    if action == USE:
        return use(id_in(body.get("id")), model_in(body.get("model"), True))
    if action == NORMAL:
        return told_the_engine({"action": NORMAL, "model": model_in(body.get("model"), True)}, NORMAL)
    raise Trouble(400, BAD_ACTION)


def answer(method: str, query: dict, body: dict | None) -> tuple[int, dict]:
    try:
        return 200, listing(model_in((query.get("model") or [""])[0], False)) if method == "GET" else changed(body or {})
    except NeedsYes as asked:
        return 409, {"error": {"message": str(asked), "type": "needs_approval", "agree": asked.agree}}
    except Trouble as trouble:
        return trouble.status, {"error": {"message": str(trouble)}}
