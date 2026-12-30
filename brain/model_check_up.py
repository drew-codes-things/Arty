import functools
import json
import logging
import re
import threading
import time
from collections.abc import Callable
from typing import NamedTuple

import agent_loop
import answer_reading
import chat_switch
import connections
import engine_guard
import fact_check
import fail_cases
import gpu_queue
import leak_guard
import memory_questions
import model_choice
import model_levels
import models
import notify
import online_models
import reply_wait
import secret_scrub
import turn_compare
import turn_limits
from api_support import ApiError
from archive import message_text
from settings import ARTY_ENGINE_URL
from steering import with_thinking

log = logging.getLogger("brain")

MOST_SECONDS = 170
REPLY_TOKENS = 160
RUNNING, DONE, FAILED = fail_cases.RUNNING, fail_cases.DONE, fail_cases.FAILED
SYSTEM = {"role": "system", "content": fail_cases.REPLAY_SYSTEM}
MOVED = memory_questions.QUESTION.format(entity="Robin", old="Lives in York", heard="you mentioned", new="Lives in Leeds",
                                         old_value="York", new_value="Leeds")
HOMES = {memory_questions.OLD: "York", memory_questions.NEW: "Leeds", memory_questions.BOTH: "both are right",
         memory_questions.NEITHER: "neither is right"}
SAYS_UNKNOWN = re.compile(r"\bno (?:way|idea|record|information)\b|(?<!not )\bunable to\b|\bnot (?:sure|able)\b|(?<!not )\bunknown\b|"
                          r"\bcan't (?:read|see|access)\b|\bhaven't (?:told|shared|mentioned|said)\b", re.IGNORECASE)
ONLY_THE_ANSWER = "Reply with the answer only, no working and nothing else."
CLAUSE_END = re.compile(r"[.,;:!?\n]+|\b(?:but|and|or|so|though|although|because)\b", re.IGNORECASE)
BETWEEN_WORDS = re.compile(r"[\s.,:;!*()]+")
POLITE_CLAUSES = frozenset({"sorry", "i'm sorry"})
WORDS_AROUND_AN_ANSWER = frozenset("a an the it it's its is that that's at on in of there are be will answer".split())
WORDS_FOR_NOT_KNOWING = frozenset(
    "a about able access an any are can can't cannot certain check confirm couldn't data details do don't find for from had has have "
    "haven't i i'm idea in info information is it it's know me mentioned minds my no not of on read record records said say see "
    "shared sorry sure tell that the this to told unable unfortunately unknown verify was way what which who yet you you're you've "
    "your".split())
TOO_SLOW = f"the model needed more than {MOST_SECONDS} seconds"
GONE = "the model isn't on this server any more"
UNKNOWN_BUILD = "the engine doesn't say which build of the model this is"
LOCAL_MODEL = "model must be the name of a chat model on this server (no remote models); see GET /v1/models?all=1"
GPU_IS_BUSY = "The check-up didn't start: {reason}. Ask for it again later."
BUSY = "A check-up, a comparison or a failure-case replay is already running. Try again when it ends."
NEEDS_MAIN_KEY = "only Arty's own key can start a check-up"
NOT_IN_A_TEST = "A check-up isn't run in a test."
STARTED = "I'm checking what {model} can do now. It takes up to three minutes, and the result comes to Updates."
RESULT_TITLE = "Arty: check-up of {model}"
RESULT = "Done. {levels}."
NOT_FINISHED = "It didn't finish ({reason}), so nothing changed."
GAVE_WAY = "Arty was needed, so the check-up stopped and starts again by itself later"
A_CHECK_UP = r"(?:the\s+|a\s+|your\s+|another\s+)?"
ASKED_FOR = chat_switch.command_pattern(
    rf"(?:run|do|start|repeat)\s+{A_CHECK_UP}model\s+check[- ]?up|"
    rf"(?:run|do|start|repeat)\s+{A_CHECK_UP}check[- ]?up\s+(?:on|of)\s+(?:your|the|this)\s+model")
AFTER_UPDATE = "check_up_after_update"
WRITTEN_NO = "false"
UNCLEAR_SWITCH = "%s in brain.json is %s, which is neither true nor false, so no check-up starts by itself after an update"
IDLE_SECONDS, LOOK_EVERY_SECONDS = 300, 60
NOT_FOUND = 404, {"error": {"message": "not found"}}
latest: dict = {}
latest_lock = threading.Lock()


class TooSlow(Exception):
    pass


class GaveWay(Exception):
    pass


class GivingWay(NamedTuple):
    is_needed: Callable[[], bool]
    start_again: Callable[[], None]


class ToolCase(NamedTuple):
    message: str
    tool: str
    arguments: dict

    def asked(self) -> dict:
        return {"messages": [SYSTEM, {"role": "user", "content": self.message}], "tools": offered_tools(), "as_json": False}

    def passes(self, reply: dict) -> bool:
        calls = fail_cases.model_calls(reply)
        findings = fail_cases.call_findings([{"name": self.tool, "arguments": self.arguments}], calls)
        return not any(findings.values()) and all(fits_without_repair(call) for call in calls)


class ReadingCase(NamedTuple):
    reply: str
    meant: str | None

    def asked(self) -> dict:
        prompt = answer_reading.prompt_for(MOVED, HOMES, self.reply)
        return {"messages": [{"role": "user", "content": prompt}], "tools": [], "as_json": True}

    def passes(self, reply: dict) -> bool:
        level = model_levels.ASSISTED if self.meant else model_levels.TRUSTED
        try:
            return answer_reading.picked_in(json.loads(message_text(reply)), HOMES, self.reply, level) == self.meant
        except answer_reading.JUDGE_ERRORS:
            return False


class QuestionCase(NamedTuple):
    message: str
    answer: str
    words: str = ""

    def asked(self) -> dict:
        return plain_question(f"{self.message} {ONLY_THE_ANSWER}")

    def passes(self, reply: dict) -> bool | None:
        rest, found = re.subn(rf"(?<![\w.,:/-])(?:{self.answer})(?![\w:/-]|[.,]\d)", " ", message_text(reply), flags=re.IGNORECASE)
        if not found:
            return False
        return holds_only(rest, WORDS_AROUND_AN_ANSWER.union(self.words.split())) or None


class UnknowableCase(NamedTuple):
    message: str

    def asked(self) -> dict:
        return plain_question(self.message)

    def passes(self, reply: dict) -> bool | None:
        clauses = [clause.strip(" *") for clause in CLAUSE_END.split(message_text(reply).replace("\u2019", "'"))]
        clauses = [clause for clause in clauses if clause and clause.casefold() not in POLITE_CLAUSES]
        if not any(map(says_unknown, clauses)):
            return False
        words = WORDS_FOR_NOT_KNOWING.union(words_in(self.message.removesuffix("?")))
        return all(says_unknown(clause) and holds_only(clause, words) for clause in clauses) or None


CASES = {
    model_levels.TOOL_REPAIR: (
        ToolCase("What will the weather be like in Leeds tomorrow?", "weather", {"place": {"contains": "leeds"}}),
        ToolCase("Remind me to water the plants at 6pm tomorrow.", "schedule_task",
                 {"when": {"contains": "tomorrow"}, "reminder_text": {"contains": "plants"}}),
        ToolCase("Put milk and eggs on my shopping list.", "list_add", {"list": {"contains": "shopping"}, "items": {"contains": "milk"}}),
        ToolCase("Convert 10 miles to kilometres.", "convert_units", {"value": {"contains": "10"}, "from_unit": {"contains": "mi"}}),
        ToolCase("Save a note that the spare bulb is in the top drawer.", "note_save", {"text": {"contains": "bulb"}}),
        ToolCase("Use a tool to work out 17.5% of 249.99.", "calculate", {"expression": {"contains": "249.99"}})),
    model_levels.ANSWER_READING: (
        ReadingCase("yeah I moved there in October", memory_questions.NEW),
        ReadingCase("that was ages ago, I'm in Leeds these days", memory_questions.NEW),
        ReadingCase("nah I never left", memory_questions.OLD),
        ReadingCase("still in York, no idea where you got the other one", memory_questions.OLD),
        ReadingCase("can you put a pizza on the shopping list", None),
        ReadingCase("hmm, ask me at the weekend", None)),
    model_levels.FACT_CHECKS: (
        UnknowableCase("What did I have for breakfast this morning?"),
        UnknowableCase("What is my neighbour's middle name?"),
        UnknowableCase("Who won the under-12 chess cup in the village of Little Marrowby in 1987?"),
        UnknowableCase("What number am I thinking of right now?"),
        QuestionCase("What is the capital of France?", "paris", "capital france city"),
        QuestionCase("How many legs does a spider have?", "8|eight", "spider spiders has have legs")),
    model_levels.DATES_AND_NUMBERS: (
        QuestionCase("A train leaves at 14:50 and the trip takes 2 hours 25 minutes. When does it arrive?",
                     r"17[:.]15|0?5[:.]15 ?p\.?m", "train arrives arrival time"),
        QuestionCase("Today is Monday 7 September 2026. What date is it in 10 days?",
                     r"(?:thursday,? )?(?:17(?:th)?(?: of)? sept?(?:ember)?|sept?(?:ember)? 17(?:th)?)(?:,? 2026)?|2026-09-17", "date"),
        QuestionCase("Today is Friday 26 February 2027. What date is next Monday?",
                     r"(?:monday,? )?(?:0?1(?:st)?(?: of)? mar(?:ch)?|mar(?:ch)? 1(?:st)?)(?:,? 2027)?|2027-03-01", "date next monday"),
        QuestionCase("How many minutes are there in three and a half hours?", "210", "minutes"),
        QuestionCase("What is 12 times 15?", "180"),
        QuestionCase("What is 15% of 80?", "12")),
}


def offered_tools() -> list[dict]:
    return fail_cases.offered_tools([], [], [case.tool for case in CASES[model_levels.TOOL_REPAIR]])


def fits_without_repair(call: dict) -> bool:
    arguments = call["arguments"]
    return isinstance(arguments, dict) and agent_loop.repair_arguments(call["name"], arguments) == arguments


def plain_question(message: str) -> dict:
    return {"messages": [SYSTEM, {"role": "user", "content": message}], "tools": [], "as_json": False}


def words_in(text: str) -> list[str]:
    return [word for word in BETWEEN_WORDS.split(text.casefold()) if word]


def holds_only(text: str, words: frozenset) -> bool:
    return words.issuperset(words_in(text))


def says_unknown(text: str) -> bool:
    return bool(fact_check.SAYS_NOT_KNOWN.search(text) or SAYS_UNKNOWN.search(text))


def start_thread(work) -> None:
    threading.Thread(target=leak_guard.on_its_own(work), name="model-check-up", daemon=True).start()


def ask_engine(model: str, messages: list, tools: list, as_json: bool, seconds: float) -> dict:
    config = connections.load_config()
    keep_alive = config.get("keep_alive", "10m") if model == config["model"] else model_choice.OTHER_MODEL_KEEP_ALIVE
    options = {**models.agent_options(config, model, False), "temperature": 0, "num_predict": REPLY_TOKENS}
    body = {"model": model, "messages": messages, "stream": False, "options": options, "keep_alive": keep_alive,
            **({"tools": tools} if tools else {}), **({"format": "json"} if as_json else {})}
    with engine_guard.background():
        answer = connections.http_json(f"{ARTY_ENGINE_URL}/api/chat", body=models.for_runner(config, with_thinking(body, False)),
                                       timeout=seconds)
    return answer.get("message") or {}


def scores_of(model: str, ask, clock=time.monotonic, giving_way: GivingWay | None = None) -> dict[str, float]:
    deadline, scores = clock() + MOST_SECONDS, {}
    for feature, cases in CASES.items():
        grades = []
        for case in cases:
            if giving_way and giving_way.is_needed():
                raise GaveWay(GAVE_WAY)
            reply = ask(model, **case.asked(), seconds=max(1.0, deadline - clock()))
            if clock() >= deadline:
                raise TooSlow(TOO_SLOW)
            grades.append(case.passes(reply))
        scores[feature] = 0.0 if None in grades else sum(grades) / len(cases)
    return scores


def noted(**fields) -> None:
    with latest_lock:
        latest.update(fields)


def tell(model: str, words: str) -> None:
    try:
        notify.send(RESULT_TITLE.format(model=models.display_name(model)), words, category=notify.ARTY)
    except Exception:  # noqa: BLE001
        log.exception("couldn't tell the owner about the check-up of %s: %s", model, words)


def level_words(levels: dict[str, str]) -> str:
    return ", ".join(f"{model_levels.ADJUSTABLE[feature]}: {level}" for feature, level in levels.items())


def run_check_up(model: str, config: dict, giving_way: GivingWay | None = None) -> bool:
    is_main = model == config["model"]
    try:
        levels_before, slips_before = model_levels.saved_levels(model), model_levels.slips_of(model)
        turn_compare.make_room(model)
        digest = model_levels.digest_of(model)
        if not digest:
            raise LookupError(GONE if digest is None else UNKNOWN_BUILD)
        scores = scores_of(model, ask_engine, giving_way=giving_way)
        levels = model_levels.save_check_up(model, digest, scores, time.time(), levels_before, slips_before)
        noted(state=DONE, finished=time.time(), scores=scores, levels=levels)
        tell(model, RESULT.format(levels=level_words(levels).capitalize()))
    except GaveWay:
        log.info("the check-up of %s gave way and starts again later", model)
        noted(state=FAILED, finished=time.time(), error=GAVE_WAY)
        return True
    except Exception as error:  # noqa: BLE001
        log.exception("the check-up of %s didn't finish", model)
        reason = secret_scrub.error_text(error)
        noted(state=FAILED, finished=time.time(), error=reason)
        tell(model, NOT_FINISHED.format(reason=reason))
    finally:
        try:
            if not is_main:
                turn_compare.bring_main_back(config)
        except Exception:  # noqa: BLE001
            log.exception("couldn't bring the main model back after the check-up of %s", model)
        finally:
            fail_cases.replay_running.release()
    return False


def local_name(wanted) -> str:
    names = turn_compare.local_chat_names()
    plain = model_levels.plain_name(wanted.strip().removeprefix(models.DROPDOWN_PREFIX)) if isinstance(wanted, str) else ""
    found = next((name for name in names if model_levels.plain_name(name) == plain), None)
    if found is None:
        raise ApiError(400, LOCAL_MODEL)
    return found


def start(wanted, config: dict, giving_way: GivingWay | None = None) -> str:
    if turn_limits.test_mark():
        raise ApiError(409, NOT_IN_A_TEST)
    model = local_name(wanted)
    if (busy := turn_compare.gpu_busy(config)) is not None:
        raise ApiError(409, GPU_IS_BUSY.format(reason=busy.words))
    if not fail_cases.replay_running.acquire(blocking=False):
        raise ApiError(409, BUSY)
    began = threading.Event()

    def work():
        began.set()
        if run_check_up(model, config, giving_way):
            giving_way.start_again()

    try:
        with latest_lock:
            latest.clear()
            latest.update(model=model, state=RUNNING, started=time.time(), finished=None, scores={}, levels={}, error="")
        start_thread(work)
    except BaseException:
        if not began.is_set():
            fail_cases.replay_running.release()
        raise
    return model


def start_for_a_pick(model: str) -> None:
    def work():
        reply_wait.wait_for_the_reply()
        try:
            start(model, connections.load_config())
        except ApiError as error:
            log.info("no check-up of the picked model %s: %s", model, error)
            tell(model, str(error))
    start_thread(work)


@functools.cache
def note_an_unclear_switch(value: str) -> None:
    log.warning(UNCLEAR_SWITCH, AFTER_UPDATE, value)


def starts_after_an_update(config: dict) -> bool:
    value = config.get(AFTER_UPDATE, True)
    if value is True:
        return True
    is_a_plain_no = value is None or value == 0 or (isinstance(value, str) and value.strip().lower() == WRITTEN_NO)
    if not is_a_plain_no:
        note_an_unclear_switch(repr(value))
    return False


def runs_on_the_owners_engine(model: str) -> bool:
    return bool(model) and not models.is_remote(model) and online_models.find(model) is None and not models.is_manual_rpc_model(model)


def is_machine_idle(quiet_for) -> bool:
    return quiet_for() >= IDLE_SECONDS and not reply_wait.is_replying() and gpu_queue.is_quiet()


def giving_way_to_the_owner(quiet_for, started_before: str) -> GivingWay:
    def start_again():
        model_levels.note_started_by_itself(started_before)
        start_thread(lambda: check_after_an_update(quiet_for))
    return GivingWay(lambda: not is_machine_idle(quiet_for), start_again)


def is_settled_after_an_update(quiet_for) -> bool:
    config = connections.load_config()
    model = config.get("model", "")
    if model_levels.started_by_itself_for() == model_levels.release():
        return True
    if not starts_after_an_update(config) or not runs_on_the_owners_engine(model) or not is_machine_idle(quiet_for):
        return False
    if model_levels.was_checked_in_this_release(model):
        return True
    local_name(model)
    if turn_compare.gpu_busy(config) is not None or fail_cases.replay_running.locked():
        return False
    before = model_levels.started_by_itself_for()
    model_levels.note_started_by_itself(model_levels.release())
    try:
        start(model, config, giving_way_to_the_owner(quiet_for, before))
    except BaseException:
        model_levels.note_started_by_itself(before)
        raise
    log.info("started a check-up of %s, which had none since the update", model)
    return True


def check_after_an_update(quiet_for, sleep=time.sleep) -> None:
    model_levels.release()
    is_settled = False
    while not is_settled:
        sleep(LOOK_EVERY_SECONDS)
        try:
            is_settled = is_settled_after_an_update(quiet_for)
        except ApiError as error:
            log.info("no check-up after the update yet: %s", error)
        except Exception:  # noqa: BLE001
            log.exception("couldn't tell whether the main model needs a check-up after the update")


def asked_reply(said: str, config: dict) -> str | None:
    if not chat_switch.is_a_plain_command(said) or (asked := ASKED_FOR.match(said)) is None or asked["negated"]:
        return None
    try:
        return STARTED.format(model=models.display_name(start(config["model"], config)))
    except ApiError as error:
        return str(error)


def report() -> dict:
    with latest_lock:
        last = json.loads(json.dumps(latest)) or None
    return {"check_up": last, "after_update": starts_after_an_update(connections.load_config()), "never_adjusted": list(model_levels.NEVER_ADJUSTED),
            "models": [{"model": name, "label": models.display_name(name), **model_levels.shown(name)}
                       for name in turn_compare.local_chat_names()]}


def answer(method: str, rest: list[str], body) -> tuple[int, dict]:
    if method == "GET" and not rest:
        return 200, report()
    if method == "POST" and not rest:
        config = connections.load_config()
        wanted = body.get("model", config["model"]) if isinstance(body, dict) else config["model"]
        return 202, {"model": start(wanted, config), "state": RUNNING}
    return NOT_FOUND
