import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import notify  # noqa: E402
import quiet_hours  # noqa: E402

ALL_DAYS = list(quiet_hours.DAYS)
OVERNIGHT = {"days": ALL_DAYS, "start": "22:00", "end": "07:00"}
LONDON = "Europe/London"


def settings(windows=None, zone=LONDON, enabled=True):
    return {"enabled": enabled, "timezone": zone, "windows": [OVERNIGHT] if windows is None else windows}


def utc(year, month, day, hour, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=timezone.utc)


class QuietHoursBase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="arty-quiet-")
        patcher = unittest.mock.patch.object(quiet_hours, "STATE_FILE", Path(folder) / "quiet.json")
        patcher.start()
        self.addCleanup(patcher.stop)


class WhenItIsQuiet(unittest.TestCase):
    def test_an_overnight_range_covers_both_sides_of_midnight(self):
        config = settings()
        self.assertTrue(quiet_hours.is_quiet(config, utc(2026, 12, 18, 22, 0)))
        self.assertTrue(quiet_hours.is_quiet(config, utc(2026, 12, 18, 23, 59)))
        self.assertTrue(quiet_hours.is_quiet(config, utc(2026, 12, 19, 0, 0)))
        self.assertTrue(quiet_hours.is_quiet(config, utc(2026, 12, 19, 6, 59)))
        self.assertFalse(quiet_hours.is_quiet(config, utc(2026, 12, 19, 7, 0)))
        self.assertFalse(quiet_hours.is_quiet(config, utc(2026, 12, 18, 21, 59)))

    def test_an_overnight_range_belongs_to_the_day_it_starts_on(self):
        friday_night = settings([{"days": ["fri"], "start": "22:00", "end": "07:00"}])
        self.assertTrue(quiet_hours.is_quiet(friday_night, utc(2026, 12, 18, 23, 0)))
        self.assertTrue(quiet_hours.is_quiet(friday_night, utc(2026, 12, 19, 3, 0)))
        self.assertFalse(quiet_hours.is_quiet(friday_night, utc(2026, 12, 19, 23, 0)))
        self.assertFalse(quiet_hours.is_quiet(friday_night, utc(2026, 12, 18, 3, 0)))

    def test_a_same_day_range_only_covers_its_days(self):
        lunch = settings([{"days": ["mon", "tue"], "start": "12:00", "end": "13:30"}])
        self.assertTrue(quiet_hours.is_quiet(lunch, utc(2026, 12, 14, 13, 0)))
        self.assertFalse(quiet_hours.is_quiet(lunch, utc(2026, 12, 14, 13, 30)))
        self.assertFalse(quiet_hours.is_quiet(lunch, utc(2026, 12, 16, 13, 0)))

    def test_it_is_never_quiet_when_switched_off(self):
        self.assertFalse(quiet_hours.is_quiet(settings(enabled=False), utc(2026, 12, 18, 23, 0)))

    def test_the_time_zone_decides_the_local_clock(self):
        new_york = settings(zone="America/New_York")
        self.assertTrue(quiet_hours.is_quiet(new_york, utc(2026, 12, 19, 4, 0)))
        self.assertFalse(quiet_hours.is_quiet(new_york, utc(2026, 12, 19, 14, 0)))
        self.assertFalse(quiet_hours.is_quiet(settings(zone="Asia/Tokyo"), utc(2026, 12, 18, 12, 59)))
        self.assertTrue(quiet_hours.is_quiet(settings(zone="Asia/Tokyo"), utc(2026, 12, 18, 13, 0)))

    def test_summer_time_shifts_the_window_against_utc(self):
        summer = utc(2026, 7, 1, 6, 30)
        self.assertFalse(quiet_hours.is_quiet(settings(), summer))
        self.assertTrue(quiet_hours.is_quiet(settings(), utc(2026, 7, 1, 5, 30)))

    def test_the_clocks_going_back_keep_the_window_on_the_wall_clock(self):
        config = settings()
        self.assertTrue(quiet_hours.is_quiet(config, utc(2026, 10, 25, 6, 30)))
        self.assertFalse(quiet_hours.is_quiet(config, utc(2026, 10, 25, 7, 0)))
        self.assertFalse(quiet_hours.is_quiet(config, utc(2026, 10, 24, 6, 30)))
        self.assertTrue(quiet_hours.is_quiet(config, utc(2026, 10, 24, 21, 30)))

    def test_the_clocks_going_forward_keep_the_window_on_the_wall_clock(self):
        config = settings()
        self.assertTrue(quiet_hours.is_quiet(config, utc(2026, 3, 29, 5, 59)))
        self.assertFalse(quiet_hours.is_quiet(config, utc(2026, 3, 29, 6, 0)))
        self.assertTrue(quiet_hours.is_quiet(config, utc(2026, 3, 28, 22, 30)))

    def test_a_time_inside_the_skipped_hour_still_gets_an_answer(self):
        night = settings([{"days": ALL_DAYS, "start": "01:00", "end": "02:00"}])
        self.assertIn(quiet_hours.is_quiet(night, utc(2026, 3, 29, 1, 30)), (True, False))


class CheckingSettings(unittest.TestCase):
    def refused(self, raw, fragment):
        with self.assertRaises(quiet_hours.QuietHoursError) as caught:
            quiet_hours.cleaned(raw)
        self.assertIn(fragment, str(caught.exception))

    def test_good_settings_come_back_tidy(self):
        tidy = quiet_hours.cleaned({"enabled": True, "timezone": LONDON, "windows": [
            {"days": ["Sat", "mon", "sat"], "start": "22:00", "end": "7:00"}]})
        self.assertEqual(tidy, {"enabled": True, "timezone": LONDON,
                                "windows": [{"days": ["mon", "sat"], "start": "22:00", "end": "07:00"}]})

    def test_bad_settings_are_refused_with_a_reason(self):
        self.refused([], "settings")
        self.refused({"enabled": "yes", "timezone": LONDON, "windows": []}, "enabled")
        self.refused({"enabled": True, "timezone": "Nowhere/Land", "windows": [OVERNIGHT]}, "time zone")
        self.refused({"enabled": True, "timezone": "../etc/passwd", "windows": [OVERNIGHT]}, "time zone")
        self.refused({"enabled": True, "timezone": LONDON, "windows": []}, "at least one")
        self.refused({"enabled": True, "timezone": LONDON, "windows": [{**OVERNIGHT, "days": []}]}, "day")
        self.refused({"enabled": True, "timezone": LONDON, "windows": [{**OVERNIGHT, "days": ["funday"]}]}, "day")
        self.refused({"enabled": True, "timezone": LONDON, "windows": [{**OVERNIGHT, "start": "25:00"}]}, "time")
        self.refused({"enabled": True, "timezone": LONDON, "windows": [{**OVERNIGHT, "end": "22:00"}]}, "different")
        self.refused({"enabled": True, "timezone": LONDON, "windows": [OVERNIGHT] * 8}, "at most")

    def test_it_can_be_switched_off_with_no_windows(self):
        self.assertFalse(quiet_hours.cleaned({"enabled": False, "timezone": "UTC", "windows": []})["enabled"])


class TheGate(QuietHoursBase):
    def quiet(self):
        quiet_hours.replace(settings())
        return utc(2026, 12, 19, 2, 0)

    def test_a_notification_is_held_while_quiet(self):
        now = self.quiet()
        held = quiet_hours.gate("Reminder", "Call mum", False, notify.CALENDAR, None, now=now)
        self.assertTrue(held)
        self.assertEqual(quiet_hours.public(now)["held"], 1)

    def test_a_notification_passes_when_it_is_not_quiet(self):
        quiet_hours.replace(settings())
        self.assertFalse(quiet_hours.gate("Reminder", "x", False, notify.REMINDERS, None, now=utc(2026, 12, 18, 12, 0)))

    def test_nothing_is_held_with_no_settings_saved(self):
        self.assertFalse(quiet_hours.gate("Reminder", "x", False, notify.REMINDERS, None, now=utc(2026, 12, 19, 2, 0)))

    def test_the_urgent_list_passes_straight_through(self):
        now = self.quiet()
        self.assertFalse(quiet_hours.gate("Arty needs you", "x", True, notify.APPROVALS, None, now=now))
        self.assertFalse(quiet_hours.gate("Server down", "x", True, notify.SERVER, None, now=now))
        self.assertFalse(quiet_hours.gate("Disk", "x", True, notify.SERVER, "disk_full", now=now))
        self.assertFalse(quiet_hours.gate("Watcher", "x", True, notify.SERVER, "urgent_watcher", now=now))
        self.assertEqual(quiet_hours.public(now)["held"], 0)

    def test_any_urgent_send_passes_whatever_its_category(self):
        now = self.quiet()
        self.assertFalse(quiet_hours.gate("Arty needs you", "x", True, notify.TASKS, None, now=now))
        self.assertFalse(quiet_hours.gate("Fake", "x", True, notify.TASKS, "made_up_kind", now=now))

    def test_owner_set_reminders_arrive_on_time(self):
        now = self.quiet()
        self.assertFalse(quiet_hours.gate("Reminder", "Call mum", False, notify.REMINDERS, None, now=now))
        self.assertEqual(quiet_hours.public(now)["held"], 0)

    def test_not_urgent_is_still_held(self):
        now = self.quiet()
        self.assertTrue(quiet_hours.gate("Server back", "x", False, notify.SERVER, None, now=now))
        self.assertTrue(quiet_hours.gate("Fix it?", "x", False, notify.APPROVALS, None, now=now))
        self.assertTrue(quiet_hours.gate("Not urgent", "x", False, notify.SERVER, "disk_full", now=now))

    def test_the_urgent_list_is_fixed_and_shown(self):
        listed = quiet_hours.public(utc(2026, 12, 18, 12, 0))["urgent"]
        self.assertEqual([item["id"] for item in listed], ["needs_you", "service_down", "backup_failed", "disk_full", "urgent_watcher"])
        self.assertTrue(all(item["label"] for item in listed))

    def test_held_notifications_are_capped(self):
        now = self.quiet()
        for number in range(quiet_hours.MOST_HELD + 20):
            quiet_hours.gate(f"n{number}", "x", False, notify.OTHER, None, now=now)
        self.assertEqual(quiet_hours.public(now)["held"], quiet_hours.MOST_HELD)

    def test_the_gate_works_through_notify_send(self):
        now = self.quiet()
        seen = []
        notify.listeners.append(lambda *args: seen.append(args))
        self.addCleanup(notify.listeners.remove, notify.listeners[-1])
        with unittest.mock.patch.object(notify, "gate", lambda *args: quiet_hours.gate(*args, now=now)):
            result = notify.send("Quiet", "hello", category=notify.TASKS)
            notify.send("Urgent", "now", urgent=True, category=notify.APPROVALS)
        self.assertEqual(result, notify.HELD_FOR_QUIET_HOURS)
        self.assertEqual([item[0] for item in seen], ["Urgent"])

    def test_a_broken_gate_never_stops_a_notification(self):
        seen = []
        notify.listeners.append(lambda *args: seen.append(args))
        self.addCleanup(notify.listeners.remove, notify.listeners[-1])
        with unittest.mock.patch.object(notify, "gate", unittest.mock.Mock(side_effect=RuntimeError("boom"))):
            notify.send("Still sent", "x")
        self.assertEqual(len(seen), 1)


class TheSummary(QuietHoursBase):
    def hold_some(self):
        quiet_hours.replace(settings())
        night = utc(2026, 12, 19, 2, 0)
        quiet_hours.gate("Reminder", "Call mum", False, notify.CALENDAR, None, now=night)
        quiet_hours.gate("Price dropped", "Kettle is 30", False, notify.ARTY, None, now=utc(2026, 12, 19, 3, 0))

    def test_nothing_is_sent_while_it_is_still_quiet(self):
        self.hold_some()
        send = unittest.mock.Mock()
        self.assertFalse(quiet_hours.deliver_summary(send, utc(2026, 12, 19, 5, 0)))
        send.assert_not_called()

    def test_one_summary_goes_out_after_quiet_hours_end(self):
        self.hold_some()
        send = unittest.mock.Mock()
        self.assertTrue(quiet_hours.deliver_summary(send, utc(2026, 12, 19, 7, 5)))
        send.assert_called_once()
        title, message = send.call_args.args[:2]
        self.assertIn("2", title)
        self.assertIn("Reminder", message)
        self.assertIn("Call mum", message)
        self.assertIn("Price dropped", message)
        self.assertEqual(send.call_args.kwargs["category"], notify.ARTY)

    def test_the_summary_is_only_sent_once(self):
        self.hold_some()
        send = unittest.mock.Mock()
        quiet_hours.deliver_summary(send, utc(2026, 12, 19, 7, 5))
        self.assertFalse(quiet_hours.deliver_summary(send, utc(2026, 12, 19, 7, 6)))
        self.assertEqual(send.call_count, 1)

    def test_nothing_is_sent_when_nothing_was_held(self):
        quiet_hours.replace(settings())
        send = unittest.mock.Mock()
        self.assertFalse(quiet_hours.deliver_summary(send, utc(2026, 12, 19, 8, 0)))

    def test_a_long_list_is_cut_short_with_a_count(self):
        quiet_hours.replace(settings())
        for number in range(quiet_hours.SUMMARY_LINES + 5):
            quiet_hours.gate(f"n{number}", "x", False, notify.OTHER, None, now=utc(2026, 12, 19, 2, 0))
        send = unittest.mock.Mock()
        quiet_hours.deliver_summary(send, utc(2026, 12, 19, 8, 0))
        self.assertIn("5 more", send.call_args.args[1])
        self.assertLessEqual(send.call_args.args[1].count("\n- "), quiet_hours.SUMMARY_LINES)

    def test_switching_quiet_hours_off_releases_what_was_held(self):
        self.hold_some()
        quiet_hours.replace(settings(enabled=False))
        send = unittest.mock.Mock()
        self.assertTrue(quiet_hours.deliver_summary(send, utc(2026, 12, 19, 3, 30)))

    def test_held_notifications_survive_a_restart(self):
        self.hold_some()
        self.assertEqual(quiet_hours.public(utc(2026, 12, 19, 4, 0))["held"], 2)

    def test_an_unreadable_state_file_holds_nothing_back(self):
        quiet_hours.STATE_FILE.write_text("{not json")
        self.assertFalse(quiet_hours.gate("x", "y", False, notify.OTHER, None, now=utc(2026, 12, 19, 2, 0)))


class FullPayload(QuietHoursBase):
    BUTTONS = [{"label": "Done", "url": "", "callback": "t:7:approve"}, {"label": "Cancel", "url": "", "callback": "t:7:deny"}]

    def hold_with_buttons(self):
        quiet_hours.replace(settings())
        quiet_hours.gate("Arty: draft ready", "Send it?", False, notify.APPROVALS, None, self.BUTTONS, now=utc(2026, 12, 19, 2, 0))
        quiet_hours.gate("Price dropped", "Kettle is 30", False, notify.ARTY, None, now=utc(2026, 12, 19, 3, 0))

    def test_a_held_item_with_buttons_is_delivered_unchanged_and_the_rest_are_summarised(self):
        self.hold_with_buttons()
        send = unittest.mock.Mock(return_value="sent")
        self.assertTrue(quiet_hours.deliver_summary(send, utc(2026, 12, 19, 8, 0)))
        first, second = send.call_args_list
        self.assertEqual(first.args, ("Arty: draft ready", "Send it?", self.BUTTONS))
        self.assertEqual(first.kwargs, {"urgent": False, "category": notify.APPROVALS, "alert_kind": None})
        self.assertIn("Price dropped", second.args[1])
        self.assertNotIn("draft ready", second.args[1])

    def test_a_held_item_survives_with_its_buttons_until_delivered(self):
        self.hold_with_buttons()
        saved = json.loads(quiet_hours.STATE_FILE.read_text())["held"]
        self.assertEqual(saved[0]["actions"], self.BUTTONS)

    def test_a_long_question_is_held_whole_next_to_its_buttons(self):
        quiet_hours.replace(settings())
        question = "Reads your notes. " * 1000 + "Reads your files."
        quiet_hours.gate("Install it?", question, False, notify.APPROVALS, None, self.BUTTONS, now=utc(2026, 12, 19, 2, 0))
        send = unittest.mock.Mock(return_value="sent")
        self.assertTrue(quiet_hours.deliver_summary(send, utc(2026, 12, 19, 8, 0)))
        self.assertEqual(send.call_args.args, ("Install it?", question, self.BUTTONS))

    def test_the_gate_receives_the_buttons_from_notify_send(self):
        quiet_hours.replace(settings())
        now = utc(2026, 12, 19, 2, 0)
        with unittest.mock.patch.object(notify, "gate", lambda *args: quiet_hours.gate(*args, now=now)):
            notify.send("Fix it?", "Shall I?", self.BUTTONS, category=notify.APPROVALS)
        self.assertEqual(json.loads(quiet_hours.STATE_FILE.read_text())["held"][0]["actions"], self.BUTTONS)

    def test_nothing_is_cleared_when_sending_fails(self):
        self.hold_with_buttons()
        for failing in (unittest.mock.Mock(return_value=notify.NOT_DELIVERED), unittest.mock.Mock(side_effect=RuntimeError("boom"))):
            self.assertFalse(quiet_hours.deliver_summary(failing, utc(2026, 12, 19, 8, 0)))
            self.assertEqual(quiet_hours.public(utc(2026, 12, 19, 8, 0))["held"], 2)
        ok = unittest.mock.Mock(return_value="sent")
        self.assertTrue(quiet_hours.deliver_summary(ok, utc(2026, 12, 19, 8, 0)))
        self.assertEqual(quiet_hours.public(utc(2026, 12, 19, 8, 0))["held"], 0)

    def test_what_became_of_a_homelab_plan_is_told_in_full_apart_from_the_summary(self):
        told = "Plan 3 was broken off before it was finished. " + "It is never carried on. " * 20 + "Done and still in place: 1 (stop CT 102 web)."
        quiet_hours.replace(settings())
        for title, message, kind in (("Homelab plan interrupted", told, quiet_hours.HOMELAB_PLAN), ("Backup", "done", None)):
            quiet_hours.gate(title, message, False, notify.SERVER, kind, now=utc(2026, 12, 19, 2, 0))
        send = unittest.mock.Mock(return_value="sent")
        self.assertTrue(quiet_hours.deliver_summary(send, utc(2026, 12, 19, 8, 0)))
        (plan, summary) = [call.args[:2] for call in send.call_args_list]
        self.assertEqual(plan, ("Homelab plan interrupted", told))
        self.assertIn("1 held", summary[0])
        self.assertNotIn("Homelab", summary[1])
        self.assertEqual(quiet_hours.public(utc(2026, 12, 19, 8, 0))["held"], 0)

    def test_something_held_while_sending_is_kept(self):
        self.hold_with_buttons()

        sent = []

        def send(title, message, *rest, **keywords):
            sent.append(title)
            if len(sent) > 1:
                return "sent"
            quiet_hours.gate("Late", "x", False, notify.OTHER, None, now=utc(2026, 12, 19, 2, 30))
            return "sent"

        quiet_hours.deliver_summary(send, utc(2026, 12, 19, 8, 0))
        self.assertEqual(quiet_hours.public(utc(2026, 12, 19, 8, 0))["held"], 1)


class UptimeAlertsFollowTheRule(QuietHoursBase):
    def record(self, status):
        import alerts
        body = {"monitor": {"name": "Wiki"}, "heartbeat": {"status": status, "msg": "x"}}
        with unittest.mock.patch.object(alerts.server_alerts, "wanted", return_value=True), \
                unittest.mock.patch.object(alerts.server_alerts, "hold"), \
                unittest.mock.patch.object(alerts.store, "add_announcement") as added, \
                unittest.mock.patch.object(alerts.engine_guard, "run_background"):
            alerts.record_alert(body)
        return added

    def test_a_back_up_notice_is_held_in_quiet_hours_and_a_down_notice_is_not(self):
        quiet_hours.replace(settings())
        now = utc(2026, 12, 19, 2, 0)
        with unittest.mock.patch.object(notify, "gate", lambda *args: quiet_hours.gate(*args, now=now)):
            self.assertEqual(self.record(1).call_count, 0)
            self.assertEqual(self.record(0).call_count, 1)
        self.assertEqual(quiet_hours.public(now)["held"], 1)

    def test_alerts_are_shown_as_before_when_not_quiet(self):
        self.assertEqual(self.record(1).call_count, 1)


class TheSettingsRoutes(QuietHoursBase):
    def test_saved_settings_are_read_back_with_the_urgent_list(self):
        saved = quiet_hours.replace(settings())
        self.assertEqual(saved["timezone"], LONDON)
        shown = quiet_hours.public(utc(2026, 12, 19, 2, 0))
        self.assertTrue(shown["quiet_now"])
        self.assertEqual(shown["windows"], [{**OVERNIGHT, "days": ALL_DAYS}])
        self.assertEqual(json.loads(quiet_hours.STATE_FILE.read_text())["settings"]["timezone"], LONDON)

    def test_a_bad_save_changes_nothing(self):
        quiet_hours.replace(settings())
        with self.assertRaises(quiet_hours.QuietHoursError):
            quiet_hours.replace({"enabled": True, "timezone": "Nowhere/Land", "windows": [OVERNIGHT]})
        self.assertEqual(quiet_hours.public(utc(2026, 12, 18, 12, 0))["timezone"], LONDON)


if __name__ == "__main__":
    unittest.main()
