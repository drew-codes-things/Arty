import contextlib
import contextvars
import re
from collections.abc import Callable
from dataclasses import dataclass

import archive
import later_queue
import online_typed
import pc_jobs
import remote_sessions
import turn_limits
import who_typed
from api_support import ApiError
from archive import message_text

TOOL = pc_jobs.TOOL
MY_PC = r"(?:my|the) (?:pc|computer|desktop|laptop)"
OPENING = r"\s*(?:(?:hey|hi|ok|okay) arty[\s,.:!-]+)?(?:please\s+|(?:can|could|would) you\s+(?:please\s+)?)?"
START_THIS = r"(?:do|run|start) (?:this|that|it)(?: job| task)?"
ON_MY_PC = re.compile(rf"{OPENING}(?:{START_THIS} on {MY_PC}\s*[:,]|on {MY_PC}\s*:)\s*(?P<task>\S.*)", re.IGNORECASE | re.DOTALL)
ON_A_NAMED_PC = re.compile(rf"{OPENING}(?:{START_THIS} )?on (?P<name>[^\n:]{{1,60}}?)\s*:\s*(?P<task>\S.*)", re.IGNORECASE | re.DOTALL)
BARE = re.compile(rf"{OPENING}{START_THIS} on {MY_PC}(?: please)?\W*", re.IGNORECASE)
HELP = 'Say what to do in the same message, like "Do this on my PC: tidy my downloads folder".'
OFFER_END = "Want me to start it when it's back?"
OFFER = "{pc} is off or asleep, or Arty isn't open on it, so nothing has started. " + OFFER_END
SENT = "Sent to {pc}. I'll put the result here when it's done."
WAITS = "OK. It starts when {pc} is back, within {hours} hours. Nothing has started yet."
_asker: contextvars.ContextVar = contextvars.ContextVar("pc_job_asker", default=lambda: None)
_turn: contextvars.ContextVar = contextvars.ContextVar("pc_job_turn", default="")


@dataclass(frozen=True)
class Wanted:
    task: str
    pc_id: str = ""


@contextlib.contextmanager
def asked_by(find_caller: Callable[[], remote_sessions.Caller | None], turn: str = ""):
    asker, asking_turn = _asker.set(find_caller), _turn.set(turn)
    try:
        yield
    finally:
        _asker.reset(asker)
        _turn.reset(asking_turn)


def asker() -> remote_sessions.Caller | None:
    return _asker.get()()


def request_in(said: str) -> Wanted | None:
    if found := ON_MY_PC.fullmatch(said):
        return Wanted(found["task"].strip()) if pc_jobs.known_pcs() else None
    if (found := ON_A_NAMED_PC.fullmatch(said)) is None:
        return None
    named = [pc for pc in pc_jobs.known_pcs() if pc.name.casefold() == found["name"].strip().casefold()]
    return Wanted(found["task"].strip(), named[0].id) if len(named) == 1 else None


def is_own_offer(text: str) -> bool:
    return text.strip() in {OFFER.format(pc=pc.name) for pc in pc_jobs.known_pcs()}


def typed_without_a_quote(message: dict) -> str:
    said = online_typed.only_typed_text(message)
    return "" if who_typed.split_text(said).quotes else said


def accepted_offer(said: str, messages: list) -> Wanted | None:
    turns = [message for message in messages if message.get("role") in ("user", "assistant")]
    if len(turns) < 3 or not later_queue.YES.match(said):
        return None
    asked, offer = turns[-3], turns[-2]
    if asked["role"] != "user" or offer["role"] != "assistant" or not is_own_offer(message_text(offer)):
        return None
    return request_in(typed_without_a_quote(asked))


def sent(wanted: Wanted, config: dict, caller: remote_sessions.Caller, may_wait: bool) -> str:
    made = pc_jobs.ask(config, caller, wanted.task, archive.current_chat.get(), may_wait, wanted.pc_id, _turn.get())
    if made is None:
        return OFFER.format(pc=pc_jobs.chosen_pc(wanted.pc_id).name)
    if pc_jobs.Pc(made["pc"], made["pc_name"]).is_here:
        return SENT.format(pc=made["pc_name"])
    return WAITS.format(pc=made["pc_name"], hours=pc_jobs.LONGEST_WAIT_HOURS)


def reply_to(messages: list, config: dict) -> str | None:
    said = typed_without_a_quote(messages[-1])
    if BARE.fullmatch(said):
        return HELP if pc_jobs.known_pcs() else None
    accepted = accepted_offer(said, messages)
    wanted = accepted or request_in(said)
    if wanted is None or (caller := asker()) is None:
        return None
    if turn_limits.is_private():
        return pc_jobs.PRIVATE
    try:
        return sent(wanted, config, caller, may_wait=accepted is not None)
    except ApiError as refused:
        return str(refused)
