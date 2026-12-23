import json
import os
import sys
import tempfile
import unittest
import unittest.mock
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import notify  # noqa: E402
import owner_watchers  # noqa: E402
import quiet_hours  # noqa: E402
import speed_log  # noqa: E402
import watcher_checks  # noqa: E402
from watcher_checks import Reading  # noqa: E402

T0 = 1_800_000_000.0
MINUTE = 60.0
SERVER_URL = "http://models.example:8090/api/tags"
CONFIG: dict = {}


def server_entry(**changes):
    return {"name": "Model server", "kind": "model_server", "target": SERVER_URL, **changes}


class WatcherBase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="arty-watchers-")
        for module, name in ((owner_watchers, "watchers.json"), (quiet_hours, "quiet.json")):
            patcher = unittest.mock.patch.object(module, "STATE_FILE", Path(folder) / name)
            patcher.start()
            self.addCleanup(patcher.stop)
        owner_watchers.check_times.clear()
        speed_log.clear()
        self.sent = []

    def send(self, title, message, **keywords):
        self.sent.append({"title": title, "message": message, **keywords})
        return "sent"

    def make(self, **changes):
        return owner_watchers.create(server_entry(**changes), CONFIG)

    def run_at(self, seconds, readings, config=CONFIG):
        feed = iter(readings)
        reader = lambda entry, settings: next(feed)  # noqa: E731
        readers = {kind: reader for kind in owner_watchers.KINDS}
        return owner_watchers.run_due(config, T0 + seconds * MINUTE, self.send, readers)

    def only(self):
        return owner_watchers.listing(CONFIG)["watchers"][0]


class OnlyChangesAreAnnounced(WatcherBase):
    def test_a_healthy_watcher_stays_silent(self):
        self.make()
        for minute in (0, 5, 10):
            self.run_at(minute, [Reading(True, "answering")])
        self.assertEqual(self.sent, [])
        self.assertEqual(self.only()["state"], "ok")

    def test_ok_to_failing_and_back_each_announce_once(self):
        self.make(interval_minutes=5)
        self.run_at(0, [Reading(True, "answering")])
        self.run_at(5, [Reading(False, "no answer")])
        self.run_at(10, [Reading(False, "no answer")])
        self.assertEqual([item["title"] for item in self.sent], ["Model server is failing"])
        self.run_at(40, [Reading(True, "answering")])
        self.run_at(45, [Reading(True, "answering")])
        self.assertEqual([item["title"] for item in self.sent], ["Model server is failing", "Model server is back to normal"])

    def test_a_first_check_that_fails_is_announced_once(self):
        self.make()
        self.run_at(0, [Reading(False, "no answer")])
        self.run_at(5, [Reading(False, "no answer")])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0]["message"], "no answer")

    def test_a_flapping_watcher_cannot_spam(self):
        self.make()
        flaps = [False, True, False, True, False, True]
        for index, healthy in enumerate(flaps):
            self.run_at(index * 5, [Reading(healthy, "x")])
        self.assertEqual(len(self.sent), 1)

    def test_a_recovery_inside_the_cool_down_is_told_when_it_ends(self):
        self.make()
        self.run_at(0, [Reading(False, "no answer")])
        self.run_at(5, [Reading(True, "answering")])
        self.assertEqual(len(self.sent), 1)
        self.run_at(25, [Reading(True, "answering")])
        self.assertEqual(len(self.sent), 1)
        self.run_at(31, [Reading(True, "answering")])
        self.assertEqual([item["title"] for item in self.sent], ["Model server is failing", "Model server is back to normal"])

    def test_a_check_that_could_not_be_made_changes_nothing_and_announces_nothing(self):
        self.make()
        self.run_at(0, [Reading(True, "answering")])
        self.run_at(5, [Reading(None, "couldn't check: that address isn't allowed")])
        self.assertEqual(self.sent, [])
        shown = self.only()
        self.assertEqual(shown["state"], "ok")
        self.assertIn("couldn't check", shown["detail"])

    def test_the_cool_down_can_be_shortened_but_not_below_its_floor(self):
        short = {"watchers": {"cooldown_minutes": 5}}
        floor = {"watchers": {"cooldown_minutes": 1}}
        self.assertEqual(owner_watchers.limits(short)["cooldown_minutes"], 5)
        self.assertEqual(owner_watchers.limits(floor)["cooldown_minutes"], owner_watchers.MIN_COOLDOWN_MINUTES)
        self.assertEqual(owner_watchers.limits({"watchers": {"cooldown_minutes": 10 ** 6}})["cooldown_minutes"],
                         owner_watchers.MAX_COOLDOWN_MINUTES)


class Urgency(WatcherBase):
    def test_an_ordinary_watcher_is_not_urgent(self):
        self.make()
        self.run_at(0, [Reading(False, "no answer")])
        self.assertEqual((self.sent[0]["urgent"], self.sent[0]["alert_kind"]), (False, None))

    def test_a_watcher_marked_urgent_raises_an_urgent_alert_when_it_fails_only(self):
        self.make(urgent=True)
        self.run_at(0, [Reading(False, "no answer")])
        self.run_at(31, [Reading(True, "answering")])
        self.assertEqual((self.sent[0]["urgent"], self.sent[0]["alert_kind"]), (True, "urgent_watcher"))
        self.assertEqual((self.sent[1]["urgent"], self.sent[1]["alert_kind"]), (False, None))

    def test_a_full_disk_is_always_urgent(self):
        owner_watchers.create({"name": "Disk", "kind": "disk_space"}, CONFIG)
        self.run_at(0, [Reading(False, "92 percent full")])
        self.assertEqual((self.sent[0]["urgent"], self.sent[0]["alert_kind"]), (True, "disk_full"))

    def test_an_urgent_watcher_gets_through_quiet_hours_and_others_are_held(self):
        quiet_hours.replace({"enabled": True, "timezone": "UTC", "windows": [
            {"days": list(quiet_hours.DAYS), "start": "00:00", "end": "23:59"}]})
        seen = []
        notify.listeners.append(lambda *args: seen.append(args[0]))
        self.addCleanup(notify.listeners.remove, notify.listeners[-1])
        with unittest.mock.patch.object(notify, "gate", quiet_hours.gate):
            owner_watchers.create(server_entry(name="Calm"), CONFIG)
            owner_watchers.create(server_entry(name="Loud", urgent=True), CONFIG)
            owner_watchers.run_due(CONFIG, T0, notify.send, {"model_server": lambda entry, settings: Reading(False, "down")})
        self.assertEqual(seen, ["Loud is failing"])
        self.assertEqual(quiet_hours.public()["held"], 1)


class LimitsAndIntervals(WatcherBase):
    def refused(self, raw, fragment, config=CONFIG):
        with self.assertRaises(owner_watchers.WatcherError) as caught:
            owner_watchers.create(raw, config)
        self.assertIn(fragment, str(caught.exception))

    def test_an_interval_under_the_minimum_is_refused(self):
        self.refused(server_entry(interval_minutes=1), "at least 5")
        self.refused({"name": "CI", "kind": "ci_run", "target": "someone/project", "interval_minutes": 5}, "at least 10")

    def test_the_default_interval_is_used_when_none_is_given(self):
        self.assertEqual(self.make()["interval_minutes"], owner_watchers.KINDS["model_server"].default_minutes)

    def test_an_interval_must_be_a_whole_number_of_minutes_and_not_huge(self):
        self.refused(server_entry(interval_minutes="5"), "whole number")
        self.refused(server_entry(interval_minutes=5.5), "whole number")
        self.refused(server_entry(interval_minutes=True), "whole number")
        self.refused(server_entry(interval_minutes=10 ** 6), "at most")

    def test_the_number_of_watchers_is_capped(self):
        config = {"watchers": {"max_watchers": 2, "max_checks_per_hour": 120}}
        owner_watchers.create(server_entry(name="a"), config)
        owner_watchers.create(server_entry(name="b"), config)
        self.refused(server_entry(name="c"), "at most 2", config)

    def test_the_cap_cannot_be_raised_past_the_hard_limit(self):
        self.assertEqual(owner_watchers.limits({"watchers": {"max_watchers": 500}})["max_watchers"],
                         owner_watchers.HARD_MAX_WATCHERS)
        self.assertEqual(owner_watchers.limits({"watchers": {"max_checks_per_hour": 10 ** 6}})["max_checks_per_hour"],
                         owner_watchers.HARD_MAX_CHECKS_PER_HOUR)
        self.assertEqual(owner_watchers.limits({"watchers": {"max_watchers": "many"}})["max_watchers"],
                         owner_watchers.DEFAULT_MAX_WATCHERS)

    def test_the_checks_per_hour_are_capped_when_adding(self):
        config = {"watchers": {"max_checks_per_hour": 12}}
        owner_watchers.create(server_entry(name="a", interval_minutes=5), config)
        self.refused(server_entry(name="b", interval_minutes=5), "checks an hour", config)
        owner_watchers.create(server_entry(name="c", interval_minutes=5, enabled=False), config)

    def test_a_longer_interval_makes_room_for_more_watchers(self):
        config = {"watchers": {"max_checks_per_hour": 12}}
        owner_watchers.create(server_entry(name="a", interval_minutes=30), config)
        owner_watchers.create(server_entry(name="b", interval_minutes=30), config)

    def test_the_checks_per_hour_are_capped_while_running(self):
        config = {"watchers": {"max_checks_per_hour": 2, "max_watchers": 5}}
        for name in "abcd":
            owner_watchers.create(server_entry(name=name, interval_minutes=30), CONFIG)
        made = self.run_at(0, [Reading(True, "ok")] * 4, config)
        self.assertEqual(made, 2)
        again = self.run_at(5, [Reading(True, "ok")] * 4, config)
        self.assertEqual(again, 0)
        later = self.run_at(61, [Reading(True, "ok")] * 4, config)
        self.assertEqual(later, 2)

    def test_a_watcher_is_not_checked_before_its_interval_is_up(self):
        self.make(interval_minutes=10)
        self.assertEqual(self.run_at(0, [Reading(True, "ok")]), 1)
        self.assertEqual(self.run_at(9, [Reading(True, "ok")]), 0)
        self.assertEqual(self.run_at(10, [Reading(True, "ok")]), 1)

    def test_a_paused_watcher_is_never_checked(self):
        self.make(enabled=False)
        self.assertEqual(self.run_at(0, [Reading(True, "ok")]), 0)
        self.assertFalse(owner_watchers.due(CONFIG, T0))

    def test_due_says_when_something_needs_checking(self):
        self.make()
        self.assertTrue(owner_watchers.due(CONFIG, T0))
        self.run_at(0, [Reading(True, "ok")])
        self.assertFalse(owner_watchers.due(CONFIG, T0 + MINUTE))


class CheckingWhatIsAsked(WatcherBase):
    def refused(self, raw, fragment):
        with self.assertRaises(owner_watchers.WatcherError) as caught:
            owner_watchers.create(raw, CONFIG)
        self.assertIn(fragment, str(caught.exception))

    def test_bad_entries_are_refused_with_a_reason(self):
        self.refused([], "object")
        self.refused(server_entry(kind="reboot_server"), "kind")
        self.refused(server_entry(name=""), "name")
        self.refused(server_entry(name="x" * 200), "name")
        self.refused(server_entry(target="ftp://models.example/"), "http")
        self.refused(server_entry(target="http://user:pass@models.example/"), "password")
        self.refused(server_entry(target="http://169.254.169.254/latest"), "address")
        self.refused(server_entry(target=""), "address")
        self.refused(server_entry(target="http://models.example/" + "a" * 600), "address")
        self.refused({"name": "CI", "kind": "ci_run", "target": "not a repo"}, "owner/name")
        for target in ("../x", "a/..", "./b", "a/.", "../..", "a/b/c"):
            self.refused({"name": "CI", "kind": "ci_run", "target": target}, "owner/name")
        for url in ("http://2852039166/", "http://0xa9fea9fe/", "http://169.254.169.254./", "http://metadata.google.internal./",
                    "http://[fe80::1]/"):
            self.refused(server_entry(target=url), "address")
        self.refused({"name": "CI", "kind": "ci_run", "target": "a/b", "workflow": "../x"}, "workflow")
        self.refused({"name": "Speed", "kind": "slow_speed", "threshold": "fast"}, "threshold")
        self.refused({"name": "GPU", "kind": "gpu_memory", "threshold": 400}, "threshold")
        self.refused(server_entry(urgent="yes"), "urgent")

    def test_a_target_is_not_taken_by_kinds_that_do_not_use_one(self):
        entry = owner_watchers.create({"name": "Jobs", "kind": "scheduled_jobs", "target": "http://x.example"}, CONFIG)
        self.assertEqual(entry["target"], "")

    def test_a_threshold_gets_its_default(self):
        entry = owner_watchers.create({"name": "GPU", "kind": "gpu_memory"}, CONFIG)
        self.assertEqual(entry["threshold"], owner_watchers.KINDS["gpu_memory"].default_threshold)

    def test_watchers_can_be_changed_paused_and_deleted(self):
        entry = self.make()
        changed = owner_watchers.update(entry["id"], {"name": "Renamed", "enabled": False, "interval_minutes": 20}, CONFIG)
        self.assertEqual((changed["name"], changed["enabled"], changed["interval_minutes"]), ("Renamed", False, 20))
        self.assertTrue(owner_watchers.delete(entry["id"]))
        self.assertFalse(owner_watchers.delete(entry["id"]))
        with self.assertRaises(owner_watchers.NoSuchWatcher):
            owner_watchers.update(entry["id"], {"name": "x"}, CONFIG)

    def test_changing_the_target_forgets_the_old_state(self):
        entry = self.make()
        self.run_at(0, [Reading(False, "no answer")])
        changed = owner_watchers.update(entry["id"], {"target": "http://other.example/health"}, CONFIG)
        self.assertEqual((changed["state"], changed["detail"]), ("unknown", ""))

    def test_the_kind_cannot_be_changed(self):
        entry = self.make()
        with self.assertRaises(owner_watchers.WatcherError):
            owner_watchers.update(entry["id"], {"kind": "disk_space"}, CONFIG)

    def test_state_survives_a_reload_and_a_save_never_loses_a_concurrent_edit(self):
        entry = self.make()

        def edit_while_checking(watcher, settings):
            owner_watchers.update(entry["id"], {"name": "Edited meanwhile"}, CONFIG)
            return Reading(False, "no answer")

        owner_watchers.run_due(CONFIG, T0, self.send, {"model_server": edit_while_checking})
        saved = self.only()
        self.assertEqual((saved["name"], saved["state"]), ("Edited meanwhile", "failing"))

    def test_a_check_that_crashes_counts_as_failing_and_the_others_still_run(self):
        self.make(name="Broken")
        self.make(name="Fine")

        def reader(watcher, settings):
            if watcher["name"] == "Broken":
                raise RuntimeError("boom")
            return Reading(True, "ok")

        owner_watchers.run_due(CONFIG, T0, self.send, {"model_server": reader})
        states = {item["name"]: item["state"] for item in owner_watchers.listing(CONFIG)["watchers"]}
        self.assertEqual(states, {"Broken": "failing", "Fine": "ok"})

    def test_an_unreadable_state_file_means_no_watchers_and_no_crash(self):
        owner_watchers.STATE_FILE.write_text("{nope")
        self.assertEqual(owner_watchers.listing(CONFIG)["watchers"], [])
        self.assertEqual(owner_watchers.run_due(CONFIG, T0, self.send, {}), 0)

    def test_the_listing_shows_the_kinds_and_limits(self):
        shown = owner_watchers.listing(CONFIG)
        self.assertEqual(set(shown["kinds"]), set(owner_watchers.KINDS))
        self.assertEqual(shown["limits"]["max_watchers"], owner_watchers.DEFAULT_MAX_WATCHERS)
        self.assertEqual(shown["kinds"]["model_server"]["min_minutes"], 5)


class TheReaders(WatcherBase):
    def answering(self, answer):
        calls = []

        def fake(url, headers=None):
            calls.append(url)
            if isinstance(answer, Exception):
                raise answer
            return answer

        return calls, unittest.mock.patch.object(watcher_checks.watch_address, "get", fake)

    def model(self, answer):
        _, patch = self.answering(answer)
        with patch:
            return watcher_checks.read_model_server({"target": SERVER_URL}, CONFIG)

    def test_a_model_server_is_ok_when_it_answers_and_only_its_status_class_is_shown(self):
        for status, shown in ((200, "2xx"), (302, "3xx"), (404, "4xx")):
            reading = self.model((status, b"secret-token-1234"))
            self.assertTrue(reading.ok, status)
            self.assertIn(shown, reading.detail)
            self.assertNotIn("secret", reading.detail)

    def test_a_model_server_is_failing_on_a_server_error_or_no_answer(self):
        self.assertFalse(self.model((503, b"")).ok)
        self.assertIn("5xx", self.model((503, b"")).detail)
        for error in (TimeoutError("slow"), ConnectionRefusedError("10.0.0.1:99 refused"), OSError("no route to 10.9.9.9")):
            reading = self.model(error)
            self.assertFalse(reading.ok, error)
            self.assertEqual(reading.detail, "no answer")

    def test_a_refused_address_is_couldnt_check_and_leaks_nothing(self):
        reading = self.model(watcher_checks.watch_address.Refused("that address isn't allowed"))
        self.assertIsNone(reading.ok)
        self.assertIn("couldn't check", reading.detail)

    def run_ci(self, runs, workflow="", target="someone/project"):
        calls, patch = self.answering((200, json.dumps({"workflow_runs": runs}).encode()))
        with patch:
            reading = watcher_checks.read_ci_run({"target": target, "workflow": workflow}, CONFIG)
        return reading, calls

    def test_ci_is_ok_after_a_good_run_and_failing_after_a_bad_one(self):
        good, calls = self.run_ci([{"conclusion": "success", "name": "tests"}])
        self.assertTrue(good.ok)
        self.assertEqual(calls, ["https://api.github.com/repos/someone/project/actions/runs?per_page=1&status=completed"])
        for conclusion in ("failure", "timed_out", "startup_failure"):
            bad, _ = self.run_ci([{"conclusion": conclusion, "name": "tests"}])
            self.assertFalse(bad.ok, conclusion)
            self.assertIn(conclusion.replace("_", " "), bad.detail)

    def test_ci_notice_never_carries_text_from_the_server(self):
        bad, _ = self.run_ci([{"conclusion": "failure", "name": "evil <b>name</b>", "html_url": "https://evil.example/x"}])
        self.assertNotIn("evil", bad.detail)
        odd, _ = self.run_ci([{"conclusion": "<script>", "name": "x"}])
        self.assertNotIn("script", odd.detail)
        self.assertTrue(odd.ok)

    def test_ci_with_no_finished_runs_or_a_cancelled_one_is_not_a_failure(self):
        self.assertTrue(self.run_ci([])[0].ok)
        self.assertTrue(self.run_ci([{"conclusion": "cancelled", "name": "tests"}])[0].ok)

    def test_ci_can_follow_one_workflow(self):
        reading, calls = self.run_ci([{"conclusion": "success"}], workflow="tests.yml")
        self.assertTrue(reading.ok)
        self.assertIn("workflows/tests.yml/runs", calls[0])

    def test_ci_that_cannot_be_read_is_couldnt_check_not_failing(self):
        for status in (403, 404, 429, 500):
            _, patch = self.answering((status, b""))
            with patch:
                reading = watcher_checks.read_ci_run({"target": "someone/project", "workflow": ""}, CONFIG)
            self.assertIsNone(reading.ok, status)
            self.assertIn("couldn't check", reading.detail)
        _, patch = self.answering((200, b"not json"))
        with patch:
            self.assertIsNone(watcher_checks.read_ci_run({"target": "someone/project", "workflow": ""}, CONFIG).ok)
        _, patch = self.answering(TimeoutError("slow"))
        with patch:
            self.assertIsNone(watcher_checks.read_ci_run({"target": "someone/project", "workflow": ""}, CONFIG).ok)

    def test_the_gpu_reader_only_asks_the_engine_for_what_is_loaded(self):
        asked = []

        def ps(path, body=None, timeout=30):
            asked.append((path, body))
            return {"models": [{"name": "m", "size_vram": 11 * 1024 ** 3}]}

        with unittest.mock.patch.object(watcher_checks.models, "_engine", ps):
            reading = watcher_checks.read_gpu_memory({"threshold": 90}, {"vram_budget_mb": 12000})
        self.assertEqual(asked, [("/api/ps", None)])
        self.assertFalse(reading.ok)

    def test_the_gpu_reader_is_ok_with_room_and_failing_when_the_engine_is_silent(self):
        with unittest.mock.patch.object(watcher_checks.models, "_engine", return_value={"models": []}):
            self.assertTrue(watcher_checks.read_gpu_memory({"threshold": 90}, {}).ok)
        with unittest.mock.patch.object(watcher_checks.models, "_engine", side_effect=urllib.error.URLError("down")):
            self.assertFalse(watcher_checks.read_gpu_memory({"threshold": 90}, {}).ok)

    def test_the_speed_reader_needs_a_few_recent_replies(self):
        speed_log.record(3.0, T0)
        self.assertTrue(watcher_checks.read_slow_speed({"threshold": 8}, {}, T0).ok)
        for value in (4.0, 5.0):
            speed_log.record(value, T0)
        slow = watcher_checks.read_slow_speed({"threshold": 8}, {}, T0)
        self.assertFalse(slow.ok)
        self.assertIn("4", slow.detail)

    def test_the_speed_reader_ignores_old_replies(self):
        for value in (3.0, 4.0, 5.0):
            speed_log.record(value, T0 - 3 * 3600)
        self.assertTrue(watcher_checks.read_slow_speed({"threshold": 8}, {}, T0).ok)

    def test_the_speed_reader_is_ok_when_fast_enough(self):
        for value in (20.0, 30.0, 25.0):
            speed_log.record(value, T0)
        self.assertTrue(watcher_checks.read_slow_speed({"threshold": 8}, {}, T0).ok)

    def test_the_queue_reader_compares_the_backlog_with_its_limit(self):
        with unittest.mock.patch.object(watcher_checks.later_queue, "waiting_count", return_value=7), \
                unittest.mock.patch.object(watcher_checks.gpu_wait, "ahead_now", return_value=0):
            self.assertFalse(watcher_checks.read_queue_backlog({"threshold": 5}, {}).ok)
            self.assertTrue(watcher_checks.read_queue_backlog({"threshold": 8}, {}).ok)

    def test_the_disk_reader_compares_use_with_its_limit(self):
        usage = unittest.mock.Mock(total=100, used=95, free=5)
        with unittest.mock.patch.object(watcher_checks.shutil, "disk_usage", return_value=usage):
            self.assertFalse(watcher_checks.read_disk_space({"threshold": 90}, {}).ok)
            self.assertTrue(watcher_checks.read_disk_space({"threshold": 96}, {}).ok)
        with unittest.mock.patch.object(watcher_checks.shutil, "disk_usage", side_effect=OSError("gone")):
            self.assertFalse(watcher_checks.read_disk_space({"threshold": 90}, {}).ok)

    def test_the_job_reader_names_failing_jobs(self):
        rows = [({"id": 3, "title": "Wiki page"}, {"kind": "watch_page", "state": {"failures": 2, "last_error": "no answer"}}),
                ({"id": 4, "title": "Briefing"}, {"kind": "briefing", "state": {}})]
        with unittest.mock.patch.object(watcher_checks.jobs, "job_rows", return_value=rows), \
                unittest.mock.patch.object(watcher_checks.jobs, "status_of",
                                           side_effect=lambda row, job: "failing (no answer)" if job["state"] else "active"):
            reading = watcher_checks.read_scheduled_jobs({}, {})
        self.assertFalse(reading.ok)
        self.assertIn("Wiki page", reading.detail)
        self.assertNotIn("Briefing", reading.detail)

    def test_the_job_reader_is_ok_when_nothing_fails(self):
        with unittest.mock.patch.object(watcher_checks.jobs, "job_rows", return_value=[]):
            self.assertTrue(watcher_checks.read_scheduled_jobs({}, {}).ok)

    def test_every_kind_has_a_reader(self):
        self.assertEqual(set(watcher_checks.READERS), set(owner_watchers.KINDS))


class RecordingSpeed(unittest.TestCase):
    def test_a_turn_report_with_a_speed_is_recorded(self):
        import auto_choice
        speed_log.clear()
        auto_choice.turn_report({}, {"eval_count": 100, "eval_duration": 5_000_000_000}, [])
        self.assertEqual(len(speed_log.samples), 1)
        self.assertAlmostEqual(speed_log.samples[0][1], 20.0)


class TheStateFileIsPlainJson(WatcherBase):
    def test_what_is_saved_is_readable_json_with_no_secrets_in_it(self):
        self.make()
        saved = json.loads(owner_watchers.STATE_FILE.read_text())
        self.assertEqual(saved["watchers"][0]["kind"], "model_server")
        self.assertIn("next_id", saved)


if __name__ == "__main__":
    unittest.main()
