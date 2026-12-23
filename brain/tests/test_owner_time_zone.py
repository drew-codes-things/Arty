import socket
import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import briefing  # noqa: E402
import connections  # noqa: E402
import date_gap  # noqa: E402
import job_fakes  # noqa: E402
import jobs  # noqa: E402
import native_calls  # noqa: E402
import personal  # noqa: E402
import reminder_words  # noqa: E402
import reply_wait  # noqa: E402
import schedules  # noqa: E402
import scheduler  # noqa: E402
import store  # noqa: E402
import timing  # noqa: E402
import weather  # noqa: E402

LONDON, NEW_YORK, SYDNEY = "Europe/London", "America/New_York", "Australia/Sydney"
MACHINES = ("UTC", LONDON, NEW_YORK, SYDNEY)
WEDNESDAY_MORNING = datetime(2026, 12, 16, 10, 0)
THURSDAY_ONE_AM = datetime(2026, 12, 17, 1, 0)
THURSDAY_MORNING = datetime(2026, 12, 17, 9, 0)
BEFORE_CLOCKS_GO_BACK = datetime(2026, 10, 24, 20, 0)
BEFORE_CLOCKS_GO_FORWARD = datetime(2027, 3, 27, 20, 0)
THURSDAY_BRIEFING = datetime(2026, 12, 17, 7, 0)
CONNECTS = ("connect", "connect_ex", "sendto")


def instant(moment: datetime, zone: str) -> float:
    return moment.replace(tzinfo=ZoneInfo(zone)).timestamp()


class WithoutTheNetwork(unittest.TestCase):
    def setUp(self):
        tried = []

        def refused(*asked, **_):
            tried.append(asked[-1])
            raise OSError("these tests never use the network")

        for name in CONNECTS:
            self.enterContext(mock.patch.object(socket.socket, name, refused))
        self.enterContext(mock.patch.object(socket, "getaddrinfo", refused))
        self.addCleanup(lambda: self.assertEqual(tried, [], "a test tried to use the network"))


class TheNetworkGuard(unittest.TestCase):
    def test_a_test_that_connects_fails_even_when_the_error_is_swallowed(self):
        def asks_for_the_weather(_):
            weather.forecast()

        def connects(_):
            with socket.socket() as plain:
                plain.connect_ex(("127.0.0.1", 9))

        for attempt in (asks_for_the_weather, connects):
            with self.subTest(attempt=attempt.__name__):
                result = unittest.TestResult()
                type("Connecting", (WithoutTheNetwork,), {"runTest": attempt})().run(result)
                self.assertEqual(len(result.failures), 1)

    def test_every_other_test_here_is_guarded(self):
        cases = [case for case in globals().values() if isinstance(case, type) and issubclass(case, unittest.TestCase)]
        self.assertEqual([case.__name__ for case in cases if not issubclass(case, WithoutTheNetwork)], ["TheNetworkGuard"])


class OnAnyMachine(WithoutTheNetwork):
    def setUp(self):
        super().setUp()
        store.init()
        self.addCleanup(time.tzset)

    def machine_in(self, zone: str) -> None:
        self.enterContext(mock.patch.dict("os.environ", {"TZ": zone}))
        time.tzset()

    def owner_in(self, zone: str, moment: datetime) -> None:
        now = instant(moment, zone)

        class FrozenClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls.fromtimestamp(now, tz)

        for module in (schedules, timing):
            self.enterContext(mock.patch.object(module, "datetime", FrozenClock))
        self.enterContext(mock.patch.object(connections, "load_config", return_value={"time_zone": zone}))


@unittest.skipUnless(hasattr(time, "tzset"), "this computer can't change its time zone")
class TheOwnersZoneDecides(OnAnyMachine):
    def made(self, when: str) -> tuple[str, str]:
        created, said = schedules.create_schedule({"reminder_text": "Call mum.", "when": when})
        self.assertIsNotNone(created, said)
        owners = ZoneInfo(connections.load_config()["time_zone"])
        return f"{datetime.fromtimestamp(created['next_run'], owners):%a %d %b %H:%M}", said

    def test_a_reminder_comes_at_the_owners_time_whatever_zone_the_machine_is_in(self):
        for machine in MACHINES:
            self.machine_in(machine)
            for owner in (LONDON, NEW_YORK, SYDNEY):
                self.owner_in(owner, WEDNESDAY_MORNING)
                for when, expected, away in (("at 5pm", "Wed 16 Dec 17:00", "in about 7 hours"), ("at 8", "Thu 17 Dec 08:00", "in about 22 hours"),
                                             ("tomorrow at half past nine", "Thu 17 Dec 09:30", "in about 24 hours"),
                                             ("in 20 minutes", "Wed 16 Dec 10:20", "in 20 minutes"),
                                             ("every day at 9pm", "Wed 16 Dec 21:00", "in about 11 hours")):
                    with self.subTest(machine=machine, owner=owner, when=when):
                        shown, said = self.made(when)
                        self.assertEqual(shown, expected)
                        self.assertIn(f"First run {away}, at {expected[-5:]} on", said)

    def test_hours_from_now_are_real_hours_when_only_the_owners_clocks_change(self):
        for machine in MACHINES:
            with self.subTest(machine=machine):
                self.machine_in(machine)
                self.owner_in(LONDON, BEFORE_CLOCKS_GO_BACK)
                shown, said = self.made("in 8 hours")
                self.assertEqual(shown, "Sun 25 Oct 03:00")
                self.assertIn("First run in about 8 hours, ", said)

    def test_the_day_asked_for_is_the_owners_day(self):
        for machine in MACHINES:
            with self.subTest(machine=machine):
                self.machine_in(machine)
                self.owner_in(SYDNEY, THURSDAY_MORNING)
                sent = instant(THURSDAY_MORNING, SYDNEY)
                said = date_gap.timed_messages([{"role": "user", "content": "Remind me at 9pm tomorrow to call mum", "time": sent}], sent)
                with date_gap.for_turn(said):
                    self.assertEqual(self.made("at 9pm")[0], "Fri 18 Dec 21:00")

    def test_a_time_is_unclear_by_the_owners_clock(self):
        for machine in MACHINES:
            with self.subTest(machine=machine):
                self.machine_in(machine)
                self.owner_in(LONDON, WEDNESDAY_MORNING.replace(hour=12))
                self.assertIn("Do you mean 8 in the morning", schedules.set_reminder(("Call mum.", "Wednesday at 8")))
                self.owner_in(LONDON, THURSDAY_ONE_AM)
                self.assertIn("Reminder set: ", schedules.set_reminder(("Call mum.", "Wednesday at 8")))

    def test_a_corrected_time_is_the_owners_and_is_tried_afresh(self):
        corrections, _ = reminder_words.corrections_to_an_earlier_one("No, make it 6.")
        for machine in MACHINES:
            for owner in (LONDON, NEW_YORK, SYDNEY):
                with self.subTest(machine=machine, owner=owner):
                    self.machine_in(machine)
                    self.owner_in(owner, WEDNESDAY_MORNING)
                    created, _ = schedules.create_schedule({"reminder_text": "Call mum.", "when": "at 5pm"})
                    store.update_schedule(created["id"], attempts=3)
                    schedules.changed_reminder(store.get_schedule(created["id"]), corrections, "at 5pm")
                    row = store.get_schedule(created["id"])
                    self.assertEqual((row["next_run"], row["attempts"]), (instant(datetime(2026, 12, 16, 18, 0), owner), 0))

    def test_a_repeat_stays_on_the_owners_clock(self):
        for machine in MACHINES:
            with self.subTest(machine=machine):
                self.machine_in(machine)
                self.owner_in(LONDON, BEFORE_CLOCKS_GO_BACK)
                created, _ = schedules.create_schedule({"reminder_text": "Take the pills.", "when": "every day at 9pm"})
                with mock.patch.object(reply_wait, "deliver_after_the_reply"):
                    scheduler.run_schedule(created, datetime.fromtimestamp(created["next_run"] + 5))
                self.assertEqual(store.get_schedule(created["id"])["next_run"], instant(datetime(2026, 10, 25, 21, 0), LONDON))

    def test_the_list_and_the_briefing_show_the_owners_time(self):
        for machine in MACHINES:
            with self.subTest(machine=machine):
                self.machine_in(machine)
                self.owner_in(SYDNEY, WEDNESDAY_MORNING)
                self.made("today at 11pm")
                config = connections.load_config()
                self.assertIn("next Wed 16 Dec 23:00", native_calls.native_tool_result("list_scheduled", {}, config, False, None)[0])
                with mock.patch.object(briefing.calendar_feed, "event_list", return_value={"events": [], "problems": []}), \
                        mock.patch.object(weather, "answer", return_value="Dry."), \
                        mock.patch.object(briefing, "deadlines", return_value=[]):
                    text = briefing.build("morning", lambda *_: "", lambda _: "", now=instant(WEDNESDAY_MORNING, SYDNEY),
                                          zone=ZoneInfo(SYDNEY))
                self.assertIn("- 23:00: Call mum.", text)

    def test_the_model_sets_a_reminder_in_the_zone_of_the_turn(self):
        self.machine_in("UTC")
        self.owner_in(LONDON, WEDNESDAY_MORNING)
        native_calls.native_tool_result("schedule_task", {"reminder_text": "Call the turn's owner.", "when": "at 11pm"}, {"time_zone": SYDNEY}, False, None)
        row = next(row for row in store.list_schedules() if row["message"] == "Call the turn's owner.")
        self.assertEqual(f"{datetime.fromtimestamp(row['next_run'], ZoneInfo(SYDNEY)):%H:%M}", "23:00")


@unittest.skipUnless(hasattr(time, "tzset"), "this computer can't change its time zone")
class RepeatsCountRealTime(OnAnyMachine):
    def gaps(self, when: str, count: int) -> tuple[float, set[float]]:
        created, said = schedules.create_schedule({"reminder_text": "Stand up.", "when": when})
        self.assertIsNotNone(created, said)
        moments = [created["next_run"]]
        with mock.patch.object(reply_wait, "deliver_after_the_reply"):
            for _ in range(count):
                scheduler.run_schedule(store.get_schedule(created["id"]), datetime.fromtimestamp(moments[-1] + 5))
                moments.append(store.get_schedule(created["id"])["next_run"])
        return moments[0], {(later - earlier) / 60 for earlier, later in zip(moments, moments[1:])}

    def test_a_repeat_every_so_often_never_pauses_or_hurries_when_the_clocks_change(self):
        for machine in MACHINES:
            self.machine_in(machine)
            for evening in (BEFORE_CLOCKS_GO_BACK, BEFORE_CLOCKS_GO_FORWARD):
                self.owner_in(LONDON, evening)
                for when, minutes in (("every 30 minutes", 30), ("every 45 minutes", 45), ("every hour", 60), ("every 2 hours", 120),
                                      ("every 5 hours", 300)):
                    with self.subTest(machine=machine, evening=evening, when=when):
                        self.assertEqual(self.gaps(when, 12 * 60 // minutes)[1], {minutes})

    def test_the_first_time_counts_real_time_too(self):
        for machine in MACHINES:
            self.machine_in(machine)
            self.owner_in(LONDON, datetime(2026, 10, 25, 1, 45))
            for when, minutes in (("every 30 minutes", 15), ("every 45 minutes", 45), ("every hour", 15)):
                with self.subTest(machine=machine, when=when):
                    self.assertEqual(self.gaps(when, 1)[0] - instant(datetime(2026, 10, 25, 1, 45), LONDON), minutes * 60)

    def test_a_repeat_missed_for_a_while_goes_on_in_step(self):
        self.assertEqual(timing.following_moment("*/30 * * * *", 0, 5 * 3600 + 60, None), 5.5 * 3600)
        self.assertEqual(timing.following_moment("*/30 * * * *", 1800, 0, None), 3600)


@unittest.skipUnless(hasattr(time, "tzset"), "this computer can't change its time zone")
class EveryPartOfTheBriefing(OnAnyMachine):
    def setUp(self):
        super().setUp()
        personal.init()
        self.asked_for = []
        self.enterContext(mock.patch.object(weather, "get_json", self.forecast))
        self.enterContext(mock.patch.object(briefing.calendar_feed, "_google_urls", return_value=""))

    def forecast(self, url: str) -> dict:
        self.asked_for.append(url)
        return {"daily": {"time": ["2026-12-17", "2026-12-18"], "weather_code": [0, 63], "temperature_2m_min": [1, 2], "temperature_2m_max": [6, 7],
                          "precipitation_probability_max": [0, 80], "wind_speed_10m_max": [5, 6]}}

    def fill(self, owner: str) -> None:
        with store.connect() as connection:
            for table in ("schedules", "events", "deadlines", "tasks"):
                connection.execute(f"DELETE FROM {table}")
        for title, at in (("Wednesday late", datetime(2026, 12, 16, 23, 30)), ("Thursday early", datetime(2026, 12, 17, 0, 30)),
                          ("Thursday late", datetime(2026, 12, 17, 23, 30)), ("Friday early", datetime(2026, 12, 18, 0, 30))):
            moment = instant(at, owner)
            store.add_event(title, moment, moment + 600, False, None)
            store.create_schedule(title, "", None, "once", moment, title)
            with store.connect() as connection:
                connection.execute("INSERT INTO deadlines (title, due, created) VALUES (?, ?, ?)", (title, moment, 0))
            task = store.create_task(title, "", "chat")
            with store.connect() as connection:
                connection.execute("UPDATE tasks SET status = 'done', updated = ? WHERE id = ?", (moment, task["id"]))
        midnight = datetime(2026, 12, 17)
        store.add_event("Thursday all day", midnight.timestamp(), (midnight + timedelta(days=1)).timestamp(), True, None)

    def briefed(self, kind: str, owner: str, moment: datetime) -> dict[str, str]:
        now = instant(moment, owner)
        with mock.patch.object(briefing.calendar_feed, "time", SimpleNamespace(time=lambda: now)):
            return dict(briefing.compose(kind, lambda *_: "", lambda _: "", now=now, zone=ZoneInfo(owner)))

    def test_the_morning_is_the_owners_day_in_every_part(self):
        for machine in MACHINES:
            for owner in (LONDON, NEW_YORK, SYDNEY):
                with self.subTest(machine=machine, owner=owner):
                    self.machine_in(machine)
                    self.fill(owner)
                    parts = self.briefed("morning", owner, THURSDAY_BRIEFING)
                    self.assertEqual(sorted(parts["calendar"].splitlines()),
                                     ["- 00:30: Thursday early", "- 23:30: Thursday late", "- All day: Thursday all day", "Calendar:"])
                    self.assertEqual(parts["reminders"], "Reminders:\n- 00:30: Thursday early\n- 23:30: Thursday late")
                    self.assertIn("- Thursday early: Thu 17 Dec 00:30 (overdue)\n- Thursday late: Thu 17 Dec 23:30 (due today)\n"
                                  "- Friday early: Fri 18 Dec 00:30 (due tomorrow)", parts["deadlines"])
                    self.assertIn("Today in London: clear, 1 to 6", parts["summary"])
                    self.assertIn(f"timezone={owner.replace('/', '%2F')}", self.asked_for[-1])

    def test_the_evening_is_the_owners_tomorrow_in_every_part(self):
        for machine in MACHINES:
            for owner in (LONDON, NEW_YORK, SYDNEY):
                with self.subTest(machine=machine, owner=owner):
                    self.machine_in(machine)
                    self.fill(owner)
                    parts = self.briefed("evening", owner, THURSDAY_BRIEFING.replace(hour=21))
                    self.assertEqual(parts["calendar"], "Calendar:\n- 00:30: Friday early")
                    self.assertEqual(parts["reminders"], "Reminders:\n- 00:30: Friday early")
                    self.assertIn("Tomorrow (Friday) in London: rain", parts["summary"])
                    self.assertEqual(sorted(parts["done"].splitlines()), ["- Friday early", "- Thursday early", "- Thursday late", "Done today:"])

    def test_whoever_builds_the_briefing_gives_it_the_owners_zone(self):
        config = {"time_zone": SYDNEY, "jobs": {}, "model": "qwen3:14b"}
        given = []

        def composed(*arguments, zone=None, **_):
            given.append(zone or arguments[-1])
            return [("greeting", "Good morning.")]

        with mock.patch.object(connections, "load_config", return_value=config), mock.patch.object(connections.hub, "routes", {"a": "b"}), \
                mock.patch.object(scheduler, "archive_turn"), mock.patch.object(briefing, "compose", composed):
            self.assertTrue(scheduler.build_and_send_briefing("Morning", "morning", job_fakes.Sent()))
            services = scheduler.job_services(job_fakes.Sent())
            run = SimpleNamespace(services=services, spec={}, call=None, now=THURSDAY_BRIEFING, title="Morning")
            jobs.run_briefing(run)
        self.assertEqual((given, services.zone), ([ZoneInfo(SYDNEY)] * 2, ZoneInfo(SYDNEY)))


if __name__ == "__main__":
    unittest.main()
