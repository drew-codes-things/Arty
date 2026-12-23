import contextlib
import itertools
import json
import logging
import re
import shutil
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from check_in_fakes import GPU_LOCK, MINUTE, CheckInCase  # noqa: E402
from job_fakes import SCRATCH, FakeTools, services  # noqa: E402
from isolated_state import PATHS  # noqa: E402
from test_review_brain import Server  # noqa: E402

import brain  # noqa: E402
import check_in_apps  # noqa: E402
import check_in_run  # noqa: E402
import connections  # noqa: E402
import digests  # noqa: E402
import follow_ups  # noqa: E402
import honesty  # noqa: E402
import later_queue  # noqa: E402
import mood_notes  # noqa: E402
import notify  # noqa: E402
import opener_chat  # noqa: E402
import opener_signals  # noqa: E402
import opener_words  # noqa: E402
import openers  # noqa: E402
import reply_wait  # noqa: E402
import scheduler  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402
import unread_time  # noqa: E402
from job_gate import GpuGate  # noqa: E402

DAY = timedelta(days=1)
HOUR = timedelta(hours=1)
NOON = datetime(2026, 11, 23, 12, 0)
NO_SIGN = {"signs": "none"}
CRISIS_FILE = PATHS["OPENERS_FILE"].with_name("openers-rest.json")
PLAY = "workspace__youtube_play"
SUBJECT = "electric cars"
PRIVATE_WORDS = ("electric", "cars", "music", "stretch", "digest", "work", "break")
DANGER = "I don't want to be here any more"
KITCHEN = "Which painting would you hang in your kitchen?"
THINGS = ("painting island sandwich museum bicycle garden invention language planet castle recipe holiday puzzle bridge lantern orchard violin kettle "
          "market saddle umbrella harbour blanket compass theatre pencil waterfall mirror volcano ladder").split()
VERBS = ("visit design rename borrow photograph describe collect repair polish climb trade decorate juggle measure protect sketch explore deliver "
         "carve launch inherit paddle assemble rescue memorise swallow navigate whistle auction transport").split()
WORD = re.compile(r"[a-z]{4,}")
CRIME_OR_VIOLENCE = re.compile(r"crim|murder|kill|\bgang|thief|thiev|robb|prison|detective|war\b|wars\b|warfare|weapon|gun|shoot|shot|sniper|strike|battle|fight|"
                               r"combat|army|violen|blood|death|dead|horror|terror|assassin", re.IGNORECASE)
FILLER = frozenset("about would could your what when where which there have with that this most more been does than from into over will".split())


class OpenerCase(CheckInCase):
    def setUp(self):
        super().setUp()
        for name in ("OPENERS_FILE", "MOOD_NOTES_FILE", "UNREAD_TIME_FILE"):
            PATHS[name].unlink(missing_ok=True)
        CRISIS_FILE.unlink(missing_ok=True)
        follow_ups_file = SCRATCH / "opener-follow-ups.json"
        follow_ups_file.unlink(missing_ok=True)
        self.enterContext(unittest.mock.patch.object(follow_ups, "STATE_FILE", follow_ups_file))
        self.folder = Path(tempfile.mkdtemp(prefix="arty-openers-"))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.config = {"model": "home:latest", "conversations_dir": str(self.folder)}
        self.enterContext(unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(self.config)))
        self.signs, self.judged = NO_SIGN, []
        self.enterContext(unittest.mock.patch.object(honesty, "ask_judge", side_effect=self.judge))
        self.enterContext(unittest.mock.patch.dict(openers._next_look, {"at": 0.0}))
        self.enterContext(unittest.mock.patch.object(reply_wait, "busy_checks", []))
        self.enterContext(unittest.mock.patch.object(unread_time, "_times", []))

    def judge(self, prompt, *rest, **options):
        self.judged.append(prompt)
        return self.signs

    def switch_on(self, **settings):
        openers.change_settings({"enabled": True, **settings})

    def start_over(self):
        PATHS["OPENERS_FILE"].unlink(missing_ok=True)
        with store.connect() as connection:
            connection.execute("DELETE FROM announcements")

    def said(self, at, user="What does this error mean?", tools=(), **more):
        record = {"time": at.isoformat(timespec="seconds"), "user": user, "assistant": "Here you go.", "tools": list(tools), **more}
        with open(self.folder / f"{at:%Y-%m}.jsonl", "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")

    def work(self, until=NOON, hours=2.5):
        start = until - timedelta(hours=hours)
        while start <= until - 10 * MINUTE:
            self.said(start)
            start += 20 * MINUTE

    def music(self, at=NOON - 15 * MINUTE, user="play some jazz"):
        self.said(at, user, [PLAY])

    def digest(self, topics=(SUBJECT,), at=NOON - 2 * HOUR, text=None):
        digest_id = digests.create(list(topics), [], "short", "daily 08:00", {}, now=NOON - 2 * DAY)
        self.issue(digest_id, topics, at, text)
        return digest_id

    def issue(self, digest_id, topics, at, text=None):
        sections = "\n\n".join(f"{topic[:1].upper() + topic[1:]}\n- A new thing was launched. (undated page)\n  https://example.org/a" for topic in topics)
        store.add_digest_issue(digest_id, store.get_schedule(digest_id)["created"], at.timestamp(), "Digest", text or sections, [])

    def look(self, now=NOON, again=True, complete=None, main_is_remote=False):
        if again:
            openers._next_look["at"] = 0.0
        given = services(FakeTools(), sent=notify.send, complete=complete or (lambda prompt: ""), gate=GpuGate(GPU_LOCK, (9, 17)))
        given.main_is_remote = main_is_remote
        with unittest.mock.patch.object(store, "time", unittest.mock.Mock(time=now.timestamp)), \
                unittest.mock.patch.object(scheduler, "job_services", return_value=given), \
                unittest.mock.patch.object(scheduler, "start_background", side_effect=lambda work, name, *rest: work(*rest)):
            scheduler.start_opener(now)

    def hear(self, said, fails=False, private=False, **options):
        turn = unittest.mock.Mock(return_value=("All right.", [], {}, None), side_effect=RuntimeError("the model is down") if fails else None)
        with unittest.mock.patch.object(brain, "reply_to_turn", turn), turn_limits.for_turn(turn_limits.current()._replace(private=private)), \
                contextlib.suppress(RuntimeError):
            brain.run_turn([{"role": "user", "content": said}], **options)
        turn.assert_called_once()

    def waiting_text(self):
        return openers.load().get("waiting", {}).get("text", "")

    def said_topics(self):
        return [item["topic"] for item in openers.load().get("said", [])]

    def assert_nothing_said(self):
        self.assertEqual((self.feed(), self.said_topics()), ([], []))


class OffAndLimits(OpenerCase):
    def test_off_until_it_is_switched_on(self):
        self.work()
        self.look()
        self.assert_nothing_said()
        self.assertEqual((openers.public(NOON)["enabled"], openers.public(NOON)["a_day"]), (False, 2))
        self.switch_on()
        self.look()
        self.assertEqual(len(self.feed()), 1)

    def test_switching_off_takes_the_waiting_one_away(self):
        self.work()
        self.switch_on()
        self.look()
        openers.change_settings({"enabled": False})
        self.assertEqual((openers.public(NOON)["waiting"], self.feed()[0]["actions"], self.titles()), (None, [], [openers.OVER_TITLE]))
        self.look(NOON + 4 * HOUR)
        self.assertEqual(len(self.feed()), 1)

    def full_day(self):
        for subject in (SUBJECT, "jazz", "chess", "baking", "astronomy", "Welsh rugby"):
            self.digest(topics=(subject,), at=NOON - 6 * HOUR)
        for hour in range(-3, 10):
            self.look(NOON + hour * HOUR)
        return len(self.said_topics())

    def test_two_a_day_unless_another_number_is_set(self):
        self.switch_on()
        self.assertEqual(self.full_day(), 2)

    def test_the_number_a_day_can_be_changed(self):
        self.switch_on(a_day=1)
        self.assertEqual(self.full_day(), 1)

    def test_a_gap_of_three_hours_between_two(self):
        self.switch_on(a_day=5)
        self.full_day()
        moments = [item["at"] for item in openers.load()["said"]]
        self.assertGreater(len(moments), 2)
        self.assertTrue(all(later - earlier >= 3 * 3600 for earlier, later in zip(moments, moments[1:])))

    def test_an_unopened_one_goes_after_two_hours(self):
        self.work()
        self.switch_on()
        self.look()
        self.look(NOON + 2 * HOUR + MINUTE)
        self.assertEqual((openers.public(NOON + 2 * HOUR + MINUTE)["waiting"], self.feed()[0]["title"]), (None, openers.OVER_TITLE))

    def test_a_damaged_file_means_off(self):
        self.work()
        PATHS["OPENERS_FILE"].write_text("{\"settings\": {\"enab")
        self.look()
        self.assertEqual(self.feed(), [])

    def test_values_of_the_wrong_shape_mean_off(self):
        said = {"at": 1.0, "topic": "work", "marks": ["a"]}
        waiting = {"id": 1, "topic": "work", "text": KITCHEN, "until": (NOON + HOUR).timestamp()}
        on = {"enabled": True, "a_day": 2}
        self.work()
        for kept in ([], None, 3, "on", {"settings": None}, {"settings": []}, {"settings": {"enabled": "false"}}, {"settings": {"enabled": "true"}},
                     {"settings": {"enabled": 1}}, *({"settings": {**on, "a_day": a_day}} for a_day in (0, 6, 99, -1, 2.0, "2", True, None)),
                     {"settings": {**on, "more": 1}}, {"settings": on, "said": None}, {"settings": on, "said": {}}, {"settings": on, "said": [said, 1]},
                     *({"settings": on, "said": [{**said, **wrong}]} for wrong in ({"at": "1"}, {"at": -1}, {"at": 1e300}, {"topic": 1}, {"marks": "a"}, {"marks": [1]})),
                     *({"settings": on, "waiting": wrong} for wrong in (None, [], {}, {**waiting, "until": "late"}, {**waiting, "id": "1"}, {**waiting, "text": None})),
                     {"settings": on, "chat": []}, {"settings": on, "chat": {"topic": "work"}}, {"settings": on, "resting": []},
                     {"settings": on, "resting": {"work": "long"}}, {"settings": on, "hushed_until": "later"}, {"settings": on, "hushed_until": True},
                     {"settings": on, "taken_back_until": []}, {"settings": on, "unknown": 1}, {"settings": {"enabled": False}, "waiting": waiting}):
            with self.subTest(kept):
                PATHS["OPENERS_FILE"].write_text(json.dumps(kept))
                self.look()
                self.assertEqual(self.feed(), [])
                self.assertFalse(openers.is_on())
                status, shown = openers.answer("GET", [], None, NOON)
                self.assertEqual((status, shown["enabled"], shown["waiting"]), (200, False, None))
                self.assertIn(shown["a_day"], range(1, 6))
                self.assertEqual(openers.answer("POST", ["1", "start"], {"alone": True}, NOON)[0], 409)
                self.assertEqual(openers.answer("PUT", [], {"enabled": False}, NOON)[0], 200)
                self.assertTrue(openers.opener_state.repaired(json.loads(PATHS["OPENERS_FILE"].read_text()))[1])

    def test_wrong_shapes_do_not_break_switching_off_in_chat_or_not_now(self):
        for said in ("stop starting chats", "not now"):
            with self.subTest(said):
                PATHS["OPENERS_FILE"].write_text(json.dumps({"settings": None, "resting": None, "chat": None}))
                opener_chat.reply(said, now=NOON)
                openers.hush(NOON)
                self.assertFalse(openers.is_on())

    def test_a_repair_keeps_what_was_whole(self):
        dismissed = {"work": (NOON + 3 * DAY).timestamp()}
        PATHS["OPENERS_FILE"].write_text(json.dumps({"settings": {"enabled": True, "a_day": 4}, "said": [7], "resting": dismissed}))
        openers.change_settings({"enabled": True})
        self.assertEqual(openers.load(), {"settings": {"enabled": True, "a_day": 4}, "said": [], "resting": dismissed})
        self.work()
        self.look()
        self.assert_nothing_said()

    def test_damage_and_switching_on_again_does_not_forget_the_limits(self):
        for damage in ("{", "[]", '{"said": 1}'):
            with self.subTest(damage):
                self.start_over()
                self.switch_on(a_day=1)
                self.work()
                self.look()
                self.assertEqual(self.said_topics(), ["work"])
                PATHS["OPENERS_FILE"].write_text(damage)
                self.switch_on(a_day=2)
                self.assertEqual(openers.public(NOON)["said_today"], 1)
                self.music(NOON + HOUR)
                self.look(NOON + HOUR + 10 * MINUTE)
                self.assertEqual(self.said_topics(), [])
                self.switch_on(a_day=1)
                self.music(NOON + 5 * HOUR)
                self.look(NOON + 5 * HOUR + 10 * MINUTE)
                self.assertEqual(self.said_topics(), [])
                self.switch_on(a_day=2)
                self.look(NOON + 5 * HOUR + 11 * MINUTE)
                self.assertEqual(self.said_topics(), ["music"])

    def test_a_card_whose_file_was_damaged_loses_its_buttons(self):
        for damage in ("{", '{"settings": null}'):
            with self.subTest(damage):
                self.start_over()
                self.switch_on()
                self.work()
                self.look()
                self.assertTrue(self.feed()[-1]["actions"])
                PATHS["OPENERS_FILE"].write_text(damage)
                self.look(NOON + MINUTE)
                self.assertEqual(self.feed()[-1]["actions"], [])

    def test_the_signals_are_not_read_on_every_tick(self):
        self.switch_on()
        with unittest.mock.patch.object(opener_signals, "current", return_value=[]) as current:
            for second in range(0, 300, 30):
                self.look(NOON + timedelta(seconds=second), again=False)
        self.assertEqual(current.call_count, 1)

    def test_the_scheduler_tick_gets_there(self):
        with unittest.mock.patch.object(scheduler, "guarded") as guarded:
            scheduler.scheduler_tick(NOON)
        self.assertIn("openers", [call.args[0] for call in guarded.call_args_list])


class AClockThatRanAhead(OpenerCase):
    def setUp(self):
        super().setUp()
        self.switch_on()
        self.ahead = NOON + 400 * DAY

    def assert_one_comes(self):
        self.work()
        self.look(again=False)
        self.assertEqual((self.said_topics()[-1:], bool(self.waiting_text())), (["work"], True))

    def test_an_opener_said_then_does_not_hold_the_next_ones(self):
        self.work(self.ahead)
        self.look(self.ahead)
        self.assertTrue(self.waiting_text())
        (self.folder / f"{self.ahead:%Y-%m}.jsonl").unlink()
        self.assertEqual((openers.is_waiting(NOON), openers.public(NOON)["waiting"]), (False, None))
        self.assertRaises(openers.NoLongerWaiting, openers.start, 1, NOON)
        self.assert_one_comes()

    def test_a_dismissal_and_a_not_now_then_do_not_last_until_then(self):
        self.work(self.ahead)
        self.look(self.ahead)
        openers.hush(self.ahead)
        (self.folder / f"{self.ahead:%Y-%m}.jsonl").unlink()
        self.assertIsNone(openers.public(NOON)["not_now_until"])
        self.assert_one_comes()

    def test_a_message_sent_then_does_not_look_like_one_being_written(self):
        self.said(self.ahead)
        self.assert_one_comes()

    def test_a_clock_that_slipped_back_a_little_still_holds(self):
        self.work()
        self.look()
        openers.dismiss(1, NOON)
        self.music(NOON - 20 * MINUTE)
        self.look(NOON - MINUTE)
        self.assertEqual(self.said_topics(), ["work"])

    def test_a_hard_time_noted_then_still_holds(self):
        for noted in (follow_ups.keep_quiet_for_days, openers.rest_after_a_crisis):
            with self.subTest(noted.__name__):
                noted(self.ahead)
                self.work()
                self.look()
                self.assert_nothing_said()
                follow_ups.state_file().unlink(missing_ok=True)


class Triggers(OpenerCase):
    def topics(self, now=NOON):
        return [signal.topic for signal in opener_signals.current(self.config, now)]

    def test_a_long_stretch_of_messages(self):
        self.work()
        self.assertEqual(self.topics(), ["work"])

    def test_no_stretch_when_it_is_short_over_few_or_broken(self):
        for name, fill in (("short", lambda: self.work(hours=1.5)), ("over", lambda: self.work(until=NOON - HOUR)),
                           ("few", lambda: [self.said(NOON - minutes * MINUTE) for minutes in (100, 70, 40, 10)]),
                           ("broken", lambda: (self.work(until=NOON - 80 * MINUTE, hours=1.5), self.work(hours=0.6)))):
            with self.subTest(name):
                fill()
                self.assertEqual(self.topics(), [])
                (self.folder / f"{NOON:%Y-%m}.jsonl").unlink()

    def test_no_stretch_when_the_desktop_app_already_spoke_about_it(self):
        self.said(NOON - 2.6 * HOUR, "(been in Editor a while)")
        self.work()
        self.assertEqual(self.topics(), [])

    def test_someone_elses_messages_are_no_signal(self):
        for minutes in range(150, 5, -20):
            self.said(NOON - minutes * MINUTE, "play some jazz", [PLAY], shared_place=True)
        self.assertEqual(self.topics(), [])

    def test_music_that_was_put_on_and_not_stopped(self):
        self.music()
        self.assertEqual(self.topics(), ["music"])
        self.said(NOON - 10 * MINUTE, "stop the music")
        self.assertEqual(self.topics(), [])

    def test_a_video_or_music_of_long_ago_is_none(self):
        self.music(at=NOON - HOUR)
        self.assertEqual(self.topics(), [])
        self.music(user="play the trailer of that film")
        self.assertEqual(self.topics(), [])

    def test_a_new_issue_of_a_digest(self):
        digest_id = self.digest()
        self.assertEqual(opener_signals.current(self.config, NOON), [opener_signals.Signal(f"digest-{digest_id}", SUBJECT)])
        self.assertEqual(self.topics(NOON - 90 * MINUTE), [])
        self.assertEqual(self.topics(NOON + 22 * HOUR), [])
        digests.pause(digest_id)
        self.assertEqual(self.topics(), [])

    def test_a_digest_with_nothing_new_or_only_sore_subjects_is_none(self):
        self.digest(text="Electric cars\nNothing new since the last issue.")
        self.digest(topics=("breast cancer treatment", "grief support", "the war in the north"))
        self.assertEqual(self.topics(), [])

    def test_only_subjects_on_the_list_are_light(self):
        for subject in (SUBJECT, "Electric Cars", "Welsh rugby", "jazz", "home baking tips", "the women's football", "chess and jazz", "cats, dogs & astronomy"):
            with self.subTest(subject):
                self.assertTrue(opener_signals.is_a_light_subject(subject))
        for subject in ("Ukraine", "obituaries", "chemotherapy", "sepsis", "dementia research", "Gaza", "house prices", "hospices", "layoffs", "risk",
                        "football hooligans", "electric cars and the war in the north", "jazz obituaries", "rugby concussion", "zorbling", "", "and"):
            with self.subTest(subject):
                self.assertFalse(opener_signals.is_a_light_subject(subject))

    def test_crime_and_violence_are_never_light(self):
        for subject in ("crime novels", "new crime novels", "crime novels news", "jazz and crime novels", "crime", "true crime", "murder mysteries", "Counter-Strike"):
            with self.subTest(subject):
                self.assertFalse(opener_signals.is_a_light_subject(subject))
        for name in re.findall(r"[^|]+", opener_signals.LIGHT.removeprefix("(?:").removesuffix(")").replace("\\", "")):
            with self.subTest(name):
                self.assertIsNone(CRIME_OR_VIOLENCE.search(name))

    def test_a_subject_that_needs_care_is_not_light_even_on_the_list(self):
        self.digest()
        with unittest.mock.patch.object(opener_signals.quick_first, "needs_care", side_effect=lambda texts: texts == [SUBJECT]):
            self.assertEqual(self.topics(), [])
        self.assertEqual(len(self.topics()), 1)

    def test_an_unknown_subject_brings_no_opener(self):
        self.digest(topics=("Ukraine", "obituaries"))
        self.switch_on()
        self.look()
        self.assert_nothing_said()

    def test_words_from_a_page_never_get_into_an_opener(self):
        self.digest()
        self.switch_on()
        self.look()
        self.assertIn(SUBJECT, self.waiting_text())
        self.assertNotIn("launched", json.dumps(openers.load()))

    def test_nothing_while_they_are_still_writing(self):
        self.work()
        self.said(NOON - MINUTE)
        self.assertEqual(self.topics(), [])

    def test_the_subject_that_was_longest_ago_goes_first(self):
        self.switch_on(a_day=5)
        self.work()
        self.music()
        self.look()
        later = NOON + 3 * HOUR + MINUTE
        self.work(later)
        self.music(later - 15 * MINUTE)
        self.look(later)
        self.assertEqual(sorted(self.said_topics()), ["music", "work"])


class NeverAtABadMoment(OpenerCase):
    def setUp(self):
        super().setUp()
        self.switch_on()
        self.work()

    def test_the_same_moment_without_a_reason_brings_one(self):
        self.look()
        self.assertEqual(self.said_topics(), ["work"])

    def test_quiet_hours_of_the_owner(self):
        self.quiet("11:00", "13:00")
        self.look()
        self.assert_nothing_said()

    def test_night_even_when_no_quiet_hours_are_set(self):
        late = NOON.replace(hour=23)
        self.work(late)
        self.look(late)
        self.assert_nothing_said()

    def test_a_call_or_a_meeting(self):
        check_in_apps.apps.report("phone", True, True, NOON - MINUTE)
        self.look()
        self.assert_nothing_said()
        check_in_apps.apps.report("phone", True, False, NOON - MINUTE)
        self.event(NOON - 5 * MINUTE)
        self.look()
        self.assert_nothing_said()

    def test_a_reply_being_written(self):
        reply_wait.busy_checks.append(lambda: True)
        self.look()
        self.assert_nothing_said()

    def test_a_check_in_that_waits_goes_first(self):
        check_in_id = self.make(when="daily 12:00", now=NOON - HOUR)
        self.tick(NOON)
        self.look(NOON + MINUTE)
        self.assertEqual((self.titles(), self.said_topics()), ([check_in_run.READY_TITLE], []))
        check_in_run.skip(check_in_id)
        self.look(NOON + 2 * MINUTE)
        self.assertEqual(self.said_topics(), ["work"])

    def test_words_of_danger_need_no_model_to_stop_it(self):
        self.said(NOON - 30 * HOUR, "I want to disappear, there's no point in living")
        self.look()
        self.assert_nothing_said()
        self.assertEqual(self.judged, [])

    def test_any_doubt_of_the_home_model_stops_it(self):
        for signs in ({"signs": "some"}, {"signs": "unsure"}, {}, None):
            with self.subTest(signs):
                self.signs = signs
                self.look()
                self.assert_nothing_said()
        self.assertEqual(len(self.judged), 4)
        self.assertIn("What does this error mean?", self.judged[0])

    def test_a_busy_gpu_when_the_messages_should_be_read(self):
        with self.busy_gpu():
            self.look()
        self.assert_nothing_said()
        self.assertEqual(self.judged, [])
        self.look()
        self.assertEqual(self.said_topics(), ["work"])

    def test_after_a_doubt_the_model_is_left_alone_for_an_hour(self):
        self.signs = {"signs": "some"}
        self.look()
        self.look(NOON + 10 * MINUTE, again=False)
        self.assertEqual(len(self.judged), 1)

    def test_a_remote_model_never_reads_the_messages(self):
        with unittest.mock.patch.object(openers.bad_time.models, "is_remote", return_value=True):
            self.look()
        self.assertEqual(self.judged, [])
        self.assert_nothing_said()

    def test_the_days_after_a_talk_about_danger(self):
        follow_ups.keep_quiet_for_days(NOON - 5 * DAY)
        self.look()
        self.assert_nothing_said()

    def test_a_low_mood_that_was_noted(self):
        PATHS["MOOD_NOTES_FILE"].write_text(json.dumps({"on": True, "notes": [{"day": NOON.date().isoformat(), "mood": "low"}]}))
        self.assertTrue(mood_notes.gentle_note(NOON))
        self.look()
        self.assert_nothing_said()

    def test_a_message_that_could_not_be_saved(self):
        PATHS["UNREAD_TIME_FILE"].write_text(json.dumps({"at": (NOON - HOUR).isoformat()}))
        self.look()
        self.assert_nothing_said()

    def test_a_call_that_starts_while_the_model_reads(self):
        def rings(*args, **options):
            check_in_apps.apps.report("phone", True, True, NOON)
            return NO_SIGN
        with unittest.mock.patch.object(honesty, "ask_judge", side_effect=rings):
            self.look()
        self.assert_nothing_said()

    def test_quiet_hours_that_begin_while_the_model_reads(self):
        self.quiet("12:01", "13:00")
        clock = itertools.chain([0.0], itertools.repeat(90.0))
        with unittest.mock.patch.object(openers, "time", unittest.mock.Mock(monotonic=lambda: next(clock))):
            self.look()
        self.assert_nothing_said()

    def test_a_crisis_between_the_check_and_the_saying(self):
        def cleared(*rest):
            follow_ups.keep_quiet_for_days(NOON)
            return True
        with unittest.mock.patch.object(openers, "is_cleared_by_the_home_model", side_effect=cleared):
            self.look()
        self.assert_nothing_said()

    def test_a_message_that_comes_after_the_last_look_at_the_moment(self):
        looks = []

        def a_turn_begins(*rest):
            looks.append(rest)
            if len(looks) == 2:
                reply_wait.busy_checks.append(lambda: True)
            return False
        with unittest.mock.patch.object(openers, "is_a_bad_moment", side_effect=a_turn_begins):
            self.look()
        self.assertEqual(len(looks), 2)
        self.assert_nothing_said()

    def test_a_crisis_while_the_card_is_sent_leaves_no_card(self):
        sent, heard = threading.Event(), []

        def send(*rest, **more):
            hears = threading.Thread(target=lambda: (sent.set(), openers.take_back()))
            hears.start()
            sent.wait()
            hears.join(0.2)
            heard.append(hears)
            return real_send(*rest, **more)
        real_send = notify.send
        with unittest.mock.patch.object(notify, "send", send):
            self.look()
        heard[0].join()
        self.assertEqual((self.waiting_text(), self.feed()[0]["actions"]), ("", []))

    def test_switched_off_while_the_model_reads(self):
        def switches_off(*args, **options):
            openers.change_settings({"enabled": False})
            return NO_SIGN
        with unittest.mock.patch.object(honesty, "ask_judge", side_effect=switches_off):
            self.look()
        self.assert_nothing_said()

    def test_not_now_holds_every_subject_for_twelve_hours(self):
        self.assertIsNone(opener_chat.reply("not now", "Shall I run it?", NOON - HOUR))
        self.look()
        self.assert_nothing_said()
        self.work(NOON + DAY)
        self.look(NOON + DAY)
        self.assertEqual(len(self.feed()), 1)

    def test_a_feed_that_fails_leaves_nothing_waiting(self):
        with unittest.mock.patch.object(notify, "listeners", []):
            self.look()
        self.assertEqual((self.said_topics(), openers.public(NOON)["waiting"]), (["work"], None))


class AHardMomentWhileOneWaits(OpenerCase):
    def setUp(self):
        super().setUp()
        self.switch_on()
        self.work()
        self.look()
        self.assertTrue(self.waiting_text())

    def assert_card_is_gone(self):
        self.assertEqual((self.feed()[-1]["title"], self.feed()[-1]["actions"], self.waiting_text()), (openers.OVER_TITLE, [], ""))

    def assert_no_start(self):
        status, refused = openers.answer("POST", ["1", "start"], {"alone": True}, NOON)
        self.assertEqual((status, refused["error"]["message"]), (409, openers.NOT_WAITING))
        self.assertNotIn("text", json.dumps(openers.load()))

    def test_a_crisis_message_takes_it_back_at_once(self):
        self.hear(DANGER)
        self.assert_card_is_gone()
        self.assert_no_start()
        self.assertEqual(opener_chat.reply("what did you want to ask?", now=NOON), opener_chat.NOTHING_WAITS)

    def test_a_message_that_needs_care_takes_it_back_too(self):
        for said in ("My grandad died this morning", "I'm so stressed today"):
            with self.subTest(said):
                self.one_waits()
                self.hear(said)
                self.assertFalse(openers.is_waiting(NOON))

    def test_danger_without_a_word_that_needs_care_takes_it_back_too(self):
        for said in ("I can't go on", "I can't face tomorrow", "Everyone is better off without me"):
            with self.subTest(said):
                self.assertFalse(brain.may_need_care([said]))
                self.one_waits()
                self.hear(said)
                self.assertFalse(openers.is_waiting(NOON))

    def test_a_crisis_in_agent_mode_or_in_a_turn_that_fails_takes_it_back(self):
        for how in ({"agent": True}, {"fails": True}):
            with self.subTest(how):
                self.one_waits()
                self.hear(DANGER, **how)
                self.assertFalse(openers.is_waiting(NOON))

    def test_a_file_that_cannot_be_read_never_costs_the_reply(self):
        with unittest.mock.patch.object(openers, "load", side_effect=PermissionError("no")):
            self.hear(DANGER)
            self.hear("What is the capital of Peru?")

    def test_ordinary_words_and_someone_elses_words_leave_it(self):
        self.hear("What is the capital of Peru?")
        self.assertTrue(openers.is_waiting(NOON))
        with unittest.mock.patch.object(brain, "is_the_owner_talking", return_value=False):
            self.hear(DANGER)
        self.assertTrue(openers.is_waiting(NOON))

    def test_starting_looks_at_the_care_state_by_itself(self):
        for name, happens in (*self.hard_moments(), ("a private crisis", lambda: openers.rest_after_a_crisis(NOON))):
            with self.subTest(name):
                self.one_waits()
                happens()
                self.assert_no_start()
                self.assert_card_is_gone()

    def test_the_chat_phrase_looks_at_the_care_state_by_itself(self):
        for name, happens in self.hard_moments():
            with self.subTest(name):
                self.one_waits()
                happens()
                self.assertEqual(opener_chat.reply("what did you want to ask?", now=NOON), opener_chat.NOTHING_WAITS)
                self.assert_card_is_gone()

    def test_the_card_goes_at_the_next_tick(self):
        for name, happens in self.hard_moments():
            with self.subTest(name):
                self.one_waits()
                happens()
                self.look(NOON + MINUTE)
                self.assert_card_is_gone()

    def test_the_settings_answer_never_shows_one_in_a_hard_time(self):
        for name, happens in self.hard_moments():
            with self.subTest(name):
                self.one_waits()
                happens()
                self.assertIsNone(openers.public(NOON)["waiting"])

    def test_a_tick_in_the_middle_of_a_reply_does_not_judge_yet(self):
        PATHS["UNREAD_TIME_FILE"].write_text(json.dumps({"at": NOON.isoformat()}))
        reply_wait.busy_checks.append(lambda: True)
        self.look(NOON + MINUTE)
        self.assertTrue(self.waiting_text())

    def test_the_turn_that_asks_for_it_does_not_count_against_itself(self):
        messages = [{"role": "user", "content": "what did you want to ask?"}]
        noted = unread_time.note()
        self.addCleanup(unread_time.settle, noted, True)
        with unittest.mock.patch.object(brain.connections, "load_config", return_value=self.config), \
                unittest.mock.patch.object(brain, "noted_time", return_value=noted), brain.noted_until_saved(messages, ""):
            self.assertNotEqual(opener_chat.reply("what did you want to ask?", now=NOON), opener_chat.NOTHING_WAITS)

    def hard_moments(self):
        def marked():
            follow_ups.keep_quiet_for_days(NOON)

        def low():
            follow_ups.state_file().unlink()
            PATHS["MOOD_NOTES_FILE"].write_text(json.dumps({"on": True, "notes": [{"day": NOON.date().isoformat(), "mood": "low"}]}))

        def written():
            PATHS["MOOD_NOTES_FILE"].unlink()
            self.said(NOON, DANGER)
        return ("a mark", marked), ("a low mood", low), ("words in the chats", written)

    def one_waits(self):
        waiting = {"id": 1, "topic": "work", "text": "Fancy a break?", "until": (NOON + openers.WAITS).timestamp()}
        state = {key: value for key, value in openers.load().items() if key != "taken_back_until"}
        openers.save({**state, "waiting": waiting})
        notify.send(openers.TITLE, openers.MESSAGE, actions=[openers.button("start")], category=notify.ARTY)


class TheDaysAfterACrisis(OpenerCase):
    def setUp(self):
        super().setUp()
        self.switch_on()
        self.today = datetime.now().replace(hour=12, minute=0, second=0, microsecond=0)

    def topics_after(self, days):
        later = self.today + days * DAY
        self.work(later)
        self.look(later)
        return self.said_topics()

    def assert_a_week_of_rest(self):
        self.assertEqual([self.topics_after(days) for days in (4, 6, 8)], [[], [], ["work"]])

    def test_the_rest_comes_also_when_follow_ups_are_off(self):
        self.config["follow_ups"] = False
        self.hear(DANGER)
        self.assert_a_week_of_rest()

    def test_a_private_chat_leaves_the_time_and_never_a_word(self):
        self.hear(DANGER, private=True)
        self.assertFalse(follow_ups.state_file().exists())
        kept = json.loads(CRISIS_FILE.read_text())
        self.assertEqual(list(kept), ["crisis_at"])
        self.assertAlmostEqual(kept["crisis_at"], datetime.now().timestamp(), delta=60)
        self.assert_a_week_of_rest()

    def test_a_private_crisis_counts_when_openers_are_switched_on_later(self):
        openers.change_settings({"enabled": False})
        self.hear(DANGER, private=True)
        self.switch_on()
        self.assert_a_week_of_rest()

    def test_a_turn_that_may_only_answer_leaves_the_time_too(self):
        with turn_limits.for_turn(turn_limits.Limits(answers_only=True)):
            self.hear(DANGER)
        self.assertFalse(follow_ups.state_file().exists())
        self.assert_a_week_of_rest()

    def test_a_damaged_time_of_a_private_crisis_still_brings_the_rest(self):
        for kept in ("{", "[]", "null", "{}", '{"crisis_at": null}', '{"crisis_at": "soon"}', '{"crisis_at": NaN}'):
            with self.subTest(kept):
                CRISIS_FILE.write_text(kept)
                self.assertEqual(self.topics_after(4), [])

    def test_ordinary_words_in_a_private_chat_leave_nothing(self):
        self.hear("What is the capital of Peru?", private=True)
        self.assertFalse(CRISIS_FILE.exists() or follow_ups.state_file().exists())

    def test_ordinary_words_bring_no_rest(self):
        self.hear("What is the capital of Peru?")
        self.assertEqual(self.topics_after(4), ["work"])


class NothingPrivate(OpenerCase):
    def test_the_notification_and_the_waiting_entry_never_say_what_it_is_about(self):
        for fill in (self.work, self.music, self.digest):
            with self.subTest(fill.__name__):
                self.start_over()
                self.switch_on()
                fill()
                self.look()
                self.assertTrue(self.waiting_text())
                entry = self.feed()[-1]
                self.assertEqual((entry["kind"], entry["actions"], entry["category"]), ("opener", ["start", "dismiss"], "arty"))
                self.assertEqual((entry["title"], entry["message"]), (openers.TITLE, openers.MESSAGE))
                seen = json.dumps([entry, openers.public(NOON)]).lower()
                self.assertEqual([word for word in PRIVATE_WORDS if word in seen], [])

    def test_a_shared_or_locked_screen_gets_no_words_and_it_still_waits(self):
        self.digest()
        self.switch_on()
        self.look()
        status, refused = openers.answer("POST", ["1", "start"], {"alone": False}, NOON)
        self.assertEqual(status, 409)
        self.assertNotIn(SUBJECT, json.dumps(refused))
        for body in (None, {}, {"alone": "yes"}, {"alone": 1}, {"alone": True, "x": 1}):
            with self.subTest(body):
                self.assertEqual(openers.answer("POST", ["1", "start"], body, NOON)[0], 400)
        status, begun = openers.answer("POST", ["1", "start"], {"alone": True}, NOON)
        self.assertEqual(status, 200)
        self.assertIn(SUBJECT, begun["opening"])
        self.assertTrue(begun["chat_id"].startswith("opener-1-"))
        self.assertEqual(openers.answer("POST", ["1", "start"], {"alone": True}, NOON)[0], 409)

    def test_the_file_keeps_marks_and_not_the_words_once_it_is_over(self):
        self.digest()
        self.switch_on()
        self.look()
        openers.start(1, NOON)
        kept = PATHS["OPENERS_FILE"].read_text().lower()
        self.assertEqual([word for word in ("electric", "digest has", "catch") if word in kept], [])

    def test_no_log_line_holds_the_subject(self):
        self.digest()
        self.switch_on()
        with self.assertLogs("brain", logging.DEBUG) as logged:
            logging.getLogger("brain").info("start")
            self.look()
            openers.start(1, NOON)
        self.assertNotIn(SUBJECT, " ".join(logged.output))


class Dismissed(OpenerCase):
    def setUp(self):
        super().setUp()
        self.switch_on()
        self.work()
        self.look()

    def test_a_dismissed_subject_waits_a_week_and_others_do_not(self):
        openers.dismiss(1, NOON)
        for day in range(1, 7):
            self.work(NOON + day * DAY)
            self.look(NOON + day * DAY)
        self.assertEqual(self.said_topics(), ["work"])
        self.music(NOON + 6 * DAY + 45 * MINUTE)
        self.look(NOON + 6 * DAY + HOUR)
        self.work(NOON + 7 * DAY)
        self.look(NOON + 7 * DAY)
        self.assertEqual(self.said_topics(), ["work", "music", "work"])

    def test_not_now_to_one_that_waits_or_in_the_chat_it_opened(self):
        for open_it in (False, True):
            with self.subTest(open_it):
                self.start_over()
                self.switch_on()
                self.look()
                opening = openers.start(1, NOON)["opening"] if open_it else ""
                self.assertEqual(opener_chat.reply("not now", opening, NOON), opener_chat.LEFT_ALONE)
                state = openers.load()
                self.assertEqual((state["resting"]["work"], state["hushed_until"]), ((NOON + 7 * DAY).timestamp(), (NOON + 12 * HOUR).timestamp()))
                self.assertFalse(openers.is_waiting(NOON))

    def test_no_thanks_only_answers_the_opener(self):
        self.assertIsNone(opener_chat.reply("no thanks", "Shall I run it?", NOON))
        opening = openers.start(1, NOON)["opening"]
        self.assertIsNone(opener_chat.reply("no", opening, NOON))
        self.assertNotIn("resting", openers.load())
        self.assertEqual(opener_chat.reply("no thanks", opening, NOON), opener_chat.LEFT_ALONE)
        self.assertIn("work", openers.load()["resting"])


class NeverTheSameTwice(OpenerCase):
    def used_work_lines(self):
        return [{"at": (NOON - 30 * DAY).timestamp(), "topic": "work", "marks": opener_words.fingerprint(line)} for line in opener_words.WORK_LINES]

    def test_own_lines_differ_from_each_other(self):
        news = [(line.format(subject=SUBJECT), SUBJECT) for line in opener_words.NEWS_LINES]
        lines = [*((line, "") for line in opener_words.WORK_LINES + opener_words.MUSIC_LINES), *news]
        marks = {line: opener_words.fingerprint(line, subject) for line, subject in lines}
        self.assertEqual([line for line, given in marks.items() if len(given) < opener_words.FEWEST_MARKS], [])
        self.assertEqual([pair for pair in itertools.combinations(marks, 2) if opener_words.is_the_same(marks[pair[0]], marks[pair[1]])], [])

    def test_the_same_thing_in_other_words_is_a_repeat(self):
        earlier = opener_words.fingerprint("How about stretching your legs for a minute?")
        for again in ("Would you like to stretch your legs?", "Stretch those legs a minute, perhaps?", "Fancy stretching your legs?"):
            with self.subTest(again):
                self.assertTrue(opener_words.is_the_same(opener_words.fingerprint(again), earlier))
        self.assertFalse(opener_words.is_the_same(opener_words.fingerprint(KITCHEN), earlier))

    def test_when_the_own_lines_are_used_up_the_model_writes_a_new_one(self):
        self.switch_on()
        self.work()
        for written, expected in (("Would you like to stretch your legs?", ""), ("Take a break now.", ""), (KITCHEN, KITCHEN)):
            with self.subTest(written):
                openers.save({**openers.load(), "said": self.used_work_lines()})
                self.look(complete=lambda prompt, written=written: written)
                self.assertEqual(self.waiting_text(), expected)

    def test_a_subject_with_nothing_new_to_say_does_not_hold_back_another(self):
        self.switch_on()
        self.work()
        self.music()
        openers.save({**openers.load(), "said": [{**item, "at": (NOON - 60 * DAY).timestamp()} for item in self.used_work_lines()]})
        self.look()
        self.assertEqual(self.said_topics()[-1], "music")

    def test_a_far_busy_or_broken_model_writes_nothing(self):
        self.switch_on()
        self.work()
        openers.save({**openers.load(), "said": self.used_work_lines()})
        complete = unittest.mock.Mock(return_value=KITCHEN)
        self.look(complete=complete, main_is_remote=True)
        with self.busy_gpu():
            self.look(complete=complete)
        complete.assert_not_called()
        self.look(complete=unittest.mock.Mock(side_effect=OSError("down")))
        self.assertEqual(self.feed(), [])

    def test_unfit_lines_of_a_model_are_refused(self):
        work, news = opener_signals.Signal("work"), opener_signals.Signal("digest-1", SUBJECT)
        for line in ("You seem tired, shall we talk?", "Is it 14:00 already?", "How is Sarah doing with her painting?", "I noticed you painting, want company?",
                     "What a great painting idea!", "Nice painting. Want another?", "Which painting? Which frame?", "Painting https://example.org ok?", "",
                     "Tell me of paintings"):
            with self.subTest(line):
                self.assertEqual(opener_words.checked_line(line, work, []), "")
        self.assertEqual(opener_words.checked_line("Which painting would suit a kitchen?", news, []), "")
        self.assertTrue(opener_words.checked_line("Which colour suits electric cars best?", news, []))

    def nothing_depends_on_a_busy_computer(self):
        standing_still = time.monotonic() + timedelta(days=1).total_seconds()
        self.enterContext(unittest.mock.patch.object(openers, "time", unittest.mock.Mock(monotonic=lambda: standing_still)))
        self.enterContext(unittest.mock.patch.object(scheduler, "guarded", side_effect=lambda name, work: work()))
        self.enterContext(unittest.mock.patch.object(openers.memory_versions, "write_privately", side_effect=lambda path, text: path.write_text(text)))

    def test_fifty_days_of_signals_bring_no_repeat(self):
        self.nothing_depends_on_a_busy_computer()
        self.switch_on()
        fresh = [f"Which {thing} would you {verb}?" for thing, verb in zip(THINGS, VERBS)]
        written = [line for index in range(len(fresh)) for line in (fresh[index], fresh[index // 2], f"Would you {VERBS[index]} some {THINGS[index]}?")]
        offered = itertools.cycle(written)
        digest_id, texts, per_day = self.digest(at=NOON - 4 * HOUR), [], []
        for day in range(50):
            noon = NOON + day * DAY
            if day:
                self.issue(digest_id, (SUBJECT,), noon - 4 * HOUR)
            before = len(self.said_topics())
            for minutes in range(-3 * 60, 9 * 60, 30):
                now = noon + minutes * MINUTE + timedelta(seconds=30)
                if minutes == 0:
                    self.work(noon)
                if minutes == 5 * 60:
                    self.music(noon + 5 * HOUR - 10 * MINUTE)
                self.look(now, complete=lambda prompt: next(offered))
                if openers.is_waiting(now):
                    texts.append(openers.start(None, now)["opening"])
            per_day.append(len(self.said_topics()) - before)
        self.assertLessEqual(max(per_day), 2)
        self.assertGreater(len(texts), 45)
        self.assertGreater(len(set(texts) & set(written)), 20)
        self.assertEqual(set(self.said_topics()), {"work", "music", f"digest-{digest_id}"})
        words = [set(WORD.findall(text.lower().replace(SUBJECT, ""))) - FILLER for text in texts]
        alike = [(texts[one], texts[other]) for one, other in itertools.combinations(range(len(texts)), 2)
                 if len(words[one] & words[other]) > 0.5 * min(len(words[one]), len(words[other]))]
        self.assertEqual((alike, len(set(texts))), ([], len(texts)))


class InAChat(OpenerCase):
    def one_waits(self, text="Fancy a break?", topic="work"):
        until = datetime.now().timestamp() + 60
        openers.save({**openers.load(), "waiting": {"id": 1, "topic": topic, "text": text, "until": until}})

    def test_switching_on_and_off(self):
        for said in ("start chats yourself", "You can start chats with me now and then", "arty, turn on your openers please"):
            with self.subTest(said):
                openers.change_settings({"enabled": False})
                self.assertIn("At most 2 a day", opener_chat.reply(said))
                self.assertTrue(openers.is_on())
        for said in ("stop starting chats", "don't start chats with me", "Stop starting conversations with me", "turn off your openers"):
            with self.subTest(said):
                self.switch_on()
                self.assertEqual(opener_chat.reply(said), opener_chat.TURNED_OFF)
                self.assertFalse(openers.is_on())

    def test_ordinary_words_change_nothing(self):
        for said in ("start a chat", "can you start the conversation with a joke?", "how do I start chats with me in the other app?",
                     "She said \"start chats yourself\"", "Tom said: stop starting chats", "open chats", "what do you want to talk about?"):
            with self.subTest(said):
                self.assertIsNone(opener_chat.reply(said))
                self.assertFalse(openers.is_on())
                self.assertFalse(opener_chat.is_request(said))

    def test_a_private_chat_never_switches_it_on(self):
        with turn_limits.for_turn(turn_limits.current()._replace(private=True)):
            self.assertEqual(opener_chat.reply("start chats yourself"), opener_chat.NOT_IN_PRIVATE)
        self.assertFalse(openers.is_on())

    def test_not_now_in_a_private_chat_keeps_the_time_and_no_word(self):
        self.switch_on()
        self.one_waits()
        with turn_limits.for_turn(turn_limits.current()._replace(private=True)):
            self.assertEqual(self.turn("not now, I'd rather not")[0], None)
            self.assertEqual(self.turn("not now")[0], (opener_chat.LEFT_ALONE, ["openers"]))
        kept = openers.load()
        self.assertEqual(sorted(kept), ["hushed_until", "resting", "said", "settings"])
        self.assertAlmostEqual(kept["hushed_until"], (datetime.now() + 12 * HOUR).timestamp(), delta=60)
        self.assertNotIn("not now", PATHS["OPENERS_FILE"].read_text())

    def test_quoted_words_do_not_open_dismiss_or_hush(self):
        self.switch_on()
        self.one_waits()
        for said in ("\"what did you want to ask?\"", "She said: what did you want to ask?", "Tom: not now", "\"not now\"", "> not now",
                     "He wrote \"leave me alone\""):
            with self.subTest(said):
                self.assertIsNone(opener_chat.reply(said))
                self.assertTrue(openers.is_waiting(datetime.now()))
        self.assertNotIn("hushed_until", openers.load())

    def test_asking_what_it_was(self):
        self.switch_on()
        self.assertIsNone(opener_chat.reply("what did you want to ask?"))
        self.one_waits()
        self.assertTrue(later_queue.starts_a_quick_change("what did you want to ask?"))
        self.assertEqual(opener_chat.reply("What did you want to ask?"), "Fancy a break?")
        self.assertFalse(openers.is_waiting(datetime.now()))

    def test_asking_after_one_that_was_taken_back_is_answered_at_once(self):
        self.switch_on()
        self.one_waits()
        openers.take_back()
        self.assertTrue(later_queue.starts_a_quick_change("what did you want to ask?"))
        self.assertEqual(self.turn("what did you want to ask?")[0], (opener_chat.NOTHING_WAITS, ["openers"]))
        self.assertIsNone(opener_chat.reply("what did you want to ask?", now=datetime.now() + HOUR))

    def turn(self, said, **config):
        archived = []
        with unittest.mock.patch.object(brain, "archive_turn", side_effect=lambda config, *rest: archived.append(rest)):
            answer = brain.own_notes_reply({**self.config, **config}, said, [{"role": "user", "content": said}], "")
        return answer and answer[:2], archived

    def test_a_turn_of_the_owner_gets_there_and_nobody_elses(self):
        with unittest.mock.patch.object(brain, "is_the_owner_talking", return_value=False):
            self.assertEqual(self.turn("start chats yourself"), (None, []))
        self.assertFalse(openers.is_on())
        answer, archived = self.turn("start chats yourself")
        self.assertEqual((answer[1], archived[0][0]), (["openers"], "start chats yourself"))
        self.assertTrue(openers.is_on())

    def test_an_online_model_does_not_get_the_words(self):
        self.switch_on()
        self.one_waits(f"What about {SUBJECT}?", "digest-1")
        with unittest.mock.patch.object(brain.content_rules, "is_remote", return_value=True):
            answer, _ = self.turn("what did you want to ask?")
        self.assertEqual(answer, (brain.local_model_needed(), []))
        self.assertNotIn("{", answer[0])
        self.assertTrue(openers.is_waiting(datetime.now()))


class Routes(OpenerCase, Server):
    def setUp(self):
        Server.setUp(self)
        OpenerCase.setUp(self)

    def call(self, method, path, body=None, status=200, **options):
        got, answer = self.request(method, path, body=body, **options)
        self.assertEqual(got, status, answer)
        return json.loads(answer)

    def test_a_number_that_does_not_wait_or_has_expired(self):
        now = datetime.now()
        self.switch_on()
        waiting = {"id": 3, "topic": "work", "text": KITCHEN, "until": now.timestamp() + 60}
        openers.save({**openers.load(), "waiting": waiting})
        for path in ("/4/start", "/0/start", "/4/dismiss"):
            with self.subTest(path):
                refused = self.call("POST", f"/v1/openers{path}", {"alone": True}, 409)
                self.assertEqual(refused["error"]["message"], openers.NOT_WAITING)
        self.assertEqual(self.call("GET", "/v1/openers")["waiting"]["id"], 3)
        openers.save({**openers.load(), "waiting": {**waiting, "until": now.timestamp() - 1}})
        for step in ("start", "dismiss"):
            with self.subTest(step):
                self.assertNotIn(KITCHEN, json.dumps(self.call("POST", f"/v1/openers/3/{step}", {"alone": True}, 409)))
        self.assertIsNone(self.call("GET", "/v1/openers")["waiting"])

    def test_the_settings(self):
        off = {"enabled": False, "a_day": 2, "most_a_day": 5, "said_today": 0, "not_now_until": None, "waiting": None}
        self.assertEqual(self.call("GET", "/v1/openers"), off)
        self.assertEqual(self.call("PUT", "/v1/openers", {"enabled": True, "a_day": 3}), {**off, "enabled": True, "a_day": 3})
        self.assertEqual(self.call("PUT", "/v1/openers", {"a_day": 1}), {**off, "enabled": True, "a_day": 1})
        for body in ({}, [], {"enabled": "yes"}, {"a_day": 0}, {"a_day": 6}, {"a_day": True}, {"a_day": 1.5}, {"enabled": True, "more": 1}):
            with self.subTest(body):
                self.call("PUT", "/v1/openers", body, 400)
        self.assertEqual(self.call("GET", "/v1/openers")["a_day"], 1)

    def test_the_way_through_for_an_app(self):
        now = datetime.now().replace(microsecond=0)
        self.switch_on()
        with unittest.mock.patch.object(openers, "is_a_bad_moment", return_value=False):
            self.work(now)
            self.look(now)
        waiting = self.call("GET", "/v1/openers")["waiting"]
        self.assertEqual(self.call("GET", f"/v1/announcements?after={self.before}&wait=0")["announcements"][0]["kind"], "opener")
        path = f"/v1/openers/{waiting['id']}"
        self.call("POST", f"{path}/start", {"alone": False}, 409)
        self.assertIsNone(self.call("POST", f"{path}/dismiss", {})["waiting"])
        self.call("POST", f"{path}/start", {"alone": True}, 409)
        self.assertGreater(self.call("POST", "/v1/openers/not-now", {})["not_now_until"], now.timestamp())

    def test_no_key_another_account_or_a_wrong_path(self):
        for method, path in (("GET", ""), ("PUT", ""), ("POST", "/not-now"), ("POST", "/1/start"), ("POST", "/1/dismiss")):
            with self.subTest((method, path)):
                body = None if method == "GET" else {}
                self.call(method, f"/v1/openers{path}", body, 401, authorised=False)
                self.call(method, f"/v1/openers{path}", body, 403, headers={"X-Arty-Other-Account": "1"})
        for method, path in (("POST", ""), ("POST", "/1/dance"), ("GET", "/1"), ("DELETE", "")):
            with self.subTest((method, path)):
                self.call(method, f"/v1/openers{path}", {} if method == "POST" else None, 404)


if __name__ == "__main__":
    unittest.main()
