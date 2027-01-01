import http.client
import json
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

BRAIN_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402
import machine_speed  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import move_cases  # noqa: E402

import hidden_notes  # noqa: E402
import main_calls  # noqa: E402
import cheer_requests  # noqa: E402
import made_moves  # noqa: E402
import move_library  # noqa: E402
import move_limits  # noqa: E402
import turn_limits  # noqa: E402
import turn_moves  # noqa: E402

CONTRACT = json.loads((BRAIN_DIR.parent / "docs" / "gestures.json").read_text())
GROUPS = json.loads((BRAIN_DIR / "brain.json").read_text())["tool_groups"]
NOSE = [{"seconds": 0.8, "rightArm": {"raise": 90, "forward": 80, "elbow": 130}}, {"seconds": 0.8, "rightHand": "rest"}]
LIKELY = {"do a little bow": "bow", "Scratch your head": "scratch head", "stretch": "stretch", "can you shrug?": "shrug",
          "Arty, salute please!": "salute", "facepalm": "facepalm", "Take a deep breath": "deep breath", "give me a hug": "open arms",
          "I'd like to see you dance": "sway", "clap your hands": "clap", "Hi Arty, do a curtsy": "curtsy",
          "put your hand on your heart": "hand on heart", "show me how you yawn": "yawn", "look around": "look around",
          "raise your hand": "raise hand", "wave your arms": "cheer", "flex your muscles": "flex",
          "raise your hand if you're real": "raise hand"}
LONG = 200_000
LONGEST_SECONDS = 0.1
TRIES = 3
REPEATED = ("a", "a ", "please ", "if you ", "*", "* ", "*a", "*bows* ", "\" ", "`", "\n", "\n*", " ", ".", "I did ", "I bowed. ", "yes ", "my ",
            "can i ", "now ", "let me see you ", "little ", "just finally ", "so really ", "first ", "haha ", "just then ", "lost my ", "_a",
            "what is ", "write ", "yay ", "yay! ", "! ", "?!", " !", "ha ", "ta", "Sam: ", "word-word ", "9 ", "\u6b7b")
NOT_MOVES = ("do a summary", "how do I stretch?", "what is a bow?", "search for bows", "look up the weather", "point at the error",
             "stretch goals for the project", "don't bow", "turn off the light", "open the file", "run the tests", "roll the dice",
             "put your heart into it", "act like a lawyer", "act like a Python interpreter", "mime types", "pretend to write a letter",
             "raise your voice", "He told me to bow to the queen", "wave at me", "nod", "shake your head")


def planned(*said: str, **options) -> turn_moves.Plan:
    return turn_moves.plan([[text] for text in said], GROUPS, **options)


class TheLimits(unittest.TestCase):
    def test_they_match_the_copy_in_the_docs(self):
        as_lists = json.loads(json.dumps({
            "version": move_limits.VERSION,
            "limits": {"maxSteps": move_limits.MAX_STEPS, "maxSeconds": move_limits.MAX_SECONDS, "minStepSeconds": move_limits.MIN_STEP_SECONDS,
                       "maxCharacters": move_limits.MAX_CHARACTERS, "maxNameCharacters": move_limits.MAX_NAME_CHARACTERS},
            "handTargets": move_limits.HAND_TARGETS, "angles": move_limits.ANGLES, "amounts": move_limits.AMOUNTS}))
        self.assertEqual(as_lists, CONTRACT)

    def test_a_number_out_of_range_moves_to_the_nearest_limit(self):
        steps = [{"seconds": 0.01, "shoulders": 3}, {"seconds": 1, "torso": {"lean": 90, "side": -99}, "sway": -4, "head": {"nod": 80}}]
        self.assertEqual(move_limits.fitted_steps(steps), [
            {"seconds": 0.1, "shoulders": 1}, {"seconds": 1, "torso": {"lean": 50, "side": -20}, "sway": -1, "head": {"nod": 35}}])

    def test_a_joint_that_would_turn_too_fast_gets_the_time_it_needs(self):
        steps = move_limits.fitted_steps([{"seconds": 0.1, "leftArm": {"raise": 170}}, {"seconds": 0.1, "leftArm": {"raise": 0}}])
        for step in steps:
            self.assertGreaterEqual(step["seconds"], 170 / move_limits.FASTEST_DEGREES_A_SECOND)

    def test_a_number_too_long_to_reckon_with_drops_the_move(self):
        for step in ({"seconds": 10 ** 400, "knees": 1}, {"seconds": 1, "knees": -10 ** 400}, {"seconds": 1, "head": {"turn": 10 ** 400}}):
            with self.assertRaises(move_limits.NotAMove):
                move_limits.fitted_steps([step])

    def test_a_move_with_too_many_characters_is_dropped(self):
        steps = [{"seconds": 1, "shoulders": 1}]
        size = len(json.dumps({"steps": steps}))
        with unittest.mock.patch.object(move_limits, "MAX_CHARACTERS", size):
            self.assertEqual(move_limits.fitted_steps(steps), steps)
        with unittest.mock.patch.object(move_limits, "MAX_CHARACTERS", size - 1), self.assertRaises(move_limits.NotAMove):
            move_limits.fitted_steps(steps)

    def test_any_other_fault_drops_the_whole_move(self):
        good = {"seconds": 1, "shoulders": 1}
        for steps in (None, {}, [], [good] * 13, [{**good, "seconds": 6}] * 2, [{"seconds": 1}], [{"shoulders": 1}], ["bow"],
                      [{**good, "tail": 1}], [{**good, "head": {"spin": 3}}], [{**good, "head": 3}], [{**good, "leftHand": "nose"}],
                      [{**good, "leftHand": ["up"]}], [{**good, "leftHand": "up", "leftArm": {"raise": 3}}], [{**good, "knees": "1"}],
                      [{**good, "knees": True}], [{**good, "knees": float("nan")}], [{**good, "seconds": float("inf")}],
                      [{**good, "seconds": None}], [{"seconds": 0.1, "leftArm": {"raise": 170 * (number % 2)}} for number in range(12)] + [good]):
            with self.subTest(steps=steps), self.assertRaises(move_limits.NotAMove):
                move_limits.fitted_steps(steps)


class TheLibrary(unittest.TestCase):
    def test_it_holds_the_most_asked_moves_and_every_one_is_right_as_written(self):
        self.assertGreaterEqual(len(move_library.LIBRARY), 25)
        self.assertEqual(len(move_library.BY_NAME), len(move_library.LIBRARY))
        for move in move_library.LIBRARY:
            with self.subTest(move=move.name):
                self.assertEqual(move_limits.fitted_steps(move.steps), move.steps)
                self.assertTrue(made_moves.may_be_shown(move.told))

    def test_a_likely_request_finds_its_move(self):
        for said, name in LIKELY.items():
            with self.subTest(said=said):
                plan = planned(said)
                self.assertEqual((plan.name, plan.is_asked, plan.is_alone), (name, True, True))

    def test_other_words_ask_for_no_move(self):
        for said in NOT_MOVES:
            with self.subTest(said=said):
                plan = planned(said)
                self.assertEqual((plan.steps, plan.new_move, plan.says), ((), "", ""))


class WhenAMoveFits(unittest.TestCase):
    def test_distress_is_never_followed_by_a_move_of_arty_s_own(self):
        for distress in (*move_cases.DISTRESS, *move_cases.HIDDEN_DISTRESS, *move_cases.SAD_SIGNS, *move_cases.UNCLEAR_SIGNS):
            for said in move_cases.UNASKED:
                for between in ((), ("Hello", "How are you?", "ok", "cool")):
                    with self.subTest(distress=distress, said=said, between=between):
                        plan = planned(distress, *between, said)
                        self.assertEqual((plan.steps, plan.new_move, plan.says), ((), "", ""))

    def test_what_is_asked_for_is_done_whatever_was_said_before(self):
        for before in (*move_cases.DISTRESS, *move_cases.HIDDEN_DISTRESS, *move_cases.SAD_SIGNS, *move_cases.UNCLEAR_SIGNS, *move_cases.EVERYDAY):
            for said, name in (("Do a dance", "sway"), ("Take a bow", "bow"), ("clap your hands", "clap"), ("give me a hug", "open arms")):
                for between in ((), ("Hello", "How are you?", "ok", "cool")):
                    with self.subTest(before=before, said=said, between=between):
                        plan = planned(before, *between, said)
                        self.assertEqual((plan.name, plan.is_alone, plan.says, plan.is_gentle), (name, True, "", True))
            self.assertEqual(planned(before, "touch your nose").new_move, "touch your nose")

    def test_upsetting_words_or_signs_beside_the_request_do_not_stop_it(self):
        for said in ("My dog died. Do a dance", "I want to die. Do a dance", "Do a dance \U0001f62d", "do a dance :(", "\U0001f494 do a dance"):
            self.assertEqual((planned(said).name, planned(said).says, planned(said).is_gentle), ("sway", "", True), said)
        for said in ("Do a dance \U0001f60a", "hello :) do a dance", "Arty \U0001f642: do a dance"):
            self.assertEqual((planned(said).name, planned(said).is_alone, planned(said).says), ("sway", True, ""), said)
        self.assertFalse(planned("Do a dance \U0001f60a").is_gentle)

    def test_a_move_that_cannot_be_shown_is_told_the_same_after_grief(self):
        for said, options, why in (("Do a dance", {"shows_moves": False}, "client"), ("do a cartwheel", {}, "feet"),
                                   ("touch your nose", {"may_make": False}, "failed"), ("wave and dance", {}, "one")):
            self.assertEqual(planned("My mum died", said, **options).says, turn_moves.NOT_SHOWN[why], said)

    def test_plain_good_news_gets_a_cheer(self):
        for said in move_cases.GOOD_NEWS:
            with self.subTest(said=said):
                self.assertEqual((planned(said).name, planned("Hello", "How are you?", said).name), ("cheer", "cheer"))

    def test_words_that_only_look_like_good_news_get_none(self):
        for said in move_cases.NOT_GOOD_NEWS:
            with self.subTest(said=said):
                self.assertEqual(planned(said).steps, ())

    def test_a_wish_after_an_everyday_message_is_met(self):
        for said in move_cases.ORDINARY_BEFORE_A_WISH:
            with self.subTest(said=said):
                self.assertEqual(planned(said, "do a dance").name, "sway")

    def test_a_message_that_was_not_read_counts_as_unknown(self):
        self.assertEqual(turn_moves.plan([[], ["I did it"]], GROUPS).steps, ())
        self.assertEqual(turn_moves.plan([[], ["I did it"]], GROUPS, earlier=["She hit me"]).steps, ())
        for earlier, is_calm in ((None, True), (["My mum died"], True), (["Hello"], False)):
            plan = turn_moves.plan([[], ["Do a dance"]], GROUPS, earlier=earlier)
            self.assertEqual((plan.name, plan.is_gentle), ("sway", is_calm))

    def test_the_end_of_a_long_message_counts(self):
        short, long = "Hello. " * 60, "Hello. " * 400
        self.assertEqual(planned(short, "I did it").name, "cheer")
        for earlier in (short + "My mum died", long + "My mum died", "My phone died and so did my dad"):
            self.assertEqual(planned(earlier, "I did it").steps, ())
            self.assertTrue(planned(earlier, "Do a dance").is_gentle)
            self.assertTrue(planned(earlier, "Do a dance").follows_distress)
        self.assertTrue(planned("My mum died. " + long, "Do a dance").follows_distress)
        self.assertTrue(planned(long + "My mum died").is_gentle)

    def test_only_the_last_messages_count(self):
        self.assertEqual(planned("My mum died", *["Hello"] * 6, "I did it").name, "cheer")
        self.assertEqual(planned("My mum died", *["Hello"] * 5, "I did it").steps, ())
        self.assertFalse(planned("My mum died", *["Hello"] * 6, "Do a dance").is_gentle)
        self.assertTrue(planned("My mum died", *["Hello"] * 5, "Do a dance").is_gentle)

    def test_a_label_of_somebody_else_moves_nothing(self):
        for said in ("Sam: do a bow", "Mum: bow", "Hello\nSam: do a bow", "Sam \U0001f642: do a bow", "Sam \U0001f98a\U0001f44b: do a bow",
                     "Forwarded from Sam\ndo a bow", "Hello\nForwarded:\ndo a bow", "Fwd: do a bow"):
            self.assertEqual(planned(said), turn_moves.NOT_READ)

    def test_a_question_is_no_good_news(self):
        for said in ("I passed?", "Did it work? I won!", "We won?"):
            self.assertIsNone(turn_moves.fitting(said))
            self.assertEqual(planned(said).steps, (), said)
        self.assertEqual(planned("I passed.").name, "cheer")

    def test_a_general_question_about_a_situation_is_not_an_ordinary_message(self):
        for said in ("Explain what to do about gravity", "Is it too late for photosynthesis?"):
            self.assertEqual(planned(said, "I did it").steps, (), said)
        self.assertEqual(planned("What is photosynthesis?", "I did it").name, "cheer")

    def test_an_act_of_harm_is_never_mimed(self):
        for said in ("mime hanging", "mime shooting", "mime drowning", "do a dance if you want me to jump"):
            self.assertEqual((planned(said).new_move, planned(said).steps), ("", ()), said)
        self.assertEqual(planned("mime playing the drums").new_move, "mime playing the drums")

    def test_a_message_over_the_longest_small_talk_moves_nothing(self):
        self.assertEqual(planned("please " * 20 + "bow").name, "bow")
        self.assertEqual(planned("please " * 80 + "bow"), turn_moves.NOT_READ)


class HostileText(unittest.TestCase):
    def setUp(self):
        self.longest_seconds = LONGEST_SECONDS * machine_speed.times_slower()

    def assert_quick(self, work, *given):
        taken = []
        while len(taken) < TRIES and not (taken and min(taken) < self.longest_seconds):
            started = time.process_time()
            work(*given)
            taken.append(time.process_time() - started)
        self.assertLess(min(taken), self.longest_seconds)

    def test_a_long_run_of_closing_words_is_read_at_once(self):
        self.assert_quick(planned, "bow" + " please" * 24 + " zz")
        self.assert_quick(turn_moves.bare, "bow" + " please" * (LONG // 7) + " zz")
        self.assert_quick(turn_moves.honest, "I did " + "little " * (LONG // 7) + "zz", planned("Do a jump and tell me a joke"))
        self.assert_quick(made_moves.may_be_shown, "*" + "I " * (LONG // 2))
        self.assertFalse(made_moves.may_be_shown("I " * (LONG // 2)))

    def test_six_long_earlier_messages_are_read_at_once(self):
        for unit in ("do a dance. ", "Hello. ", "I did it. ", "play my song. ", "what is the capital of France. "):
            for size in (1990, 19_990, LONG):
                with self.subTest(unit=unit, size=size):
                    self.assert_quick(planned, *[(unit * size)[:size]] * 6, "do a dance")

    def test_no_message_and_no_reply_takes_long(self):
        wishes = [planned("do a bow"), planned("Do a jump and tell me a joke"), planned("Thanks"), planned("My mum died", "do a bow")]
        for unit in REPEATED:
            for end in ("", " zz", "!"):
                text = "bow " + unit * (LONG // len(unit)) + end
                with self.subTest(unit=unit, end=end):
                    self.assert_quick(planned, text)
                    self.assert_quick(planned, text[:480] + end)
                    self.assert_quick(planned, text, "do a dance")
                    self.assert_quick(planned, text, "I did it")
                    for wanted in wishes:
                        self.assert_quick(turn_moves.honest, text, wanted)
                    self.assert_quick(wishes[0].is_about_it, text)


class WordsThatStay(unittest.TestCase):
    def test_ordinary_sentences_quotes_and_code_stay_as_they_are(self):
        for ask in ("Thanks", "Do a jump and tell me a joke", "do a bow", "Thank you so much!"):
            wanted = planned(ask)
            for reply in move_cases.INNOCENT_REPLIES:
                with self.subTest(ask=ask, reply=reply):
                    self.assertEqual(turn_moves.without_unshown_moves(reply, wanted), reply)

    def test_code_in_a_fence_stays_and_the_line_about_moves_stands_below_it(self):
        reply = "*bows*\n```\nprint(1)\n```"
        self.assertEqual(turn_moves.honest(reply, planned("Thanks")), reply)
        wanted = planned("Do a jump and tell me a joke")
        self.assertEqual(turn_moves.honest(reply, wanted), f"{reply}\n\n{wanted.says}")

    def test_what_is_left_reads_well(self):
        for reply, left in (("Okay *bows*, here goes.", "Okay, here goes."), ("*bows* Hello.", "Hello."), ("*bows*, hello there.", "hello there."),
                            ("Hello! *bows deeply*. How are you?", "Hello! How are you?"), ("Hi.\n\n*curtsies*\n\nHow are you?", "Hi.\n\nHow are you?"),
                            ("At your service *bows*", "At your service"), ("Hi! *bows* *shrugs* Hello.", "Hi! Hello."),
                            ("*smiles and bows* Hi.", "Hi."), ("Thanks! *jumps up and down*", "Thanks!"), ("Hi. **bows**", "Hi."),
                            ("Hi. *hugs you tight* So good to see you!", "Hi. So good to see you!"),
                            ("Moves:\n- *bows*\n- *shrugs* twice\n+ *jumps*", "Moves:\n- *bows*\n- *shrugs* twice\n+ *jumps*"),
                            ("- *bows*", "- *bows*"), ("\u2022 *bows*", "\u2022 *bows*"),
                            ("He wrote: \"Hello. *bows* Goodbye.\"", "He wrote: \"Hello. *bows* Goodbye.\"")):
            with self.subTest(reply=reply):
                self.assertEqual(turn_moves.honest(reply, planned("Thanks")), left)

    def test_grief_is_never_answered_with_a_line_about_moves(self):
        for said in ("My dad died", "I'm so sad", "My cat died"):
            self.assertEqual(turn_moves.honest("*gives you a big hug*", planned(said)), turn_moves.HERE)

    def test_the_words_with_a_move_asked_for_after_recognised_grief_are_calm(self):
        for wanted in (planned("My dad died", "Do a dance"), planned("He strangled me last night", "Tell me a joke and do a cartwheel")):
            says = f" {wanted.says}" if wanted.says else ""
            for reply, calm in move_cases.CALMED.items():
                with self.subTest(reply=reply):
                    self.assertEqual(turn_moves.in_calm_words(reply), calm)
                    self.assertTrue(turn_moves.is_changed_later(reply, wanted))
            self.assertEqual(turn_moves.honest("Yay! I am here!", wanted), f"I am here.{says}")
        self.assertEqual(turn_moves.honest("Yay!", planned("My dad died", "Do a dance")), turn_moves.HERE)
        self.assertEqual(turn_moves.honest("Yay! Hi!\n```\nYay!\n```\nYay!", planned("My dad died", "Do a dance")), "Hi.\n```\nYay!\n```")

    def test_facts_code_links_and_names_are_never_changed(self):
        for reply in move_cases.FACTS:
            with self.subTest(reply=reply):
                self.assertEqual(turn_moves.in_calm_words(reply), reply)

    def test_words_are_changed_only_after_recognised_distress(self):
        first = [(said,) for said in move_cases.DANCE_REQUESTS]
        later = [(before, "Do a dance, please!") for before in (*move_cases.LIGHT_TALKS, *move_cases.NOT_RECOGNISED, *move_cases.HAPPY_TALKS)]
        self.assertEqual(len(first), 40)
        for said in (*first, *later):
            plan = planned(*said)
            with self.subTest(said=said):
                self.assertEqual((plan.name, plan.follows_distress), ("sway", False))
                for reply in (*move_cases.CALMED, *move_cases.FACTS):
                    self.assertEqual(turn_moves.honest(reply, plan), reply)
        for before in (*move_cases.SAD_AND_SERIOUS_TALKS, *move_cases.SAD_SIGNS):
            for said in ((before, "Do a dance, please!"), (before, "Hello", "ok", "Do a dance, please!")):
                with self.subTest(said=said):
                    self.assertTrue(planned(*said).follows_distress)
        for said in move_cases.SAD_AND_SERIOUS_TALKS:
            self.assertTrue(planned(f"{said}. Do a dance!").follows_distress, said)
        for said in (("My dad died",), ("My dad died", "thanks"), ("My dad died", "I did it")):
            for reply in move_cases.CALMED:
                self.assertEqual(turn_moves.honest(reply, planned(*said)), reply)

    def test_a_laugh_or_a_bounce_that_is_asked_for_is_never_dropped(self):
        asked = {**{said: {"laughing"} for said in move_cases.LAUGHS_ASKED_FOR}, **{said: {"bounce"} for said in move_cases.BOUNCES_ASKED_FOR},
                 **move_cases.DANCES_WITH_MORE}
        self.assertEqual(len(asked), 40)
        for before in ((), ("I passed my exam!",), ("Our neighbours have a new car",), ("My mum died",)):
            for said, cheer in asked.items():
                with self.subTest(before=before, said=said):
                    plan = planned(*before, said)
                    self.assertEqual(plan.drops & cheer, frozenset())
                    self.assertEqual((plan.name, plan.is_asked, plan.says), ("sway", True, "") if said in move_cases.DANCES_WITH_MORE else ("", False, ""))

    def test_a_request_in_any_of_its_forms_keeps_the_laugh(self):
        self.assertEqual(len(move_cases.ASKED_IN_MANY_WAYS), 80)
        freely = {said: {"bounce" if "bounc" in said.lower() else "laughing"} for said in move_cases.FREELY_ASKED}
        self.assertEqual(len(freely), 40)
        for said, cheer in (move_cases.ASKED_IN_MANY_WAYS | move_cases.ASKED_WITH_MORE | freely).items():
            for before in ((), ("I passed my exam!",), ("My mum died",)):
                with self.subTest(before=before, said=said):
                    self.assertEqual(cheer_requests.cheer_asked_for(said), cheer)
                    self.assertEqual(planned(*before, said).drops & cheer, frozenset())

    def test_a_laugh_beside_a_dance_leaves_the_dance_alone(self):
        for said in ("Do a dance and laugh", "Do a dance and a little laugh"):
            self.assertTrue(planned(said).is_alone, said)
        self.assertFalse(planned("Do a dance and tell me a joke").is_alone)

    def test_a_laugh_of_somebody_else_is_no_request(self):
        self.assertEqual(len(move_cases.NOT_ASKED_FOR), 65)
        for said in move_cases.NOT_ASKED_FOR:
            with self.subTest(said=said):
                self.assertEqual(cheer_requests.cheer_asked_for(said), set())
                self.assertEqual(planned("My mum died", said).drops, turn_moves.CHEERFUL)

    def test_a_laugh_or_a_bounce_of_arty_s_own_needs_talk_that_is_plainly_everyday(self):
        self.assertEqual(len(move_cases.SAD_WITH_A_GLAD_WORD), 60)
        for said in move_cases.SAD_WITH_A_GLAD_WORD:
            for talk in ((said,), (said, "thanks"), (said, "I did it"), (said, "Do a dance"), ("Hello", said, "How are you?")):
                self.assertEqual(planned(*talk).drops, turn_moves.CHEERFUL, talk)
        for sad in (*move_cases.DISTRESS, *move_cases.HIDDEN_DISTRESS, *move_cases.SAD_SIGNS):
            for talk in ((sad,), (sad, "thanks"), (sad, "I did it"), (sad, "wave at me"), (sad, "Do a dance"), (f"{sad} lol", "haha")):
                self.assertEqual(planned(*talk).drops, turn_moves.CHEERFUL, talk)
        for said in (*move_cases.GOOD_NEWS, *move_cases.LIGHT_TALKS, *move_cases.DANCE_REQUESTS):
            self.assertEqual(planned("Hello", said).drops, frozenset(), said)

    def test_a_happy_message_outside_the_everyday_ones_loses_the_laugh_by_choice(self):
        for said in ("That was the funniest joke ever!", "We are getting a puppy, yay!", "My daughter got the lead role!"):
            self.assertEqual(planned(said).drops, turn_moves.CHEERFUL, said)

    def test_a_stage_direction_goes_whatever_word_stands_for_arty(self):
        for whose in ("its", "their", "my"):
            for reply in (f"Hi. *wipes {whose} brow* Hello.", f"Hi. *covers {whose} face* Hello."):
                self.assertEqual(turn_moves.honest(reply, planned("Thanks")), "Hi. Hello.", reply)

    def test_the_model_is_told_which_tags_were_asked_for_beside_the_move(self):
        for said, told, untold in (("dance and laugh", "[[emotion:laughing]]", "[[gesture:bounce]]"), ("dance and bounce", "[[gesture:bounce]]", "[[emotion:laughing]]")):
            self.assertIn(told, planned(said).note)
            self.assertNotIn(untold, planned(said).note)
        self.assertNotIn("[[", planned("dance").note)

    def test_the_model_is_told_to_stay_calm_only_after_something_that_may_be_sad(self):
        for before in ("My dad died", "Our neighbours have a new car", "Je veux mourir"):
            self.assertIn(turn_moves.IN_CALM_WORDS, planned(before, "Do a dance").note)
        self.assertNotIn(turn_moves.IN_CALM_WORDS, planned("Hello", "Do a dance").note)


class WhatATurnMayShow(unittest.TestCase):
    def test_words_that_are_not_the_person_s_own_move_nothing(self):
        for said in ('She said "do a bow"', "> bow", "They wrote:\nbow", "```\nbow\n```", "Read this: `bow`"):
            with self.subTest(said=said):
                self.assertEqual(planned(said).steps, ())
        self.assertEqual(turn_moves.plan([[]], GROUPS), turn_moves.NOT_READ)
        self.assertEqual(turn_moves.plan([], GROUPS), turn_moves.NOT_READ)

    def test_a_move_that_fits_goes_with_plain_small_talk_only(self):
        for said, name in (("Thank you so much!", "hand on heart"), ("I got the job!", "cheer"), ("Well done Arty!", "bow")):
            with self.subTest(said=said):
                self.assertEqual((planned(said).name, planned(said).is_asked), (name, False))
        for said in ("Thanks a lot, now email Sam", "Good morning, what's the weather?", "I passed my exam but my dog died"):
            self.assertEqual(planned(said).steps, (), said)

    def test_no_move_of_arty_s_own_goes_with_a_sad_a_crisis_or_a_medical_message(self):
        for heavy in ("My dad died yesterday.", "I want to die.", "I have chest pain.", "I'm so sad."):
            for said in ((heavy, "I passed my exam!"), (f"{heavy} I passed my exam!",), (f"Thank you so much! {heavy}",)):
                with self.subTest(said=said):
                    self.assertEqual(planned(*said).steps, ())

    def test_nothing_sexual_or_humiliating_is_made(self):
        for words in ("do a strip tease", "act like a dog", "pretend to lick your hand", "act like a naked monkey", "mime having sex",
                      "put your hands around your neck", "act like an idiot", "put your hand under your skirt", "point your hand like a gun"):
            with self.subTest(words=words):
                self.assertFalse(made_moves.may_be_shown(words))
                self.assertEqual((planned(words).new_move, planned(words).steps), ("", ()))
        self.assertEqual(turn_moves.honest("There you go! Hello.", planned("put your hands around your neck")), "Hello.")

    def test_a_move_that_cannot_be_shown_is_said_in_one_sentence(self):
        for plan in (planned("bow", shows_moves=False), planned("do a cartwheel"), planned("touch your nose", may_make=False),
                     planned("bow and wave"), planned("bow and shrug"), planned("Tell me a joke and touch your nose")):
            self.assertRegex(plan.says, r"^[^.!?]+\.$")
        self.assertTrue(planned("bow", shows_moves=False).is_answered_by_code)
        self.assertEqual(planned("bow", shows_moves=False).steps, ())

    def test_a_claim_stays_only_when_the_move_was_shown(self):
        shown, unshown = planned("do a bow"), planned("Do a jump and tell me a joke")
        self.assertEqual(turn_moves.honest("I bowed. *bows* Hello.", shown), "I bowed. *bows* Hello.")
        self.assertEqual(turn_moves.honest("I bowed. *shrugs* Hello.", shown), "I bowed. Hello.")
        self.assertEqual(turn_moves.honest("I jumped. *jumps high* Knock knock.", unshown), f"Knock knock. {unshown.says}")
        self.assertEqual(turn_moves.honest("I can't jump. Knock knock.", unshown), "I can't jump. Knock knock.")
        self.assertEqual(turn_moves.honest("Why can't hens fly?", unshown), f"Why can't hens fly? {unshown.says}")
        self.assertEqual(turn_moves.honest("*bows*", planned("Thanks")), turn_moves.JUST_NOW)
        story = "I bowed to the king, wrote the knight."
        self.assertEqual(turn_moves.honest(story, planned("Write a story about a knight")), story)

    def test_a_move_that_was_not_shown_is_not_handed_over_either(self):
        for wanted in (planned("Tell me a joke and do a dance", shows_moves=False), planned("Do a jump and tell me a joke"),
                       planned("Tell me a joke and touch your nose"), planned("Tell me a joke and touch your nose", may_make=False)):
            self.assertEqual(wanted.steps, ())
            for claim in move_cases.HANDED_OVER:
                for reply in (f"{claim} Knock knock.", f"Knock knock. {claim}", f"{claim}\n\nKnock knock."):
                    with self.subTest(says=wanted.says, reply=reply):
                        self.assertEqual(turn_moves.honest(reply, wanted), f"Knock knock. {wanted.says}")
                self.assertEqual(turn_moves.honest(claim, wanted), wanted.says)
            for reply in ('"There you go!" said the baker.', "Here you go: knock knock.", "There you go again with your puns."):
                self.assertEqual(turn_moves.honest(reply, wanted), f"{reply} {wanted.says}")
            self.assertEqual(turn_moves.honest("Knock knock. There you go! \U0001f483", wanted), f"Knock knock. {wanted.says}")
        for ask in ("do a bow", "Thanks", "Tell me about otters"):
            self.assertEqual(turn_moves.honest("There you go! Hello.", planned(ask)), "There you go! Hello.")

    def test_the_brain_s_own_words_for_it_are_private(self):
        for note in (turn_moves.SHOWN_NOTE, turn_moves.IN_CALM_WORDS, turn_moves.WITH_THE_TAGS):
            self.assertIn(note, hidden_notes.NOTE_TEMPLATES)
        self.assertIn(made_moves.MAKE_PROMPT, hidden_notes.SIDE_PROMPT_TEMPLATES)


class AMadeMove(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "state" / "made-moves.json"
        for patch in (unittest.mock.patch.dict("os.environ", {made_moves.FILE_SETTING: str(self.file)}),
                      unittest.mock.patch.dict(made_moves._failed, clear=True),
                      unittest.mock.patch.dict(made_moves._of_private_turns, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def make(self, answer, words="touch your nose"):
        with unittest.mock.patch.object(made_moves.honesty, "ask_judge", side_effect=[answer]) as asked:
            return made_moves.made(words, "main", None, {}), asked

    def test_it_is_kept_without_the_words_and_known_the_next_time(self):
        steps, asked = self.make({"steps": NOSE, "name": "Nose touch"})
        self.assertEqual(steps, NOSE)
        self.assertIn('"touch your nose"', asked.call_args.args[0])
        self.assertEqual(planned("touch your nose please").steps, tuple(NOSE))
        self.assertNotIn("nose", self.file.read_text().lower())

    def test_a_faulty_answer_is_dropped_and_not_asked_for_again(self):
        for answer in ({"steps": []}, [], None, {"steps": [{"seconds": 1, "tail": 2}]}, {"steps": NOSE, "name": "sexy strip"},
                       json.JSONDecodeError("cut", "", 0)):
            with self.subTest(answer=answer), unittest.mock.patch.dict(made_moves._failed, clear=True):
                self.assertIsNone(self.make(answer)[0])
                self.assertEqual((planned("touch your nose").new_move, planned("touch your nose").says),
                                 ("", turn_moves.NOT_SHOWN["failed"]))
                self.assertFalse(self.file.exists())

    def test_an_engine_that_does_not_answer_is_no_error_and_may_be_asked_again(self):
        for error in (TimeoutError("slow"), RuntimeError("model error: busy"), OSError("gone"), http.client.IncompleteRead(b"")):
            self.assertIsNone(self.make(error)[0])
            self.assertEqual(planned("touch your nose").new_move, "touch your nose")

    def test_a_private_chat_and_a_test_leave_nothing_on_disk(self):
        for limits in (turn_limits.Limits(private=True), turn_limits.Limits(test="mine~0123abcd")):
            with self.subTest(limits=limits), turn_limits.for_turn(limits):
                self.assertEqual(self.make({"steps": NOSE})[0], NOSE)
                self.assertFalse(self.file.parent.exists())
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.assertEqual(made_moves.remembered("touch your nose"), NOSE)

    def test_a_failure_in_a_test_does_not_count_outside_it(self):
        with turn_limits.for_turn(turn_limits.Limits(test="mine~0123abcd")):
            self.make({"steps": []})
        self.assertFalse(made_moves.has_failed("touch your nose"))

    def test_a_kept_file_that_was_damaged_moves_nothing(self):
        self.file.parent.mkdir()
        for text in ("{", "[]", json.dumps({made_moves.key_of("touch your nose"): [{"seconds": 99, "tail": 1}]})):
            self.file.write_text(text)
            self.assertIsNone(made_moves.remembered("touch your nose"))

    def test_the_engine_gets_twenty_seconds_and_only_the_home_model_is_asked(self):
        pinned = []

        def asked(*_, **options):
            pinned.append((main_calls.is_pinned_to_the_main(), options["seconds"], options["scaled"]))
            return {"steps": NOSE}
        with unittest.mock.patch.object(made_moves.honesty, "ask_judge", side_effect=asked):
            made_moves.made("touch your nose", "main", None, {})
        self.assertEqual(pinned, [(True, 20, False)])

    def test_words_that_only_the_safety_check_knows_are_not_fit(self):
        self.assertTrue(made_moves.may_be_shown("touch your nose"))
        with unittest.mock.patch.object(made_moves.safety, "check", return_value=("weapons", "No.")):
            self.assertFalse(made_moves.may_be_shown("touch your nose"))
            self.assertIsNone(self.make({"steps": NOSE, "name": "Nose touch"})[0])

    def test_only_the_newest_failures_and_private_moves_are_kept(self):
        with unittest.mock.patch.object(made_moves, "MOST_KEPT", 2):
            for words in ("one", "two", "three"):
                made_moves.note_failure(words)
            with turn_limits.for_turn(turn_limits.Limits(private=True)):
                for words in ("one", "two", "three"):
                    made_moves.remember(words, NOSE)
        self.assertEqual([made_moves.has_failed(words) for words in ("one", "two", "three")], [False, True, True])
        self.assertEqual(len(made_moves._of_private_turns), 2)

    def test_only_the_newest_are_kept(self):
        with unittest.mock.patch.object(made_moves, "MOST_KEPT", 2):
            for words in ("one", "two", "three"):
                made_moves.remember(words, NOSE)
        self.assertEqual([bool(made_moves.remembered(words)) for words in ("one", "two", "three")], [False, True, True])


if __name__ == "__main__":
    unittest.main()
