import logging

import archive
import auto_choice
import coding
import connections
import later_queue
import main_calls
import models
import online_doubt
import online_models
import online_replies
import online_sharing
import online_trust
import online_typed
import person_memory
import question_kinds
import quick_first
import turn_fixes
import turn_limits

from api_support import ApiError
from model_choice import ENGINE_DOWN
from reply_rules import user_words
from shortcuts import KEPT_HOME_BY_A_RULE, needs_owner_data
from steering import HARD_REQUEST, MULTI_STEP_REQUEST, with_plain_quotes

log = logging.getLogger("brain.online_choice")

HARD_KINDS = ("quiz", "puzzle")
ONLINE_ROLES = frozenset({auto_choice.CHAT, auto_choice.CODE})
CHAT_ROLES = frozenset({"user", "assistant"})


def is_hard(said: str) -> bool:
    said = with_plain_quotes(coding.classified_part(said))
    return bool(HARD_REQUEST.search(said) or MULTI_STEP_REQUEST.search(said)) or coding.is_big_job(said) \
        or question_kinds.needs_reasoning(said, HARD_KINDS)


def is_only_text(message: dict) -> bool:
    content = message.get("content")
    parts = content if isinstance(content, list) else []
    return isinstance(content, str) or bool(parts) and all(isinstance(part, dict) and part.get("type") == "text" for part in parts)


def was_only_typed(message: dict) -> bool:
    text = online_typed.BATTERY_NOTE.sub("", archive.message_text(message))
    return " ".join(online_typed.words_of(message)).strip() == text.strip()


def is_plain_chat(message: dict) -> bool:
    is_safe = message.get("role") in CHAT_ROLES and not message.get("tool_calls") and is_only_text(message)
    return is_safe and (message["role"] != "user" or was_only_typed(message))


def holds_only_the_chat(messages: list[dict], client: str, client_tools: list | None) -> bool:
    if turn_limits.is_private() or client_tools or client == later_queue.LATER_CLIENT or turn_fixes.is_fixed_turn():
        return False
    return bool(messages) and messages[-1].get("role") == "user" and all(map(is_plain_chat, messages))


def typed_by_the_person(messages: list[dict]) -> list[str]:
    return ["\n".join(pieces) for pieces in online_typed.in_each_message(messages)]


def for_a_hard_question(config: dict, role: str, said: str, messages: list[dict], client: str, client_tools: list | None) -> str:
    choice = online_models.auto_choice()
    if choice is None or not is_hard(said):
        return ""
    may_go = may_go_online(config, choice, role, said, messages, client, client_tools, typed_by_the_person(messages))
    return f"{models.DROPDOWN_PREFIX}{choice.name}" if may_go else ""


def rules_that_keep_home(config: dict):
    import routing_rules

    rules = routing_rules.rules_in(config)
    return lambda said: routing_rules.ONLINE in routing_rules.refused_targets(rules, said)


def a_rule_keeps_it_home(config: dict, messages: list[dict]) -> bool:
    return rules_that_keep_home(config)(person_memory.user_texts(messages))


def is_picked_by_hand(config: dict, requested_model: str) -> bool:
    picked = requested_model.removeprefix(models.DROPDOWN_PREFIX)
    return picked != requested_model and main_calls.same_model(config["model"], picked)


def is_kept_apart(messages: list[dict], client: str) -> bool:
    is_heard_by_others = person_memory.is_shared_place(messages) or person_memory.passes_on_other_words(messages)
    return is_heard_by_others or turn_limits.is_private() or bool(turn_limits.test_mark()) or client == later_queue.LATER_CLIENT


def give_the_trust(config: dict, messages: list[dict], requested_model: str, client: str) -> None:
    if not models.is_remote(config["model"]) or not is_picked_by_hand(config, requested_model):
        return
    if not is_kept_apart(messages, client) and not a_rule_keeps_it_home(config, messages):
        online_trust.give(config["model"])


def must_stay_home(config: dict, messages: list[dict], requested_model: str) -> bool:
    if not models.is_remote(config["model"]):
        return False
    if not is_picked_by_hand(config, requested_model) and a_rule_keeps_it_home(config, messages):
        log.info("a remote model was set up for something that one of the owner's rules keeps home")
        return True
    online_sharing.rules_let_it_go_to(config["model"])
    return False


def kept_home_reply(config: dict) -> str:
    import routing_rules

    bans_everything = routing_rules.bans_everything(routing_rules.rules_in(config))
    return f"{KEPT_HOME_BY_A_RULE} {routing_rules.NOTHING_GOES_ONLINE}" if bans_everything else KEPT_HOME_BY_A_RULE


def was_told_of_the_rule(messages: list[dict]) -> bool:
    return any(message.get("role") == "assistant" and online_sharing.PICKED_AGAINST_A_RULE in archive.message_text(message)
               for message in messages)


def with_the_rule_named(answer: tuple, state: online_replies.TurnState, messages: list[dict]) -> tuple:
    if not state.sharing.model or was_told_of_the_rule(messages) or not a_rule_keeps_it_home(connections.load_config(), messages):
        return answer
    return online_replies.with_line(answer, online_sharing.PICKED_AGAINST_A_RULE)


def may_go_online(config: dict, choice: online_models.Choice, role: str, said: str, messages: list[dict], client: str,
                  client_tools: list | None, typed: list[str]) -> bool:
    if role not in ONLINE_ROLES or needs_owner_data(said, client) or not holds_only_the_chat(messages, client, client_tools):
        return False
    if a_rule_keeps_it_home(config, messages):
        log.info("a question stays on the home model: one of the owner's rules says so")
        return False
    if not online_doubt.is_plainly_general(typed):
        log.info("a question stays on the home model: it may be about somebody")
        return False
    if not online_sharing.earlier_replies_may_go(messages, choice.name):
        log.info("a question stays on the home model: earlier replies in this chat were written there")
        return False
    if not online_doubt.home_model_says_it_is_general(config, typed):
        log.info("a question stays on the home model: it didn't call it general")
        return False
    return True


def is_the_home_model_down(error: Exception) -> bool:
    if isinstance(error, main_calls.MainModelDown):
        return True
    if isinstance(error, ApiError):
        return str(error) == ENGINE_DOWN
    return isinstance(error, OSError) and not models.engine_answers()


def has_shown_text(stream) -> bool:
    return stream is not None and stream.guard.sent not in ("", quick_first.said())


def takeover_for(error: Exception, messages: list[dict], requested_model: str, stream, client: str, agent: bool,
                 client_tools: list | None = None):
    choice = online_models.takeover_choice()
    if choice is None or agent or has_shown_text(stream) or not holds_only_the_chat(messages, client, client_tools):
        return None
    if models.is_remote(requested_model.removeprefix(models.DROPDOWN_PREFIX)):
        return None
    if needs_owner_data(user_words(archive.message_text(messages[-1]), client), client):
        return None
    if a_rule_keeps_it_home(connections.load_config(), messages) or not online_doubt.is_plainly_general(typed_by_the_person(messages)):
        return None
    return choice if is_the_home_model_down(error) else None


def answered(run, messages, requested_model, client_tools, skip_groups, stream, client, any_installed, agent, *rest, **options):
    def reply(chat, model, any_model):
        return run(chat, model, client_tools, skip_groups, stream, client, any_model, agent, *rest, **options)

    with online_replies.tracked(person_memory.user_texts(messages)) as state:
        try:
            return with_the_rule_named(online_replies.reported(reply(messages, requested_model, any_installed), state), state, messages)
        except Exception as error:
            if state.trust.was_sent:
                return online_replies.told_after_a_failure(error, state)
            choice = None if state.fell_back or not isinstance(error, (OSError, ApiError)) else takeover_for(
                error, messages, requested_model, stream, client, agent, client_tools)
            if choice is None:
                raise
            down = error
    log.warning("the home model isn't answering (%s); %s takes this reply over", type(down).__name__, choice.name)
    with online_replies.tracked(person_memory.user_texts(messages), is_takeover=True) as state:
        try:
            taken_over = reply(messages, f"{models.DROPDOWN_PREFIX}{choice.name}", False)
        except (OSError, ApiError):
            raise down from None
    return online_replies.reported_takeover(taken_over, state, choice)
