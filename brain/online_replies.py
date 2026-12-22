import contextlib
import contextvars
import logging
from dataclasses import dataclass, field

import engine_guard
import main_calls
import models
import online_calls
import online_models
import online_sharing
import turn_trace

from reply_rules import NOT_FOR_ME

log = logging.getLogger("brain.online_replies")

FALLBACK_KEY = "online_fallback"
HOME_MODEL_DOWN = "the home model isn't answering"
FINISHED_AT_HOME = "{label} {reason}" + online_sharing.NOTE_ENDS[0]
TAKEN_OVER = "The home model isn't answering, so {label}" + online_sharing.NOTE_ENDS[1]
LEFT_OUT = "{label} {unseen}," + online_sharing.LEFT_OUT_END
NOT_ALL_SEEN = "didn't see all of this chat"
NOT_SENT = "wasn't sent {kinds}"
CARRY_ON = ("Your reply was cut off part way. Carry on from exactly where it stopped. Don't repeat any of it and don't "
            "mention the break.")
NOTHING_TO_REPLAY = "an online model's prompt can't be replayed"


@dataclass
class TurnState:
    failed_label: str = ""
    failed_reason: str = ""
    written: str = ""
    sharing: online_sharing.Sharing = field(default_factory=online_sharing.Sharing)

    @property
    def fell_back(self) -> bool:
        return bool(self.failed_reason)

    def fall_back(self, choice: online_models.Choice, failure: online_calls.OnlineFailure) -> None:
        self.failed_label, self.failed_reason = choice.label, str(failure)


_turn: contextvars.ContextVar = contextvars.ContextVar("online_turn", default=None)


@contextlib.contextmanager
def tracked():
    with online_sharing.for_turn() as sharing:
        state = TurnState(sharing=sharing)
        token = _turn.set(state)
        try:
            yield state
        finally:
            _turn.reset(token)


def takes(url: str, body) -> bool:
    return (isinstance(body, dict) and main_calls.is_generation_call(url)
            and online_models.find(body.get("model")) is not None)


def owner_zone(config: dict):
    from prompting import local_zone

    return local_zone(config)


def for_the_home_model(config: dict, body: dict) -> dict:
    return models.for_runner(config, {**body, "model": config["model"], "keep_alive": config.get("keep_alive", "10m")})


def carrying_on(body: dict, written: str) -> dict:
    if not written.strip():
        return body
    return {**body, "messages": [*body["messages"], {"role": "assistant", "content": written},
                                 {"role": "user", "content": CARRY_ON}]}


def with_the_start(raw: dict, written: str) -> dict:
    if not written.strip():
        return raw
    message = raw.get("message") or {}
    return {**raw, "message": {**message, "content": written + (message.get("content") or "")}}


def finished_at_home(config: dict, body: dict, send_home, state: TurnState) -> dict:
    written = state.written
    raw = with_the_start(send_home(for_the_home_model(config, carrying_on(body, written))), written)
    state.written = ""
    return raw


def answered(body: dict, load_config, send_home, on_text=None) -> dict:
    config, state = load_config(), _turn.get() or TurnState()
    if state.fell_back:
        return finished_at_home(config, body, send_home, state)
    if body.get(engine_guard.NOT_STREAMED):
        raise ValueError(NOTHING_TO_REPLAY)
    choice = online_models.find(body["model"])
    if choice is None or not main_calls.is_a_reply():
        return send_home(for_the_home_model(config, body))
    heard = []

    def hearing(piece: str) -> None:
        heard.append(piece)
        on_text(piece)
    try:
        return online_calls.call(choice, body, owner_zone(config), hearing if on_text else None)
    except online_calls.OnlineFailure as failure:
        turn_trace.end_if_stopped(turn_trace.current())
        state.fall_back(choice, failure)
        log.warning("%s %s; finishing this reply on %s", choice.name, failure, config["model"])
    state.written = "".join(heard)
    return finished_at_home(config, body, send_home, state)


def with_line(answer: tuple, note: str) -> tuple:
    text, tools_used, raw, client_calls = answer
    says_it = not client_calls and text != NOT_FOR_ME
    return text + online_sharing.NOTE_START + note if says_it else text, tools_used, raw, client_calls


def with_note(answer: tuple, note: str, label: str, reason: str) -> tuple:
    text, tools_used, raw, client_calls = with_line(answer, note)
    return text, tools_used, {**(raw or {}), FALLBACK_KEY: {"model": label, "reason": reason}}, client_calls


def label_of(name: str) -> str:
    choice = online_models.find(name)
    return choice.label if choice else name.rsplit("/", 1)[-1]


def with_left_out_line(answer: tuple, state: TurnState) -> tuple:
    sharing = state.sharing
    unseen = [NOT_SENT.format(kinds=online_sharing.listed(sharing.kept_back, "the"))] if sharing.kept_back else []
    unseen += [NOT_ALL_SEEN] if sharing.left_out else []
    return with_line(answer, LEFT_OUT.format(label=label_of(sharing.model), unseen=" and ".join(unseen))) if unseen else answer


def reported(answer: tuple, state: TurnState) -> tuple:
    if not state.fell_back:
        return with_left_out_line(answer, state)
    note = FINISHED_AT_HOME.format(label=state.failed_label, reason=state.failed_reason)
    return with_note(answer, note, state.failed_label, state.failed_reason)


def reported_takeover(answer: tuple, state: TurnState, choice: online_models.Choice) -> tuple:
    if state.fell_back:
        return reported(answer, state)
    return with_note(with_left_out_line(answer, state), TAKEN_OVER.format(label=choice.label), choice.label, HOME_MODEL_DOWN)
