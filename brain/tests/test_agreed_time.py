import os
import sys
import types
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import app_actions  # noqa: E402
import date_gap  # noqa: E402
import native_calls  # noqa: E402
import reminder_dialogues as dialogues  # noqa: E402
import reminder_replies  # noqa: E402
import schedules  # noqa: E402
import small_steps  # noqa: E402
import store  # noqa: E402
import timing  # noqa: E402
import turn_sources  # noqa: E402
from prompting import local_zone  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import ScriptedWorld, arty, user  # noqa: E402

ZONE = local_zone({})
MINUTE = 60


class AnAnswerToAnOffer(ScriptedWorld):
    def setUp(self):
        super().setUp()
        self.enterContext(unittest.mock.patch.object(reminder_replies, "note_reminder"))

    def run_native(self, name, arguments, *rest, **named):
        if name != "schedule_task":
            return super().run_native(name, arguments, *rest, **named)
        return native_calls.run_native(name, arguments, *rest, **named)

    def at_the_moment(self, now):
        class FrozenClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.fromtimestamp(now, tz or ZONE).replace(tzinfo=tz)

        for module in (schedules, small_steps, timing):
            self.enterContext(unittest.mock.patch.object(module, "datetime", FrozenClock))
        self.enterContext(unittest.mock.patch.object(date_gap, "time", types.SimpleNamespace(time=lambda: now)))

    def messages_of(self, dialogue, now, with_the_steps):
        before = dialogue.before if isinstance(dialogue.before, list) else [user(dialogue.before)]
        offered = now - dialogue.minutes_since * MINUTE
        messages = [*({**message, "time": offered} for message in before), {**arty(dialogue.offer), "time": offered}, {**user(dialogue.said), "time": now}]
        for at, message in enumerate(messages):
            read = [earlier["tool_name"] for earlier in messages[:at] if earlier["role"] == "tool"]
            if message.get("tool_calls"):
                turn_sources.keep_step(message["tool_calls"], read, messages[:at])
            elif message["role"] == "assistant":
                turn_sources.keep_reply(message["content"], read, messages[:at])
        return messages if with_the_steps else [message for message in messages if message["role"] != "tool" and not message.get("tool_calls")]

    def set_after(self, dialogue, *more_calls, with_the_steps=True, day=29):
        app_actions.STATE_FILE.unlink(missing_ok=True)
        hour, minute = map(int, dialogue.now.split(":"))
        now = datetime(2026, 12, day, hour, minute, tzinfo=ZONE).timestamp()
        self.at_the_moment(now)
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM schedules")
        step = dialogues.reminder(dialogue.text, dialogue.when)
        self.reply = self.chat(self.messages_of(dialogue, now, with_the_steps), step, *more_calls, "Done.")[0]
        with store.connect() as connection:
            rows = connection.execute("SELECT message, next_run, cron FROM schedules").fetchall()
        return [(row["message"], f"{datetime.fromtimestamp(row['next_run'], ZONE):%a %d %b %H:%M}", row["cron"]) for row in rows]

    def test_a_yes_sets_exactly_what_was_offered_once(self):
        for dialogue in dialogues.SET:
            with self.subTest(**dialogue._asdict()):
                self.assertEqual(self.set_after(dialogue), [(dialogue.text, dialogue.due, None)])

    def test_what_was_not_offered_is_not_set(self):
        for dialogue in dialogues.NOT_SET:
            with self.subTest(**dialogue._asdict()):
                self.assertEqual(self.set_after(dialogue), [])

    def test_an_offer_after_a_page_is_not_taken_from_an_app_that_shows_no_steps(self):
        for dialogue in (dialogue for dialogue in dialogues.NOT_SET if dialogue.before is dialogues.PAGE):
            with self.subTest(offer=dialogue.offer):
                self.assertEqual(self.set_after(dialogue, with_the_steps=False), [])

    def test_a_second_call_in_other_words_sets_nothing_more(self):
        for said, when in (("yes", "at 7"), ("yes, but at 8", "at 8")):
            again = dialogues.reminder("Wake up!", when)
            with self.subTest(said=said):
                self.assertEqual(len(self.set_after(dialogues.said_to_wake(said, when), again)), 1)

    def test_an_offered_twelve_answered_with_tonight_is_the_midnight_ahead(self):
        for offer, said, called, due in (
                ("Shall I wake you at 12?", "tonight", "tonight", f"{dialogues.TOMORROW} 00:00"), ("Shall I wake you at 12:30?", "yes, tonight", "tonight", f"{dialogues.TOMORROW} 00:30"),
                ("Shall I wake you at 12?", "tomorrow night", "tomorrow night", f"{dialogues.THURSDAY} 00:00"), ("Shall I wake you at midnight?", "tonight", "tonight", f"{dialogues.TOMORROW} 00:00"),
                ("Shall I wake you at 12?", "in the evening", "in the evening", f"{dialogues.TODAY} 18:00"), ("Shall I wake you at noon?", "tonight", "tonight", f"{dialogues.TODAY} 20:00"),
                ("Shall I wake you this afternoon at 12?", "tonight", "tonight", f"{dialogues.TODAY} 20:00")):
            with self.subTest(offer=offer, said=said):
                self.assertEqual(self.set_after(dialogues.said_to_wake(said, called, offer=offer)), [(dialogues.UP, due, None)])
        after_midnight = dialogues.said_to_wake("tonight", "tonight", offer="Shall I wake you at 12?", now="00:30")
        self.assertEqual(self.set_after(after_midnight), [(dialogues.UP, f"{dialogues.TOMORROW} 00:00", None)])

    def test_an_offered_hour_stays_only_where_it_fits_the_part_of_the_day(self):
        for offer, said, due in (("Shall I wake you tomorrow at 2?", "in the evening", f"{dialogues.TOMORROW} 18:00"), ("Shall I wake you tomorrow at 9?", "tomorrow afternoon", f"{dialogues.TOMORROW} 14:00"),
                                 ("Shall I wake you tomorrow at 5?", "in the morning", f"{dialogues.TOMORROW} 05:00"), ("Shall I wake you tomorrow at 7?", "in the evening", f"{dialogues.TOMORROW} 19:00"),
                                 ("Shall I wake you at 1?", "tonight", f"{dialogues.TOMORROW} 01:00")):
            with self.subTest(offer=offer, said=said):
                self.assertEqual(self.set_after(dialogues.said_to_wake(said, said, offer=offer)), [(dialogues.UP, due, None)])

    def test_an_offer_to_repeat_repeats(self):
        for offer, when, said in (("Shall I wake you every day at 6?", "every day at 6", "yes"), ("Soll ich dich jeden Tag um 6 wecken?", "jeden Tag um 6", "ja")):
            with self.subTest(offer=offer):
                self.assertEqual([cron for _, _, cron in self.set_after(dialogues.said_to_wake(said, when, offer=offer))], ["0 6 * * *"])

    def test_a_yes_after_midnight_never_means_another_week(self):
        for offered, when in (("next Monday at 9", "next Monday at 9"), ("next Monday at 9", "Monday at 9"), ("on Monday at 9", "next Monday at 9"),
                              ("on Monday at 9", "on Monday at 9"), ("tomorrow at 9", "tomorrow at 9"), ("tomorrow at 9", "next Monday at 9")):
            with self.subTest(offered=offered, when=when):
                late = dialogues.Dialogue(f"Shall I remind you {offered} to call the dentist?", "Call the dentist", when, minutes_since=15, now="00:05")
                made = self.set_after(late, day=28)
                if made:
                    self.assertEqual(made, [("Call the dentist", "Mon 28 Dec 09:00", None)])
                else:
                    self.assertIn("I need your OK", self.reply)
                if made or offered == when:
                    self.assertIn("2026-12-28 09:00" if not made else "Done.", self.reply)

    def test_a_time_that_passed_is_asked_for_again(self):
        late = dialogues.Dialogue("Shall I remind you at 14:00 to call Sam?", "Call Sam", "at 14:00", minutes_since=20, now="14:10")
        with self.assertLogs("brain", "WARNING") as logs:
            self.assertEqual(self.set_after(late), [])
        self.assertIn("didn't ask for that", " ".join(logs.output))


if __name__ == "__main__":
    unittest.main()
