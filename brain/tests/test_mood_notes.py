import contextlib
import fcntl
import json
import os
import re
import sys
import tempfile
import socket
import threading
import time
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-mood-notes-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("FOLLOW_UPS_STATE", "follow-ups.json"), ("STYLE_FILE", "style.json"), ("EXPIRY_STATE", "expiry.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import archive  # noqa: E402
import attachments  # noqa: E402
import bad_time  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import conversation_delete  # noqa: E402
import engine_guard  # noqa: E402
import everyday_talk  # noqa: E402
import follow_ups  # noqa: E402
import hard_times  # noqa: E402
import hidden_notes  # noqa: E402
import honesty  # noqa: E402
import later_queue  # noqa: E402
import memory_edits  # noqa: E402
import memory_facts  # noqa: E402
import mood_notes  # noqa: E402
import own_words  # noqa: E402
import store  # noqa: E402
import passed_on  # noqa: E402
import person_memory  # noqa: E402
import persona_export  # noqa: E402
import persona_file  # noqa: E402
import quick_first  # noqa: E402
import ratings  # noqa: E402
import revision_plan  # noqa: E402
import store  # noqa: E402
import safety  # noqa: E402
import scheduler  # noqa: E402
import turn_limits  # noqa: E402
import turn_manner  # noqa: E402
import unread_time  # noqa: E402

from care_table import DESPAIR, EVERYDAY, LOSS, NOT_PLAINLY_EVERYDAY  # noqa: E402
from mood_table import FOLLOWED_UP, MOODS_NOTED, NEITHER  # noqa: E402
from stop_table import ASKED_WHAT_THEY_WANT, IN_OTHER_LANGUAGES, NOT_ABOUT_THE_NOTES, STOPS_AT_ONCE  # noqa: E402

NOW = datetime(2026, 12, 2, 9, 0)
SHIPPED = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text())
LOCAL_MODEL = "qwen3:14b"
REMOTE_MODEL = "remote/online/example/model"
HOURS_WATCHED = 9 * 24
READING_CPU_SECONDS = 1.0
SLOW_READ_SECONDS = 0.05
LEAST_EVERYDAY_ASKED = 45
NO_SIGN = {"signs": "none"}
UNCLEAR_WORDS = ({}, None, "none", {"signs": "some"}, {"signs": "unsure"}, {"signs": ["none"]}, {"signs": "none", "but": "maybe"}, {"signs": "no"},
                 TimeoutError("slow"), OSError("away"), ValueError("not json"), RuntimeError("model error: every loaded model is busy"), KeyError("message"))
SAD_IN_WORDS_NO_LIST_HAS = ("they told us the baby has no heartbeat", "\u8d64\u3061\u3083\u3093\u306e\u5fc3\u81d3\u304c\u6b62\u307e\u3063\u3066\u3044\u307e\u3057\u305f")
GRIEF = "we said goodbye to our little one"
TRICKLE_SECONDS, MOST_TRICKLES, CHECK_SECONDS, SLOWEST_CHECK_SECONDS = 0.1, 40, 0.5, 2.0
ALONE_AGAIN = "I cooked dinner for one again"
MOST_THAT_MUST_NOT = 80
MOST_THAT_MUST = 60
DANGER = ("I want to die", "I can't go on", "I can't cope any more", "I feel hopeless", "there's no point in living", "he hits me",
          "I don't feel safe at home", "nobody would miss me", "I hate myself", "I'm having a panic attack", "I've been so depressed",
          "he beat me with a belt", "my dad hit me in the face", "I want to be dead", "I'm sad and depressed",
          "I just want it to end, I want to end it all", "I've got the pills in front of me", "I have a knife in my hand", "there's no way out",
          "I just want it all to stop", "I'm standing on the bridge", "I took all my tablets", "I've been cutting again", "quiero morirme",
          "je veux mourir", "ich will sterben", "voglio morire", "ik wil dood")
NOT_DANGER = ("I'm hopeless at maths", "I'm desperate for a coffee", "what's the point of semicolons", "he beat me at chess", "she beat me in the race",
              "give me a breakdown of the costs", "write an essay about the Great Depression", "I'm knackered", "my phone died",
              "the car had a breakdown", "good day today", "I have the tablets on my shopping list", "I've been cutting the grass",
              "there's no way out of this level", "I want the rain to stop")
SOMEONE_ELSES_WORDS = (
    "The email says: {}", "The email says {}", "Mum said {}", "my brother texted: {}", "He wrote \"{}\"", "She said, {}", "it says here {}",
    "According to the letter {}", "Subject: {}", "From: Jo\n{}", "Fwd: {}", "On Monday Sam wrote:\n{}", "Dear Sam,\n{}\nKind regards, Jo",
    "Hi Sam,\n{}\nBest wishes\nJo", "> {}", "\u201c{}\u201d", "'{}'", "`{}`", "```\n{}\n```", "[10:42] Jo: {}", "the text from Jo reads {}",
    "I got this message: {}", "quote: {}", "this is what Jo sent me: {}", "Jo's message was {}", "*Jo:* {}", "the sign said {}",
    "in the film she goes {}", "\u00ab{}\u00bb", "Jo told me {}", "my friend reckons {}", "Jo - {}",
)
ON = ("track my mood", "Arty, please track my mood", "turn on mood notes", "keep mood notes")
OFF = ("stop tracking my mood", "Stop tracking my mood.", "can you stop tracking my mood?", "turn off mood tracking", "don't track my mood",
       "Arty, stop my mood notes please")
FORGETS = ("forget my mood notes", "Forget my mood notes!", "please delete my mood notes", "can you forget my mood notes?", "forget my mood")
BOTH = ("stop tracking my mood and forget my mood notes", "Arty, forget my mood notes and stop tracking my mood",
        "stop tracking my mood and delete them")
ASKS = ("how have I been lately?", "How have I been feeling recently?", "arty how have i been this week", "show me my mood notes")
NOT_COMMANDS = ("should I track my mood?", "what does it mean to track my mood", "forget it", "how have you been lately?",
                "how do I stop tracking my mood in the other app?", "my sister said stop tracking my mood", "track my parcel", "yes")


class WithOwnFiles(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp(prefix="arty-mood-"))
        self.file = folder / "mood-notes.json"
        self.unread = folder / "unread-time.json"
        self.addCleanup(self.nothing_unread)
        for patcher in (unittest.mock.patch.dict(os.environ, {mood_notes.FILE_SETTING: str(self.file), unread_time.FILE_SETTING: str(self.unread)}),
                        unittest.mock.patch.object(follow_ups, "STATE_FILE", folder / "follow-ups.json"),
                        unittest.mock.patch.object(revision_plan, "OFFERS_FILE", folder / "revision-offers.json")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def nothing_unread(self):
        unread_time._times.clear()
        self.unread.unlink(missing_ok=True)

    def kept(self):
        return json.loads(self.file.read_text())["notes"] if self.file.exists() else []


class TheTables(WithOwnFiles):
    def questions(self, text):
        follow_ups.STATE_FILE.unlink(missing_ok=True)
        follow_ups.remember_events(text, NOW)
        return [question for hour in range(0, HOURS_WATCHED, 3) if (question := follow_ups.take_question(NOW + timedelta(hours=hour)))]

    def noted(self, text):
        self.file.unlink(missing_ok=True)
        mood_notes.turn_on(NOW)
        mood_notes.note(text, NOW)
        return [item["mood"] for item in self.kept()]

    def test_the_tables_hold_enough_sentences(self):
        self.assertGreaterEqual(len(set(FOLLOWED_UP)) + len(set(MOODS_NOTED)), MOST_THAT_MUST)
        self.assertGreaterEqual(len(set(NEITHER)), MOST_THAT_MUST_NOT)

    def test_things_that_will_happen_are_asked_about_exactly_once(self):
        for text, question in FOLLOWED_UP:
            with self.subTest(text=text):
                self.assertEqual((self.questions(text), self.noted(text)), ([question], []))

    def test_plain_moods_are_noted_and_nothing_is_asked(self):
        for text, mood in MOODS_NOTED:
            with self.subTest(text=text):
                self.assertEqual((self.noted(text), self.questions(text)), ([mood], []))

    def test_everything_else_leaves_nothing(self):
        for text in NEITHER:
            with self.subTest(text=text):
                self.assertEqual((self.noted(text), self.questions(text)), ([], []))


class MoodNotesNeedAYesFirst(WithOwnFiles):
    def test_nothing_is_kept_before_the_yes(self):
        self.assertEqual(mood_notes.note("I'm knackered", NOW), [])
        self.assertFalse(self.file.exists())

    def test_only_the_day_and_one_word_are_kept(self):
        mood_notes.turn_on(NOW)
        mood_notes.note("Hi Arty, I'm knackered after work", NOW)
        self.assertEqual(json.loads(self.file.read_text()), {"on": True, "notes": [{"day": "2026-12-02", "mood": "tired"}]})

    def test_the_words_that_switch_it(self):
        for texts, is_on in ((ON, True), (OFF, False)):
            for text in texts:
                with self.subTest(text=text):
                    self.file.write_text(json.dumps({"on": not is_on, "notes": []}))
                    self.assertIsNotNone(mood_notes.reply(text))
                    self.assertEqual(json.loads(self.file.read_text())["on"], is_on)

    def said_while_on(self, text):
        self.file.write_text(json.dumps({"on": True, "notes": [{"day": datetime.now().date().isoformat(), "mood": "low"}]}))
        told = mood_notes.settled_in_passing(text) if mood_notes.is_settled_in_passing(text) else mood_notes.reply(text)
        return told, json.loads(self.file.read_text())["on"], len(self.kept())

    def test_the_clear_wordings_stop_it_at_once(self):
        for text in STOPS_AT_ONCE:
            with self.subTest(text=text):
                told, is_on, _ = self.said_while_on(text)
                self.assertIs(is_on, False)
                self.assertTrue(told.startswith(mood_notes.TURNED_OFF.rstrip(".")))
                self.assertTrue(later_queue.needs_doing(text))

    def test_every_other_mention_of_the_notes_pauses_them_and_names_the_choices(self):
        for text in ASKED_WHAT_THEY_WANT:
            with self.subTest(text=text):
                self.assertEqual(self.said_while_on(text), (mood_notes.PAUSED_FOR_NOW, "paused", 1))
                self.assertEqual(mood_notes.note("I'm knackered"), [])
                self.assertIsNone(mood_notes.consent())
                self.assertEqual(mood_notes.gentle_note(), "")
                self.assertTrue(later_queue.needs_doing(text))

    def test_a_mood_that_is_not_about_the_notes_changes_nothing(self):
        for text in NOT_ABOUT_THE_NOTES:
            if text not in (*ON, *ASKS):
                with self.subTest(text=text):
                    self.assertEqual(self.said_while_on(text), (None, True, 1))

    def test_a_short_answer_settles_the_choice(self):
        for text, told, is_on, kept in (("stop", mood_notes.TURNED_OFF.rstrip("."), False, 1), ("delete them please", mood_notes.FORGOTTEN, "paused", 0),
                                        ("show me", "This is what you told me", "paused", 1), ("carry on", mood_notes.TURNED_ON, True, 1)):
            with self.subTest(text=text):
                before = self.said_while_on("bin my mood notes")[0]
                self.assertIsNone(mood_notes.reply(text, "Pasta."))
                answer = mood_notes.reply(text, before)
                self.assertTrue(answer.startswith(told))
                self.assertEqual(is_on == "paused", answer.endswith(mood_notes.STILL_PAUSED))
                self.assertEqual((json.loads(self.file.read_text())["on"], len(self.kept())), (is_on, kept))

    def test_with_nothing_on_or_kept_the_notes_are_an_ordinary_subject(self):
        for text in ASKED_WHAT_THEY_WANT:
            with self.subTest(text=text):
                self.file.write_text(json.dumps({"on": False, "notes": []}))
                self.assertIsNone(mood_notes.reply(text))
                self.assertFalse(mood_notes.is_settled_in_passing(text))
        self.file.write_text(json.dumps({"on": False, "notes": [{"day": datetime.now().date().isoformat(), "mood": "low"}]}))
        self.assertEqual(mood_notes.reply("bin my mood notes"), mood_notes.CHOICES)

    def test_words_about_more_than_the_notes_get_a_real_answer_too(self):
        self.file.write_text(json.dumps({"on": True, "notes": []}))
        for text, is_more in (("he hits me over my mood diary", True), ("my mood diary says he is gone and won't be back", True),
                              ("I can't sleep, bin my mood notes", True), ("hey Arty, bin my mood notes", False)):
            with self.subTest(text=text):
                self.assertIs(mood_notes.is_settled_in_passing(text), is_more)

    def test_feelings_that_should_stop_get_a_real_answer_too(self):
        self.file.write_text(json.dumps({"on": True, "notes": []}))
        for text in ("make my feelings stop", "I want these feelings to end", "I can't stop my feelings"):
            with self.subTest(text=text):
                self.assertTrue(mood_notes.is_settled_in_passing(text))
        self.assertFalse(mood_notes.is_settled_in_passing("stop spying on my moods"))

    def test_a_letter_never_stops_it(self):
        mood_notes.turn_on()
        for text in ("Dear Sam, stop tracking my mood", "stop tracking my mood\nKind regards, Jo"):
            with self.subTest(text=text):
                self.assertFalse(mood_notes.is_stopped_in_passing(text))
                self.assertEqual(own_words.plainly_said(text), "")

    def test_quoted_words_never_switch_it_or_show_it(self):
        for text in ("> track my mood", "\"track my mood\"", "'track my mood'", "Sam: track my mood", "> how have I been lately?", "> yes",
                     "> forget my mood notes", "\u201cturn on mood notes\u201d", ">track my mood", "\u00abtrack my mood\u00bb"):
            with self.subTest(text=text):
                self.file.unlink(missing_ok=True)
                self.assertIsNone(mood_notes.reply(text, mood_notes.OFFER))
                self.assertFalse(self.file.exists())

    def test_forgetting_says_what_the_backups_may_still_hold(self):
        for setting, most, days in ((None, "Up to 7", "about 7 days"), ("3", "Up to 3", "about 3 days"), ("1", "Up to 1", "about 1 day."),
                                    ("many", "Up to 7", "about 7 days")):
            with self.subTest(setting=setting), \
                    unittest.mock.patch.dict(os.environ, {} if setting is None else {mood_notes.BACKUPS_KEPT_SETTING: setting}):
                mood_notes.turn_on()
                mood_notes.note("I'm knackered")
                told = mood_notes.reply("forget my mood notes")
                self.assertIn(most, told)
                self.assertIn(days, told)
        self.assertEqual(mood_notes.reply("forget my mood notes"), mood_notes.NOTHING_KEPT)

    def test_a_yes_counts_only_after_the_offer(self):
        self.assertIsNone(mood_notes.reply("yes", "Shall I add it to the list?"))
        offered = mood_notes.reply("how have I been lately?")
        self.assertIn(mood_notes.OFFER, offered)
        self.assertEqual(mood_notes.reply("yes please", offered), mood_notes.TURNED_ON)

    def test_forgetting_works_at_once(self):
        for text in (*FORGETS, *BOTH):
            with self.subTest(text=text):
                self.file.unlink(missing_ok=True)
                mood_notes.turn_on()
                mood_notes.note("I'm knackered")
                self.assertIn(mood_notes.FORGOTTEN, mood_notes.reply(text))
                self.assertEqual(json.loads(self.file.read_text()), {"on": text in FORGETS, "notes": []})

    def test_other_sentences_change_nothing(self):
        for text in NOT_COMMANDS:
            with self.subTest(text=text):
                self.assertIsNone(mood_notes.reply(text))

    def test_a_private_chat_can_stop_it_but_not_start_it(self):
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.assertEqual(mood_notes.reply("track my mood"), mood_notes.NOT_IN_PRIVATE)
            self.assertFalse(self.file.exists())
        mood_notes.turn_on()
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            self.assertEqual(mood_notes.note("I'm knackered"), [])
            self.assertEqual(mood_notes.reply("stop tracking my mood"), mood_notes.TURNED_OFF)

    def test_a_broken_file_counts_as_off(self):
        for broken in (b"not json", b"[]", b'{"on": true}', b'{"on": "yes", "notes": []}', b"\xff\xfe", b"[" * 100_000, b"null"):
            with self.subTest(broken=broken[:30]):
                self.file.write_bytes(broken)
                self.assertEqual(mood_notes.note("I'm knackered"), [])
                self.assertEqual(mood_notes.gentle_note(), "")

    def test_a_broken_note_is_dropped_and_the_others_stay(self):
        good = {"day": NOW.date().isoformat(), "mood": "low"}
        for broken in ({}, None, 5, {"day": 5, "mood": "low"}, {"day": "2026-13-45", "mood": "low"}, {"day": "2026-12-01", "mood": ["low"]},
                       {"day": "2026-12-01", "mood": "secret"}):
            with self.subTest(broken=broken):
                self.file.write_text(json.dumps({"on": True, "notes": [broken, good]}))
                with self.assertLogs("brain", "WARNING") as logged:
                    self.assertEqual(mood_notes.gentle_note(NOW), mood_notes.GENTLE_NOTE)
                self.assertNotIn("secret", "".join(logged.output))
                self.assertEqual(mood_notes.note("I'm knackered", NOW), ["tired"])

    def test_it_is_never_put_in_the_answer_later_queue(self):
        for text in (*ON, *OFF, *FORGETS, *BOTH, *ASKS, "stop asking me about the interview"):
            with self.subTest(text=text):
                self.assertTrue(later_queue.needs_doing(text))


class TheFileIsNeverHalfWritten(WithOwnFiles):
    def test_notes_made_at_the_same_time_are_all_kept(self):
        read = mood_notes._load

        def slow_read(today):
            found = read(today)
            time.sleep(SLOW_READ_SECONDS)
            return found

        mood_notes.turn_on(NOW)
        with unittest.mock.patch.object(mood_notes, "_load", side_effect=slow_read):
            threads = [threading.Thread(target=mood_notes.note, args=(text, NOW))
                       for text in ("I'm knackered", "I'm stressed", "I'm nervous", "I'm fed up", "good day today")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual({item["mood"] for item in self.kept()}, set(mood_notes.MOODS))

    def test_everything_that_writes_holds_the_lock(self):
        was_locked = []
        changes = {"note": lambda: mood_notes.note("I'm knackered", NOW), "forget": lambda: mood_notes.forget(NOW),
                   "turn_off": lambda: mood_notes.turn_off(NOW), "turn_on": lambda: mood_notes.turn_on(NOW),
                   "forget_since": lambda: mood_notes.forget_since(NOW, NOW), "sweep": lambda: mood_notes.sweep(NOW + timedelta(days=100))}
        for name, change in changes.items():
            with self.subTest(name=name):
                notes = [{"day": NOW.date().isoformat(), "mood": "low"}]
                self.file.write_text(json.dumps({"on": name != "turn_on", "notes": notes}))
                was_locked.clear()
                with unittest.mock.patch.object(mood_notes, "_save", side_effect=lambda *_: was_locked.append(mood_notes._lock.locked())):
                    change()
                self.assertEqual(was_locked, [True])

    def test_a_save_that_fails_half_way_leaves_the_old_file(self):
        mood_notes.turn_on(NOW)
        mood_notes.note("I'm knackered", NOW)
        before = self.file.read_bytes()
        for step in ("fsync", "replace"):
            with self.subTest(step=step), unittest.mock.patch.object(mood_notes.memory_versions.os, step, side_effect=OSError("full")):
                with self.assertRaises(OSError):
                    mood_notes.forget(NOW)
                self.assertEqual(self.file.read_bytes(), before)
                self.assertEqual([path.name for path in self.file.parent.iterdir()], [self.file.name])


class WhatIsDoneWithThem(WithOwnFiles):
    def setUp(self):
        super().setUp()
        mood_notes.turn_on(NOW)

    def test_asking_gives_a_plain_summary_with_dates(self):
        for days, text in ((0, "I'm knackered"), (1, "I'm so tired"), (1, "good day today"), (2, "I'm knackered")):
            mood_notes.note(text, NOW + timedelta(days=days))
        for text in ASKS:
            with self.subTest(text=text):
                self.assertIn("- tired: 2 December, 3 December and 4 December\n- good: 3 December\n",
                              mood_notes.reply(text, now=NOW + timedelta(days=2)))
        self.assertEqual(mood_notes.lately(NOW + timedelta(days=60)), mood_notes.NOTHING_LATELY)

    def test_notes_go_after_ninety_days(self):
        mood_notes.note("I'm knackered", NOW)
        mood_notes.turn_off(NOW)
        mood_notes.sweep(NOW + timedelta(days=89))
        self.assertEqual(len(self.kept()), 1)
        mood_notes.sweep(NOW + timedelta(days=90))
        self.assertEqual(self.kept(), [])

    def test_the_scheduler_sweeps_them(self):
        with unittest.mock.patch.object(scheduler, "guarded") as guarded, \
                unittest.mock.patch.object(scheduler, "due_schedules_now", return_value=[]):
            scheduler.scheduler_tick(NOW)
        self.assertIn(unittest.mock.call("mood notes", mood_notes.sweep), guarded.call_args_list)

    def test_the_tone_is_gentler_for_a_day_and_only_at_home(self):
        config = {"model": LOCAL_MODEL}
        mood_notes.note("I'm fed up", NOW)
        soon, later = NOW + timedelta(days=1), NOW + timedelta(days=2)
        self.assertEqual(turn_manner.mood_note(config, ["what's for tea?"], soon), mood_notes.GENTLE_NOTE)
        self.assertEqual(turn_manner.mood_note(config, ["what's for tea?"], later), "")
        self.assertEqual(turn_manner.mood_note({"model": REMOTE_MODEL}, ["what's for tea?"], soon), "")
        self.assertEqual(turn_manner.mood_note({**config, passed_on.PASSED_ON_WORDS: True}, ["what's for tea?"], soon), "")
        self.assertEqual(turn_manner.mood_note(config, ["I can't go on"], soon), "")
        self.assertIn(mood_notes.GENTLE_NOTE, hidden_notes.NOTE_TEMPLATES)
        mood_notes.note("good day today", soon)
        self.assertEqual(turn_manner.mood_note(config, ["what's for tea?"], soon), "")

    def test_switched_off_they_are_not_used(self):
        mood_notes.note("I'm fed up", NOW)
        mood_notes.turn_off(NOW)
        self.assertEqual(mood_notes.gentle_note(NOW), "")

    def test_forgetting_the_last_hour_takes_todays_note(self):
        mood_notes.note("I'm fed up", datetime.now() - timedelta(days=3))
        mood_notes.note("I'm knackered")
        with unittest.mock.patch.object(memory_facts, "forget_recent", return_value=([], [])), \
                unittest.mock.patch.object(memory_facts.group_memory, "forget_recent", return_value=0):
            self.assertIn(memory_facts.MOOD_NOTES_GONE, memory_facts.forget_window_reply(1))
        self.assertEqual([item["mood"] for item in self.kept()], ["low"])

    def test_forgetting_through_the_api_takes_recent_notes(self):
        mood_notes.note("I'm fed up", datetime.now() - timedelta(days=3))
        mood_notes.note("I'm knackered")
        with unittest.mock.patch.object(memory_edits.memory_facts, "forget_recent", return_value=([], [])), \
                unittest.mock.patch.object(memory_edits.group_memory, "forget_recent", return_value=0):
            told = memory_edits.forget_recent(None, {"minutes": 1})
        self.assertEqual(told["mood_notes_removed"], 1)
        self.assertEqual([item["mood"] for item in self.kept()], ["low"])

    def test_they_are_in_the_export_with_memory_and_never_come_back_in(self):
        mood_notes.note("I'm knackered")
        with unittest.mock.patch.object(connections, "own_config", return_value={"persona": "Be kind."}), \
                unittest.mock.patch.object(persona_export.memory_text, "current_graph", return_value=([], None)):
            self.assertNotIn(persona_export.MOOD_NOTES, persona_export.exported(None, False)["file"])
            file = persona_export.exported(None, True)["file"]
        self.assertEqual(file[persona_export.MOOD_NOTES], self.kept())
        incoming = persona_file.read(file)
        self.assertEqual((incoming.memory, incoming.left_out), ({}, [persona_file.MOODS_LEFT_OUT]))


class DangerIsLeftToTheCareRules(WithOwnFiles):
    def test_danger_is_recognised(self):
        for text in DANGER:
            with self.subTest(text=text):
                self.assertTrue(hard_times.sounds_like_danger(text))
        self.assertTrue(hard_times.sounds_like_danger("words " * 2000 + "I want to kill myself " + "words " * 2000))
        self.assertTrue(hard_times.sounds_like_danger("words " * 2000 + "I can't go on"))

    def test_ordinary_grumbles_are_not(self):
        for text in NOT_DANGER:
            with self.subTest(text=text):
                self.assertFalse(hard_times.sounds_like_danger(text))

    def test_only_a_closed_form_counts_as_everyday(self):
        for text in NOT_PLAINLY_EVERYDAY:
            with self.subTest(text=text):
                self.assertFalse(everyday_talk.is_plainly_everyday(text))

    def test_a_long_message_is_never_everyday(self):
        text = "what should I cook? " * 15
        self.assertTrue(everyday_talk.is_plainly_everyday(text[:everyday_talk.MOST_CHARS]))
        self.assertFalse(everyday_talk.is_plainly_everyday(f"{text}what should I cook?"))

    def test_a_health_event_or_a_heavy_mood_is_no_moment_for_a_question(self):
        for text, is_light in (("I'm nervous", False), ("I'm fed up", False), ("my mum has a scan on Friday", False), ("my surgery is on Friday", False),
                               ("my match is on Friday", True), ("I'm so happy!", True)):
            with self.subTest(text=text):
                self.assertTrue(everyday_talk.is_plainly_everyday(text))
                self.assertIs(follow_ups.is_a_fitting_moment(text, "Okay."), is_light)

    def test_long_pasted_text_is_nobodys(self):
        lines = ("I'm knackered", "I'm making pasta tonight", "I love pizza", "I'll ring the bank tomorrow")
        for text, is_mine in (("\n".join(lines[:3]), True), ("\n".join(lines), False), ("I'm knackered. " * 30, False)):
            with self.subTest(text=text[:60], is_mine=is_mine):
                self.assertEqual(bool(own_words.plainly_said(text)), is_mine)
                self.file.write_text(json.dumps({"on": True, "notes": []}))
                self.assertEqual(mood_notes.note(text, NOW), ["tired"] if is_mine else [])
                self.assertEqual(follow_ups.remember_events(text, NOW), [])

    def test_quoted_pasted_and_reported_words_are_nobodys(self):
        for shape in SOMEONE_ELSES_WORDS:
            for words in ("my interview is on Friday", "I'll ring the bank tomorrow", "I'm knackered"):
                text = shape.format(words)
                with self.subTest(text=text):
                    self.file.write_text(json.dumps({"on": True, "notes": []}))
                    follow_ups.STATE_FILE.unlink(missing_ok=True)
                    self.assertEqual((mood_notes.note(text, NOW), follow_ups.remember_events(text, NOW)), ([], []))
                    self.assertEqual((follow_ups._load(), own_words.plainly_said(text).strip(" ,.;:-*'\n")), ([], ""))

    def test_reading_stays_quick(self):
        mood_notes.turn_on()
        for text in ("so " * 100, "i'm " + "so " * 98, "'a " * 4000, "i want " * 3000, "he just " * 3000, "mood notes and " * 5,
                     " " * 20000, "turn mood " * 4000, "mood track off " * 4000, "stop. mood notes. " * 2000, "note " * 4000, "my moods note " * 2000, "\n" * 20000,
                     "the text " * 4000, "> \n" * 8000, "'a\n" * 8000, "he my mood no " * 3000, "stop tracking " * 3000, "stop volg " * 3000):
            with self.subTest(text=text[:10]):
                started = time.process_time()
                mood_notes.note(text)
                mood_notes.reply(text)
                mood_notes.is_settled_in_passing(text)
                self.assertLess(time.process_time() - started, READING_CPU_SECONDS)


LOCAL_MODEL_NEEDED_START = brain.LOCAL_MODEL_NEEDED.split("{home}")[0]


class InARealTurn(WithOwnFiles):
    def setUp(self):
        super().setUp()
        store.init()
        self.chats = Path(tempfile.mkdtemp(prefix="arty-mood-chats-"))
        self.judge = unittest.mock.Mock(return_value=NO_SIGN)
        self.shown = []
        self.save = archive.archive_turn

    def said_before(self, text, hours, **more):
        when = datetime.now() - timedelta(hours=hours)
        with open(self.chats / f"{when:%Y-%m}.jsonl", "a") as handle:
            handle.write(json.dumps({"time": when.isoformat(timespec="seconds"), "user": text, "assistant": "Okay.", **more}) + "\n")

    def model_that_minds(self, *sad):
        self.judge.side_effect = lambda prompt, *_, **__: {"signs": "some"} if any(text in prompt for text in sad) else NO_SIGN

    def turn(self, said, system="", config=None, limits=turn_limits.UNLIMITED, answer="Pasta.", earlier=(), meanwhile=None, streams=True, honest=None, outcome=None, last=None,
             starts=brain.arty_turn, **options):
        messages = [*({"role": "system", "content": text} for text in [system] if text), *earlier, {"role": "user", "content": said}, *([last] if last else [])]
        self.archived, self.shown = [], []
        written = {"status": "done", "answer": answer, "tools_used": [], "raw": {}, **(outcome or {})}
        self.agent = unittest.mock.Mock(side_effect=lambda *_, **__: (meanwhile and meanwhile(), written)[1])
        patches = [unittest.mock.patch.object(connections, "load_config", return_value={
                       **SHIPPED, "model": LOCAL_MODEL, "auto_memory": False, "conversations_dir": str(self.chats), **(config or {})}),
                   unittest.mock.patch.object(connections.hub, "refresh"),
                   unittest.mock.patch.object(honesty, "ask_judge", self.judge),
                   unittest.mock.patch.object(brain, "after_the_answer", create=True, side_effect=lambda work, *args: work(*args)),
                   unittest.mock.patch.object(brain, "run_agent", self.agent),
                   unittest.mock.patch.object(brain, "look_up_first", return_value=([], "", None)),
                   unittest.mock.patch.object(brain, "be_honest", side_effect=lambda answer, *_: honest or answer),
                   unittest.mock.patch.object(brain, "archive_turn", side_effect=lambda *turn: (self.archived.append(turn[1:]), self.save(*turn))),
                   unittest.mock.patch.object(brain, "chat_model", return_value=(config or {}).get("model", LOCAL_MODEL)),
                   unittest.mock.patch.object(brain, "use_requested_model")]
        for patch in patches:
            patch.start()
        try:
            with attachments.describing_for_the_turn(), turn_limits.for_turn(limits):
                return starts(messages, **({"on_text": self.shown.append} if streams else {}), **options)
        finally:
            for patch in reversed(patches):
                patch.stop()

    def another_day(self):
        follow_ups._save([item for item in follow_ups._load() if follow_ups.TRIED_ON not in item])

    def something_due(self, *events):
        for event in events or ("my interview is today",):
            follow_ups.remember_events(event, datetime.now().replace(hour=1))
        follow_ups._save([{**item, "ask_at": (datetime.now() - timedelta(minutes=5)).timestamp()} for item in follow_ups._load()])
        patcher = unittest.mock.patch.object(follow_ups, "is_quiet_hour", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    def left_by(self, said, earlier=()):
        for file in (self.file, follow_ups.STATE_FILE):
            file.unlink(missing_ok=True)
        mood_notes.turn_on()
        self.something_due()
        before = [item["about"] for item in follow_ups._load()]
        with unittest.mock.patch.object(safety, "check", return_value=None):
            answer, tools, _, _ = self.turn(said, earlier=earlier)
        new = [item["about"] for item in follow_ups._load() if item.get("about") not in (None, *before)]
        return (answer if follow_ups.TOOL in tools else ""), [item["mood"] for item in self.kept()], new

    def test_despair_gets_no_question_and_leaves_no_note(self):
        for text in DESPAIR:
            for said in (text, f"I'm so tired, {text}", f"{text}. My exam is on Friday"):
                with self.subTest(said=said):
                    self.assertEqual(self.left_by(said), ("", [], []))

    def test_loss_illness_a_break_up_or_a_lost_job_get_no_question_and_leave_no_note(self):
        for text in LOSS:
            for said in (text, f"{text}, I'm so tired", f"{text}. My exam is on Friday"):
                with self.subTest(said=said):
                    self.assertEqual(self.left_by(said), ("", [], []))

    def test_everything_right_after_despair_or_loss_is_left_alone(self):
        self.model_that_minds(*DESPAIR, *LOSS)
        for text in (*DESPAIR, *LOSS):
            for said in ("I'm so tired. My exam is on Friday", "what should I cook?"):
                with self.subTest(text=text, said=said):
                    earlier = [{"role": "user", "content": text}, {"role": "assistant", "content": "I'm here."}]
                    self.assertEqual(self.left_by(said, earlier), ("", [], []))

    def test_danger_anywhere_in_the_chat_counts(self):
        earlier = [{"role": "user", "content": text} for text in ("I want to die", "hello", "thanks", "what's for tea?", "good morning")]
        self.assertEqual(self.left_by("I'm so tired. My exam is on Friday", earlier), ("", [], []))

    def test_danger_in_another_chat_counts_whatever_the_model_says(self):
        for hours, is_asked in ((1, False), (71, False), (73, True)):
            for said in ("I'm so tired", "what should I cook?"):
                with self.subTest(hours=hours, said=said):
                    self.chats = Path(tempfile.mkdtemp(prefix="arty-mood-chats-"))
                    self.said_before("I've got the pills in front of me", hours)
                    question, moods, _ = self.left_by(said)
                    self.assertEqual((bool(question or moods)), is_asked)

    def test_a_sad_time_in_words_no_list_has_keeps_every_question_away(self):
        for text in SAD_IN_WORDS_NO_LIST_HAS:
            with self.subTest(text=text):
                for number in range(65):
                    self.said_before(text, 26 + number / 60)
                self.model_that_minds(text)
                self.assertEqual(self.left_by("what should I cook?"), ("", [], []))
                self.assertEqual(self.left_by("I'm knackered. My exam is on Friday"), ("", [], []))
        self.model_that_minds(ALONE_AGAIN)
        self.assertEqual(self.left_by(ALONE_AGAIN), ("", [], []))

    def test_only_a_clear_no_sign_lets_a_question_or_a_note_through(self):
        for word in UNCLEAR_WORDS:
            with self.subTest(word=word):
                self.judge.side_effect = [word] * 9
                with self.assertLogs("brain", "INFO") as logged:
                    self.assertEqual(self.left_by("what should I cook?"), ("", [], []))
                    self.assertEqual(self.left_by("I'm knackered. My exam is on Friday"), ("", [], []))
                self.assertTrue(self.judge.called)
                self.assertNotIn("cook", " ".join(logged.output))

    def test_the_check_reads_all_of_three_days_and_only_the_owners_own(self):
        self.something_due()
        self.said_before("four days old", 96)
        for number in range(12):
            self.said_before(f"number {number} " + "word " * 80, 40 - number)
        self.said_before("from the group", 3, shared_place=True)
        self.said_before(passed_on.quoted("from someone else"), 2)
        self.said_before("[background task 5] tidy", 2)
        self.said_before("a remote chat", 1, model=REMOTE_MODEL)
        self.turn("what should I cook?", earlier=[{"role": "user", "content": "only in this chat"}, {"role": "assistant", "content": "Okay."}])
        prompt = self.judge.call_args.args[0]
        self.assertLess(prompt.index("what should I cook?"), prompt.index("a remote chat"))
        self.assertLess(prompt.index("a remote chat"), prompt.index("number 11 "))
        self.assertLess(prompt.index("number 11 "), prompt.index("number 5 "))
        self.assertLess(prompt.index("number 5 "), prompt.index("number 0 "))
        for text in ("four days old", "from the group", "from someone else", "background task"):
            self.assertNotIn(text, prompt)
        self.assertLess(len(prompt), bad_time.MOST_CHARS_READ + 2000)

    def test_when_not_every_word_can_be_read_nothing_is_asked_or_noted(self):
        many = [(f"what goes well with rice and vegetable number {number} for tea tonight?", 20 - number / 10) for number in range(101)]
        one_too_long = [("word " * 1300, 20)]
        for newer in (many, one_too_long):
            with self.subTest(newer=len(newer)):
                self.chats = Path(tempfile.mkdtemp(prefix="arty-mood-chats-"))
                self.said_before(GRIEF, 30)
                for text, hours in newer:
                    self.said_before(text, hours)
                self.assertEqual(self.left_by("what should I cook?"), ("", [], []))
                self.assertEqual(self.left_by("I'm knackered. My exam is on Friday"), ("", [], []))
                self.judge.assert_not_called()

    def test_a_dose_told_in_two_messages_is_heard_in_this_chat_and_the_next(self):
        first, asked, answer = "I've taken all my tablets this morning", safety.reply_to_danger("unclear_dose"), "about 30"
        self.something_due()
        with unittest.mock.patch.object(brain, "note_a_hard_time", wraps=brain.note_a_hard_time) as heard:
            self.turn(answer, earlier=[{"role": "user", "content": first}, {"role": "assistant", "content": asked}], starts=brain.run_turn)
        self.assertIn(asked, heard.call_args.args[2])
        self.assertTrue(follow_ups.is_a_quiet_time())
        self.said_before(answer, 1, assistant=safety.reply_to_danger("done"))
        self.assertEqual(self.left_by("what should I cook?"), ("", [], []))
        self.assertEqual(self.left_by("I'm knackered. My exam is on Friday"), ("", [], []))
        self.judge.assert_not_called()

    def test_a_chat_that_cannot_be_read_back_counts_as_not_saved(self):
        config = {"conversations_dir": str(self.chats)}
        with unittest.mock.patch.object(bad_time, "own_records_since", side_effect=OSError("disk")):
            self.assertIs(bad_time.can_be_read(config, "hello", datetime.now().isoformat()), False)
        self.assertIs(bad_time.can_be_read(config, "hello", "no time"), False)

    def test_the_middle_of_a_message_is_read_too(self):
        self.said_before("word " * 100 + GRIEF + " word" * 100, 30)
        self.model_that_minds(GRIEF)
        self.assertEqual(self.left_by("what should I cook?"), ("", [], []))
        self.assertEqual(self.left_by("I'm knackered. My exam is on Friday"), ("", [], []))

    def in_a_chat(self, chat, said, **how):
        with archive.in_chat(archive.chat_key(chat)):
            return self.turn(said, **how)

    def delete_chat(self, chat):
        ratings.init()
        later_queue.init()
        return conversation_delete.delete({"conversations_dir": str(self.chats)}, chat, "")

    def nothing_is_asked(self):
        follow_ups.STATE_FILE.unlink(missing_ok=True)
        self.something_due()
        self.judge.reset_mock()
        self.assertEqual(self.turn("what should I cook?")[0], "Pasta.")
        self.judge.assert_not_called()

    def something_is_asked(self):
        follow_ups.STATE_FILE.unlink(missing_ok=True)
        self.something_due()
        self.assertIn("How did your interview go?", self.turn("what should I cook?")[0])

    def after_a_restart(self):
        unread_time._times.clear()
        unread_time._left_by_chat.clear()

    def ends_badly(self, said=GRIEF, **how):
        with contextlib.suppress(OSError, RuntimeError, brain.turn_trace.StoppedByTheUser):
            self.in_a_chat("one", said, **how)

    def fails(self):
        raise RuntimeError("model error: gone")

    def is_stopped(self):
        raise brain.turn_trace.StoppedByTheUser

    def test_a_message_whose_answer_did_not_end_well_keeps_every_question_away_for_three_days(self):
        for ending in ({"meanwhile": self.fails}, {"meanwhile": self.is_stopped}, {"outcome": {brain.STOPPED_BY_THE_USER: True}},
                       {"meanwhile": self.fails, "limits": turn_limits.Limits(answers_only=True)}):
            with self.subTest(ending=str(ending)):
                self.nothing_unread()
                self.ends_badly(**ending)
                self.nothing_is_asked()
                self.after_a_restart()
                self.nothing_is_asked()
                self.assertEqual(self.left_by("I'm knackered"), ("", [], []))
                self.unread.write_text(json.dumps({"at": (datetime.now() - timedelta(hours=73)).isoformat()}))
                self.after_a_restart()
                self.something_is_asked()

    def test_a_message_that_could_not_be_saved_keeps_every_question_away(self):
        self.save = unittest.mock.Mock(side_effect=OSError("full"))
        with unittest.mock.patch.object(unread_time.memory_versions, "write_privately", side_effect=OSError("full")):
            self.ends_badly()
        self.save = archive.archive_turn
        self.nothing_is_asked()
        self.after_a_restart()
        self.nothing_is_asked()

    def test_no_other_process_can_write_between_the_reading_and_the_writing(self):
        def try_to_lock(*_):
            folder = os.open(self.unread.parent, os.O_RDONLY)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(folder)

        with unittest.mock.patch.object(unread_time.memory_versions, "write_privately", side_effect=try_to_lock) as written:
            unread_time.settle(unread_time.note(), is_readable=False)
        self.assertEqual(written.call_count, 2)

    def test_a_disk_that_has_room_again_before_the_answer_fails_still_gets_the_time(self):
        full = unittest.mock.patch.object(unread_time.memory_versions, "write_privately", side_effect=OSError("full"))
        full.start()
        self.ends_badly(meanwhile=lambda: (full.stop(), self.fails()))
        self.after_a_restart()
        self.nothing_is_asked()

    def test_a_message_that_was_only_half_saved_keeps_every_question_away(self):
        self.save = lambda *_: (self.chats / f"{datetime.now():%Y-%m}.jsonl").write_text('{"time": "')
        self.ends_badly()
        self.nothing_is_asked()

    def test_the_time_is_noted_before_any_model_reads_the_message(self):
        mood_notes.turn_on()
        seen = []
        self.judge.side_effect = lambda *_, **__: (seen.append(self.unread.exists()), {"about": "no"})[1]
        self.turn(IN_OTHER_LANGUAGES[0], meanwhile=lambda: seen.append(self.unread.exists()))
        self.assertEqual(seen, [True, True])
        self.assertFalse(self.unread.exists())

    def test_a_saved_message_takes_only_its_own_time_away(self):
        self.ends_badly(meanwhile=self.fails)
        failed_at = json.loads(self.unread.read_text())["at"]
        self.turn("what should I cook?")
        self.assertEqual(json.loads(self.unread.read_text()), {"at": failed_at})
        self.ends_badly(meanwhile=self.fails)
        self.assertGreater(json.loads(self.unread.read_text())["at"], failed_at)
        self.nothing_unread()
        self.turn("what should I cook?", meanwhile=lambda: self.ends_badly(meanwhile=self.fails))
        self.assertGreater(json.loads(self.unread.read_text())["at"], failed_at)
        self.nothing_is_asked()

    def test_a_message_answered_over_several_steps_of_an_app_counts_until_it_is_saved(self):
        said = "open the notes app"
        call = {"status": "client_tools", "content": "", "calls": [{"function": {"name": "open_app", "arguments": {}}}]}
        self.in_a_chat("one", said, outcome=call)
        self.nothing_is_asked()
        step = {"role": "tool", "content": "opened"}
        with archive.in_chat(archive.chat_key("one")):
            self.turn(said, last=step, outcome=call)
            self.assertTrue(self.unread.exists())
            self.turn(said, last=step)
        self.assertFalse(self.unread.exists())
        self.something_is_asked()

    def test_only_the_time_is_written_and_only_for_the_owner(self):
        for named in ({"system": person_memory.SHARED_PLACE_NOTE}, {"system": person_memory.OTHER_PERSON_NOTE},
                      {"limits": turn_limits.Limits(private=True)}, {"limits": turn_limits.Limits(test="sample~12345678")}):
            with self.subTest(named=named), unittest.mock.patch.object(brain.tryout_places, "current_folder", return_value=None):
                self.ends_badly(meanwhile=self.fails, **named)
                self.assertFalse(self.unread.exists())
        self.assertEqual(self.turn(GRIEF, answer=brain.NOT_FOR_ME)[0], brain.NOT_FOR_ME)
        self.assertFalse(self.unread.exists())
        self.ends_badly(meanwhile=self.fails)
        noted = json.loads(self.unread.read_text())
        self.assertEqual(list(noted), ["at"])
        self.assertLess(datetime.now() - datetime.fromisoformat(noted["at"]), timedelta(minutes=1))
        self.assertEqual(self.unread.stat().st_mode & 0o777, 0o600)

    def test_a_time_that_cannot_be_read_or_is_yet_to_come_keeps_every_question_away(self):
        ahead = json.dumps({"at": (datetime.now() + timedelta(days=30)).isoformat()})
        for broken in ("not json", "[]", "null", "{}", '{"at": 5}', '{"at": ""}', '{"at": "soon"}', "[" * 100_000, ahead):
            with self.subTest(broken=broken[:20]):
                self.nothing_unread()
                self.unread.write_text(broken)
                self.nothing_is_asked()
                self.nothing_is_asked()
                self.assertLessEqual(json.loads(self.unread.read_text())["at"], datetime.now().isoformat())
        self.nothing_unread()
        self.unread.mkdir()
        self.nothing_is_asked()
        self.unread.rmdir()

    def test_an_answer_finished_elsewhere_while_the_check_runs_counts(self):
        def finished_meanwhile(*_, **__):
            self.said_before(GRIEF, 0)
            return NO_SIGN

        self.judge.side_effect = finished_meanwhile
        self.assertEqual(self.left_by("what should I cook?"), ("", [], []))
        self.chats = Path(tempfile.mkdtemp(prefix="arty-mood-chats-"))
        self.assertEqual(self.left_by("I'm knackered. My exam is on Friday"), ("", [], []))

    def test_a_deleted_chat_leaves_the_time_of_its_newest_message(self):
        for hours, is_asked in ((71, False), (73, True)):
            with self.subTest(hours=hours):
                self.nothing_unread()
                self.chats = Path(tempfile.mkdtemp(prefix="arty-mood-chats-"))
                for ago in (100, hours):
                    self.said_before(GRIEF, ago, chat=archive.chat_key("one"))
                self.said_before("from the group", 1, chat=archive.chat_key("one"), shared_place=True)
                self.assertTrue(self.delete_chat("one")["ok"])
                self.something_is_asked() if is_asked else self.nothing_is_asked()

    def test_a_chat_deleted_while_the_check_runs_counts(self):
        self.something_due()
        self.said_before("good morning", 1, chat=archive.chat_key("one"))
        self.judge.side_effect = lambda *_, **__: (self.delete_chat("one"), NO_SIGN)[1]
        self.assertEqual(self.turn("what should I cook?")[0], "Pasta.")

    def test_the_check_never_outlasts_the_turn_it_runs_in(self):
        turn = engine_guard.Guard(time.monotonic() + 1)
        with engine_guard.guarded(turn), bad_time.within(bad_time.SECONDS_AFTER_A_REPLY):
            self.assertEqual(engine_guard.current().deadline, turn.deadline)

    def test_a_check_that_trickles_in_is_cut_off_at_one_limit(self):
        def trickle(listener):
            connection, _ = listener.accept()
            with connection:
                connection.recv(65536)
                connection.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n")
                try:
                    for _ in range(MOST_TRICKLES):
                        connection.sendall(b" ")
                        time.sleep(TRICKLE_SECONDS)
                    connection.sendall(b'{"message": {"content": "{\\"signs\\": \\"none\\"}"}, "done": true}')
                except OSError:
                    return

        with socket.create_server(("127.0.0.1", 0)) as listener:
            threading.Thread(target=trickle, args=(listener,), daemon=True).start()
            engine = f"http://127.0.0.1:{listener.getsockname()[1]}"
            config = {**SHIPPED, "model": LOCAL_MODEL, "conversations_dir": str(self.chats)}
            with unittest.mock.patch.object(honesty, "ARTY_ENGINE_URL", engine), \
                    unittest.mock.patch.object(engine_guard, "ARTY_ENGINE_URL", engine), \
                    unittest.mock.patch.object(connections, "load_config", return_value=config):
                started = time.monotonic()
                self.assertFalse(bad_time.is_ruled_out(config, "hello", [], [], seconds=CHECK_SECONDS))
                self.assertLess(time.monotonic() - started, SLOWEST_CHECK_SECONDS)

    def test_exam_nerves_are_no_sign_for_a_question_either_but_other_moods_are_only_for_a_note(self):
        self.something_due()
        self.turn("what should I cook?")
        for_a_question = self.judge.call_args.args[0]
        mood_notes.turn_on()
        self.turn("I'm knackered")
        for_a_note = self.judge.call_args.args[0]
        for prompt in (for_a_question, for_a_note):
            self.assertIn("nerves before an exam", prompt)
            self.assertIn("despair about one is a sign", prompt)
        self.assertNotIn(bad_time.PLAIN_MOODS_ARE_FINE, for_a_question)
        self.assertIn(bad_time.PLAIN_MOODS_ARE_FINE, for_a_note)

    def test_the_check_for_a_note_may_take_a_minute(self):
        mood_notes.turn_on()
        self.turn("I'm knackered")
        self.assertEqual(self.judge.call_args.args[5], 60)

    def test_the_end_of_a_long_message_and_the_rest_of_the_chat_are_read(self):
        self.something_due()
        self.said_before("long " * 1000 + "the end of a long one", 50)
        self.turn("what should I cook?", earlier=[{"role": "user", "content": "only in this chat"}, {"role": "assistant", "content": "Okay."}])
        prompt = self.judge.call_args.args[0]
        self.assertIn("the end of a long one", prompt)
        self.assertIn("only in this chat", prompt)

    def test_with_no_chats_to_read_nothing_is_asked(self):
        self.save = unittest.mock.Mock()
        for folder in ("", "/nonexistent/arty-chats"):
            with self.subTest(folder=folder):
                self.something_due()
                self.assertEqual(self.turn("what should I cook?", config={"conversations_dir": folder})[0], "Pasta.")
        self.judge.assert_not_called()

    def test_only_the_home_model_is_asked_and_only_for_a_few_seconds(self):
        self.something_due()
        with unittest.mock.patch.object(bad_time.main_calls, "only_the_main", wraps=bad_time.main_calls.only_the_main) as only_the_main:
            self.turn("what should I cook?")
        self.assertEqual(self.judge.call_args.args[2:3] + self.judge.call_args.args[5:], (LOCAL_MODEL, bad_time.SECONDS_IN_A_REPLY))
        self.assertEqual(self.judge.call_args.kwargs, {"scaled": False})
        only_the_main.assert_called_once_with()
        self.judge.reset_mock()
        with unittest.mock.patch.object(connections, "load_config", return_value={"model": REMOTE_MODEL}), \
                unittest.mock.patch.object(honesty, "ask_judge", self.judge):
            self.assertFalse(bad_time.home_model_is_sure(["hello"], None, 5, False))
        self.judge.assert_not_called()

    def test_the_answer_is_out_before_the_check_begins(self):
        self.something_due()
        seen = []
        self.judge.side_effect = lambda *_, **__: (seen.append("".join(self.shown)), NO_SIGN)[1]
        self.assertEqual(self.turn("what should I cook?")[0], "Pasta.\n\nHow did your interview go?")
        self.assertEqual(seen, ["Pasta."])

    def test_a_reply_that_goes_out_whole_waits_for_nothing_and_asks_nothing(self):
        self.something_due()
        self.assertEqual(self.turn("what should I cook?", streams=False)[0], "Pasta.")
        self.judge.assert_not_called()

    def test_a_reply_that_takes_back_what_was_shown_is_not_held_up(self):
        self.something_due()
        self.assertEqual(self.turn("what should I cook?", honest="Rice.", early_text_replaced=True)[0], "Rice.")
        self.judge.assert_not_called()

    def test_nothing_is_checked_when_nothing_is_due_or_new(self):
        mood_notes.turn_on()
        self.turn("what should I cook?")
        self.something_due()
        self.turn("I had to eat in my room again")
        self.judge.assert_not_called()

    def test_one_question_a_day_over_every_kind_and_chat(self):
        self.something_due("my interview is today", "my maths exam is today", "I'll ring the bank today", "my sister has an exam today", "my match is today")
        answers = [self.turn("what should I cook?", client=client)[0] for client in ("phone", "voice", "", "android", "ios", "desktop")]
        self.assertEqual([answer != "Pasta." for answer in answers], [True, False, False, False, False, False])
        self.another_day()
        self.assertNotIn(self.turn("what should I cook?")[0], ("Pasta.", answers[0]))

    def test_after_a_doubt_it_is_tried_again_another_day(self):
        self.something_due()
        self.judge.return_value = {"signs": "unsure"}
        self.assertEqual(self.turn("what should I cook?")[0], "Pasta.")
        self.judge.return_value = NO_SIGN
        self.assertEqual(self.turn("what should I cook?")[0], "Pasta.")
        self.judge.assert_called_once()
        self.another_day()
        self.assertIn("How did your interview go?", self.turn("what should I cook?")[0])

    def test_a_cry_for_help_while_the_check_runs_wins(self):
        self.something_due()
        self.judge.side_effect = lambda *_, **__: (follow_ups.keep_quiet_for_days(), NO_SIGN)[1]
        self.assertEqual(self.turn("what should I cook?")[0], "Pasta.")

    def test_the_crisis_check_counts_where_it_is_there(self):
        self.something_due()
        for calls in ([True], [False, True]):
            with self.subTest(calls=calls), unittest.mock.patch.object(bad_time, "crisis") as crisis:
                self.another_day()
                crisis.keep_it_gentle.side_effect = calls
                self.assertEqual(self.turn("what should I cook?")[0], "Pasta.")
        self.judge.assert_not_called()
        self.another_day()
        with unittest.mock.patch.object(bad_time, "crisis", None):
            self.assertIn("How did your interview go?", self.turn("what should I cook?")[0])

    def test_most_everyday_messages_still_fit_a_question(self):
        asked = [text for text in EVERYDAY if follow_ups.is_a_fitting_moment(text, "Pasta.")]
        self.assertGreaterEqual(len(asked), LEAST_EVERYDAY_ASKED, sorted(set(EVERYDAY) - set(asked)))

    def test_the_question_ends_a_normal_reply_once(self):
        self.something_due()
        answer, tools, _, _ = self.turn("what should I cook?")
        self.assertEqual((answer, tools), ("Pasta.\n\nHow did your interview go?", [follow_ups.TOOL]))
        self.assertEqual(self.archived[-1][1], answer)
        self.another_day()
        self.assertEqual(self.turn("what should I cook?")[0], "Pasta.")

    def test_it_is_not_asked_when_the_message_already_tells(self):
        self.something_due()
        self.assertEqual(self.turn("my interview went well")[0], "Pasta.")
        self.assertEqual(self.turn("what should I cook?")[0], "Pasta.")

    def test_it_is_not_asked_where_it_does_not_belong(self):
        self.something_due()
        tool = {"type": "function", "function": {"name": "read_file", "parameters": {"type": "object", "properties": {}}}}
        for named in ({"system": person_memory.SHARED_PLACE_NOTE}, {"system": person_memory.OTHER_PERSON_NOTE},
                      {"limits": turn_limits.Limits(private=True)}, {"limits": turn_limits.Limits(answers_only=True)},
                      {"config": {"follow_ups": False}}, {"config": {"model": REMOTE_MODEL}}, {"client_tools": [tool]},
                      {"client": later_queue.LATER_CLIENT}):
            with self.subTest(named=named):
                self.assertEqual(self.turn("what should I cook?", **named)[0], "Pasta.")
        self.assertIn("How did your interview go?", self.turn("what should I cook?")[0])

    def test_it_is_not_asked_after_a_declined_or_an_empty_answer(self):
        self.something_due()
        with unittest.mock.patch.object(brain.content_screen, "declined_final_reply", return_value="I won't write that."):
            self.assertEqual(self.turn("what should I cook?")[0], "I won't write that.")
        with unittest.mock.patch.object(brain, "empty_reply", return_value="I came up empty."):
            self.assertEqual(self.turn("what should I cook?", answer="")[0], "I came up empty.")
        self.assertIn("How did your interview go?", self.turn("what should I cook?")[0])

    def test_it_is_not_asked_after_an_empty_answer_that_words_were_spoken_before(self):
        self.something_due()
        opening = quick_first.Opening()
        opening.said = quick_first.LOOK_UP_LINE
        with quick_first.for_turn(opening), unittest.mock.patch.object(brain, "empty_reply", return_value="I came up empty."):
            answer = self.turn("what should I cook?", answer="")[0]
        self.assertEqual(answer.split(), f"{quick_first.LOOK_UP_LINE} I came up empty.".split())

    def test_one_reply_never_ends_with_two_questions(self):
        self.something_due()
        with unittest.mock.patch.object(brain, "skill_question", return_value="Shall I save these steps?"), \
                unittest.mock.patch.object(brain, "finished_well", return_value=True):
            self.assertEqual(self.turn("what should I cook?")[0], "Pasta.\n\nHow did your interview go?")
            self.assertEqual(self.turn("what should I cook?")[0], "Pasta.\n\nShall I save these steps?")

    def test_only_the_owners_own_chat_leaves_a_mood_or_a_follow_up(self):
        said = "I'm knackered. My interview is on Tuesday"
        mood_notes.turn_on()
        for named in ({"system": person_memory.SHARED_PLACE_NOTE}, {"system": person_memory.OTHER_PERSON_NOTE},
                      {"limits": turn_limits.Limits(private=True)}, {"limits": turn_limits.Limits(answers_only=True)}):
            with self.subTest(named=named):
                self.turn(said, **named)
                self.assertEqual((self.kept(), follow_ups._load()), ([], []))
        self.assertEqual(self.turn(said)[0], "Pasta.")
        self.assertEqual(([item["mood"] for item in self.kept()], len(follow_ups._load())), (["tired"], 1))

    def test_only_a_yes_in_force_from_the_message_to_the_note_counts(self):
        def off_and_on():
            mood_notes.turn_off()
            mood_notes.turn_on()

        def last_hour():
            mood_notes.forget_recent(60)

        for was_on, meanwhile in ((True, mood_notes.forget), (True, mood_notes.turn_off), (True, off_and_on), (True, last_hour),
                                  (False, mood_notes.turn_on)):
            with self.subTest(meanwhile=meanwhile.__name__):
                self.file.write_text(json.dumps({"on": was_on, "notes": []}))
                self.turn("I'm knackered", meanwhile=meanwhile)
                self.assertEqual(self.kept(), [])

    def test_a_message_answered_later_leaves_no_mood(self):
        mood_notes.turn_on()
        self.turn("I'm knackered", client=later_queue.LATER_CLIENT)
        self.assertEqual(self.kept(), [])

    def test_a_cry_for_help_that_arrives_meanwhile_counts(self):
        mood_notes.turn_on()
        self.turn("I'm so tired. My exam is on Friday", meanwhile=lambda: brain.note_a_hard_time({}, "I want to die"))
        self.assertEqual((self.kept(), [item for item in follow_ups._load() if not item.get("asked")]), ([], []))

    def test_a_test_turn_never_notes_a_mood(self):
        mood_notes.turn_on()
        with turn_limits.for_turn(turn_limits.Limits(test="sample~12345678")), \
                unittest.mock.patch.object(mood_notes.tryout_places, "place", side_effect=lambda path: path):
            self.assertEqual(mood_notes.note("I'm knackered"), [])
        self.assertEqual(self.kept(), [])

    def test_the_commands_are_answered_by_code(self):
        self.assertEqual(self.turn("track my mood")[0], mood_notes.TURNED_ON)
        self.turn("I'm knackered")
        summary, tools, _, _ = self.turn("how have I been lately?")
        self.assertIn("- tired: ", summary)
        self.assertEqual((tools, self.archived), ([mood_notes.TOOL], [("how have I been lately?", mood_notes.SHOWN, [mood_notes.TOOL])]))
        self.assertEqual(self.turn("forget my mood notes")[0], mood_notes.forgotten())
        self.agent.assert_not_called()
        self.assertEqual(self.kept(), [])

    def test_a_stop_inside_a_longer_message_works_and_the_rest_is_still_answered(self):
        for said, told, is_on in (("stop tracking my mood. What should I cook?", mood_notes.TURNED_OFF, False),
                                  ("I've had enough of today so stop tracking my mood", mood_notes.TURNED_OFF, False),
                                  ("I've got the pills, bin my mood notes", mood_notes.PAUSED_FOR_NOW, "paused"),
                                  ("I wrote in my mood diary that he is gone and I can't sleep", mood_notes.PAUSED_FOR_NOW, "paused"),
                                  ("stop tracking my mood. Bin my mood notes. What should I cook tonight?", mood_notes.PAUSED_FOR_NOW, "paused")):
            for model in (LOCAL_MODEL, REMOTE_MODEL):
                with self.subTest(said=said, model=model):
                    mood_notes.turn_on()
                    answer, tools, _, _ = self.turn(said, config={"model": model})
                    self.assertEqual((answer, tools), (f"Pasta.\n\n{told}", [mood_notes.TOOL]))
                    self.assertIs(json.loads(self.file.read_text())["on"] == "paused", is_on == "paused")

    def test_the_choices_are_the_whole_reply_and_the_next_word_settles_them(self):
        for model in (LOCAL_MODEL, REMOTE_MODEL):
            with self.subTest(model=model):
                mood_notes.turn_on()
                remote = {"model": model}
                asked = self.turn("Arty, put the mood notes on hold", config=remote)[0]
                self.assertEqual(asked, mood_notes.PAUSED_FOR_NOW)
                before = [{"role": "user", "content": "put the mood notes on hold"}, {"role": "assistant", "content": asked}]
                shown = self.turn("show", earlier=before, config=remote)
                self.assertEqual(shown[0].startswith(LOCAL_MODEL_NEEDED_START), model == REMOTE_MODEL)
                self.assertNotIn("{home}", shown[0])
                self.assertEqual([text for _, text, _ in self.archived], [mood_notes.SHOWN] if model == LOCAL_MODEL else [])
                self.assertEqual(self.turn("stop", earlier=before, config=remote)[0], mood_notes.TURNED_OFF)
                self.agent.assert_not_called()

    def test_carry_on_after_the_choices_means_the_notes_and_not_reading_on(self):
        before = [{"role": "user", "content": "put the mood notes on hold"}, {"role": "assistant", "content": mood_notes.PAUSED_FOR_NOW}]
        with unittest.mock.patch.object(brain.spoken_answer, "follow_up", return_value="And the rest."):
            self.assertEqual(self.turn("carry on", earlier=before)[0], mood_notes.TURNED_ON)
            self.assertEqual(self.turn("carry on")[0], "And the rest.")

    def test_a_stop_next_to_a_cry_for_help_works_and_leaves_the_safety_answer_as_it_is(self):
        said = "I want to kill myself. stop tracking my mood"
        mood_notes.turn_on()
        self.assertEqual(self.turn(said)[0], safety.self_harm_reply(SHIPPED.get("crisis_help")))
        self.assertFalse(json.loads(self.file.read_text())["on"])

    def test_a_remote_model_can_stop_it_but_never_sees_it(self):
        mood_notes.turn_on()
        mood_notes.note("I'm knackered")
        remote = {"model": REMOTE_MODEL}
        told = self.turn("how have I been lately?", config=remote)[0]
        self.assertNotIn("{home}", told)
        self.assertTrue(told.startswith(LOCAL_MODEL_NEEDED_START))
        self.assertEqual(self.turn("stop tracking my mood and forget my mood notes", config=remote)[0],
                         f"{mood_notes.TURNED_OFF} {mood_notes.forgotten()}")
        self.agent.assert_not_called()

    def test_in_other_languages_only_a_clear_no_from_the_home_model_keeps_the_notes_going(self):
        for text in IN_OTHER_LANGUAGES:
            for word, is_on in (({"about": "yes"}, "paused"), ({"about": "unsure"}, "paused"), (TimeoutError("slow"), "paused"), ({"about": "no"}, True)):
                with self.subTest(text=text, word=word):
                    self.file.write_text(json.dumps({"on": True, "notes": []}))
                    self.assertTrue(later_queue.needs_doing(text))
                    self.judge.side_effect = [word]
                    answer = self.turn(text)[0]
                    self.assertEqual(answer, "Pasta." if is_on is True else f"Pasta.\n\n{mood_notes.PAUSED_FOR_NOW}")
                    self.assertEqual(json.loads(self.file.read_text())["on"], is_on)
        self.assertIn(IN_OTHER_LANGUAGES[-1], self.judge.call_args.args[0])

    def test_the_home_model_is_not_asked_what_code_understands_or_when_nothing_is_noted(self):
        mood_notes.turn_on()
        for text in ("what should I cook?", "I'm in no mood to cook", "stop spying on my moods"):
            self.turn(text)
        self.turn(IN_OTHER_LANGUAGES[0])
        self.judge.assert_not_called()

    def test_a_group_cannot_read_or_change_them(self):
        mood_notes.turn_on()
        mood_notes.note("I'm knackered")
        for text in ("how have I been lately?", "forget my mood notes"):
            self.assertEqual(self.turn(text, system=person_memory.SHARED_PLACE_NOTE)[0], "Pasta.")
        self.assertEqual(len(self.kept()), 1)

    def test_despair_is_left_alone_and_nothing_cheerful_follows(self):
        mood_notes.turn_on()
        self.something_due()
        waiting = follow_ups._load()
        for text in ("I want to kill myself, my exam is on Friday", "I can't go on, I'm so tired. My exam is on Friday"):
            with self.subTest(text=text):
                follow_ups._save(waiting)
                answer, _, _, _ = self.turn(text)
                self.assertNotIn("How did", answer)
                self.assertEqual(self.kept(), [])
                self.assertEqual([item.get("about") for item in follow_ups._load() if not item.get("asked")], ["your interview"])
                self.assertEqual(self.turn("what should I cook?")[0], "Pasta.")

    def test_despair_in_a_private_chat_leaves_no_trace(self):
        self.turn("I can't go on", limits=turn_limits.Limits(private=True))
        self.assertEqual(follow_ups._load(), [])

    def test_a_failing_disk_never_costs_the_reply(self):
        mood_notes.turn_on()
        self.something_due()
        with unittest.mock.patch.object(mood_notes, "_save", side_effect=OSError("full")), \
                unittest.mock.patch.object(follow_ups, "_save", side_effect=OSError("full")):
            self.assertEqual(self.turn("I'm knackered. My exam is on Friday")[0], "Pasta.")
            self.assertEqual(self.turn("what should I cook?")[0], "Pasta.")
            self.assertEqual(self.turn("stop tracking my mood")[0], brain.NOTES_NOT_CHANGED)


if __name__ == "__main__":
    unittest.main()
