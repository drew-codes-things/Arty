import contextlib
import contextvars
import functools
import http.client
import logging
from dataclasses import dataclass, field

import engine_guard
import main_calls
import models
import online_calls
import online_models
import online_sharing
import online_trust
import reply_steps
import step_words
import turn_limits
import turn_trace

from reply_rules import NOT_FOR_ME

log = logging.getLogger("brain.online_replies")

FALLBACK_KEY = "online_fallback"
TRUST_KEY = "online_trust"
TRUST_LINES = "online_trust_lines"
NOTES_KEY = "online_notes"
HOME_MODEL = "the home model"
HOME_MODEL_DOWN = "the home model isn't answering"
FINISHED_AT_HOME = "{label} {reason}" + online_sharing.NOTE_ENDS[0]
TAKEN_OVER = "The home model isn't answering, so {label}" + online_sharing.NOTE_ENDS[1]
LEFT_OUT = "{label} {unseen}," + online_sharing.LEFT_OUT_END
PICK_IT, ASK_LATER = (end.removesuffix(")") for end in online_sharing.REFUSED_ENDS)
REFUSED = "{label} may only look things up on the web and work things out, so this wasn't done: {things}."
REFUSED_AT_HOME = ("This message was for {label}, so only looking things up on the web and working things out was allowed. This wasn't "
                   "done: {things}.")
HOME_CAN = online_sharing.OWN_MODEL_START + "{home} can do that:" + PICK_IT
HOME_CAN_LATER = online_sharing.OWN_MODEL_START + "{home} can do that once it is answering:" + ASK_LATER
SENT_TO_A_TRUSTED_MODEL = ("This chat, and what I remembered or looked up for it, was sent to {provider}, as {label}"
                           + online_sharing.TRUSTED_END)
TRUST_LOST = "{reason}" + online_sharing.TRUST_LOST_END
NOT_ALL_SEEN = "didn't see all of this chat"
NOT_SENT = "wasn't sent {kinds}"
CARRY_ON = ("Your reply was cut off part way. Carry on from exactly where it stopped. Don't repeat any of it and don't "
            "mention the break.")
NOBODY_ANSWERED = "Neither the online model nor the home model could answer just now. Try again in a moment."
UNEXPLAINED_FAILURES = (OSError, ValueError, http.client.HTTPException)
NO_HOME_MODEL = "the main model is an online one, so there is no home model to finish this"
NOTHING_TO_REPLAY = "an online model's prompt can't be replayed"


@dataclass(frozen=True)
class SetUpAtHome:
    config: dict = field(default_factory=dict)
    instructions: str = ""
    instead_of: str = ""


@dataclass
class TurnState:
    failed_label: str = ""
    failed_reason: str = ""
    written: str = ""
    is_takeover: bool = False
    set_up_at_home: SetUpAtHome = SetUpAtHome()
    sharing: online_sharing.Sharing = field(default_factory=online_sharing.Sharing)
    trust: online_trust.Trust = field(default_factory=online_trust.Trust)

    @property
    def fell_back(self) -> bool:
        return bool(self.failed_reason)

    def fall_back(self, choice: online_models.Choice, failure: online_calls.OnlineFailure) -> None:
        self.failed_label, self.failed_reason = choice.label, str(failure)


_turn: contextvars.ContextVar = contextvars.ContextVar("online_turn", default=None)


@contextlib.contextmanager
def tracked(said=(), is_takeover: bool = False):
    with online_sharing.for_turn() as sharing, online_trust.for_turn(may_be_given=not is_takeover) as trust:
        sharing.said = list(said)
        state = TurnState(sharing=sharing, is_takeover=is_takeover, trust=trust)
        token = _turn.set(state)
        try:
            yield state
        finally:
            _turn.reset(token)


def takes(url: str, body) -> bool:
    return (isinstance(body, dict) and main_calls.is_generation_call(url)
            and online_models.find(body.get("model")) is not None)


def keep_the_set_up_for_home(config: dict, instructions: str, instead_of: str) -> None:
    if (state := _turn.get()) is not None:
        state.set_up_at_home = SetUpAtHome(config, instructions, instead_of)


def with_the_set_up_for_home(body: dict, set_up: SetUpAtHome) -> dict:
    from prompting import allow_own_instructions

    if not set_up.instead_of:
        return body
    allow_own_instructions(set_up.config)
    return {**body, "messages": [{**message, "content": message["content"].replace(set_up.instead_of, set_up.instructions, 1)}
                                 if message.get("role") == "system" else message for message in body["messages"]]}


def refuses_tools(model: str, refused_this_turn: bool) -> bool:
    state, choice = _turn.get(), online_models.find(model)
    is_at_home = state is not None and state.fell_back
    return choice is not None and not is_at_home and (refused_this_turn or online_calls.refuses_tools(choice))


def remember_refused_tools(model: str, raw: dict) -> None:
    choice = online_models.find(model)
    if choice is not None and raw.get("model") == choice.name:
        online_calls.remember_refused_tools(choice)


def owner_zone(config: dict):
    from prompting import local_zone

    return local_zone(config)


def for_the_home_model(config: dict, body: dict) -> dict:
    if online_models.find(config["model"]) is not None:
        raise online_sharing.MustStayHome(NO_HOME_MODEL)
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
    asked = with_the_set_up_for_home(carrying_on(body, written), state.set_up_at_home)
    raw = with_the_start(send_home(for_the_home_model(config, asked)), written)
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


def is_words_in_a_list(data) -> bool:
    return isinstance(data, list) and bool(data) and all(isinstance(part, str) for part in data)


def is_for_a_program(text: str) -> bool:
    from crisis import data_in

    data = data_in(text)
    return turn_limits.wants_data() or data is not None and not is_words_in_a_list(data)


def with_note_beside_it(raw: dict | None, note: str) -> dict:
    with reply_steps.step(step_words.NOTES_FOR_YOU, step_words.plain(note)):
        return {**(raw or {}), NOTES_KEY: [*(raw or {}).get(NOTES_KEY, []), note]}


def with_line(answer: tuple, note: str) -> tuple:
    text, tools_used, raw, client_calls = answer
    if client_calls or text == NOT_FOR_ME:
        return answer
    if is_for_a_program(text):
        return text, tools_used, with_note_beside_it(raw, f"({note}"), client_calls
    return online_sharing.with_note_to_the_person(text, note), tools_used, raw, client_calls


def with_note(answer: tuple, note: str, label: str, reason: str) -> tuple:
    text, tools_used, raw, client_calls = with_line(answer, note)
    return text, tools_used, {**(raw or {}), FALLBACK_KEY: {"model": label, "reason": reason}}, client_calls


def label_of(name: str) -> str:
    choice = online_models.find(name)
    return choice.label if choice else name.rsplit("/", 1)[-1]


def refusal_wording(state: TurnState) -> str:
    if state.fell_back:
        return REFUSED_AT_HOME + HOME_CAN
    return REFUSED + (HOME_CAN_LATER if state.is_takeover else HOME_CAN)


def told_what_was_refused(model: str, tools: list[str], config: dict) -> str:
    things = list(dict.fromkeys(step_words.words_for(tool).doing for tool in tools))
    wording = refusal_wording(_turn.get() or TurnState())
    told = wording.format(label=label_of(model), things=", ".join(thing[0].lower() + thing[1:] for thing in things),
                          home=models.own_model_label(config))
    online_sharing.tell_the_person(told)
    return told


def with_refused_line(answer: tuple, state: TurnState) -> tuple:
    refused = state.sharing.refused
    return with_line(answer, f"{refused})") if refused and refused not in answer[0] else answer


def with_left_out_line(answer: tuple, state: TurnState) -> tuple:
    sharing = state.sharing
    unseen = [NOT_SENT.format(kinds=online_sharing.listed(sharing.kept_back, "the"))] if sharing.kept_back else []
    unseen += [NOT_ALL_SEEN] if sharing.left_out else []
    return with_line(answer, LEFT_OUT.format(label=label_of(sharing.model), unseen=" and ".join(unseen))) if unseen else answer


def with_trust_lines(answer: tuple, state: TurnState) -> tuple:
    trust = state.trust
    if trust.choice is None or not (trust.was_sent or trust.lost):
        return answer
    label, provider = trust.choice.label, trust.choice.provider_name
    lines = [TRUST_LOST.format(reason=trust.lost.format(label=label))] if trust.lost else []
    lines += [SENT_TO_A_TRUSTED_MODEL.format(provider=provider, label=label)] if trust.was_sent else []
    text, tools_used, raw, client_calls = answer
    answer = text, tools_used, {**(raw or {}), TRUST_KEY: {"model": label, "provider": provider, "was_sent": trust.was_sent,
                                                          "is_lost": bool(trust.lost)}, TRUST_LINES: lines}, client_calls
    return functools.reduce(with_line, lines, answer)


def with_where_it_went(text: str, tools_used: list, raw: dict | None, client_calls: list | None) -> str:
    told = "\n".join([text, *(raw or {}).get(NOTES_KEY, [])])
    missing = [line for line in (raw or {}).get(TRUST_LINES, []) if line not in told]
    return functools.reduce(with_line, missing, (text, tools_used, raw, client_calls))[0]


def told_after_a_failure(error: Exception, state: TurnState) -> tuple:
    if isinstance(error, UNEXPLAINED_FAILURES) and not isinstance(error, main_calls.MainModelDown):
        log.error("a reply failed after something was sent online", exc_info=error)
        return with_trust_lines((NOBODY_ANSWERED, [], {}, None), state)
    told = with_trust_lines((str(error), [], {}, None), state)
    if isinstance(error, turn_trace.StoppedByTheUser):
        error.report = told[2]
    if isinstance(error, main_calls.MainModelDown):
        return told
    error.args = told[:1]
    raise error


def who_asks_for_tools(model: str) -> str:
    state = _turn.get()
    if state is None or not state.fell_back or online_models.find(model) is None:
        return model
    main = main_calls.read_main()
    return main.name if main else HOME_MODEL


def reported(answer: tuple, state: TurnState) -> tuple:
    answer = with_trust_lines(with_refused_line(answer, state), state)
    if not state.fell_back:
        return with_left_out_line(answer, state)
    note = FINISHED_AT_HOME.format(label=state.failed_label, reason=state.failed_reason)
    return with_note(answer, note, state.failed_label, state.failed_reason)


def reported_takeover(answer: tuple, state: TurnState, choice: online_models.Choice) -> tuple:
    if state.fell_back:
        return reported(answer, state)
    answer = with_left_out_line(with_trust_lines(with_refused_line(answer, state), state), state)
    return with_note(answer, TAKEN_OVER.format(label=choice.label), choice.label, HOME_MODEL_DOWN)
