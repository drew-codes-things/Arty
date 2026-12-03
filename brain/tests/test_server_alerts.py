import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-server-alerts-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("SERVER_ALERTS_STATE", "server-alerts.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import alerts  # noqa: E402
import notify  # noqa: E402
import server_alerts  # noqa: E402
import store  # noqa: E402

DOWN = {"monitor": {"name": "Plex"}, "heartbeat": {"status": 0, "msg": "timeout"}}


class Sent:
    def __init__(self):
        self.items = []

    def __call__(self, title, message, *rest, **options):
        self.items.append((title, options.get("category")))
        return "sent"


class WithAFreshSetting(unittest.TestCase):
    def setUp(self):
        store.init()
        self.state = Path(tempfile.mkdtemp(prefix="arty-server-alerts-state-")) / "server-alerts.json"
        for patcher in (unittest.mock.patch.object(server_alerts, "STATE_FILE", self.state),
                        unittest.mock.patch.object(server_alerts.connections, "load_config", return_value={})):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.sent = Sent()
        self.addCleanup(server_alerts._kept_in_memory.clear)

    def record(self, body=DOWN):
        before = store.latest_announcement_id()
        with unittest.mock.patch.object(notify, "send", self.sent), \
                unittest.mock.patch.object(alerts.threading, "Thread") as thread:
            alerts.record_alert(body)
        return [item["title"] for item in store.list_announcements(before)], thread.call_count


class ServerAlertsAreHeldUntilAskedFor(WithAFreshSetting):
    def test_by_default_alerts_are_kept_and_nothing_is_sent(self):
        self.assertEqual(server_alerts.mode(), server_alerts.HELD)
        self.assertEqual(self.record(), ([], 0))
        self.assertEqual(server_alerts.send_if_wanted("SSH login", "from 10.0.0.9", urgent=True, send=self.sent),
                         "held: server alerts are kept until asked for")
        self.assertEqual(self.sent.items, [])
        held = server_alerts.held_alerts(server_alerts._load())
        self.assertEqual([(item["title"], item["urgent"]) for item in held], [("Plex is down", True), ("SSH login", True)])

    def test_asking_shows_the_new_ones_once(self):
        self.record()
        server_alerts.send_if_wanted("SSH login", "from 10.0.0.9", send=self.sent)
        for said in ("any server problems?", "server alerts", "show me the server alerts from last night",
                     "Any homelab issues today?"):
            with self.subTest(said=said):
                self.assertIsNotNone(server_alerts.ASKED_FOR_HELD.match(said))
        reply = server_alerts.switch_reply("any server problems?")
        self.assertIn("2 new", reply)
        self.assertLess(reply.index("Plex is down (urgent): timeout"), reply.index("SSH login"))
        self.assertTrue(server_alerts.switch_reply("any server problems?").startswith("No new server alerts"))

    def test_a_long_night_is_listed_in_parts_urgent_first(self):
        for number in range(15):
            server_alerts.hold(f"alert {number}", urgent=number == 1, now=1_000_000 + number)
        reply = server_alerts.switch_reply("any server problems?")
        self.assertIn("15 new", reply)
        self.assertTrue(reply.splitlines()[1].endswith("alert 1 (urgent)"))
        self.assertEqual(reply.count("\n- "), server_alerts.MOST_SHOWN)
        self.assertIn('5 more are held; say "show more server alerts"', reply)
        rest = server_alerts.switch_reply("show more server alerts")
        self.assertIn("5 new", rest)
        self.assertIn("alert 0", rest)
        self.assertNotIn("more are held", rest)
        self.assertTrue(server_alerts.switch_reply("any server problems?").startswith("No new server alerts"))

    def test_alerts_delivered_live_are_remembered_too(self):
        server_alerts.switch_reply("turn server alerts on")
        self.record()
        reply = server_alerts.switch_reply("any server problems?")
        self.assertIn("The last one:", reply)
        self.assertIn("Plex is down", reply)

    def test_an_unreadable_file_is_left_alone(self):
        server_alerts.STATE_FILE.write_text("{not json")
        self.assertIn("couldn't save", server_alerts.switch_reply("turn server alerts on"))
        server_alerts.hold("Plex is down")
        self.assertEqual(server_alerts.STATE_FILE.read_text(), "{not json")

    def test_an_unseen_urgent_alert_outlives_a_flood_of_others(self):
        server_alerts.hold("Plex is down", urgent=True, now=1_000_000)
        for number in range(server_alerts.MOST_HELD + 20):
            server_alerts.hold(f"disk flap {number}", now=1_000_001 + number)
        held = server_alerts.held_alerts(json.loads(self.state.read_text()))
        self.assertEqual(len(held), server_alerts.MOST_HELD)
        self.assertEqual(held[0]["title"], "Plex is down")
        self.assertTrue(server_alerts.switch_reply("any server problems?").splitlines()[1].endswith("Plex is down (urgent)"))

    def test_shown_alerts_go_before_unseen_ones(self):
        server_alerts.hold("unseen", now=1_000_000)
        server_alerts.hold("already seen", urgent=True, now=1_000_001, shown=True)
        with unittest.mock.patch.object(server_alerts, "MOST_HELD", 2):
            server_alerts.hold("unseen too", now=1_000_002)
        titles = [item["title"] for item in server_alerts.held_alerts(json.loads(self.state.read_text()))]
        self.assertEqual(titles, ["unseen", "unseen too"])

    def test_while_the_file_is_unreadable_alerts_are_kept_in_memory_and_it_says_so(self):
        self.state.write_text("{not json")
        server_alerts.hold("Plex is down", urgent=True)
        reply = server_alerts.switch_reply("any server problems?")
        self.assertIn("Plex is down (urgent)", reply)
        self.assertIn("can't be read", reply)
        self.assertNotIn(server_alerts.NOTHING_HELD, reply)
        self.assertEqual(self.state.read_text(), "{not json")
        self.state.write_text("{}")
        server_alerts.hold("Plex is up")
        titles = [item["title"] for item in server_alerts.held_alerts(json.loads(self.state.read_text()))]
        self.assertEqual(titles, ["Plex is down", "Plex is up"])

    def test_with_nothing_held_it_says_so(self):
        self.assertEqual(server_alerts.switch_reply("server alerts"), server_alerts.NOTHING_HELD)

    def test_the_store_is_bounded(self):
        with unittest.mock.patch.object(server_alerts, "MOST_HELD", 3):
            for number in range(5):
                server_alerts.hold(f"alert {number}")
        self.assertEqual([item["title"] for item in server_alerts.held_alerts(server_alerts._load())],
                         ["alert 2", "alert 3", "alert 4"])

    def test_a_bad_time_in_the_file_does_not_break_anything(self):
        server_alerts._save({"held": [{"time": "yesterday", "title": "Plex is down"}, "junk"], "asked": "yesterday"})
        server_alerts.hold("SSH login")
        self.assertIn("unknown time Plex is down", server_alerts.switch_reply("any server problems?"))

    def test_turned_on_in_chat_they_come_through(self):
        self.record()
        reply = server_alerts.switch_reply("turn server alerts on")
        self.assertTrue(reply.startswith(server_alerts.TURNED_ON))
        self.assertIn("1 came in while they were off", reply)
        self.assertEqual(self.record(), (["Plex is down"], 1))
        self.assertEqual(server_alerts.send_if_wanted("SSH login", "from 10.0.0.9", send=self.sent), "sent")
        self.assertEqual(self.sent.items, [("SSH login", notify.SERVER)])

    def test_turned_on_in_brain_json_they_come_through(self):
        with unittest.mock.patch.object(server_alerts.connections, "load_config", return_value={"server_alerts": "on"}):
            self.assertEqual(self.record(), (["Plex is down"], 1))

    def test_turned_off_again_they_are_held(self):
        server_alerts.switch_reply("turn server alerts on")
        self.assertEqual(server_alerts.switch_reply("stop sending me server alerts"), server_alerts.TURNED_OFF)
        self.assertEqual(self.record(), ([], 0))

    def test_brain_json_wins_over_a_chat_choice_and_says_so(self):
        server_alerts.switch_reply("turn server alerts off")
        with self.assertLogs("brain", "WARNING"):
            self.assertTrue(server_alerts.wanted({"server_alerts": "on"}))
        reply = server_alerts.switch_reply("turn server alerts off", {"server_alerts": "on"})
        self.assertIn("brain.json", reply)
        self.assertTrue(server_alerts.wanted({"server_alerts": "on"}))

    def test_switch_phrases(self):
        for said, reply in (("turn on server alerts", server_alerts.TURNED_ON),
                            ("can you turn the homelab alerts back on", server_alerts.TURNED_ON),
                            ("send me server alerts", server_alerts.TURNED_ON),
                            ("Hey Arty, turn server alerts on please.", server_alerts.TURNED_ON),
                            ("turn server alerts off", server_alerts.TURNED_OFF),
                            ("mute server alerts", server_alerts.TURNED_OFF),
                            ("don't send me server alerts", server_alerts.TURNED_OFF),
                            ("never turn server alerts on", server_alerts.TURNED_OFF)):
            with self.subTest(said=said):
                self.assertTrue(server_alerts.switch_reply(said).startswith(reply))

    def test_questions_quotes_and_asides_never_switch(self):
        for said in ("should I turn server alerts on?", "what does 'turn server alerts on' do?",
                     "how do I turn server alerts off?", "please don't turn the server alerts off",
                     "why did you stop sending me homelab notifications?",
                     'Say "turn server alerts on" to get them. what does this mean',
                     "I told my brother to turn server alerts on at his place", "is the server down?",
                     "turn the lights on"):
            with self.subTest(said=said):
                reply = server_alerts.switch_reply(said)
                self.assertNotIn(reply, (server_alerts.TURNED_OFF,))
                self.assertFalse(str(reply).startswith(server_alerts.TURNED_ON))
                self.assertNotIn("mode", server_alerts._load())

    def test_an_unwritable_folder_fails_softly(self):
        with unittest.mock.patch.object(server_alerts, "_save", side_effect=PermissionError("read-only")):
            self.assertIn("couldn't save", server_alerts.switch_reply("turn server alerts on"))
            server_alerts.hold("Plex is down")

    def test_other_categories_are_untouched(self):
        with unittest.mock.patch.object(notify, "listeners", [lambda *args: None]):
            self.assertTrue(notify.send("Reminder", "bins", category=notify.REMINDERS).startswith("sent"))


if __name__ == "__main__":
    unittest.main()
