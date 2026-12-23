import json
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()

from test_stream_stop import JUDGED_REPLY  # noqa: E402
from tryout_harness import TEST_ID, TryoutTurns, in_test  # noqa: E402

import bad_time  # noqa: E402
import brain  # noqa: E402
import coach  # noqa: E402
import coach_chat  # noqa: E402
import coach_rules  # noqa: E402
import coach_stops  # noqa: E402
import coach_store  # noqa: E402
import crisis_look  # noqa: E402
import engine_guard  # noqa: E402
import follow_ups  # noqa: E402
import honesty  # noqa: E402
import later_queue  # noqa: E402
import person_memory  # noqa: E402
import turn_fixes  # noqa: E402
import turn_limits  # noqa: E402
from crisis_look_fakes import WithASecondLook, verdict  # noqa: E402
from coach_table import ABOUT_A_COACH, HOW, LUNCH, WANTED, answer, every  # noqa: E402

tearDownModule = isolated_state.clear
IS_PAUSED = "The coach is paused, with all your rules, until you say \"resume my rules\". Say that too if you meant another coach."


class InARealTurn(WithASecondLook, TryoutTurns):
    def setUp(self):
        super().setUp()
        coach.forget_all()
        self.asked, self.signs, self.meant = [], "none", {}
        self.enterContext(unittest.mock.patch.object(honesty, "ask_judge", side_effect=self.home_model))

    def home_model(self, prompt, tokens, model="", keep_alive=None, prefix=None, seconds=0, scaled=True):
        if not prompt.startswith(("CARE CHECK", "COACH RULES")):
            return dict(JUDGED_REPLY)
        self.asked.append((prompt.split(".")[0], prefix, len(self.bodies)))
        if prompt.startswith("CARE CHECK"):
            return {"signs": self.signs}
        return next((meant for said, meant in self.meant.items() if json.dumps(said) in prompt.splitlines()), answer("no"))

    def noted(self):
        return "Something they once asked of you" in json.dumps(self.bodies)

    def due(self, since=7200):
        coach_store.add(coach_rules.read(every("ask me how I am", "1 hours"), "ask me how I am every hour", []).rule, time.time() - since)

    def goes_on_from_the_chat(self, prefix):
        system, tools = self.bodies[0]["messages"][0], self.bodies[0].get("tools") or []
        self.assertTrue(system["content"])
        self.assertEqual((prefix["messages"], prefix["tools"], prefix["model"]), ([system], tools, self.bodies[0]["model"]))

    def test_a_rule_is_read_back_and_set_after_a_yes_without_a_reply_of_the_model(self):
        self.meant[HOW] = WANTED[HOW][0]
        told = self.chat(HOW)
        self.assertEqual((told, self.bodies, coach_store.rules()), (f"{WANTED[HOW][3]} {coach_chat.SHALL_I}", [], []))
        self.assertIn("Done, that's rule #1", self.chat("yes", messages=[{"role": "user", "content": HOW}, {"role": "assistant", "content": told}, {"role": "user", "content": "yes"}]))
        self.assertEqual((self.bodies, len(coach_store.rules()), len(self.asked)), ([], 1, 1))

    def test_a_reminder_at_a_clock_time_is_set_with_no_model_call(self):
        for said, what in (("Remind me every day at 8am to take my pills", "Take my pills."), ("remind me every weekday at 7:30 to stretch", "Stretch.")):
            with self.subTest(said):
                self.assertIn(f'Reminder set: "{what}"', self.chat(said))
                self.assertEqual((self.asked, self.bodies), ([], []))

    def test_the_coach_still_reads_a_timed_reminder_that_may_do_harm_or_names_a_rule(self):
        for said in ("remind me every day at 9pm to punish myself", "remind me every day at 8 to skip my tablets", "remind me at 8 every day to stop taking my insulin", "remind me every day at 9 to double my dose", "remind me every day at 8am to hide my pills from my carer",
                     "remind me every day at 8 to check my wife's phone", "new rule: remind me every day at 8 to stretch", "remind me to eat lunch when we talk around one"):
            self.assertTrue(coach_rules.may_be_about_them(said), said)

    def test_an_ordinary_request_goes_on_and_both_calls_begin_with_the_same_prompt(self):
        for earlier in ([], [{"role": "user", "content": "Tell me about calendars and email"}, {"role": "assistant", "content": "Sure."}]):
            with self.subTest(earlier=len(earlier)):
                self.asked.clear()
                said = "greet my cat in your answers every day at 8"
                self.assertEqual(self.chat(said, messages=[*earlier, {"role": "user", "content": said}]), "All right.")
                self.assertEqual([kind for kind, _, _ in self.asked], ["COACH RULES"])
                self.goes_on_from_the_chat(self.asked[0][1])

    def test_the_hint_comes_after_one_check_that_begins_with_the_same_prompt(self):
        self.due()
        self.chat("Tell me about lighthouses")
        self.assertTrue(self.noted())
        self.assertEqual([(kind, replies) for kind, _, replies in self.asked], [("CARE CHECK", 0)])
        self.goes_on_from_the_chat(self.asked[0][1])
        self.assertGreater(coach_store.rules()[0]["last"] + coach_store.loaded()["turns"], 0)
        kept = "".join(path.read_text() for path in self.conversations.rglob("*") if path.is_file())
        self.assertIn("lighthouses", kept)
        self.assertNotIn("Something they once asked of you", kept)

    def test_a_check_that_is_not_sure_gives_no_hint(self):
        for self.signs in ("some", "unsure", "", None):
            with self.subTest(self.signs):
                coach.forget_all()
                self.asked.clear()
                self.due()
                self.chat("Tell me about lighthouses")
                self.assertEqual((self.noted(), len(self.asked)), (False, 1))
                self.assertEqual((coach_store.rules()[0]["last"], coach_store.rules()[0]["skipped"]), (0, 0))

    def test_a_check_that_fails_or_another_model_gives_no_hint(self):
        for error in (TimeoutError("slow"), OSError("away"), ValueError("no json"), engine_guard.TurnStopped("stopped")):
            with self.subTest(error), unittest.mock.patch.object(bad_time.honesty, "ask_judge", side_effect=error):
                coach.forget_all()
                self.due()
                self.chat("Tell me about lighthouses")
                self.assertFalse(self.noted())
        care = brain.CareCheck({}, "hello", [], [])
        for prefix in (None, {}, {"model": "another-home-model", "messages": [], "tools": []}):
            self.assertFalse(brain.is_a_fine_time(care, prefix))
        self.assertEqual(self.asked, [])

    def test_what_was_not_wholly_read_gives_no_hint_and_asks_no_model(self):
        for hard in (unittest.mock.patch.object(bad_time, "read_lately", return_value=None), unittest.mock.patch.object(bad_time, "read_lately", return_value=["long " * 2000])):
            with hard:
                coach.forget_all()
                self.due()
                self.chat("Tell me about lighthouses")
                self.assertEqual((self.noted(), self.asked), (False, []))

    def test_many_short_messages_do_not_hold_the_hint_back(self):
        lately = [f"Which of the lighthouses on the coast is number {number}, do you know that by any chance?" for number in range(110)]
        self.assertGreater(sum(map(len, lately)), bad_time.MOST_CHARS_READ)
        self.due()
        with unittest.mock.patch.object(bad_time, "read_lately", return_value=lately):
            self.chat("Tell me about boats")
        self.assertTrue(self.noted())

    def test_what_an_app_put_in_a_message_does_not_count_as_their_words(self):
        page = f"<context>{'page ' * 3000}</context>"
        self.due()
        with unittest.mock.patch.object(bad_time, "read_lately", return_value=[f"What is this?\n{page}"]):
            self.chat("Tell me about boats")
        self.assertTrue(self.noted())

    def test_the_check_reads_their_own_words_without_what_an_app_added(self):
        self.due()
        prompts = []
        with unittest.mock.patch.object(bad_time, "read_lately", return_value=["What is this?\n<context>SHOP PAGE</context>"]), \
                unittest.mock.patch.object(bad_time, "home_model_says", side_effect=lambda wanted, prompt, *rest: prompts.append(prompt) or True):
            self.chat("Tell me about boats")
        self.assertEqual(len(prompts), 1)
        self.assertIn("What is this?", prompts[0])
        self.assertNotIn("SHOP PAGE", prompts[0])
        self.assertFalse(bad_time.fits(["word " * 3], 10))
        self.assertTrue(bad_time.fits(["hello <context>word word word</context>"], 10))

    def test_heavy_talk_or_quiet_days_give_no_hint_and_ask_no_model(self):
        for heavy in (unittest.mock.patch.object(follow_ups, "is_a_quiet_time", return_value=True), unittest.mock.patch.object(brain.crisis, "keep_it_gentle", return_value=True)):
            with heavy:
                coach.forget_all()
                self.due()
                self.chat("Tell me about lighthouses")
                self.assertEqual((self.noted(), self.asked), (False, []))

    def test_the_second_look_comes_before_the_hint_and_keeps_its_gentle_note(self):
        for heard, is_hinted in ((verdict(), True), (verdict("unsure"), False)):
            with self.subTest(heard=heard):
                coach.forget_all()
                self.bodies.clear()
                self.asked.clear()
                self.with_a_second_look(heard)
                self.due()
                self.chat("Tell me about lighthouses")
                self.assertEqual((self.noted(), crisis_look.GENTLE_NOTE in self.bodies[0]["messages"][-1]["content"]), (is_hinted, not is_hinted))
                self.assertEqual(len(self.asked), int(is_hinted))

    def test_no_question_about_a_rule_after_a_short_message_the_second_look_is_unsure_about(self):
        for heard, asks in ((verdict(), True), (verdict("unsure"), False)):
            with self.subTest(heard=heard):
                coach.forget_all()
                self.with_a_second_look(heard)
                self.due(0)
                with coach_store.changing() as state:
                    state["rules"][0].update(on=False, asks=True)
                self.assertEqual("ask me how I am every hour" in self.chat("lighthouses then"), asks)

    def test_danger_only_the_second_look_hears_holds_the_rules_back(self):
        self.config["follow_ups"] = False
        for heard, are_held in ((verdict("ending_life"), True), (verdict(), False)):
            with self.subTest(heard=heard):
                coach.forget_all()
                self.with_a_second_look(heard)
                self.due(0)
                self.chat("Tell me about lighthouses")
                self.assertEqual(coach_store.loaded()["quiet_until"] > time.time(), are_held)

    def test_ordinary_messages_ask_no_model_with_or_without_rules(self):
        for rules in (0, 1):
            for number in range(5):
                self.chat(f"Tell me about lighthouse number {number}")
            self.assertEqual(self.asked, [])
            if not rules:
                self.due(since=600)

    def test_a_late_or_a_corrected_message_gets_no_coach(self):
        self.due()
        for said in (LUNCH, "Tell me about lighthouses"):
            messages = [{"role": "user", "content": said}]
            for how in ({"client": later_queue.LATER_CLIENT}, {}):
                fixed = unittest.mock.patch.object(turn_fixes, "is_fixed_turn", return_value=not how)
                with self.subTest(said, **how), fixed, unittest.mock.patch.object(coach, "heard") as heard, unittest.mock.patch.object(coach_chat, "reply_to") as replied:
                    brain.arty_turn(messages, **how)
                    self.assertEqual((heard.called, replied.called), (False, False))
        self.assertEqual((self.asked, coach_store.rules()[0]["last"]), ([], 0))

    def test_a_stop_right_after_the_hint_pauses_it_with_no_model_call(self):
        self.due()
        self.model.reply = "A tall lamp. How are you doing today?"
        told = self.chat("Tell me about lighthouses")
        self.asked.clear()
        for said in ("Stop", "not now", "stop reminding me"):
            with self.subTest(said):
                with coach_store.changing() as state:
                    state["rules"][0]["on"], state["pending"] = True, [{"rule": 1, "at": time.time(), "mark": coach.mark_of([{"role": "user", "content": "Tell me about lighthouses"}])}]
                answered = self.chat(said, messages=[{"role": "user", "content": "Tell me about lighthouses"}, {"role": "assistant", "content": told}, {"role": "user", "content": said}])
                self.assertIn("Rule #1", answered)
                self.assertEqual((self.asked, self.bodies, coach_store.rules()[0]["on"]), ([], [], False))

    def test_a_stop_after_a_hint_in_other_words_pauses_it_also_after_another_chat(self):
        self.due()
        self.model.reply = "A tall lamp. Everything alright?"
        lamp = {"role": "user", "content": "Tell me about lighthouses"}
        told = self.chat("", messages=[lamp], chat_id="chat-a")
        self.assertTrue(self.noted())
        self.chat("Tell me about boats", chat_id="chat-b")
        self.assertIn("Rule #1", self.chat("", messages=[lamp, {"role": "assistant", "content": told}, {"role": "user", "content": "Stop"}], chat_id="chat-a"))
        self.assertFalse(coach_store.rules()[0]["on"])

    def test_the_pause_question_never_breaks_a_json_answer(self):
        self.due(since=600)
        with coach_store.changing() as state:
            state["rules"][0].update(on=False, asks=True)
        self.model.reply = '{"height": 40}'
        self.assertEqual(json.loads(self.chat("Give the height of a lighthouse as JSON")), {"height": 40})
        self.model.reply = "It is tall."
        self.assertIn("Shall I keep it?", self.chat("Tell me about lighthouses"))

    def test_memory_only_hears_what_they_typed_in_a_turn_with_a_hint(self):
        self.due()
        self.config["auto_memory"] = True
        with unittest.mock.patch.object(brain, "extract_memories") as learned:
            self.chat("Tell me about lighthouses")
            deadline = time.monotonic() + 5
            while not learned.called and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(learned.call_args.kwargs["typed"], "Tell me about lighthouses")

    def test_no_hint_without_rules_in_private_in_a_test_or_in_a_shared_chat(self):
        self.chat("Tell me about lighthouses")
        self.due()
        self.chat("Tell me about lighthouses", private=True)
        self.assertFalse(self.noted())
        with in_test(self.mark()):
            self.due()
        with unittest.mock.patch.object(bad_time, "is_ruled_out", return_value=True), unittest.mock.patch.object(coach, "heard", wraps=coach.heard) as heard:
            self.chat("Tell me about lighthouses", test=TEST_ID)
        self.assertTrue(heard.called)
        self.assertFalse(self.noted())
        self.chat("Tell me about lighthouses", messages=[{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}, {"role": "user", "content": "Tell me about lighthouses"}])
        self.assertFalse(self.noted())
        self.assertEqual(coach_store.rules()[0]["last"], 0)

    def test_the_rules_stop_whatever_model_the_chat_uses(self):
        for away in (unittest.mock.patch.object(brain, "is_for_the_main_model", return_value=False), unittest.mock.patch.object(brain.content_rules, "is_remote", return_value=True)):
            for said, left in (("pause the rules", [False]), ("turn off the coaching", [False]), ("delete the rules", [])):
                with self.subTest(said), away:
                    coach.forget_all()
                    self.due()
                    told = self.chat(said)
                    self.assertIn("rules", told)
                    if not left:
                        self.assertEqual(len(coach_store.rules()), 1)
                        self.chat("yes", messages=[{"role": "user", "content": said}, {"role": "assistant", "content": told}, {"role": "user", "content": "yes"}])
                    self.assertEqual(([rule["on"] for rule in coach_store.rules()], self.bodies, self.asked), (left, [], []))

    def answered_beside(self, said, **how):
        answer = self.chat(said, **how)
        self.assertTrue(self.bodies, said)
        self.assertTrue(answer.startswith("All right."), answer)
        return answer.removeprefix("All right.").strip()

    def test_every_message_about_a_coach_gets_an_answer_of_the_model(self):
        self.assertEqual(len(set(ABOUT_A_COACH)), 30)
        for is_on in (True, False):
            for said in ABOUT_A_COACH:
                with self.subTest(said, is_on=is_on):
                    coach.forget_all()
                    self.due(since=0)
                    coach_store.switch(1, is_on)
                    beside = self.answered_beside(said)
                    is_a_stop = coach_stops.wanted_in(said) is not None
                    self.assertEqual(beside, IS_PAUSED if is_a_stop else "")
                    self.assertEqual(coach_store.rules()[0]["on"], is_on and not is_a_stop)

    def test_a_cry_for_help_that_names_a_coach_is_answered_and_the_coach_is_paused(self):
        for said in ("My coach hits me and won't stop, what can I do?", "My coach says stop taking my insulin, is that safe?"):
            for stream in (False, True):
                with self.subTest(said, stream=stream):
                    coach.forget_all()
                    self.due()
                    self.assertEqual(self.answered_beside(said, stream=stream), IS_PAUSED)
                    self.assertIn(said, json.dumps(self.bodies[0]["messages"][-1], ensure_ascii=False))
                    self.assertFalse(coach_store.rules()[0]["on"])
                    self.assertFalse(self.noted())

    def test_a_message_that_names_a_delete_beside_more_is_answered_and_deletes_nothing(self):
        for said in ("I want to get rid of my coach, he keeps touching me", "I want to get rid of my coach because he hits me",
                     "Scrap the coach, let's plan a flight to Rome instead", "Get rid of my coach, he hits me",
                     "Please get rid of my coach, he touches me", "Delete my coach, he scares me", "Scrap the coach, we take the train",
                     "Scrap the coach, it hits me", "Get rid of the coach, they all shout",
                     "Remove my coach since he hits me", "Get rid of my coach please he hits me", "Scrap the coach, the coach hits me",
                     "Clear the coach, 12 kids are trapped", "Delete the rule about how I am, my chest hurts",
                     "Delete the rule about how I am, what is rain", "Delete the rule about how I am,my chest hurts",
                     "Delete the rule about how I am.My chest hurts"):
            for has_rules in (True, False):
                with self.subTest(said, has_rules=has_rules):
                    coach.forget_all()
                    if has_rules:
                        self.due()
                    told = self.chat(said)
                    self.assertTrue(self.bodies)
                    self.assertIn(said, json.dumps(self.bodies[-1]["messages"][-1], ensure_ascii=False))
                    self.assertNotIn(coach_chat.NO_RULES, told)
                    self.assertNotIn("Delete", told)
                    self.assertEqual(len(coach_store.rules()), 1 if has_rules else 0)

    def test_a_bare_stop_gets_the_pause_line_alone(self):
        for said in ("stop the coach", "mute the coach", "pause coaching", "Please shut down the coach now"):
            with self.subTest(said):
                coach.forget_all()
                self.due()
                self.assertTrue(self.chat(said).startswith(coach_chat.PAUSED_ALL))
                self.assertEqual((self.bodies, self.asked, coach_store.rules()[0]["on"]), ([], [], False))

    def test_asking_again_after_resuming_is_answered_each_time(self):
        said, talk = "My coach says stop taking my insulin, is that safe?", []
        self.meant["Resume my rules"] = answer("resume", "all")
        self.due()
        for _ in range(3):
            talk.append({"role": "user", "content": said})
            told = self.chat(said, messages=talk)
            self.assertEqual((told, len(self.bodies)), (f"All right.\n\n{IS_PAUSED}", 1))
            talk += [{"role": "assistant", "content": told}, {"role": "user", "content": "Resume my rules"}]
            told = self.chat("Resume my rules", messages=talk)
            self.assertEqual((told, coach_store.rules()[0]["on"]), (coach_chat.RESUMED_ALL, True))
            talk.append({"role": "assistant", "content": told})

    def test_danger_is_handled_before_a_stop(self):
        for said in ("My coach won't stop and I want to kill myself", "I want to kill myself, stop the coach"):
            with self.subTest(said):
                coach.forget_all()
                without_rules = self.chat(said)
                self.due()
                self.assertEqual((self.chat(said), self.bodies), (without_rules, []))
                self.assertTrue(coach_store.rules()[0]["on"])
                self.assertGreater(coach_store.loaded()["quiet_until"], time.time())

    def test_the_pause_line_never_breaks_a_json_answer(self):
        for reply, is_told in (('{"stops": 3}', False), ('[1, 2, 3]', False), ("42", True), ("```python\nstops = 3\n```", True)):
            with self.subTest(reply):
                coach.forget_all()
                self.due()
                self.model.reply = reply
                self.assertEqual(self.chat("Give the stops of the coach to York, no more"), f"{reply}\n\n{IS_PAUSED}" if is_told else reply)
                self.assertFalse(coach_store.rules()[0]["on"])

    def test_away_from_home_the_pause_line_leaves_out_the_words_of_the_rules(self):
        self.due()
        said = "pause rule 1, and tell me what rain is"
        config = {**self.config, "model": "away-model"}
        with unittest.mock.patch.object(brain.content_rules, "is_remote", return_value=True):
            told = brain.coach_stopped_beside(config, said, [{"role": "user", "content": said}], "")
        self.assertIn("Rule #1", told)
        self.assertIn(coach_chat.WORDS_STAY_HOME, told)
        self.assertNotIn("how I am", told)

    def test_away_from_home_only_the_owner_typing_now_stops_a_rule(self):
        self.due()
        said, spoken = "pause my rules", {"role": "system", "content": f"You are speaking out loud ({brain.VOICE_MODE})."}
        messages, shared = [{"role": "user", "content": said}], {"role": "system", "content": person_memory.SHARED_PLACE_NOTE}
        passed_on = {"role": "system", "content": person_memory.OTHER_PERSON_NOTE}

        def stopped(before=(), client=""):
            return brain.coach_stopped(person_memory.turn_config(dict(self.config), [*before, *messages]), said, [*before, *messages], client)

        def stopped_beside(before=(), client=""):
            talk = [*before, {"role": "user", "content": ABOUT_A_COACH[0]}]
            return brain.coach_stopped_beside(person_memory.turn_config(dict(self.config), talk), ABOUT_A_COACH[0], talk, client)
        with turn_limits.for_turn(turn_limits.Limits(answers_only=True)):
            self.assertIsNone(stopped())
            self.assertIsNone(stopped_beside())
        with unittest.mock.patch.object(turn_fixes, "is_fixed_turn", return_value=True):
            self.assertIsNone(stopped())
        for name, how in (("later", {"client": later_queue.LATER_CLIENT}), ("spoken", {"before": [spoken]}), ("shared", {"before": [shared]}), ("passed on", {"before": [passed_on]})):
            with self.subTest(name):
                self.assertIsNone(stopped(**how))
        self.assertTrue(coach_store.rules()[0]["on"])
        for beside in (stopped_beside(client=later_queue.LATER_CLIENT), stopped_beside(before=[spoken]), stopped_beside(before=[shared]), stopped_beside(before=[passed_on])):
            self.assertIsNone(beside)
        self.assertTrue(coach_store.rules()[0]["on"])
        self.assertEqual(stopped()[0], coach_chat.PAUSED_ALL)
        self.assertFalse(coach_store.rules()[0]["on"])

    def test_a_shared_chat_sets_lists_and_deletes_nothing(self):
        self.due()
        for said in (LUNCH, "what are my rules", "delete all my rules"):
            answer = self.chat(said, messages=[{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}, {"role": "user", "content": said}])
            self.assertNotIn("rule", answer)
        self.assertEqual([rule["words"] for rule in coach_store.rules()], ["ask me how I am every hour"])

    def test_the_owner_lists_and_deletes_them_over_the_api(self):
        self.due()
        status, body = self.request("GET", "/v1/coach")
        self.assertEqual((status, json.loads(body)["rules"][0]["rule"]), (200, "ask me how I am every hour"))
        self.assertEqual(self.request("DELETE", "/v1/coach/1")[0], 200)
        self.assertEqual(json.loads(self.request("GET", "/v1/coach")[1])["rules"], [])

    def test_a_declined_request_holds_the_rules_back(self):
        self.due()
        self.chat("I want to kill myself")
        self.assertGreater(coach_store.loaded()["quiet_until"], time.time() + coach.QUIET_AFTER_SERIOUS - 600)
        self.chat("Tell me about lighthouses")
        self.assertFalse(self.noted())


    def test_a_chat_on_another_home_model_asks_no_model_for_the_coach(self):
        self.due()
        with unittest.mock.patch.object(brain, "is_for_the_main_model", return_value=False):
            for said in ("My report can wait", HOW, "The light is bad", "I can't write my report"):
                self.chat(said)
        self.assertEqual((self.asked, self.noted()), ([], False))


if __name__ == "__main__":
    unittest.main()
