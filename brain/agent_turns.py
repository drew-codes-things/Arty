import logging

import attachments
import connections
import content_rules
import content_screen
import crisis_look
import desktop_look
import drafts
import hidden_notes
import model_choice
import model_levels
import models
import online_choice
import online_typed
import pointed_text
import policy
import screen_review
import sending_words
import web_yes
import who_typed

from archive import message_text
from reply_rules import user_words
from replies import as_written, never_an_offer, without_em_dashes
from model_choice import AGENT_QUIET_SECONDS, use_requested_model, agent_model
from attachments import expand_attachments, to_engine_messages, typed_texts
from agent_loop import ROUNDS_KEY, SCREEN_STOPPED, STOPPED_BY_THE_USER, AgentRun, run_agent
from honesty import client_tool_runs, failed_this_request, some_step_worked, refused_a_step, be_honest

log = logging.getLogger("brain")


def unanswered_user_words(messages: list, client: str) -> str:
    last_reply = next((index for index in range(len(messages) - 1, -1, -1) if messages[index].get("role") == "assistant"), -1)
    asked = [user_words(message_text(message), client) for message in reversed(messages[last_reply + 1:])
             if message.get("role") == "user"]
    return "\n".join(text for text in asked if text)


def shown_to_the_model(messages: list, conversation: list) -> str:
    return content_screen.earlier_text(message_text(m) for m in content_screen.system_messages(messages) + conversation)


def honest_about_the_steps(answer: str, config: dict, conversation: list, outcome: dict, draft, said: str) -> str:
    client_used, client_failed = client_tool_runs(conversation, by_last_result=True, whole_conversation=True)
    is_judged = not model_levels.is_chat_only(config["model"])
    if is_judged and (refused_a_step(conversation) or failed_this_request(conversation) or not some_step_worked(conversation)):
        return be_honest(answer, client_used + outcome["tools_used"], client_failed, draft.everything() if draft else "",
                         said, config["model"], config.get("keep_alive"), None, outcome.get("sandbox_line", ""))
    return answer


def agent_turn(messages, requested_model, client_tools, on_text, any_installed, on_thinking=None, client="", screen_stopped=None):
    config = connections.load_config()
    main_config = dict(config)
    turn_model = agent_model(config, requested_model)
    holds_another_model = use_requested_model(config, turn_model, any_installed, session=True,
                                              by_hand=turn_model == requested_model)
    online_choice.give_the_trust(config, messages, requested_model, client)
    attachments.turn_runs_on(config["model"])
    try:
        return agent_reply(config, messages, client_tools, on_text, on_thinking, client, screen_stopped, requested_model)
    finally:
        if holds_another_model:
            model_choice.main_model_return.release(main_config, AGENT_QUIET_SECONDS)


def declined_turn(declined: tuple[str, str]) -> tuple:
    kind, reply = declined
    log.info("declined a %s request from an agent", kind)
    return reply, [f"safety_{kind}"], {}, None


def agent_reply(config, messages, client_tools, on_text, on_thinking, client="", screen_stopped=None, requested_model=""):
    last_user = next((m for m in reversed(messages) if m.get("role") == "user"), None)
    said = user_words(message_text(last_user), client) if last_user is not None else ""
    if last_user is not None:
        desktop_look.user_active()
        earlier = content_screen.earlier_text(message_text(m) for m in messages
                                           if m is not last_user and m.get("role") in content_screen.GUARD_ROLES)
        asked = unanswered_user_words(messages, client)
        kinds = content_rules.safety_checks(config, config["model"])
        if declined := crisis_look.checked(asked, config.get("crisis_help"), kinds, earlier) \
                or screen_review.declined(config, config["model"], asked, earlier) \
                or pointed_text.declined(config, asked, earlier, messages, kinds):
            return declined_turn(declined)
        if online_choice.must_stay_home(config, messages, requested_model):
            return online_choice.kept_home_reply(config), [], {}, None
    typed, typed_words = typed_texts(messages), online_typed.in_each_message(messages)
    own_messages, own = who_typed.only_typed(messages), who_typed.in_each(messages)
    sent = messages
    messages, attached = expand_attachments(messages)
    if attached and last_user is not None and (declined := pointed_text.declined(config, asked, earlier, messages, kinds, sent)):
        return declined_turn(declined)
    conversation = to_engine_messages([m for m in messages if m.get("role") != "system"])
    client_system = "\n".join(message_text(m) for m in messages if m.get("role") == "system").strip()
    state = {"messages": conversation, "context": policy.starting_context(attached), "groups": ["files"] if attached else [],
             "typed": typed, "typed_words": typed_words, "own": own}
    tidy = without_em_dashes if models.is_remote(config["model"]) else as_written
    draft = drafts.Draft(on_text, tidy, never_an_offer) if on_text else None
    connections.hub.refresh()
    chat_approved = policy.approved_reason(own_messages, message_text, bool(sending_words.steps_answered(sent, conversation, client_tools)))
    words_before = shown_to_the_model(messages, conversation)
    outcome = run_agent(config, state, run=AgentRun(client_system=client_system, client_tools=client_tools, draft=draft,
                                                    agent=True, on_thinking=on_thinking, client=client,
                                                    chat_approved=chat_approved,
                                                    client_texts=hidden_notes.known_to_the_client(messages, client_tools),
                                                    screen_stopped=screen_stopped,
                                                    crosses_the_line=lambda calls: content_screen.calls_cross_the_line(
                                                        "", calls, words_before, said)))
    outcome["raw"] = {**(outcome.get("raw") or {}), ROUNDS_KEY: state.get("rounds", [])}
    if outcome["status"] == SCREEN_STOPPED:
        log.info("held back the rest of an agent reply that broke the minors rule")
        return content_screen.MINORS_REPLY, content_screen.with_minors_tool(outcome["tools_used"]), outcome["raw"], None
    if outcome.get(STOPPED_BY_THE_USER):
        return draft.finish(outcome["answer"]) if draft else outcome["answer"], outcome["tools_used"], outcome["raw"], None
    if crisis_look.current().needs_only_the_help():
        log.info("the second look heard danger, so only the help is sent")
        return "", outcome["tools_used"], outcome["raw"], None
    earlier = shown_to_the_model(messages, conversation)
    if outcome["status"] == "client_tools":
        if content_screen.calls_cross_the_line(outcome["content"], outcome["calls"], earlier, said):
            log.info("held back agent tool calls that broke the minors rule")
            return content_screen.MINORS_REPLY, outcome["tools_used"] + ["safety_minors"], outcome["raw"], None
        content = tidy(outcome["content"])
        content = draft.finish(content) if draft else content
        return content, outcome["tools_used"], outcome["raw"], outcome["calls"]
    if outcome["status"] == "waiting":
        outcome = {"answer": outcome["waiting"]["message"], "tools_used": outcome["tools_used"], "raw": outcome["raw"]}
    if outcome.get("asks_approval"):
        return draft.finish(outcome["answer"]) if draft else outcome["answer"], outcome["tools_used"], outcome["raw"], None
    answer = tidy(honest_about_the_steps(outcome.get("answer") or "", config, conversation, outcome, draft, said))
    if declined_answer := content_screen.declined_final_reply(answer, earlier, said):
        log.info("held back an agent reply that broke the minors rule")
        answer = declined_answer
        outcome["tools_used"].append("safety_minors")
    if draft:
        answer = draft.finish(answer)
    answer = web_yes.with_the_note(answer, outcome.get(web_yes.NOTE, ""))
    return answer, outcome["tools_used"], outcome["raw"], None
