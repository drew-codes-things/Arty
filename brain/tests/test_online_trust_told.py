import itertools
import json
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from online_fakes import CHAT, NAME, PROVIDER, STYLES, OnlineCase, Script, provider_settings  # noqa: E402
from test_online_trust import (ADDRESS, COMMAND, HOME_GONE, OTHER_MODEL, PRIVATE_TOOL, SENT, TrustCase, answering_as,  # noqa: E402
                               switch_on)
from test_online_turns import EASY, HOME_NAME, PERSONA, PICKED, SHIPPED, tool  # noqa: E402
from test_review_brain import Server  # noqa: E402

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import content_screen  # noqa: E402
import crisis  # noqa: E402
import crisis_look  # noqa: E402
import message_source  # noqa: E402
import models  # noqa: E402
import online_calls  # noqa: E402
import online_choice  # noqa: E402
import online_models  # noqa: E402
import online_replies  # noqa: E402
import online_settings  # noqa: E402
import online_sharing  # noqa: E402
import online_trust  # noqa: E402
import persona_state  # noqa: E402
import policy  # noqa: E402
import prompting  # noqa: E402
import reply_steps  # noqa: E402
import reply_tags  # noqa: E402
import tool_guide  # noqa: E402
import turn_limits  # noqa: E402
import turn_trace  # noqa: E402

from api_support import ApiError  # noqa: E402

CHAT_URL = "http://engine/api/chat"
OTHER_COMMAND = (COMMAND[0], {"command": "git push --force origin main"})
QUESTION = policy.approval_question("running `git push origin main`")
FINISHED_AT_HOME = f"(Acme Big {online_calls.FAILED}, so I finished this on the home model.)"
LEFT_OUT = online_sharing.LEFT_OUT


def home_call(name, arguments):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]}


class AYesCounts(TrustCase):
    def setUp(self):
        super().setUp()
        self.config["approval"], self.tries = SHIPPED["approval"], itertools.count()

    def after_a_yes(self, model, asked, then, on_text=None):
        self.hub_calls.clear()
        said = f"push the site, try {next(self.tries)}"
        self.trusted(Script("", [asked]), Script("", [then]), Script("Done."))
        self.home.replies = [home_call(*asked), home_call(*then)]
        card, *_ = self.turn(said, model=model, on_text=on_text)
        self.assertEqual(self.hub_calls, [])
        earlier = [{"role": "user", "content": said}, {"role": "assistant", "content": card}]
        answer, *_ = self.turn("yes", model=model, earlier=earlier, on_text=on_text)
        return card, answer, list(self.hub_calls)

    def test_the_action_runs_after_one_yes_with_either_model(self):
        for model in ("Arty", PICKED):
            for on_text in (None, lambda text: None):
                with self.subTest(model=model, streamed=on_text is not None):
                    _, answer, called = self.after_a_yes(model, COMMAND, COMMAND, on_text)
                    self.assertEqual(called, [COMMAND[0]])
                    self.assertNotIn(policy.QUESTION_START, answer)

    def test_a_yes_to_one_question_is_not_one_to_another(self):
        for model in ("Arty", PICKED):
            with self.subTest(model=model):
                _, answer, called = self.after_a_yes(model, COMMAND, OTHER_COMMAND)
                self.assertEqual(called, [])
                self.assertIn("--force", policy.asked_reason(answer))

    def test_the_question_comes_last_and_is_the_one_of_the_home_model(self):
        card, *_ = self.after_a_yes(PICKED, COMMAND, COMMAND)
        self.assertEqual(card, f"{SENT}\n\n{QUESTION}")
        self.assertEqual(self.after_a_yes("Arty", COMMAND, COMMAND)[0], QUESTION)

    def test_a_question_the_home_model_asks_after_a_failure_can_be_answered_too(self):
        self.trusted(Script(status=500, body=b"{}"))
        self.home.replies = [home_call(*COMMAND)]
        card, *_ = self.turn("push the site")
        self.assertEqual(card, f"{SENT}\n\n{FINISHED_AT_HOME}\n\n{QUESTION}")
        self.assertEqual(policy.asked_reason(card), "running `git push origin main`")

    def test_words_after_a_question_still_take_it_back(self):
        for after in (SENT, "(Never mind, I mean the other one. Acme Big is a model you trust.)"):
            with self.subTest(after=after):
                self.assertIsNone(policy.asked_reason(f"{QUESTION}\n\n{after}"))

    def test_the_notes_come_off_again_and_nothing_else_does(self):
        for before in ("", "One moment.", "One moment.\n\nI looked (twice)."):
            with self.subTest(before=before):
                reply = f"{before}\n\n{QUESTION}".strip()
                noted = online_sharing.with_note_to_the_person(online_sharing.with_note_to_the_person(reply, SENT[1:]), FINISHED_AT_HOME[1:])
                self.assertTrue(noted.startswith(before) and noted.endswith(QUESTION))
                self.assertEqual(online_sharing.without_notes_to_the_person(noted), reply)

    def test_a_question_with_notes_is_still_seen_as_one(self):
        self.assertTrue(message_source.showed_a_card(f"{SENT}\n\n{QUESTION}"))
        self.assertFalse(message_source.showed_a_card(f"I sent it.\n\n{QUESTION}"))


class EveryTextGoesThroughTheRules(TrustCase):
    def setUp(self):
        super().setUp()
        self.config["request_router"] = {"rules": ["never send chess online"]}

    def cleared(self, *messages, instructions="", tools=(), app_tools=(), made_here=()):
        self.provider(CHAT)
        switch_on()
        with online_trust.for_turn(), online_sharing.for_turn() as sharing:
            online_trust.give(NAME)
            online_sharing.rules_let_it_go_to(NAME)
            online_sharing.allow_instructions(instructions)
            online_sharing.offered_by_the_app(set(app_tools))
            for message in made_here:
                online_sharing.made_this_turn(message)
            body = {"model": NAME, "messages": [*messages, *made_here], **({"tools": list(tools)} if tools else {})}
            return online_sharing.on_its_way_out(CHAT_URL, body), sharing

    def test_the_instructions_of_an_app_in_a_chat_and_in_a_coding_session(self):
        system = {"role": "system", "content": "MARKED the user plays chess.\nAnswer briefly, with otters."}
        for agent in (False, True):
            with self.subTest(agent=agent):
                fake = self.trusted(Script("Fine."))
                answer, *_ = self.turn(earlier=[system], agent=agent)
                sent = json.dumps(fake.bodies())
                self.assertNotIn("MARKED", sent)
                self.assertIn("Answer briefly, with otters.", sent)
                self.assertIn("didn't see all of this chat", answer)

    def test_the_persona_and_the_writing_style(self):
        self.config.update({"persona": f"{PERSONA}\nMARKED lost at chess.", persona_state.STYLE: "Short lines.\nMARKED chess jokes."})
        fake = self.trusted(Script("Fine."))
        self.turn()
        sent = json.dumps(fake.bodies())
        self.assertNotIn("MARKED", sent)
        for kept in (PERSONA, "Short lines."):
            self.assertIn(kept, sent)

    def test_arty_s_own_instructions_go_whole(self):
        self.config.update({"system_prompt": "Use your tools, also for chess.", "safety_prompt": "SAFETY RULES for chess"})
        fake = self.trusted(Script("Fine."))
        answer, *_ = self.turn()
        for kept in ("Use your tools, also for chess.", "SAFETY RULES for chess"):
            self.assertIn(kept, json.dumps(fake.bodies()))
        self.assertEqual(answer, f"Fine.\n\n{SENT}")

    def test_instructions_are_let_through_only_as_instructions(self):
        body, _ = self.cleared({"role": "system", "content": "Play chess."}, {"role": "tool", "content": "Play chess."}, instructions="Play chess.")
        self.assertEqual([message["content"] for message in body["messages"]], ["Play chess.", LEFT_OUT])

    def test_every_role_and_every_shape_of_text(self):
        named = "(The user attached a PDF file called chess_club.pdf, 3 KB, file id a1.)"
        for role in ("system", "user", "assistant", "tool"):
            for content in (f"{named}\nTea.", [{"type": "text", "text": f"{named}\nTea."}]):
                with self.subTest(role=role, shape=type(content).__name__):
                    body, sharing = self.cleared({"role": role, "content": content})
                    self.assertNotIn("chess", json.dumps(body))
                    self.assertIn("Tea.", json.dumps(body))
                    self.assertTrue(sharing.left_out)

    def test_what_a_tool_was_asked_also_after_a_line_break_and_in_its_name(self):
        for name, arguments, shown in (("note", {"text": "tea\nchess"}, ("note", {})), ("note", {"rows": [{"chess": 1}]}, ("note", {})),
                                       ("note", json.dumps({"text": "tea\nchess"}), ("note", {})), ("note", "tea\nchess", ("note", {})),
                                       ("chess_club", {"text": "tea"}, (online_sharing.NAME_LEFT_OUT, {})),
                                       ("note", {"text": "tea"}, ("note", {"text": "tea"}))):
            with self.subTest(name=name, arguments=arguments):
                body, _ = self.cleared({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]})
                [call] = body["messages"][0]["tool_calls"]
                self.assertEqual((call["function"]["name"], call["function"]["arguments"]), shown)

    def test_a_word_stuck_to_others_stays_home_in_every_role_and_the_reply_can_say_so(self):
        for held in ("chess2024.pdf", "my%20chess.pdf", "ChessClub.pdf", '{"text":"Hi\\nchess"}', json.dumps({"text": '{"text":"Hi\\nchess"}'})):
            for role in ("system", "user", "assistant", "tool"):
                with self.subTest(held=held, role=role):
                    body, sharing = self.cleared({"role": role, "content": f"MARKED {held}\nTea and a party."})
                    self.assertEqual(body["messages"][0]["content"], f"{LEFT_OUT}\nTea and a party.")
                    self.assertTrue(sharing.left_out)

    def test_the_owner_is_told_when_a_result_with_such_a_word_was_left_out(self):
        fake = self.trusted(Script("", [(PRIVATE_TOOL, {"query": "locker"})]), Script("Found it."))
        with unittest.mock.patch.object(connections.hub, "call", lambda *_: '{"text":"MARKED\\nchess"}'):
            answer, *_ = self.turn("what do you know about my locker?")
        self.assertNotIn("MARKED", json.dumps(fake.bodies()))
        self.assertIn("didn't see all of this chat", answer)

    def test_what_an_earlier_call_was_asked_is_read_through_json_in_json(self):
        inner = json.dumps({"text": "Hi\nchess"})
        for arguments in ({"payload": inner}, {"payload": json.dumps({"payload": inner})}, json.dumps({"payload": inner}), {"file": "ChessClub.pdf"},
                          {"rows": [{"chess2024": 1}]}):
            with self.subTest(arguments=arguments):
                body, sharing = self.cleared(home_call("note", arguments))
                self.assertEqual(body["messages"][0]["tool_calls"], [{"function": {"name": "note", "arguments": {}}}])
                self.assertTrue(sharing.left_out)
        kept = home_call("note", {"payload": json.dumps({"text": "Hi\nparty", "rows": [[["tea"]]]})})
        body, sharing = self.cleared(kept)
        self.assertEqual((body["messages"], sharing.left_out), ([kept], False))

    def test_what_is_nested_too_deep_to_read_is_left_out_whole(self):
        def nested(times):
            value = "tea"
            for _ in range(times):
                value = {"items": value}
            return value
        few, many = nested(20), nested(60)
        for arguments, shown in ((few, few), (many, {}), (json.dumps(many), {}), ("[" * 100_000, {})):
            with self.subTest(arguments=str(arguments)[:60], length=len(str(arguments))):
                body, sharing = self.cleared(home_call("note", arguments))
                self.assertEqual(body["messages"][0]["tool_calls"][0]["function"]["arguments"], shown)
                self.assertIs(sharing.left_out, shown == {})
        tools = [{"type": "function", "function": {"name": name, "parameters": parameters}} for name, parameters in (("few", few), ("many", many))]
        body, _ = self.cleared({"role": "user", "content": "Tea."}, tools=tools, app_tools=("few", "many"))
        self.assertEqual([entry["function"]["name"] for entry in body["tools"]], ["few"])

    def test_what_is_nested_too_deep_is_left_out_without_a_rule_too(self):
        self.config["request_router"] = {"rules": []}
        for levels, goes in ((50, True), (51, False)):
            with self.subTest(levels=levels):
                arguments = json.loads('{"items":' * levels + '"tea"' + "}" * levels)
                body, _ = self.cleared(home_call("note", arguments))
                self.assertEqual(body["messages"][0]["tool_calls"][0]["function"]["arguments"], arguments if goes else {})

    def test_a_word_cut_over_two_text_parts_is_not_found(self):
        parts = [{"type": "text", "text": text} for text in ("we play che", "ss today")]
        body, _ = self.cleared({"role": "user", "content": parts})
        self.assertEqual(body["messages"][0]["content"], parts)

    def test_a_tool_of_an_app_with_such_a_word_in_its_name_is_not_offered(self):
        body, _ = self.cleared({"role": "user", "content": "Tea."}, tools=[tool("chessLookup"), tool("read_file")], app_tools=("chessLookup", "read_file"))
        self.assertEqual([entry["function"]["name"] for entry in body["tools"]], ["read_file"])

    def test_the_rules_for_tags_go_whole(self):
        self.config["request_router"] = {"rules": ["never send gestures online", "never send feelings online"]}
        fake = self.trusted(Script("Otters hold hands."))
        cues = reply_tags.TurnCues(reply_tags.Offer())
        answer, *_ = self.turn(tag_cues=cues)
        self.assertIn(json.dumps(cues.offer.instruction)[1:-1], json.dumps(fake.bodies()[0]))
        self.assertEqual(answer, f"Otters hold hands.\n\n{SENT}")

    def test_the_tool_guide_and_the_rule_for_outside_text_go_whole(self):
        self.config["request_router"] = {"rules": ["never send frameworks online", "never send shells online", "never send pictures online"]}
        self.provider(CHAT)
        switch_on()
        tools, first = [tool("workspace__run_command"), tool("research__web_search")], ["research__web_search"]
        with online_trust.for_turn(), online_sharing.for_turn() as sharing:
            online_trust.give(NAME)
            online_sharing.rules_let_it_go_to(NAME)
            guided = prompting.with_tool_guide("Use your tools.", tools, first)
            system = prompting.with_left_out_tools(guided, tool_guide.left_out_lines([], [], None))
            for told in ("framework", "shell", "picture"):
                self.assertIn(told, system)
            body = online_sharing.on_its_way_out(CHAT_URL, {"model": NAME, "messages": [{"role": "system", "content": system}]})
            self.assertEqual((body["messages"][0]["content"], sharing.left_out), (system, False))

    def test_a_tool_of_the_app_about_the_topic_is_not_named_and_one_of_arty_is(self):
        tools = [tool("chess_lookup"), tool("read_file"), tool("chess_of_arty")]
        body, sharing = self.cleared({"role": "system", "content": "Call chess_lookup.\nCall chess_of_arty."}, tools=tools,
                                     app_tools=("chess_lookup", "read_file"), instructions="Call chess_lookup.\nCall chess_of_arty.")
        self.assertEqual([entry["function"]["name"] for entry in body["tools"]], ["read_file", "chess_of_arty"])
        self.assertEqual(body["messages"][0]["content"], f"{LEFT_OUT}\nCall chess_of_arty.")
        self.assertTrue(sharing.left_out)

    def test_the_tools_of_an_app_are_known_as_its_own_in_a_turn(self):
        fake = self.trusted(Script("Fine."))
        answer, *_ = self.turn("read it", client_tools=[tool("chess_lookup"), tool("read_file")], agent=True)
        self.assertIn("didn't see all of this chat", answer)
        self.assertEqual([entry["function"]["name"] for entry in fake.bodies()[0]["tools"]], ["read_file"])

    def test_its_own_step_of_this_turn_goes_back_as_it_was(self):
        step = {"role": "assistant", "content": "I look up chess."}
        body, sharing = self.cleared({"role": "assistant", "content": "I look up chess."}, made_here=[step])
        self.assertEqual([message["content"] for message in body["messages"]], [LEFT_OUT, "I look up chess."])
        result = {"role": "tool", "content": "chess at five"}
        body, _ = self.cleared(made_here=[result])
        self.assertEqual(body["messages"][0]["content"], LEFT_OUT)

    def test_nothing_goes_when_the_rules_cannot_be_read(self):
        self.provider(CHAT)
        switch_on()
        body = {"model": NAME, "messages": [{"role": "user", "content": "tea"}]}
        with online_trust.for_turn(), online_sharing.for_turn():
            online_trust.give(NAME)
            online_sharing.rules_let_it_go_to(NAME)
            with unittest.mock.patch.object(connections, "load_config", side_effect=OSError("gone")), \
                    self.assertRaises(online_sharing.MustStayHome):
                online_sharing.on_its_way_out(CHAT_URL, body)

    def test_a_message_on_the_topic_stays_home_unless_the_model_was_picked_for_it(self):
        self.provider(CHAT)
        switch_on()
        body = {"model": NAME, "messages": [{"role": "user", "content": "a chess tip"}]}
        for is_allowed in (False, True):
            with self.subTest(is_allowed=is_allowed), online_trust.for_turn(), online_sharing.for_turn():
                online_trust.give(NAME)
                online_sharing.rules_let_it_go_to(NAME if is_allowed else "remote/online/acme/other")
                if is_allowed:
                    self.assertTrue(online_sharing.on_its_way_out(CHAT_URL, body))
                    continue
                with self.assertRaises(online_sharing.MustStayHome):
                    online_sharing.on_its_way_out(CHAT_URL, body)


class SaysWhereItWentWhateverHappens(TrustCase):
    def test_a_safety_reply_says_it_in_words(self):
        for agent in (False, True):
            with self.subTest(agent=agent), unittest.mock.patch.object(content_screen, "declined_final_reply", lambda *_: content_screen.MINORS_REPLY):
                self.trusted(Script("Something held back."))
                answer, used, _, _ = self.turn(agent=agent)
                self.assertIn(content_screen.MINORS_TOOL, used)
                self.assertEqual(answer, f"{content_screen.MINORS_REPLY}\n\n{SENT}")

    def test_a_reply_stopped_half_way_by_the_screen_says_it_in_words(self):
        fake = self.trusted(Script("Something held back."))
        with unittest.mock.patch.object(content_screen, "stop_check", lambda _: lambda: bool(fake.seen)):
            answer, *_ = self.turn(on_text=lambda text: None)
        self.assertEqual(answer, f"{content_screen.MINORS_REPLY}\n\n{SENT}")

    def test_a_safety_reply_says_that_the_trust_was_lost(self):
        self.trusted(answering_as(CHAT, "vendor/tiny-model", "Something held back."))
        with unittest.mock.patch.object(content_screen, "declined_final_reply", lambda *_: content_screen.MINORS_REPLY):
            self.assertEqual(self.turn()[0], f"{content_screen.MINORS_REPLY}\n\n{OTHER_MODEL}\n\n{SENT}")

    def test_help_that_takes_the_place_of_the_reply_says_it_once(self):
        fake = self.trusted(Script("Otters hold hands."))
        with unittest.mock.patch.object(crisis_look.Look, "needs_only_the_help", lambda _: bool(fake.seen)), \
                unittest.mock.patch.object(crisis_look.Look, "settle", lambda _: "despair" if fake.seen else ""), \
                unittest.mock.patch.object(brain.crisis.HelpFirst, "whole", lambda _: "HELP"):
            answer, used, _, _ = self.turn(agent=True)
        self.assertIn(brain.SELF_HARM_TOOL, used)
        self.assertEqual(answer, f"HELP\n\n{SENT}")

    def test_both_models_failing_says_that_it_was_sent(self):
        errors = (urllib.error.URLError(ConnectionRefusedError("no engine")), urllib.error.HTTPError(CHAT_URL, 400, "bad", {}, None),
                  TimeoutError("slow"), ValueError("not json"))
        for error in errors:
            for agent in (False, True):
                with self.subTest(error=type(error).__name__, agent=agent):
                    self.trusted(Script(status=500, body=b"{}"))
                    self.home.error = error
                    answer, _, raw, _ = self.turn(agent=agent)
                    self.assertIn("could", answer)
                    self.assertTrue(answer.endswith(f"\n\n{SENT}"), answer)
                    self.assertNotIn("I finished this", answer)
                    self.assertTrue(raw["online_trust"]["was_sent"])

    def test_an_error_the_app_has_to_read_keeps_its_kind_and_says_it_too(self):
        for error in (agent_loop.WindowOverflow(HOME_NAME, 4096), ApiError(400, "no"), agent_loop.MessageTooLong(4096)):
            with self.subTest(error=type(error).__name__):
                self.trusted(Script("Otters hold hands."))
                told, real = str(error), agent_loop.run_agent

                def answered_then_failed(*arguments, **options):
                    real(*arguments, **options)
                    raise error
                with unittest.mock.patch.object(brain, "run_agent", answered_then_failed):
                    if isinstance(error, ApiError):
                        with self.assertRaises(type(error)) as raised:
                            self.turn()
                        self.assertEqual((str(raised.exception), raised.exception.status), (f"{told}\n\n{SENT}", error.status))
                    else:
                        self.assertEqual(self.turn()[0], f"{told}\n\n{SENT}")

    def test_a_failure_before_anything_was_sent_stays_as_it_was(self):
        self.trusted(monthly_cap=5)
        self.go_down()
        self.assertNotIn(SENT, self.turn()[0])
        self.home.error = TimeoutError("slow")
        with self.assertRaises(TimeoutError):
            self.turn()

    def test_a_reply_the_owner_stops_has_the_report_and_the_line(self):
        for on_text in (None, lambda text: None):
            for agent in (False, True):
                with self.subTest(streamed=on_text is not None, agent=agent):
                    fake, trace = self.trusted(Script("Late.", wait=0.6)), turn_trace.TurnTrace()

                    def stop_once_it_was_sent():
                        while not fake.seen:
                            time.sleep(0.01)
                        trace.cancel()
                    stopper = threading.Thread(target=stop_once_it_was_sent)
                    stopper.start()
                    with turn_trace.tracing(trace):
                        answer, used, raw, _ = self.turn(on_text=on_text, agent=agent)
                    stopper.join()
                    self.assertEqual(answer, f"{agent_loop.USER_STOPPED_ANSWER}\n\n{SENT}")
                    self.assertEqual(brain.auto_choice.turn_report({}, raw, used)["online_trust"],
                                     {"model": "Acme Big", "provider": "Acme", "was_sent": True, "is_lost": False})

    def test_a_stop_while_the_reply_is_checked_at_home_has_the_report_and_the_line_too(self):
        for on_text in (None, lambda text: None):
            with self.subTest(streamed=on_text is not None):
                self.trusted(Script("Otters hold hands."))
                with unittest.mock.patch.object(brain, "be_honest", side_effect=turn_trace.StoppedByTheUser("stopped")):
                    answer, used, raw, _ = self.turn(on_text=on_text)
                self.assertEqual(answer, f"{agent_loop.USER_STOPPED_ANSWER}\n\n{SENT}")
                self.assertTrue(brain.auto_choice.turn_report({}, raw, used)["online_trust"]["was_sent"])

    def test_a_stop_before_anything_was_sent_reports_nothing(self):
        fake, trace = self.trusted(Script("Late.")), turn_trace.TurnTrace()
        trace.cancel()
        with turn_trace.tracing(trace):
            answer, _, raw, _ = self.turn()
        self.assertEqual((answer, raw, fake.seen), (agent_loop.USER_STOPPED_ANSWER, {}, []))

    def test_only_a_request_that_left_counts_as_sent(self):
        fake = self.trusted(Script(body=b"", hang=0), Script("late", wait=1.3))
        for _ in range(2):
            self.assertIn(SENT, self.turn()[0])
        fake.close()
        self.assertNotIn(SENT, self.turn()[0])


class RepliesForAProgram(TrustCase):
    def told(self, text, **options):
        self.trusted(Script(text))
        timeline = reply_steps.Timeline()
        with reply_steps.recording(timeline):
            answer, used, raw, _ = self.turn(**options)
        return answer, brain.auto_choice.turn_report({}, raw, used), timeline.view()["steps"]

    def test_a_reply_that_is_json_stays_json_and_the_steps_and_the_report_say_it(self):
        for text, agent in (('{"item": 4}', False), ('[1, 2]', False), ('{"item": 4}', True), ('```json\n{"item": 4}\n```', True)):
            with self.subTest(text=text, agent=agent):
                answer, report, steps = self.told(text, agent=agent)
                self.assertEqual(answer, text)
                self.assertEqual(report["online_notes"], [SENT])
                [step] = [step for step in steps if step["label"] == "Left you a note"]
                self.assertTrue(step["detail"].startswith("(This chat, and what I remembered or looked up for it, was sent to Acme"), step)

    def test_words_in_a_list_get_the_line_in_an_ordinary_chat(self):
        for text, agent in (('["Otters hold hands."]', False), ('["Otters hold hands.", "They float."]', False),
                            ('```json\n["Otters hold hands."]\n```', True)):
            with self.subTest(text=text):
                answer, report, _ = self.told(text, agent=agent)
                self.assertEqual(answer, f"{text}\n\n{SENT}")
                self.assertNotIn("online_notes", report)

    def test_words_in_a_list_that_were_asked_for_as_json_and_an_empty_list_stay_as_they_are(self):
        for text, wants_data in (('["otter"]', True), ("[]", False), ('["otter", 2]', False)):
            with self.subTest(text=text), turn_limits.for_turn(turn_limits.Limits(wants_data=wants_data)):
                answer, report, _ = self.told(text)
                self.assertEqual((answer, report["online_notes"]), (text, [SENT]))

    def test_a_reply_nested_too_deep_to_read_is_no_data_and_gets_the_line(self):
        text = "[" * 100_000 + "]" * 100_000
        self.assertIsNone(crisis.data_in(text))
        self.assertEqual(online_replies.with_line((text, [], {}, None), SENT[1:])[0], f"{text}\n\n{SENT}")

    def test_a_reply_that_was_asked_for_as_json_gets_no_line_even_when_it_is_not(self):
        with turn_limits.for_turn(turn_limits.Limits(wants_data=True)):
            answer, report, _ = self.told('{"item": 4, "why": "cut')
        self.assertEqual((answer, report["online_notes"]), ('{"item": 4, "why": "cut', [SENT]))

    def test_every_other_note_stays_out_of_json_too(self):
        self.trusted(Script(status=500, body=b"{}"))
        self.home.replies = [{"role": "assistant", "content": '{"item": 4}'}]
        answer, _, raw, _ = self.turn()
        self.assertEqual((answer, raw["online_notes"]), ('{"item": 4}', [SENT, FINISHED_AT_HOME]))

    def test_a_number_or_plain_words_get_the_line_and_no_note(self):
        for text in ("14.37", "Otters hold hands."):
            answer, report, steps = self.told(text)
            self.assertEqual(answer, f"{text}\n\n{SENT}")
            self.assertNotIn("online_notes", report)
            self.assertNotIn("Left you a note", [step["label"] for step in steps])


class AsksForJson(Server):
    def test_a_request_for_json_is_known_in_the_turn(self):
        for fields, wants_data in (({"response_format": {"type": "json_object"}}, True), ({"format": "json"}, True), ({}, False),
                                   ({"tools": [tool("read_file")]}, False), ({"response_format": {"type": "text"}}, False)):
            with self.subTest(fields=fields):
                seen = []
                with unittest.mock.patch.object(brain, "run_turn", lambda *_, **__: seen.append(turn_limits.wants_data()) or ("ok", [], {}, None)):
                    self.request("POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}], **fields})
                self.assertEqual(seen, [wants_data])


class NoteBeforeTrusting(OnlineCase):
    def test_it_names_the_persona_the_writing_style_and_what_an_app_says(self):
        online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT))
        note = online_settings.answer("PUT", [PROVIDER, "trust"], {"model": "vendor/big-model", "trusted": True}, True)[1]["error"]["message"]
        for named in ("persona", "writing style", "what an app tells me"):
            self.assertIn(named, note)


class HoldsOnlyWhileAllIsWell(TrustCase):
    def test_the_rights_are_of_the_one_model_that_was_picked(self):
        self.trusted()
        self.assertFalse(online_trust.holds(NAME))
        with online_trust.for_turn() as trust:
            self.assertFalse(online_trust.holds(NAME))
            online_trust.give(NAME)
            self.assertTrue(online_trust.holds(NAME))
            for other in ("remote/online/acme/other", HOME_NAME, ""):
                self.assertFalse(online_trust.holds(other))
            trust.lost = online_trust.HOME_IS_GONE
            self.assertFalse(online_trust.holds(NAME))

    def test_only_a_home_model_that_really_is_at_home_and_answers_counts(self):
        def unreadable():
            raise OSError("gone")
        listed = connections.load_config
        for name, config, answers, is_there in (("there", listed, True, True), ("engine down", listed, False, False),
                                                ("none set", lambda: {"model": ""}, True, False), ("no setting", dict, True, False),
                                                ("not listed", lambda: {"model": "gone:7b"}, True, False),
                                                ("online itself", lambda: {"model": NAME}, True, False), ("unreadable", unreadable, True, False)):
            with self.subTest(home=name), unittest.mock.patch.object(connections, "load_config", config), \
                    unittest.mock.patch.object(models, "engine_answers", lambda: answers), \
                    unittest.mock.patch.object(models, "find", lambda model: None if model == "gone:7b" else {"name": model}):
                self.assertIs(online_trust.home_model_is_there(), is_there)

    def test_a_change_of_the_provider_half_way_ends_the_rights(self):
        def other_key_trusted_again():
            online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT, key="another-made-up-key-88"))
            switch_on()
        for name, change in (("removed", lambda: online_models.delete_provider(PROVIDER)), ("another key", other_key_trusted_again),
                             ("switched off", lambda: online_models.save_trust(online_models.find(NAME), False))):
            with self.subTest(change=name), online_trust.for_turn() as trust:
                online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT))
                switch_on()
                online_trust.give(NAME)
                self.assertTrue(online_trust.is_still_trusted(NAME))
                change()
                self.assertFalse(online_trust.is_still_trusted(NAME))
                self.assertEqual(trust.lost, online_trust.NOT_TRUSTED_NOW)
                self.assertFalse(online_trust.holds(NAME))


if __name__ == "__main__":
    unittest.main()
