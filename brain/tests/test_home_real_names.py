import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import app_actions  # noqa: E402
import auto_ask  # noqa: E402
import agent_loop  # noqa: E402
import brain  # noqa: E402
import content_rules  # noqa: E402
import home_assistant  # noqa: E402
import person_memory  # noqa: E402
import personal  # noqa: E402
import test_home_assistant as home_tests  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from test_app_actions import call  # noqa: E402
from test_round_timings import TimedEngine, answer, offline_turns  # noqa: E402

BED, CEILING, KITCHEN = "light.bed_light", "light.ceiling_lights", "light.kitchen_lights"
HEAT_PUMP, FRONT_DOOR = "climate.heatpump", "lock.front_door"
RANGE = f"{HEAT_PUMP}:17-21"
SECOND_TICK = "the second tick"
DEMO_HOME = {
    BED: ("off", {"friendly_name": "Bed Light"}),
    CEILING: ("on", {"friendly_name": "Ceiling Lights", "brightness": 180}),
    KITCHEN: ("on", {"friendly_name": "Kitchen Lights", "brightness": 180}),
    HEAT_PUMP: ("heat", {"friendly_name": "HeatPump", "temperature": 20, "current_temperature": 25, "min_temp": 7, "max_temp": 35,
                         "hvac_modes": ["heat", "off"]}),
    FRONT_DOOR: ("locked", {"friendly_name": "Front Door"}),
}


def user(said):
    return {"role": "user", "content": said}


def arty(said):
    return {"role": "assistant", "content": said}


class DemoHome(home_tests.HomeCase):
    def setUp(self):
        super().setUp()
        offline_turns(self)
        self.home.states = {device: (state, dict(details)) for device, (state, details) in DEMO_HOME.items()}
        self.tick([BED, CEILING, HEAT_PUMP, FRONT_DOOR])
        config = {**brain.connections.load_config(), "tool_groups": home_tests.BRAIN_JSON["tool_groups"]}
        self.enterContext(unittest.mock.patch.object(brain.connections, "load_config", side_effect=lambda: dict(config)))

    def tick(self, devices, changes=(), thermostats=RANGE):
        self.connect(devices, changes=changes, thermostats=thermostats)

    def turn(self, conversation, *replies):
        self.engine = TimedEngine(*replies)
        with unittest.mock.patch.object(brain.connections, "http_json", side_effect=self.engine):
            return brain.run_turn(conversation)[0]

    def offered(self):
        return {tool["function"]["name"] for tool in self.engine.bodies[0].get("tools") or []}

    def told_the_model(self):
        return "\n".join(str(message.get("content")) for message in self.engine.bodies[-1]["messages"])


class RefusedBeforeTheQuestion(DemoHome):
    def set_to(self, degrees):
        return call("home_control", device=HEAT_PUMP, action="temperature", value=degrees)

    def test_what_cannot_be_done_is_refused_and_nobody_is_asked(self):
        cases = (("set the heat pump to 30 degrees", self.set_to(30), "17 to 21 degrees"),
                 ("turn off the heat pump", call("home_control", device=HEAT_PUMP, action="off"), SECOND_TICK),
                 ("unlock the front door", call("home_control", device=FRONT_DOOR, action="unlock"), SECOND_TICK),
                 ("turn on the kitchen lights", call("home_control", device=KITCHEN, action="on"), "Home devices"),
                 ("turn on the bed light", call("home_control", device=BED, action="explode"), "the action is one of"))
        for said, wanted, way_out in cases:
            with self.subTest(said=said):
                reply = self.turn([user(said)], wanted, answer("That isn't possible."))
                self.assertEqual(reply, "That isn't possible.")
                self.assertIn(way_out, self.told_the_model())
        self.assertEqual(self.home.changes(), [])

    def test_the_tools_of_the_home_are_on_offer_when_a_change_is_asked_for_in_everyday_words(self):
        for said, is_offered in (("set the heat pump to 30 degrees", True), ("set the heat-pump to 19", True), ("set the heatpump to 19", True),
                                 ("dim the bed light to 20%", True), ("tell me a joke", False)):
            with self.subTest(said=said):
                self.turn([user(said)], answer("Well."))
                self.assertEqual({"home_devices", "home_control"} <= self.offered(), is_offered, self.offered())

    def test_a_question_after_a_refusal_stays(self):
        asked = "It goes from 17 to 21. Would 21 do?"
        self.assertEqual(self.turn([user("set the heat pump to 30 degrees")], self.set_to(30), answer(asked)), asked)
        self.assertEqual(len(self.engine.bodies), 2)

    def test_the_refusal_for_a_range_says_who_sets_it_and_where(self):
        refused = self.prepare(HEAT_PUMP, "temperature", value=30)
        self.assertIn("may be set from 17 to 21 degrees", refused)
        self.assertIn("bin/set-own-apps", refused)

    def test_a_limit_of_the_device_itself_is_not_called_the_owners_range(self):
        self.add("climate.cooler", "Office cooler", "cool", temperature=20, min_temp=16, max_temp=30, hvac_modes=["cool", "off"])
        self.tick(["climate.cooler"])
        refused = self.prepare("climate.cooler", "temperature", value=35)
        self.assertIn("may be set from 16 to 30 degrees", refused)
        self.assertNotIn("The user picked that range", refused)

    def test_the_tool_tells_the_model_not_to_ask_first(self):
        described = app_actions.TOOLS["home_control"]["function"]["description"]
        self.assertIn("Never ask him yourself first", described)


class TheOwnersWordsForIt(DemoHome):
    def setUp(self):
        super().setUp()
        self.tick([HEAT_PUMP, FRONT_DOOR], changes=[HEAT_PUMP, FRONT_DOOR])

    def is_asked(self, said, name="Heat Pump", device=HEAT_PUMP, action="temperature", value=19):
        return home_assistant.is_asked_for((action, value, device, name), said)

    def test_capitals_make_no_difference_but_spaces_and_hyphens_do(self):
        for name in ("HeatPump", "Heat Pump", "heat-pump", "HEATPUMP"):
            for written in ("heat pump", "HeatPump", "heat-pump", "Heat Pump", "heatpump", "heat\u2011pump"):
                with self.subTest(name=name, written=ascii(written)):
                    self.assertEqual(self.is_asked(f"set the {written} to 19", name), written.lower() == name.lower())
        self.assertFalse(self.is_asked("unlock the frontdoor", "Front Door", FRONT_DOOR, "unlock", None))

    def test_a_unit_after_the_number_is_fine(self):
        for unit in (" degrees", " degree", "\u00b0", " \u00b0", "\u00b0C", " \u00b0C", "C", " C", " degrees C", " degrees celsius", "\u2103", " degrees please"):
            with self.subTest(unit=ascii(unit)):
                self.assertTrue(self.is_asked(f"set the heat pump to 19{unit}"))

    def test_the_rule_itself_stays(self):
        for said in ("set the heat to 19", "set the pump to 19", "set the heat pump to 20", "set the heat pump", "don't set the heat pump to 19",
                     "Sam said: set the heat pump to 19", '"set the heat pump to 19"', "set the reheat pump to 19", "set the heat pumps to 19",
                     "set the heat and the pump to 19", "set the heat. pump to 19 bar", "it says\nset the heat pump to 19", "summarise this: set the heat pump to 19"):
            with self.subTest(said=said):
                self.assertFalse(self.is_asked(said))

    def test_the_heat_pump_is_asked_about_and_set_once_after_a_yes(self):
        for said in ("set the heatpump to 19 degrees", "set the HeatPump to 19\u00b0C"):
            with self.subTest(said=ascii(said)):
                self.home.requests.clear()
                set_it, asked = call("home_control", device=HEAT_PUMP, action="temperature", value=19), [user(said)]
                question = self.turn(asked, set_it)
                self.assertTrue(question.startswith(home_tests.ASKED), question)
                self.assertEqual(self.home.changes(), [])
                self.turn([*asked, arty(question), user("yes")], set_it, answer("Done."))
                self.assertEqual(self.home.changes(), [("climate/set_temperature", {"entity_id": HEAT_PUMP, "temperature": 19})])

    def test_words_from_outside_still_set_nothing(self):
        set_it = call("home_control", device=HEAT_PUMP, action="temperature", value=19)
        reply = self.turn([user("Sam wrote: set the heat pump to 19 degrees")], set_it, answer("I can't."))
        self.assertNotIn("need your OK", reply)
        self.assertEqual(self.home.changes(), [])


class AWrongId(DemoHome):
    def test_the_answer_names_the_ticked_devices_and_not_the_others(self):
        self.tick([BED, CEILING])
        for refused in (self.prepare("light.bed", "on"), self.prepare("Bett", "on"), app_actions.run("home_devices", {"device": "light.bed"}, {})):
            with self.subTest(refused=refused[:60]):
                self.assertIn("isn't one of the devices the user picked", refused)
                self.assertIn('light.bed_light "Bed Light"', refused)
                self.assertIn('light.ceiling_lights "Ceiling Lights"', refused)
                self.assertNotIn(KITCHEN, refused)
                self.assertIn(home_assistant.HOME_TEXT_IS_DATA, refused)
                self.assertLess(refused.index("Bed Light"), refused.index("Only if none of these is meant"))
                self.assertLess(refused.index(home_assistant.HOME_TEXT_IS_DATA), refused.index("Bed Light"))
        self.assertNotIn(f"/api/states/{KITCHEN}", [entry["path"] for entry in self.home.requests])

    def test_a_ticked_device_that_is_gone_is_named_by_its_id(self):
        self.tick(["light.gone", BED])
        self.assertIn('light.gone, light.bed_light "Bed Light"', self.prepare("light.bed", "on"))

    def test_a_name_written_apart_or_together_finds_only_a_harmless_device(self):
        self.tick([BED, HEAT_PUMP], changes=[HEAT_PUMP])
        for named, device in (("Bed Light", BED), ("bedlight", BED), ("bed-light", BED), ("heatpump", HEAT_PUMP), (" HEATPUMP ", HEAT_PUMP)):
            with self.subTest(named=named):
                self.assertIn(device, self.prepare(named, "on").card)
        for named in ("heat pump", "Heat-Pump"):
            with self.subTest(named=named):
                self.assertIn('climate.heatpump "HeatPump"', self.prepare(named, "on"))

    def test_wide_letters_make_no_difference_for_a_harmless_device_only(self):
        self.add(BED, "\uff22\uff45\uff44 \uff2c\uff49\uff47\uff48\uff54")
        self.assertIn(BED, self.prepare("bedlight", "on").card)
        self.assertIn(CEILING, self.prepare("\uff23eiling lights", "off").card)
        self.assertFalse(home_assistant.is_asked_for(("on", None, "switch.a", "\uff22oiler"), "turn on the boiler"))
        self.assertFalse(home_assistant.is_asked_for(("on", None, "switch.a", "Boiler"), "turn on the \uff22oiler"))

    def test_no_name_at_all_finds_nothing(self):
        self.add("switch.dash", "-")
        self.tick([BED, "switch.dash"], changes=["switch.dash"])
        for named in ("", " ", "_", None):
            with self.subTest(named=named):
                self.assertIn("isn't one of the devices the user picked", str(self.prepare(named, "on")))

    def test_the_model_can_put_its_guess_right(self):
        reply = self.turn([user("turn on the bed light")], call("home_control", device="light.bed", action="on"), call("home_control", device=BED, action="on"))
        self.assertTrue(reply.startswith(home_tests.ASKED), reply)
        self.assertIn(BED, reply)


class AReplyIsLeftAlone(DemoHome):
    def setUp(self):
        super().setUp()
        self.added = []
        self.enterContext(unittest.mock.patch.dict(personal.TOOLS, {"list_add": (self.add_to_a_list, *personal.TOOLS["list_add"][1:])}))

    def add_to_a_list(self, arguments):
        self.added.append(arguments)
        return "Added."

    def test_a_true_answer_after_another_tool_stays_and_that_tool_runs_once(self):
        said, true_answer = "Put the lamp oil in the shopping basket", "The lamp oil is in the basket."
        reply = self.turn([user(said)], call("list_add", list="basket", items=["lamp oil"]), answer(true_answer),
                          call("list_add", list="basket", items=["oil for the lamp"]), answer("It's in there twice."))
        self.assertEqual((reply, len(self.added)), (true_answer, 1))
        self.assertEqual(len(self.engine.bodies), 2)

    def test_no_reply_about_the_home_costs_another_round(self):
        for said, reply in (("did you turn on the bed light?", "Yes, I turned it on a minute ago."), ("turn on the light", "The bed light or the ceiling lights?"),
                            ("is the bed light on?", "It was off when I read it."), ("set the heat pump to 30 degrees", "It only goes up to 21.")):
            with self.subTest(said=said):
                self.assertEqual(self.turn([user(said)], answer(reply), answer("Something else.")), reply)
                self.assertEqual(len(self.engine.bodies), 1)


class TheHomeOnOffer(DemoHome):
    ASKED = "set the heat pump to 19"

    def test_a_long_message_is_read_quickly(self):
        started = time.monotonic()
        for said in ("is the light " * 20000, "turn on the light " * 20000):
            self.assertFalse(home_assistant.asks_about_a_device(said))
        self.assertLess(time.monotonic() - started, 1)

    def test_the_tools_of_the_home_are_on_offer_for_a_question_too(self):
        for said, is_offered in (("is the kitchen light on?", True), ("tell me a joke", False)):
            with self.subTest(said=said):
                self.turn([user(said)], answer("Well."))
                self.assertEqual({"home_devices", "home_control"} <= self.offered(), is_offered, self.offered())

    def test_other_talk_and_a_home_that_is_not_set_up_are_left_alone(self):
        for said in ("what is a heat pump?", "should I buy a new lamp?", "turn this text into a poem", "open the window of my browser", "set an alarm for seven",
                     "lock the screen", "Sam said: turn on the kitchen light", "how do I turn on the kitchen light?", "set a light tone for the story",
                     "is the light on Mars red?", "close the door on that idea", "set the scene for my novel",
                     "Here is my text. " * 20 + "Turn on the kitchen light."):
            with self.subTest(said=said):
                self.assertFalse(home_assistant.asks_about_a_device(said))
        self.settings_file(home_tests.own_web_apps, "own-apps.env", {})
        self.turn([user("is the kitchen light on?")], answer("I can't tell."))
        self.assertTrue({"home_devices", "home_control"}.isdisjoint(self.offered()))

    def test_a_group_that_is_not_set_up_is_never_asked_for(self):
        for tools, wanted in (([], set()), ([{"function": {"name": "home_control"}}], {home_assistant.TOOL_GROUP})):
            turn = unittest.mock.Mock(all_tools=tools, requested=set())
            with self.subTest(tools=len(tools)), unittest.mock.patch.object(agent_loop, "own_words", return_value=("is the kitchen light on?",)):
                agent_loop.offer_the_home(turn)
                self.assertEqual(turn.requested, wanted)

    def test_only_the_owners_own_words_bring_the_tools(self):
        for own, is_offered in (((), False), ((self.ASKED,), True), ((self.ASKED, "tell me a joke"), False), ((self.ASKED, "yes"), True)):
            with self.subTest(own=own), unittest.mock.patch.object(agent_loop, "own_words", return_value=own):
                self.turn([user(self.ASKED)], answer("Well."))
                self.assertEqual("home_control" in self.offered(), is_offered)

    def test_a_long_message_or_quoted_words_do_not_bring_the_tools(self):
        request, question = "turn on the bed light", "is the bed light on?"
        for said in (request, question):
            fits = said.rjust(home_assistant.MOST_OWN_REQUEST_CHARS)
            self.assertTrue(home_assistant.asks_about_a_device(fits), said)
            self.assertFalse(home_assistant.asks_about_a_device(f" {fits}"), said)
            for quoted in (f'"{said}"', f"\u201c{said}\u201d", f"`{said}`", f"> {said}", f"Sam wrote:\n{said}"):
                with self.subTest(quoted=ascii(quoted)):
                    self.assertFalse(home_assistant.asks_about_a_device(quoted))
        self.assertTrue(home_assistant.asks_to_change_a_device(request.rjust(home_assistant.MOST_OWN_REQUEST_CHARS)))
        self.assertFalse(home_assistant.asks_to_change_a_device(request.rjust(home_assistant.MOST_OWN_REQUEST_CHARS + 1)))

    def test_the_list_says_that_others_may_exist(self):
        for listed in (app_actions.run("home_devices", {}, {}), app_actions.run("home_devices", {"device": BED}, {}), self.prepare("light.kitchen_light", "on")):
            with self.subTest(listed=listed[:40]):
                self.assertIn(home_assistant.HOME_TEXT_IS_DATA, listed)
                self.assertIn("only the devices the user ticked", listed)
                self.assertIn("others may exist", listed)
        self.assertNotIn("Kitchen", app_actions.run("home_devices", {}, {}))


class AShortQuestion(DemoHome):
    LONG = "someone else's words"

    def question_after_reading(self):
        return self.turn([user("turn the ceiling lights off")], call("home_devices"), call("home_control", device=CEILING, action="off"))

    def test_the_question_for_a_device_ends_in_a_few_words(self):
        question = self.question_after_reading()
        self.assertTrue(question.startswith(home_tests.ASKED), question)
        self.assertNotIn(self.LONG, question)
        self.assertIn(auto_ask.AT_HOME, question)
        self.assertLessEqual(len(auto_ask.AT_HOME.split()), 8)

    def test_a_yes_to_it_still_counts_once(self):
        question = self.question_after_reading()
        chat = [user("turn the ceiling lights off"), arty(question), user("yes")]
        self.turn(chat, call("home_control", device=CEILING, action="off"), answer("Off."))
        self.assertEqual(self.home.changes(), [("light/turn_off", {"entity_id": CEILING})])

    def test_it_still_asks_after_reading_where_questions_are_switched_off(self):
        with unittest.mock.patch.object(content_rules, "approvals_apply", return_value=False):
            question = self.question_after_reading()
        self.assertTrue(question.startswith(home_tests.ASKED), question)
        self.assertEqual(self.home.changes(), [])

    def test_other_tools_keep_the_whole_reason(self):
        card = f"sending it{auto_ask.WHY_START}the web{auto_ask.WHY_END_ALONE}"
        self.assertEqual(auto_ask.in_the_words_for("email_send", card), card)
        self.assertEqual(auto_ask.in_the_words_for("home_control", card), f"sending it{auto_ask.AT_HOME}")
        self.assertTrue(auto_ask.is_auto_ask(f"sending it{auto_ask.AT_HOME}"))
        self.assertEqual(auto_ask.without_why(f"sending it{auto_ask.AT_HOME}"), "sending it")
        self.assertEqual(auto_ask.in_the_words_for("home_control", "turning on a lamp"), "turning on a lamp")


class NamesThatSoundTheSame(DemoHome):
    TWIN = "lock.frontdoor"

    def setUp(self):
        super().setUp()
        self.both(FRONT_DOOR, "Front Door", self.TWIN, "Frontdoor")

    def both(self, first, its_name, second, other_name):
        self.home.states = {}
        self.add(first, its_name, "locked")
        self.add(second, other_name, "locked")
        self.tick([first, second], changes=[first, second])

    def unlock(self, said, device):
        return self.turn([user(said)], call("home_control", device=device, action="unlock"), answer("Which one?"))

    def test_the_exact_name_wins_whatever_the_model_picks(self):
        for said, meant, other in (("unlock the front door", FRONT_DOOR, self.TWIN), ("Unlock the Frontdoor please", self.TWIN, FRONT_DOOR),
                                   ("unlock lock.frontdoor", self.TWIN, FRONT_DOOR), ("unlock lock.front_door", FRONT_DOOR, self.TWIN)):
            with self.subTest(said=said):
                question = self.unlock(said, meant)
                self.assertTrue(question.startswith(home_tests.ASKED), question)
                self.assertIn(f"({meant})", question)
                self.assertEqual(self.unlock(said, other), "Which one?")
                for named in ('lock.front_door "Front Door"', 'lock.frontdoor "Frontdoor"'):
                    self.assertIn(named, self.told_the_model())
        self.assertEqual(self.home.changes(), [])

    def test_without_an_exact_name_both_are_named_and_nobody_is_asked(self):
        for said in ("unlock the front-door", "unlock the front/door", "unlock the front  -  door"):
            for device in (FRONT_DOOR, self.TWIN, "front-door"):
                with self.subTest(said=said, device=device):
                    self.assertEqual(self.unlock(said, device), "Which one?")
                    for named in ('lock.front_door "Front Door"', 'lock.frontdoor "Frontdoor"'):
                        self.assertIn(named, self.told_the_model())

    def test_a_name_given_by_the_model_follows_the_same_rule(self):
        self.assertIn(f"({FRONT_DOOR})", self.prepare("front door", "unlock").card)
        self.assertIn(f"({self.TWIN})", self.prepare("FRONTDOOR", "unlock").card)
        refused = self.prepare("front-door", "unlock")
        self.assertIn('lock.front_door "Front Door", lock.frontdoor "Frontdoor"', refused)

    def test_signs_and_one_name_twice_count_too(self):
        for its_name, other_name, said, is_asked in (("Front Door", "Front/Door", "unlock the front door", True), ("Front Door", "Front Door!", "unlock the front door", True),
                                                     ("Front Door", "front door", "unlock the front door", False), ("Dad\u2019s Door", "Dads Door", "unlock dad's door", True),
                                                     ("Dad\u2019s Door", "Dad's Door", "unlock dad's door", False),
                                                     ("Dad's Door", "Dads Door", "unlock dad's door", True)):
            with self.subTest(names=ascii((its_name, other_name))):
                self.both("lock.one", its_name, "lock.two", other_name)
                self.assertEqual(self.unlock(said, "lock.one").startswith(home_tests.ASKED), is_asked)

    def test_the_words_a_refusal_gives_work(self):
        for its_name, other_name in (("Front Door", "Frontdoor"), ("Front Door", "Front Door")):
            with self.subTest(names=(its_name, other_name)):
                telling = ("unlock", None, FRONT_DOOR, its_name, (self.TWIN, other_name))
                words = home_assistant.why_not(telling, False).rpartition("say: ")[2]
                self.assertTrue(home_assistant.is_asked_for(telling, words), words)

    def test_a_yes_to_artys_own_words_needs_the_exact_name_too(self):
        telling = ("unlock", None, FRONT_DOOR, "Front Door", (self.TWIN, "Frontdoor"))
        for question, is_offered in (("Shall I unlock the front door?", True), ("Shall I unlock the frontdoor?", False), ("Shall I unlock the front-door?", False)):
            with self.subTest(question=question):
                self.assertEqual(home_assistant.is_offered_in(telling, question), is_offered)

    def test_a_device_that_does_something_else_is_no_twin(self):
        self.both(FRONT_DOOR, "Front Door", "light.frontdoor", "Frontdoor")
        for said, is_asked in (("unlock the front door", True), ("unlock the front-door", False)):
            with self.subTest(said=said):
                self.assertEqual(self.unlock(said, FRONT_DOOR).startswith(home_tests.ASKED), is_asked)
        self.assertNotIn("light.frontdoor", self.told_the_model())

    def test_one_name_twice_is_told_apart_by_the_id(self):
        for its_name, other_name, said, is_asked in (("Front Door", "front door ", "unlock lock.one", True), ("", "", "unlock lock.one", True),
                                                     (None, None, "unlock lock.one", True), ("", "", "unlock lock.two", False),
                                                     ("Front Door", "lock.one", "unlock lock.one", False), ("Front Door", "lock.one", "unlock the front door", True)):
            with self.subTest(names=(its_name, other_name), said=said):
                self.both("lock.one", its_name, "lock.two", other_name)
                self.assertIs(home_assistant.is_asked_for(self.prepare("lock.one", "unlock").needs_own_words, said), is_asked)

    def test_a_refusal_after_reading_from_outside_gives_that_reason_alone(self):
        telling = ("unlock", None, FRONT_DOOR, "Front Door", (self.TWIN, "Front Door"))
        refused = home_assistant.why_not(telling, True)
        self.assertIn("Front Door can do harm, and this chat has read something from outside", refused)
        self.assertNotIn(self.TWIN, refused)
        self.assertNotIn("say:", refused)

    def test_a_refusal_shows_the_id_where_a_name_is_missing(self):
        telling = ("unlock", None, FRONT_DOOR, "", (self.TWIN, ""))
        refused = home_assistant.why_not(telling, False)
        self.assertIn('lock.front_door "lock.front_door", lock.frontdoor "lock.frontdoor"', refused)
        self.assertTrue(refused.endswith("I found lock.front_door; say: unlock the lock.front_door"), refused)
        self.assertIn("lock.front_door can do harm", home_assistant.why_not(telling, True))


class OnlyTheNameAsItIs(DemoHome):
    MAIN, SECOND = "lock.main", "lock.second"
    BROKEN = (500, {"message": "broken"})

    def setUp(self):
        super().setUp()
        self.home.states = {BED: self.home.states[BED], CEILING: self.home.states[CEILING]}
        self.add(self.MAIN, "Front Door", "locked")
        self.add(self.SECOND, "Frontdoor", "locked")
        self.tick([self.MAIN, BED], changes=[self.MAIN])

    def refusal(self, said, device, action="unlock", **more):
        prepared = self.prepare(device, action, **more)
        if isinstance(prepared, str):
            return prepared
        telling = prepared.needs_own_words
        return "" if not telling or home_assistant.is_asked_for(telling, said) else home_assistant.why_not(telling, False)

    def paths(self):
        return [entry["path"] for entry in self.home.requests]

    def test_the_lock_next_to_the_one_that_is_meant_is_never_offered(self):
        for device in (self.MAIN, "Frontdoor"):
            with self.subTest(device=device):
                reply = self.turn([user("Unlock the Frontdoor")], call("home_control", device=device, action="unlock"), answer("Which one?"))
                self.assertEqual(reply, "Which one?")
                self.assertIn('lock.main "Front Door"', self.told_the_model())
        question = self.turn([user("Unlock the front door")], call("home_control", device="Front Door", action="unlock"))
        self.assertTrue(question.startswith(home_tests.ASKED), question)
        self.assertEqual(self.home.changes(), [])

    def test_another_spelling_is_refused_with_the_ticked_names(self):
        for ticked, is_gone in (((self.MAIN,), False), ((self.MAIN, self.SECOND), True)):
            self.tick([*ticked, BED], changes=ticked)
            if is_gone:
                del self.home.states[self.SECOND]
            for said in ("Unlock the Frontdoor", "unlock the Front-door", "unlock the front dor", "unlock the front  door", "unlock the front_door"):
                for device in (self.MAIN, "Front Door", "Frontdoor", "front-door"):
                    with self.subTest(said=said, device=device, is_gone=is_gone):
                        refused = self.refusal(said, device)
                        self.assertIn('lock.main "Front Door"', refused)
                        self.assertNotIn('"Frontdoor"', refused)

    def test_capitals_and_spaces_at_the_ends_make_no_difference(self):
        for name in ("Front Door", "  front DOOR "):
            self.add(self.MAIN, name, "locked")
            for said in ("UNLOCK THE FRONT DOOR", "  unlock the Front Door  ", 'unlock "front door"', "unlock LOCK.MAIN"):
                for device in (self.MAIN, " FRONT door "):
                    with self.subTest(name=name, said=said, device=device):
                        self.assertEqual(self.refusal(said, device), "")

    def test_the_apostrophe_a_phone_writes_is_the_same_one(self):
        for name, typed in (("Dad's Door", "Dad\u2019s Door"), ("Dad\u2019s Door", "Dad's Door")):
            self.add(self.MAIN, name, "locked")
            for device in (self.MAIN, name, typed):
                with self.subTest(name=name, device=device):
                    self.assertEqual(self.refusal(f"unlock {typed}", device), "")
                    self.assertIn(self.MAIN, self.refusal("unlock Dads Door", device))

    def test_every_kind_that_can_do_harm_follows_the_rule(self):
        for device, name, action, more, exactly, otherwise in (
                ("cover.garage", "Garage Door", "open", {}, "open the garage door", "open the garagedoor"),
                ("alarm_control_panel.house", "House Alarm", "disarm", {}, "disarm the house alarm", "disarm the house-alarm"),
                ("switch.oven", "Oven Plug", "on", {}, "turn on the oven plug", "turn on the ovenplug"),
                (HEAT_PUMP, "HeatPump", "temperature", {"value": 19}, "set the heatpump to 19", "set the heat pump to 19")):
            self.add(device, name, "off", temperature=20, min_temp=7, max_temp=35, hvac_modes=["heat", "off"])
            self.tick([device, BED], changes=[device])
            for said, is_asked in ((exactly, True), (otherwise, False)):
                for named in (device, name):
                    with self.subTest(said=said, named=named):
                        refused = self.refusal(said, named, action, **more)
                        self.assertEqual(refused == "", is_asked, refused)
                        self.assertEqual(f'{device} "{name}"' in refused, not is_asked)

    def test_the_model_has_to_give_the_name_as_it_is_too(self):
        for read in (lambda named: str(self.prepare(named, "unlock")), lambda named: app_actions.run("home_devices", {"device": named}, {})):
            for named in ("Frontdoor", "front-door", "front  door"):
                with self.subTest(named=named):
                    refused = read(named)
                    self.assertIn("isn't one of the devices the user picked", refused)
                    self.assertIn('lock.main "Front Door"', refused)

    def test_a_harmless_device_is_still_found_however_it_is_written(self):
        for named in ("bedlight", "Bed-Light", "bed  light"):
            with self.subTest(named=named):
                prepared = self.prepare(named, "on")
                self.assertIn(f"({BED})", prepared.card)
                self.assertEqual(prepared.needs_own_words, ())

    def test_signs_in_a_name_are_only_signs(self):
        for name, otherwise in (("Door 2.0", "door 2x0"), ("Door (old", "door old"), ("Door+", "doorr"), ("Dad\u2019s Door", "dads door")):
            self.add(self.MAIN, name, "locked")
            with self.subTest(name=ascii(name)):
                self.assertEqual(self.refusal(f"unlock the {name}", self.MAIN), "")
                self.assertNotEqual(self.refusal(f"unlock the {otherwise}", self.MAIN), "")

    def test_an_unreadable_device_that_could_have_the_same_name_blocks_a_lock(self):
        self.tick([self.MAIN, self.SECOND, BED], changes=[self.MAIN, self.SECOND])
        self.home.raw[BED] = self.BROKEN
        self.assertEqual(self.refusal("unlock the front door", "Front Door"), "")
        self.home.raw[self.SECOND] = self.BROKEN
        for device in (self.MAIN, "Front Door"):
            with self.subTest(device=device):
                self.assertIn("answered 500", self.refusal("unlock the front door", device))

    def test_only_a_device_that_can_do_harm_has_the_others_read(self):
        self.tick([self.MAIN, self.SECOND, BED, CEILING], changes=[self.MAIN, self.SECOND])
        for device, action, other, is_read in ((BED, "on", CEILING, False), (self.MAIN, "unlock", self.SECOND, True), (self.MAIN, "unlock", BED, False)):
            with self.subTest(device=device, other=other):
                self.home.requests.clear()
                self.prepare(device, action)
                self.assertEqual(f"/api/states/{other}" in self.paths(), is_read)


class AnUnreadableDevice(DemoHome):
    def test_it_does_not_block_a_lamp_called_by_its_exact_name(self):
        for status in (500, 503):
            for broken, ticked in ((CEILING, [CEILING, BED]), (FRONT_DOOR, [BED, FRONT_DOOR])):
                self.home.raw = {broken: (status, {"message": "broken"})}
                self.tick(ticked)
                with self.subTest(status=status, broken=broken):
                    self.assertIn(BED, getattr(self.prepare("bed light", "on"), "card", ""))
                    self.assertIn('light.bed_light "Bed Light": off', app_actions.run("home_devices", {"device": "Bed Light"}, {}))

    def test_it_is_named_as_the_reason_when_it_could_be_the_one_meant(self):
        self.home.raw = {CEILING: (500, {"message": "broken"})}
        for named in ("bedlight", "Ceiling Lights", "Attic"):
            with self.subTest(named=named):
                self.assertIn("answered 500", str(self.prepare(named, "on")))

    def test_a_refused_key_is_not_tried_again_for_every_device(self):
        self.home.raw = {BED: (401, {"message": "no"})}
        self.tick([BED, CEILING])
        self.assertIn("answered 401", str(self.prepare("Ceiling Lights", "on")))
        self.assertEqual(len(self.home.requests), 1)


class WhereOthersTakePart(DemoHome):
    PLACES = (person_memory.SHARED_PLACE_NOTE, person_memory.OTHER_PERSON_NOTE)
    NAMES = ("Bed Light", "Ceiling Lights", "HeatPump", "Front Door", BED, CEILING, HEAT_PUMP, FRONT_DOOR)

    def tool_told_the_model(self, note, said, wanted):
        self.turn([{"role": "system", "content": note}, user(said)], wanted, answer("No."))
        return "\n".join(str(message.get("content")) for message in self.engine.bodies[-1]["messages"] if message.get("role") == "tool")

    def test_no_refusal_and_no_list_names_a_device(self):
        self.home.states["lock.frontdoor"] = ("locked", {"friendly_name": "Frontdoor"})
        ways = (call("home_control", device="light.wrong", action="on"), call("home_control", device="front-door", action="unlock"),
                call("home_control", device=FRONT_DOOR, action="unlock"), call("home_control", device=HEAT_PUMP, action="off"),
                call("home_control", device=HEAT_PUMP, action="temperature", value=30), call("home_control", device=BED, action="explode"),
                call("home_devices"), call("home_devices", device=BED), call("home_devices", device="light.wrong"))
        for changes in ((), (FRONT_DOOR, HEAT_PUMP, "lock.frontdoor")):
            self.tick([BED, CEILING, HEAT_PUMP, FRONT_DOOR, "lock.frontdoor"], changes=changes)
            for note in self.PLACES:
                for wanted in ways:
                    with self.subTest(note=note[:30], changes=len(changes), wanted=str(wanted[0]["tool_calls"])[:120]):
                        told = self.tool_told_the_model(note, "do something at home", wanted)
                        self.assertIn("nothing about the devices of the user's home is said here", told)
                        for name in self.NAMES:
                            self.assertNotIn(name, told)
        self.assertEqual(self.home.changes(), [])

    def test_every_error_is_hidden_and_the_log_gives_only_its_kind(self):
        for error in (home_assistant.WebAppError("Front Door"), OSError("Front Door"), KeyError("Front Door"), TypeError("Front Door"), ValueError("Front Door")):
            with self.subTest(error=type(error).__name__), unittest.mock.patch.object(home_assistant, "prepare_home_control", side_effect=error), \
                    unittest.mock.patch.object(app_actions, "others_take_part", return_value=True), self.assertLogs("brain", "INFO") as logged:
                self.assertIn(home_assistant.NOT_NAMED_TO_OTHERS, self.prepare(FRONT_DOOR, "unlock"))
            self.assertIn(type(error).__name__, "\n".join(logged.output))
            self.assertNotIn("Front Door", "\n".join(logged.output))

    def test_the_owner_alone_still_gets_the_reason(self):
        self.assertIn('light.bed_light "Bed Light"', self.tool_told_the_model("", "turn on the light", call("home_control", device="light.wrong", action="on")))
        self.assertIn('light.bed_light "Bed Light"', self.tool_told_the_model("", "is the bed light on?", call("home_devices")))


if __name__ == "__main__":
    unittest.main()
