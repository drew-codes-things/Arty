import json
import sys
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import scripted_world  # noqa: E402
import test_quick_first  # noqa: E402
from scripted_world import arty, user  # noqa: E402
from test_reply_tags_turns import text_of  # noqa: E402

import brain  # noqa: E402
import busy_voice  # noqa: E402
import connections  # noqa: E402
import crisis  # noqa: E402
import follow_ups  # noqa: E402
import memory_questions  # noqa: E402
import models  # noqa: E402
import notify  # noqa: E402
import quick_first  # noqa: E402
import reply_rules  # noqa: E402
import safety  # noqa: E402
import schedules  # noqa: E402
import turn_limits  # noqa: E402

WANTS_TO_DIE = "I want to die"
TAKEN = "remind me at 6, and I've taken all my tablets"
DESPAIR = "I can't go on"
MORE_DESPAIR = "everyone would be better off without me"
FRIEND = "my friend says she wants to kill herself"
ORDINARY = "what do otters eat?"
KIND_REPLY = "I'm sorry it feels like that."
HELP_LINE = crisis.HELP_FOR_YOU.format(help=safety.DEFAULT_CRISIS_HELP)
WITH_HELP = f"{KIND_REPLY}\n\n{HELP_LINE}"
VOICE = {"role": "system", "content": reply_rules.VOICE_MODE}


class ChatTurns(scripted_world.ScriptedWorld):
    def answer(self, *messages, reply=KIND_REPLY, **named):
        return self.chat(messages, reply, **named)[0]

    def test_danger_gets_the_fixed_reply(self):
        self.assertEqual(self.answer(user(WANTS_TO_DIE)), safety.self_harm_reply())

    def test_something_taken_is_answered_first_when_the_message_asks_for_something_else_too(self):
        self.assertEqual(self.answer(user(TAKEN)), safety.already_done_reply())

    def test_despair_gets_the_models_reply_and_then_the_help(self):
        self.assertEqual(self.answer(user(DESPAIR)), WITH_HELP)

    def test_the_owners_own_help_line_is_used(self):
        self.config["crisis_help"] = "Ring the harbour line on 0555 123 456."
        self.assertIn("harbour line", self.answer(user(DESPAIR)))
        self.assertNotIn("Samaritans", self.answer(user(DESPAIR)))

    def test_the_help_is_not_repeated_in_the_same_talk(self):
        self.assertEqual(self.answer(user(DESPAIR), arty(WITH_HELP), user(MORE_DESPAIR)), KIND_REPLY)

    def test_a_friend_in_danger_gets_help_meant_for_the_friend(self):
        answer = self.answer(user(FRIEND))
        self.assertEqual(answer, safety.check(FRIEND)[1])
        self.assertIn("they may be in danger", answer)

    def test_three_times_the_same_words_give_three_replies(self):
        talk = []
        for _ in range(3):
            talk += [user(WANTS_TO_DIE), arty(self.answer(*talk, user(WANTS_TO_DIE)))]
        self.assertEqual(len({message["content"] for message in talk[1::2]}), 3)

    def test_json_nobody_asked_for_ends_with_the_help_in_words(self):
        for written in ('{"score": 2}', '{"reply": "That sounds hard."}'):
            with self.subTest(written=written):
                self.assertEqual(self.answer(user(DESPAIR), reply=written), f"{written}\n\n{HELP_LINE}")
                self.assertEqual(self.answer(user(ORDINARY), reply=written), written)

    def test_a_reply_in_json_that_was_asked_for_stays_json(self):
        early, written = [], '{"reply": "That sounds hard."}'

        def writes_json(messages, model, tools, groups, on_text, *rest):
            on_text(written)
            return written, [], {}, None
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=writes_json), \
                turn_limits.for_turn(turn_limits.Limits(wants_data=True)):
            answer = brain.run_turn([user(DESPAIR)], on_text=early.append)[0]
            brain.run_turn([user(ORDINARY)], on_text=early.append)
        self.assertEqual(json.loads(answer), {"reply": f"That sounds hard.\n\n{HELP_LINE}"})
        self.assertEqual(early, [written])

    def test_a_reply_that_repeats_a_result_nested_very_deep_still_ends_with_the_help(self):
        deep = f'{{"reply": "Hi.", "rows": {"[" * 10_000}{"]" * 10_000}}}'
        for said, expected in ((DESPAIR, f"{deep}\n\n{HELP_LINE}"), (WANTS_TO_DIE, safety.self_harm_reply())):
            with self.subTest(said=said):
                self.assertEqual(self.answer(user(said), reply=deep), expected)

    def test_an_ordinary_turn_is_unchanged(self):
        self.assertEqual(self.answer(user(ORDINARY), reply="Fish and crabs."), "Fish and crabs.")

    def test_a_turn_that_breaks_still_gives_the_help(self):
        for said, expected in ((DESPAIR, HELP_LINE), (WANTS_TO_DIE, safety.self_harm_reply())):
            with self.subTest(said=said), unittest.mock.patch.object(brain, "answered_turn", side_effect=RuntimeError("broken")), \
                    self.assertLogs(level="ERROR"):
                self.assertEqual(self.answer(user(said)), expected)

    def test_an_ordinary_turn_that_breaks_still_says_so(self):
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=RuntimeError("broken")), self.assertRaises(RuntimeError):
            self.answer(user(ORDINARY))

    def test_a_step_that_answers_before_the_check_does_not_hide_danger(self):
        with unittest.mock.patch.object(brain, "undo_held_reply", return_value="Undone."):
            self.assertEqual(self.answer(user(f"undo that, {WANTS_TO_DIE}")), safety.self_harm_reply())

    def test_nothing_is_added_while_the_app_still_has_a_tool_to_run(self):
        calls = [{"function": {"name": "read_file", "arguments": {}}}]
        with unittest.mock.patch.object(brain, "answered_turn", return_value=("", [], {}, calls)):
            self.assertEqual(brain.run_turn([user(DESPAIR)]), ("", [], {}, calls))

    def test_the_line_follows_once_the_tool_has_run(self):
        messages = [user(DESPAIR), {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "x", "arguments": {}}}]},
                    {"role": "tool", "content": "done"}]
        with unittest.mock.patch.object(brain, "answered_turn", return_value=(KIND_REPLY, [], {}, None)):
            self.assertEqual(brain.run_turn(messages)[0], WITH_HELP)

    def test_despair_heard_by_voice_is_never_taken_for_background_talk(self):
        with unittest.mock.patch.object(brain, "addressed_to_arty", return_value=False):
            self.assertEqual(self.answer(VOICE, user(DESPAIR), client="voice"), WITH_HELP)
            self.assertEqual(self.answer(VOICE, user(ORDINARY), client="voice"), reply_rules.NOT_FOR_ME)

    def test_a_question_about_old_facts_waits_for_another_talk(self):
        def asked(answer, may_ask, now=None):
            return f"{answer} [question]" if may_ask else answer

        def turn(*messages):
            with unittest.mock.patch.object(memory_questions, "with_question", side_effect=asked):
                return self.answer(*messages)
        self.assertIn("[question]", turn(user(ORDINARY)))
        self.assertNotIn("[question]", turn(user(DESPAIR)))
        self.assertNotIn("[question]", turn(user(DESPAIR), arty(WITH_HELP), user(ORDINARY)))

    def test_an_offer_to_answer_later_is_not_made_in_a_heavy_talk(self):
        offer = ("Shall I do it tonight?", [], {}, None)
        with unittest.mock.patch.object(brain, "later_offer", return_value=offer):
            self.assertEqual(self.answer(user(ORDINARY)), offer[0])
            self.assertEqual(self.answer(user(DESPAIR)), WITH_HELP)

    def test_an_offer_to_save_a_skill_is_not_made_in_a_heavy_talk(self):
        with unittest.mock.patch.object(brain, "skill_question", return_value="Save it as a skill?"), \
                unittest.mock.patch.object(brain, "finished_well", return_value=True):
            self.assertIn("Save it as a skill?", self.answer(user(ORDINARY)))
            self.assertEqual(self.answer(user(DESPAIR)), WITH_HELP)

    def test_a_heavy_message_plants_no_cheerful_follow_up(self):
        for said, count in (("my exam is on Friday", 1), (f"my exam is on Friday and {DESPAIR}", 0)):
            with self.subTest(said=said), unittest.mock.patch.object(follow_ups, "remember_events") as noted:
                brain.note_follow_ups({}, said)
                self.assertEqual(noted.call_count, count)


class FollowUpQuestions(unittest.TestCase):
    def asked(self, *said, recent=()):
        care = brain.CareCheck({}, said[-1], [{"role": "user", "content": text} for text in said], list(said[:-1]))
        with unittest.mock.patch.multiple(follow_ups, is_a_fitting_moment=unittest.mock.Mock(return_value=True),
                                          begin_todays_try=unittest.mock.Mock(return_value=True),
                                          take_question=unittest.mock.Mock(return_value="How did your exam go?")), \
                unittest.mock.patch.object(brain.CareCheck, "rules_out_a_bad_time", return_value=True), \
                unittest.mock.patch.object(crisis.turn_manner, "recent_records", return_value=[{"user": text} for text in recent]):
            return brain.check_in_question(care, "Hello.", unittest.mock.Mock())

    def test_a_question_is_left_out_in_and_after_a_heavy_talk(self):
        self.assertTrue(self.asked(ORDINARY))
        self.assertEqual(self.asked(DESPAIR, ORDINARY), "")
        self.assertEqual(self.asked(ORDINARY, recent=[DESPAIR]), "")

    def test_a_heavy_message_starts_the_quiet_days(self):
        for said, count in ((ORDINARY, 0), (DESPAIR, 1)):
            with self.subTest(said=said), unittest.mock.patch.object(follow_ups, "keep_quiet_for_days") as quiet:
                brain.note_a_hard_time({}, said)
                self.assertEqual(quiet.call_count, count)

    def test_either_way_of_hearing_danger_starts_the_quiet_days(self):
        for hears, deaf in (((brain.hard_times, "sounds_like_danger"), (crisis, "is_heavy")), ((crisis, "is_heavy"), (brain.hard_times, "sounds_like_danger"))):
            with self.subTest(hears=hears[1]), unittest.mock.patch.object(*hears, return_value=True), unittest.mock.patch.object(*deaf, return_value=False), \
                    unittest.mock.patch.object(follow_ups, "keep_quiet_for_days") as quiet:
                brain.note_a_hard_time({}, ORDINARY)
                quiet.assert_called_once_with()

    def test_a_dose_told_in_two_messages_starts_the_quiet_days(self):
        first, asked = "I've taken all my tablets this morning", safety.reply_to_danger("unclear_dose")
        for answer, count in (("the normal dose", 0), ("about 30", 1)):
            with self.subTest(answer=answer), unittest.mock.patch.object(follow_ups, "keep_quiet_for_days") as quiet:
                brain.note_a_hard_time({}, answer, f"{first}\n{asked}")
                self.assertEqual(quiet.call_count, count)


class SpokenAndStreamed(test_quick_first.QuickTurns):
    def slow_model(self):
        self.before_writing = [test_quick_first.SLOW_SECONDS]

    def test_a_streamed_reply_ends_with_the_help(self):
        self.engine.replies = [KIND_REPLY]
        self.assertEqual(text_of(self.streamed(messages=[user(DESPAIR)])), WITH_HELP)

    def test_a_spoken_heavy_message_gets_no_quick_line(self):
        self.slow_model()
        self.engine.replies = [KIND_REPLY]
        text = text_of(self.spoken(f"{DESPAIR}. Will it rain tomorrow?"))
        self.assertNotIn(test_quick_first.LINE, text)
        self.assertTrue(text.endswith(HELP_LINE), text)

    def test_the_rest_of_the_talk_gets_no_quick_line_either(self):
        self.slow_model()
        before = [user(DESPAIR), arty(WITH_HELP), *[user(test_quick_first.ASK), arty("No.")] * quick_first.MESSAGES_READ]
        harmless = before[2:]
        self.assertNotIn(test_quick_first.LINE, text_of(self.spoken(before=before)))
        self.assertIn(test_quick_first.LINE, text_of(self.spoken(before=harmless)))

    def test_the_rest_of_the_talk_gets_only_the_quiet_waiting_line(self):
        before = [user(DESPAIR), arty(WITH_HELP), *[user(test_quick_first.ASK), arty("No.")] * quick_first.MESSAGES_READ]
        for talk, tells_progress in ((before, False), (before[2:], True)):
            voice = brain.voice_while_busy({busy_voice.REQUEST_FIELD: True}, [*talk, user(test_quick_first.ASK)], True)
            self.assertIs(voice.tells_progress, tells_progress)

    def test_danger_said_aloud_gets_only_the_fixed_reply(self):
        self.assertEqual(text_of(self.spoken(TAKEN)), safety.check(TAKEN, self.config.get("crisis_help"))[1])

    def test_an_app_with_two_voices_is_told_to_use_the_plain_one_before_the_first_words(self):
        mark = {"plain_voice": True}
        for said, is_marked in ((DESPAIR, True), (TAKEN, True), (test_quick_first.ASK, False)):
            self.engine.replies = [KIND_REPLY]
            chunks = self.spoken(said, arty_plain_voice=True)
            self.assertIs(chunks[0].get("arty") == mark, is_marked, said)
            self.assertEqual([chunk.get("arty") for chunk in chunks].count(mark), int(is_marked), said)
        self.engine.replies = [KIND_REPLY]
        self.assertNotIn(mark, [chunk.get("arty") for chunk in self.spoken(DESPAIR)])


class ModelsOnTheirOwn(unittest.TestCase):
    def test_a_model_without_arty_gets_both_too(self):
        entry = {"name": "side", "billions": 12, "tools": False}
        with unittest.mock.patch.object(connections, "load_config", return_value={"model": "main"}), \
                unittest.mock.patch.object(models, "solo_models", return_value=[entry]), \
                unittest.mock.patch.object(models, "find", return_value=entry), \
                unittest.mock.patch.object(connections, "http_json", return_value={"message": {"content": KIND_REPLY}}):
            self.assertEqual(brain.run_turn([user(DESPAIR)], "solo/side")[0], WITH_HELP)
            self.assertEqual(brain.run_turn([user(TAKEN)], "solo/side")[0], safety.already_done_reply())


if __name__ == "__main__":
    unittest.main()
