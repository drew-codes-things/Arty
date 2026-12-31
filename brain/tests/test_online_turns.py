import json
import sys
import unittest
import unittest.mock
import urllib.error
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from online_fakes import CHAT, KEY, MESSAGES, NAME, PROVIDER, STYLES, OnlineCase, Script  # noqa: E402

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import agent_loop  # noqa: E402
import archive  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import content_rules  # noqa: E402
import fixed_start  # noqa: E402
import main_calls  # noqa: E402
import models  # noqa: E402
import online_calls  # noqa: E402
import online_choice  # noqa: E402
import online_models  # noqa: E402
import online_replies  # noqa: E402
import online_sharing  # noqa: E402
import prompting  # noqa: E402
import quick_first  # noqa: E402
import reply_tags  # noqa: E402
import turn_limits  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

HOME_NAME = "home:14b"
HOME = {"name": HOME_NAME, "billions": 14.0, "tools": True, "vision": False, "embedding": False, "thinking": False,
        "context_length": 0}
SHIPPED = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text())
SECRET_MEMORY = "PLANTED-MEMORY the locker code is 4411"
PERSONA = "You are Arty, warm and direct."
HARD = "Compare the pros and cons of heat pumps and gas boilers"
EASY = "tell me a fun fact about otters"
PICKED = f"arty/{NAME}"
REAL_ENGINE_ANSWERS = models.engine_answers


def tool(name):
    return {"type": "function", "function": {"name": name, "description": name, "parameters": {"type": "object", "properties": {}}}}


HUB_TOOLS = [tool(name) for name in ("research__web_search", "workspace__run_command", "memory__add_observations",
                                     "memory__search_nodes", "homelab__restart_guest")]


class HomeEngine:
    def __init__(self):
        self.bodies, self.replies, self.error, self.verdict = [], [], None, {"private": "no"}

    def reply(self, body):
        self.bodies.append(body)
        if self.error:
            raise self.error
        if body.get("format") == "json":
            return {"message": {"role": "assistant", "content": json.dumps(self.verdict)}}
        message = self.replies.pop(0) if self.replies else {"role": "assistant", "content": "Home answer."}
        return {"message": message, "done": True, "done_reason": "stop"}

    def plain(self, url, body=None, *_, **__):
        return self.reply(body) if body and "messages" in body else {}

    def stream(self, body, on_text, *_, **__):
        raw = self.reply(body)
        on_text(raw["message"]["content"])
        return raw

    def chats(self):
        return [body for body in self.bodies if body.get("format") != "json"]


class TurnCase(OnlineCase):
    def setUp(self):
        super().setUp()
        self.config = {"model": HOME_NAME, "persona": PERSONA, "system_prompt": "Use your tools.", "safety_prompt": "SAFETY RULES",
                       "options": {"num_ctx": 24576, "num_predict": 256}, "tool_groups": {}, "approval": {},
                       "model_windows": {"enabled": True, "num_ctx": {HOME_NAME: 32768}},
                       "conversations_dir": str(self.folder / "conversations"),
                       content_rules.REMOTE_TOOLS: SHIPPED[content_rules.REMOTE_TOOLS], "unknowable_gate": False}
        self.home, self.hub_calls = HomeEngine(), []
        routes = {entry["function"]["name"]: "hub" for entry in HUB_TOOLS}
        for target, name, value in (
                (connections, "load_config", lambda: dict(self.config)), (connections, "plain_json", self.home.plain),
                (connections, "plain_stream_chat", self.home.stream), (connections.hub, "refresh", lambda: None),
                (connections.hub, "tools", HUB_TOOLS), (connections.hub, "routes", routes),
                (connections.hub, "call", lambda name, arguments, *_: self.hub_calls.append(name) or "Search result."),
                (main_calls, "read_main", lambda *_: main_calls.MainModel(HOME_NAME)),
                (models, "engine_models", lambda refresh=False: [HOME]), (models, "arty_models", lambda: [HOME_NAME]),
                (models, "toolless_allowed", lambda: False), (models, "solo_models", lambda: []),
                (models, "helper_models", lambda: []), (models, "make_room", lambda *_: []),
                (models, "engine_name_of", lambda name: ""), (models, "engine_answers", lambda: True),
                (prompting, "recalled_memories", lambda *_, **__: SECRET_MEMORY),
                (brain, "extract_memories", lambda *_, **__: None), (brain, "local_addon", None),
                (brain, "look_up_first", lambda *_: ([], "", None)),
                (brain.model_choice, "schedule_main_reload", lambda *_: None),
                (brain.model_choice.main_model_return, "hold", lambda *_: None),
                (brain.model_choice.main_model_return, "release", lambda *_: None)):
            patch = unittest.mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def turn(self, said=EASY, model=PICKED, earlier=(), **options):
        return brain.run_turn([*earlier, {"role": "user", "content": said}], model, **options)

    def go_down(self):
        self.home.error = urllib.error.URLError(ConnectionRefusedError("no engine"))


class Picked(TurnCase):
    def test_a_picked_online_model_answers_with_the_harmless_tools_and_no_memory(self):
        for style in STYLES:
            with self.subTest(style=style):
                fake = self.provider(style, Script("Otters hold hands."))
                answer, _, raw, _ = self.turn()
                self.assertEqual((answer, raw["model"]), ("Otters hold hands.", NAME))
                sent = json.dumps(fake.bodies())
                self.assertIn(prompting.STAND_IN_PERSONA.format(name="Arty"), sent)
                self.assertIn("research__web_search", sent)
                for kept_home in (PERSONA, SECRET_MEMORY, "workspace__run_command", "memory__add_observations", "homelab__restart_guest", KEY):
                    self.assertNotIn(kept_home, sent)
                self.assertEqual(self.home.chats(), [])

    def test_the_mark_of_the_fixed_start_goes_to_the_home_engine_and_never_online(self):
        self.config.update({"mark_fixed_prompt": True, "persona": ""})
        self.enterContext(unittest.mock.patch.object(fixed_start, "_keeps_prompts", True))
        self.turn(model="Arty")
        self.assertEqual([("fixed_prompt" in body) for body in self.home.chats()], [True])
        for style in STYLES:
            with self.subTest(style=style):
                fake = self.provider(style, Script("Otters hold hands."))
                self.turn()
                self.assertTrue(fake.bodies())
                self.assertNotIn("fixed_prompt", json.dumps(fake.bodies()))

    def test_core_tools_it_does_not_need_are_not_shown_to_it(self):
        self.config["always_tools"] = ["research__web_search", "calculate"]
        fake = self.provider(CHAT, Script("Hello!"), Script("14.37"))
        self.turn("hi there!")
        self.turn("what is 17% of 84.50?")
        self.assertEqual([[entry["function"]["name"] for entry in body.get("tools") or []] for body in fake.bodies()], [[], ["calculate"]])

    def test_a_tool_round_trip(self):
        for style in STYLES:
            for on_text in (None, lambda text: None):
                with self.subTest(style=style, streamed=on_text is not None):
                    self.hub_calls.clear()
                    fake = self.provider(style, Script("", [("research__web_search", {"query": "otters"})]), Script("Found it."))
                    answer, used, _, _ = self.turn("search the web for otters", on_text=on_text)
                    self.assertEqual((answer, self.hub_calls), ("Found it.", ["research__web_search"]))
                    self.assertIn("research__web_search", used)
                    self.assertIn("Search result.", json.dumps(fake.bodies()[1]["messages"]))

    def test_it_is_told_how_to_show_feelings_but_not_which_outfits_there_are(self):
        for style in STYLES:
            for on_text in (None, lambda text: None):
                with self.subTest(style=style, streamed=on_text is not None):
                    fake = self.provider(style, Script("[[emotion:happy 0.8]] Otters hold hands."), Script("[[gesture:wave]]"))
                    cues = reply_tags.TurnCues(reply_tags.Offer(("secret-dress",)))
                    answer, _, _, _ = self.turn(on_text=on_text, tag_cues=cues)
                    self.assertEqual((answer, [cue["name"] for _, cue in cues.place(answer, is_last=True)]),
                                     ("Otters hold hands.", ["happy"]))
                    sent = json.dumps(fake.bodies()[0])
                    self.assertIn("[[emotion:NAME STRENGTH]]", sent)
                    self.assertIn("Copy the tags exactly", sent)
                    self.assertNotIn("secret-dress", sent)
                    waved = self.turn("wave at me", on_text=on_text, tag_cues=reply_tags.TurnCues(reply_tags.Offer()))
                    self.assertEqual(waved[0], reply_tags.WORDLESS_TEXT)
                    self.assertTrue(online_sharing.earlier_replies_may_go(
                        [{"role": "user", "content": "wave at me"}, {"role": "assistant", "content": "(waves)"}], NAME))

    def test_a_turn_for_words_only_tells_the_online_model_so_and_left_nothing_out(self):
        for style in STYLES:
            with self.subTest(style=style), turn_limits.for_turn(turn_limits.Limits(answers_only=True)):
                fake = self.provider(style, Script("Otters hold hands."))
                self.assertEqual(self.turn()[0], "Otters hold hands.")
                sent = json.dumps(fake.bodies()[0])
                self.assertIn(json.dumps(agent_loop.ANSWER_ONLY_NOTE.strip())[1:-1], sent)
                self.assertNotIn("research__web_search", sent)

    def test_a_private_chat_goes_on_with_the_picked_model_and_writes_nothing_down_about_it(self):
        with turn_limits.for_turn(turn_limits.Limits(private=True)), \
                unittest.mock.patch.object(online_sharing, "_private_replies", OrderedDict()):
            fake = self.provider(CHAT, Script("Otters hold hands."), Script("In winter too."))
            answer, *_ = self.turn()
            earlier = [{"role": "user", "content": EASY}, {"role": "assistant", "content": answer}]
            self.assertEqual(self.turn("in winter too?", earlier=earlier)[0], "In winter too.")
            self.assertIn("Otters hold hands.", json.dumps(fake.bodies()[1]))
            self.assertTrue(online_sharing.earlier_replies_may_go(earlier, NAME))
        self.assertFalse(online_sharing.earlier_replies_may_go(earlier, NAME))

    def test_a_tool_it_was_never_offered_does_not_run(self):
        self.provider(MESSAGES, Script("", [("homelab__restart_guest", {})]), Script("I can't do that."))
        self.turn("restart it")
        self.assertEqual(self.hub_calls, [])

    def test_a_streamed_answer_reaches_the_app(self):
        self.provider(MESSAGES, Script("Otters hold hands. They really do."))
        heard = []
        answer, *_ = self.turn(on_text=heard.append)
        self.assertTrue(heard)
        self.assertTrue(answer.startswith("".join(heard).rstrip()))

    def test_an_empty_reply_is_not_replayed_on_the_online_model(self):
        fake = self.provider(CHAT, Script(""), Script("Here you go."))
        self.assertEqual(self.turn()[0], "Here you go.")
        self.assertEqual(len(fake.seen), 2)

    def test_judges_stay_on_the_home_model(self):
        fake = self.provider(CHAT)
        with unittest.mock.patch.object(models, "for_runner", lambda config, asked: asked):
            connections.http_json(f"{connections.ARTY_ENGINE_URL}/api/chat",
                                  body={"model": NAME, "format": "json", "messages": [{"role": "user", "content": "judge"}]})
        self.assertEqual(fake.seen, [])
        self.assertEqual(self.home.bodies[0]["model"], HOME_NAME)


class FallsBackHome(TurnCase):
    def test_every_failure_is_finished_at_home_and_said_in_one_line(self):
        cases = ((Script(status=401, body=b"{}"), online_calls.KEY_REFUSED), (Script(status=429, body=b"{}"), online_calls.RATE_LIMITED),
                 (Script(status=500, body=b"{}"), online_calls.FAILED), (Script("late", wait=1.3), online_calls.SLOW),
                 (Script(body=b"{nope"), online_calls.UNREADABLE))
        for style in STYLES:
            for script, reason in cases:
                with self.subTest(style=style, reason=reason):
                    self.provider(style, script)
                    answer, _, raw, _ = self.turn()
                    self.assertEqual(answer, f"Home answer.\n\n(Acme Big {reason}, so I finished this on the home model.)")
                    self.assertEqual(brain.auto_choice.turn_report({}, raw, [])["online_fallback"],
                                     {"model": "Acme Big", "reason": reason})
                    self.assertEqual(self.home.chats()[-1]["model"], HOME_NAME)
                    self.assertEqual(self.home.chats()[-1]["options"]["num_ctx"], 32768)

    def test_a_reply_over_the_cap_or_without_prices_is_finished_at_home(self):
        for changes, reason in (({"monthly_cap": 0.0001, "input_price": 5, "output_price": 5}, online_calls.OVER_BUDGET),
                                ({"monthly_cap": 5}, online_calls.NO_PRICES)):
            fake = self.provider(CHAT, **changes)
            answer, *_ = self.turn()
            self.assertIn(reason, answer)
            self.assertTrue(answer.startswith("Home answer."))
            self.assertEqual(fake.seen, [])

    def test_a_stream_cut_half_way_is_carried_on_at_home(self):
        for style, kept in ((CHAT, 1), (MESSAGES, 4)):
            with self.subTest(style=style):
                self.provider(style, Script("Otters hold hands. They float and they ", cut_after=kept))
                self.home.replies = [{"role": "assistant", "content": "and then the rest."}]
                heard = []
                answer, *_ = self.turn(on_text=heard.append)
                self.assertTrue(answer.startswith("Otters hold hands"))
                self.assertIn("and then the rest.", answer)
                self.assertIn(online_calls.CUT, answer)
                self.assertTrue(answer.startswith("".join(heard).rstrip()))
                self.assertEqual(self.home.chats()[-1]["messages"][-2]["role"], "assistant")

    def test_the_rest_of_the_turn_stays_at_home(self):
        fake = self.provider(CHAT, Script(status=429, body=b"{}"))
        self.home.replies = [{"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "research__web_search", "arguments": {"query": "otters"}}}]}]
        answer, *_ = self.turn("search the web for otters")
        self.assertEqual((len(fake.seen), len(self.home.chats())), (1, 2))
        self.assertEqual(answer.count("so I finished this"), 1)

    def test_the_home_model_gets_no_extra_tools_or_memory_on_the_way_back(self):
        self.provider(CHAT, Script(status=500, body=b"{}"))
        self.turn()
        sent = json.dumps(self.home.chats())
        self.assertNotIn("workspace__run_command", sent)
        self.assertNotIn(SECRET_MEMORY, sent)

    def test_the_home_model_gets_its_own_set_up_back_when_a_core_tool_is_offered(self):
        self.config["always_tools"] = ["research__web_search"]
        fake = self.provider(CHAT, Script(status=500, body=b"{}"))
        self.turn()
        online, home = json.dumps(fake.bodies()[0]), self.home.chats()[-1]["messages"][0]["content"]
        self.assertIn("research__web_search", online)
        self.assertNotIn(PERSONA, online)
        self.assertIn(PERSONA, home)
        self.assertNotIn(prompting.STAND_IN_PERSONA.format(name="Arty"), home)

    def test_an_agent_turn_falls_back_too(self):
        self.provider(MESSAGES, Script(status=429, body=b"{}"))
        answer, *_ = self.turn(agent=True)
        self.assertIn(online_calls.RATE_LIMITED, answer)

    def test_both_down_says_so_plainly(self):
        self.provider(CHAT, Script(status=500, body=b"{}"))
        self.go_down()
        self.assertIn("couldn't answer just now", self.turn()[0])


class TakesOver(TurnCase):
    def setUp(self):
        super().setUp()
        self.go_down()

    def switched_on(self, *scripts, style=MESSAGES):
        fake = self.provider(style, *scripts)
        online_models.save_choices({"takeover_model": NAME})
        return fake

    def test_nothing_goes_online_unless_the_owner_turned_it_on(self):
        fake = self.provider(CHAT)
        self.assertIn("couldn't answer just now", self.turn(model="Arty")[0])
        self.assertEqual(fake.seen, [])

    def test_the_online_model_answers_without_memory_or_private_tools(self):
        fake = self.switched_on(Script("Otters hold hands."))
        picks = []
        answer, _, raw, _ = self.turn(model="Arty", on_model=picks.append)
        self.assertEqual(answer, "Otters hold hands.\n\n(The home model isn't answering, so Acme Big answered this one.)")
        self.assertEqual((raw["model"], picks[-1]["model"]), (NAME, NAME))
        self.assertIn(SECRET_MEMORY, json.dumps(self.home.bodies))
        sent = json.dumps(fake.bodies())
        for kept_home in (SECRET_MEMORY, "workspace__run_command", "memory__add_observations"):
            self.assertNotIn(kept_home, sent)

    def test_the_online_model_is_told_what_was_already_said_aloud(self):
        fake, said, reply = self.switched_on(Script("Otters hold hands.")), [], self.home.reply

        def spoken_to_then_down(body):
            quick_first.about_to_use(quick_first.SEARCH_TOOL)
            quick_first.current().speak_if_still_silent()
            quick_first.words_the_model_has_not_seen()
            return reply(body)
        self.home.reply = spoken_to_then_down
        with quick_first.for_turn(quick_first.Opening()):
            answer, *_ = self.turn(model="Arty", on_text=said.append)
        self.assertEqual("".join(said).count(quick_first.LOOK_UP_LINE), 1)
        self.assertTrue(answer.startswith(f"{quick_first.LOOK_UP_LINE}\n\nOtters hold hands."))
        self.assertIn(json.dumps(quick_first.SAID_NOTE.format(said=quick_first.LOOK_UP_LINE))[1:-1], json.dumps(fake.bodies()))

    def test_an_engine_that_is_wholly_gone_is_taken_over_too(self):
        self.switched_on(Script("Otters hold hands."))
        with self.no_engine():
            self.assertIn("Acme Big answered", self.turn(model="Arty")[0])

    def test_a_picked_online_model_answers_while_the_engine_is_wholly_gone(self):
        self.provider(CHAT, Script("Otters hold hands."))
        with self.no_engine():
            self.assertEqual(self.turn()[0], "Otters hold hands.")

    def no_engine(self):
        gone = unittest.mock.Mock(side_effect=urllib.error.URLError(ConnectionRefusedError("no engine")))
        return unittest.mock.patch.multiple(models, _engine=gone, engine_models=gone, engine_answers=REAL_ENGINE_ANSWERS)

    def test_earlier_home_replies_are_left_out(self):
        fake = self.switched_on(Script("Sure."))
        earlier = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "Your PRIVATE-CALENDAR has a dentist."}]
        self.turn(model="Arty", earlier=earlier)
        sent = json.dumps(fake.bodies())
        self.assertNotIn("PRIVATE-CALENDAR", sent)
        self.assertIn("left out", sent)

    def test_a_turn_that_ran_a_step_never_goes_online(self):
        fake = self.switched_on()
        self.down_after_calling("homelab__restart_guest")
        answer, *_ = self.turn("restart the guest", model="Arty")
        self.assertEqual(self.hub_calls, ["homelab__restart_guest"])
        self.assertEqual(fake.seen, [])
        self.assertIn("had already run", answer)

    def test_what_a_memory_search_found_is_never_sent_online(self):
        fake = self.switched_on()
        self.down_after_calling("memory__search_nodes")
        self.assertIn("had already run", self.turn(model="Arty")[0])
        self.assertEqual(self.hub_calls, ["memory__search_nodes"])
        self.assertEqual(fake.seen, [])

    def down_after_calling(self, name):
        self.home.error = None
        self.home.replies = [{"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": {}}}]}]
        reply = self.home.reply

        def once_then_down(body):
            answer = reply(body)
            if body.get("format") != "json":
                self.go_down()
            return answer
        self.home.reply = once_then_down

    def test_private_or_attached_things_and_agents_never_go_online(self):
        fake = self.switched_on()
        messages = ([{"role": "user", "content": "what is this?\n<screen>bank page</screen>"}],
                    [{"role": "user", "content": "<file name=\"a\">pay slip</file> sum this up"}],
                    [{"role": "user", "content": [{"type": "text", "text": "read it"}, {"type": "file", "file": {"file_id": "x"}}]}],
                    [{"role": "user", "content": "go"}, {"role": "assistant", "content": "", "tool_calls": [
                        {"id": "a", "function": {"name": "read_file", "arguments": "{}"}}]},
                     {"role": "tool", "tool_call_id": "a", "content": "file text"}])
        down = main_calls.MainModelDown(main_calls.MainModel(HOME_NAME), "down")
        for chat in messages:
            with self.subTest(chat=chat):
                self.assertIsNone(online_choice.takeover_for(down, chat, "Arty", None, "", False))
        plain = [{"role": "user", "content": EASY}]
        self.assertIsNotNone(online_choice.takeover_for(down, plain, "Arty", None, "", False))
        self.assertIsNone(online_choice.takeover_for(down, plain, "Arty", None, "", True))
        self.assertIsNone(online_choice.takeover_for(
            down, [{"role": "user", "content": "anything important in my inbox?"}], "Arty", None, "", False))
        for chat, client, client_tools in (([{"role": "system", "content": "(voice mode)"}, *plain], "", None),
                                           (plain, "later", None), (plain, "", [tool("read_file")])):
            self.assertIsNone(online_choice.takeover_for(down, chat, "Arty", None, client, False, client_tools))
        self.assertIsNone(online_choice.takeover_for(OSError("disk full"), plain, "Arty", None, "", False))
        self.assertEqual(fake.seen, [])

    def test_a_takeover_that_fails_says_the_home_model_is_down(self):
        self.switched_on(Script(status=500, body=b"{}"))
        answer, *_ = self.turn(model="Arty")
        self.assertIn("couldn't answer just now", answer)

    def test_the_room_never_goes_online(self):
        fake = self.switched_on()
        state = {"messages": [{"role": "user", "content": EASY}]}
        with self.assertRaises(main_calls.MainModelDown):
            agent_loop.run_agent(dict(self.config), state, agent_loop.AgentRun(room=True))
        self.assertEqual(fake.seen, [])


class AutoPicks(TurnCase):
    def setUp(self):
        super().setUp()
        self.fake = self.provider(CHAT, Script("Heat pumps win."), Script("More."))

    def switched_on(self):
        online_models.save_choices({"auto_model": NAME})

    def test_a_hard_question_goes_online_only_when_chosen(self):
        self.assertEqual(self.turn(HARD, "auto")[0], "Home answer.")
        self.switched_on()
        picks = []
        self.assertEqual(self.turn(HARD, "auto", on_model=picks.append)[0], "Heat pumps win.")
        self.assertEqual((picks[0]["model"], picks[0]["auto"]), (NAME, True))
        self.assertNotIn(SECRET_MEMORY, json.dumps(self.fake.bodies()))

    def test_easy_private_and_plain_arty_questions_stay_home(self):
        self.switched_on()
        for said, model in ((EASY, "auto"), (HARD, "Arty"), (f"{HARD}\n<context>my bank page</context>", "auto")):
            with self.subTest(said=said, model=model):
                self.turn(said, model)
        self.assertEqual(self.fake.seen, [])

    def test_a_private_chat_stays_home_unless_the_online_model_is_picked(self):
        self.switched_on()
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.assertEqual(self.turn(HARD, "auto")[0], "Home answer.")
            self.assertEqual(self.fake.seen, [])
            self.assertEqual(self.turn(HARD)[0], "Heat pumps win.")

    def test_the_phone_s_battery_note_is_the_only_note_that_may_go_along(self):
        self.switched_on()
        notes = ("the phone is at 54% battery and charging", "the phone is at 7% battery, not charging", "the phone is at 80% battery and plugged in")
        for note in notes:
            self.fake.scripts = [Script("Heat pumps win.")]
            self.assertEqual(self.turn(f"{HARD}\n\n<context>{note}</context>", "auto", client="android")[0], "Heat pumps win.")
        asked = len(self.fake.seen)
        for note in ("the phone is at 54% battery and charging. Bank page open", "the phone is at home"):
            self.turn(f"{HARD}\n\n<context>{note}</context>", "auto", client="android")
        self.assertEqual(len(self.fake.seen), asked)

    def test_questions_about_the_owner_and_app_turns_stay_home(self):
        self.switched_on()
        for said in ("Compare what we talked about yesterday with the plan", "Compare my notes on heat pumps and boilers",
                     "Compare the two jobs you know about me applying for", "Compare the jobs I told you to remember"):
            with self.subTest(said=said):
                self.assertTrue(online_choice.is_hard(said))
                self.turn(said, "auto")
        self.turn(HARD, "auto", client_tools=[tool("read_file")])
        self.turn(HARD, "auto", client="later")
        self.turn(HARD, "auto", earlier=[{"role": "system", "content": "The screen shows a bank page."}])
        self.assertEqual(self.fake.seen, [])

    def test_a_chat_with_home_replies_stays_home_and_one_answered_online_goes_on(self):
        self.switched_on()
        first = [{"role": "user", "content": EASY}, {"role": "assistant", "content": "Home answer."}]
        self.turn(HARD, "auto", earlier=first)
        self.assertEqual(self.fake.seen, [])
        answer, *_ = self.turn(HARD, "auto")
        online = [{"role": "user", "content": HARD}, {"role": "assistant", "content": answer}]
        self.assertEqual(self.turn("Now compare the costs", "auto", earlier=online)[0], "More.")

    def test_a_failed_online_turn_is_archived_as_remote_and_never_replayed_as_memory(self):
        self.switched_on()
        self.fake.scripts = [Script(status=500, body=b"{}")]
        self.turn(HARD, "auto")
        records = list(archive.archive_records(self.config))
        self.assertEqual([(record["model"], record["assistant"]) for record in records], [(NAME, "Home answer.")])
        self.assertEqual(archive.recent_exchanges({**self.config, "recent_exchanges": 5}), "")


class BrokenOff(TurnCase):
    def test_one_home_error_after_a_cut_does_not_repeat_the_shown_text(self):
        self.provider(CHAT, Script("Otters hold hands. They float and they ", cut_after=1))
        reply, failed = self.home.reply, []

        def fails_once(body):
            if body.get("format") != "json" and not failed:
                failed.append(True)
                raise urllib.error.HTTPError("http://engine", 500, "boom", {}, None)
            return reply(body)
        self.home.reply = fails_once
        self.home.replies = [{"role": "assistant", "content": "and then the rest."}]
        heard = []
        answer = self.turn(on_text=heard.append)[0]
        self.assertEqual(failed, [True])
        self.assertEqual(self.home.chats()[-1]["messages"][-2]["role"], "assistant")
        self.assertTrue(answer.startswith("Otters hold hands."), answer)
        self.assertIn("and then the rest.", answer)
        self.assertEqual(answer.count("Otters hold hands"), 1)

    def test_the_shown_text_is_carried_on_once_and_not_at_every_later_step(self):
        self.provider(CHAT, Script("Otters hold hands while", cut_after=2))
        self.home.replies = [{"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "research__web_search", "arguments": {"query": "otters"}}}]}, {"role": "assistant", "content": "They sleep."}]
        self.turn(on_text=lambda text: None)
        asked = [json.dumps(body).count(online_replies.CARRY_ON) for body in self.home.chats()]
        self.assertEqual(asked, [1, 0])


class BrokenSettings(TurnCase):
    def test_a_malformed_provider_is_skipped_and_the_rest_keep_working(self):
        for broken in ({}, None, [], "x", {"models": [{}]}, {"key": 5, "headers": [], "models": None}):
            with self.subTest(broken=broken):
                self.provider(CHAT, Script("Otters hold hands."))
                saved = json.loads(self.settings_file.read_text())
                saved["providers"]["a"] = broken
                self.settings_file.write_text(json.dumps(saved))
                self.assertEqual(self.turn(model="Arty")[0], "Home answer.")
                self.assertEqual(self.turn()[0], "Otters hold hands.")
                self.assertEqual([choice.provider for choice in online_models.choices()], [PROVIDER])
                online_models.save_choices({"auto_model": NAME})
                online_models.delete_provider("a")


class LocalOnly(TurnCase):
    def test_without_online_models_nothing_changes(self):
        self.assertEqual(models.installed(), [HOME])
        self.assertIsNone(models.find(NAME))
        answer, _, raw, _ = self.turn(HARD, "auto")
        self.assertEqual(answer, "Home answer.")
        self.assertNotIn("online_fallback", raw)
        with self.assertNoLogs("brain.online_models"):
            self.assertIn("isn't in the model list", self.turn()[0])
        self.assertFalse(self.settings_file.exists())


if __name__ == "__main__":
    unittest.main()
