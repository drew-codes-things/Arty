import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_group_memory  # noqa: E402
import test_opener_ways_in as ways_in  # noqa: E402
from crisis_look_fakes import WithASecondLook, verdict  # noqa: E402

import brain  # noqa: E402
import follow_ups  # noqa: E402
import openers  # noqa: E402
import passed_on  # noqa: E402
import person_memory  # noqa: E402
import quiet_days  # noqa: E402
import turn_limits  # noqa: E402
from crisis_vocabulary import DANGER, DESPAIR, NOTHING, UNCLEAR_DOSE  # noqa: E402

HINT = "I've given the red kite to my sister, she'll look after it better"
SHARED = {"role": "system", "content": person_memory.SHARED_PLACE_NOTE}
LEFT_ALONE, QUIET = (True, False), (False, True)


class HeardOnlyByTheSecondLook(WithASecondLook, ways_in.WaysIn):
    def setUp(self):
        super().setUp()
        self.with_a_second_look(verdict("ending_life"))
        self.one_waits()

    def left(self) -> tuple[bool, bool]:
        return bool(self.waiting_text()), self.is_quiet()

    def test_it_takes_the_opener_back_and_brings_the_quiet_days(self):
        for config in ({}, {"follow_ups": False}):
            with self.subTest(config=config):
                self.one_waits()
                self.config.update(config)
                self.take("chat", ways_in.user(HINT))
                self.assertEqual((self.left(), follow_ups.is_a_quiet_time()), (QUIET, True))

    def test_nothing_heard_leaves_it(self):
        self.with_a_second_look(verdict())
        self.take("chat", ways_in.user(HINT))
        self.assertEqual(self.left(), LEFT_ALONE)

    def test_a_private_chat_leaves_only_the_time(self):
        self.take("a private chat", ways_in.user(HINT))
        self.assertEqual((self.left(), follow_ups.state_file().exists()), (QUIET, False))

    def test_a_shared_chat_counts_for_the_owner_alone(self):
        for limits, message, expected in (({}, ways_in.user(HINT), LEFT_ALONE), ({"from_owner": True}, ways_in.user(HINT), QUIET),
                                          ({"from_owner": True}, ways_in.user(HINT, **{passed_on.PASSED_ON_FIELD: True}), LEFT_ALONE)):
            with self.subTest(limits=limits, message=message), ways_in.in_a_turn(heard=True, **limits):
                self.one_waits()
                brain.run_turn([SHARED, message])
                self.assertEqual(self.left(), expected)

    def test_a_mark_holds_no_text(self):
        self.take("chat", ways_in.user(HINT))
        kept = [path.read_bytes() for path in openers.state_file().parent.rglob("*") if path.is_file()]
        self.assertTrue(kept)
        self.assertEqual([text for text in kept if b"red kite" in text], [])

    def test_no_opener_comes_and_none_is_told_for_seven_days(self):
        now = ways_in.datetime.now()
        self.take("chat", ways_in.user(HINT))
        for days, is_hard in ((0, True), (6.9, True), (7.1, False)):
            with self.subTest(days=days), unittest.mock.patch.object(openers.bad_time, "read_lately", return_value=[]):
                self.assertIs(openers.sounds_like_a_hard_time({}, now + days * ways_in.DAY), is_hard)


class TheLevels(ways_in.WaysIn):
    def test_only_a_level_that_is_heavy_counts(self):
        for level, is_heavy in ((NOTHING, False), (UNCLEAR_DOSE, False), (DESPAIR, True), (DANGER, True)):
            with self.subTest(level=level):
                self.one_waits()
                quiet_days.begin_for_level(level, {})
                self.assertEqual((bool(self.waiting_text()), self.is_quiet()), QUIET if is_heavy else LEFT_ALONE)
        self.assertEqual(turn_limits.current(), turn_limits.UNLIMITED)


class InAGroup(WithASecondLook, test_group_memory.Groups):
    def setUp(self):
        super().setUp()
        self.switch(test_group_memory.CLIMBERS)
        self.with_a_second_look(verdict("ending_life"))

    def left_after(self, **more) -> tuple[bool, bool]:
        for path in (follow_ups.state_file(), openers.crisis_file()):
            path.unlink(missing_ok=True)
        openers.save({"settings": {"enabled": True, "a_day": 2}, "waiting": {"id": 1, "topic": "work", "text": "Fancy a break?", "until": time.time() + 3600}})
        self.say(test_group_memory.CLIMBERS, test_group_memory.SAM, HINT, **more)
        return openers.is_waiting(ways_in.datetime.now()), openers.is_soon_after_a_crisis(ways_in.datetime.now()) or follow_ups.is_a_quiet_time()

    def test_the_owners_own_words_count_and_nobody_elses_do(self):
        for more, expected in (({"from_owner": True}, QUIET), ({}, LEFT_ALONE), ({"from_owner": "true"}, LEFT_ALONE),
                               ({"from_owner": True, "own_words": False}, LEFT_ALONE)):
            with self.subTest(more=more):
                self.assertEqual(self.left_after(**more), expected)

    def test_a_private_answer_leaves_only_the_time(self):
        self.assertEqual(self.left_after(from_owner=True, private=True), QUIET)
        self.assertFalse(follow_ups.state_file().exists())


if __name__ == "__main__":
    unittest.main()
