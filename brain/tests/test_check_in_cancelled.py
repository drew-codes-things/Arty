import json
import sys
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_in_fakes import DAY, MONDAY, THEME, CheckInCase  # noqa: E402
from isolated_state import clear as tearDownModule  # noqa: E402, F401
from test_review_brain import Server  # noqa: E402

import check_in_chat  # noqa: E402
import check_in_run  # noqa: E402
import check_ins  # noqa: E402
import connections  # noqa: E402
import digest_spec  # noqa: E402
import job_tools  # noqa: E402
import native_calls  # noqa: E402
import schedules  # noqa: E402
import store  # noqa: E402

NEVER_COMES = "0 20 31 2 *"


def say(said):
    reply = check_in_chat.reply_to(said, [{"role": "user", "content": said}], {})
    return reply.text if reply else None


class CancelledElsewhere(CheckInCase):
    def cancelled(self, about=THEME):
        check_in_id = self.make(about=about)
        self.assertEqual(schedules.cancel_by_name("cancel the check-in reminder"), "Cancelled: Check-in (every day at 20:00).")
        self.assertIsNone(store.get_schedule(check_in_id)["next_run"])
        return check_in_id

    def test_every_chat_command_takes_it_as_paused(self):
        cases = (("delete my check-in", "Deleted check-in #{id}"), ("delete my evening check-in", "Deleted check-in #{id}"),
                 ("resume my check-in", "Check-in #{id} is on again. Next one: "), ("start checking in with me again", "Check-in #{id} is on again"),
                 ("pause my check-in", "Check-in #{id} is paused"), ("skip my check-in", "No check-in is waiting right now"),
                 ("start my check-in", "Check-in #{id} is paused, so resume it first."), ("list my check-ins", "about my knee exercises: paused"),
                 ("show my check-in", "- Next one: none while it is paused"), ("move my check-in to 9pm", "every day at 21:00"),
                 ("make my check-in about my garden", "- I ask about: my garden"))
        for said, expected in cases:
            with self.subTest(said):
                check_in_id = self.cancelled()
                self.assertIn(expected.format(id=check_in_id), say(said))
                if check_in_run.find(check_in_id):
                    check_ins.delete(check_in_id)

    def test_resumed_it_comes_again_at_its_time(self):
        check_in_id = self.cancelled()
        self.tick(MONDAY)
        self.assertEqual(self.feed(), [])
        check_ins.resume(check_in_id, MONDAY)
        self.assertEqual(self.next_run(check_in_id), MONDAY + DAY)
        self.tick(MONDAY + DAY)
        self.assertEqual(self.titles(), [check_in_run.READY_TITLE])

    def test_cancelled_while_it_waits_it_asks_for_nothing_any_more(self):
        check_in_id = self.make()
        self.tick()
        schedules.cancel_active(check_in_id)
        self.assertEqual(check_ins.all_waiting(), [])
        self.assertNotIn("Waiting for you now", check_ins.described(check_in_id))
        self.tick(MONDAY + DAY)
        self.assertEqual(self.titles(), [check_in_run.READY_TITLE])

    def test_the_lists_of_the_model_show_it_too(self):
        check_in_id = self.cancelled()
        self.assertIn(f"#{check_in_id} Check-in [Check-in, every day at 20:00]: paused", job_tools.TOOLS["list_jobs"][0]({}, {}))
        native_calls.native_tool_result("list_scheduled", {}, {}, False, None)

    def test_a_time_that_cannot_be_worked_out_never_breaks_anything(self):
        for cron in (NEVER_COMES, "nonsense", None):
            with self.subTest(cron):
                check_in_id = self.make()
                store.update_schedule(check_in_id, cron=cron, next_run=None)
                self.assertIn("paused", check_ins.listing())
                self.assertIn("Next one: none", check_ins.described(check_in_id))
                self.tick()
                with self.assertRaises(digest_spec.SpecProblem) as refused:
                    check_ins.resume(check_in_id, MONDAY)
                self.assertIn(f"\"move check-in {check_in_id} to every evening at 8\"", str(refused.exception))
                self.assertIn("Deleted", say("delete my check-in"))

    def test_a_due_one_with_an_unknown_time_is_switched_off(self):
        check_in_id = self.make()
        store.update_schedule(check_in_id, cron="nonsense", next_run=MONDAY.timestamp())
        self.tick()
        self.tick()
        self.assertEqual((store.get_schedule(check_in_id)["enabled"], store.get_schedule(check_in_id)["next_run"], self.feed()), (0, None, []))


class CancelledByAnApp(CheckInCase, Server):
    def setUp(self):
        Server.setUp(self)
        CheckInCase.setUp(self)
        self.enterContext(unittest.mock.patch.object(connections, "load_config", return_value={}))

    def call(self, method, path, body=None):
        status, answer = self.request(method, path, body=body)
        self.assertEqual(status, 200, answer)
        return json.loads(answer)

    def test_every_route_takes_it_as_paused(self):
        for method, step, body in (("GET", "", None), ("PUT", "", {"when": "daily 21:00"}), ("PUT", "", {"about": "my garden"}), ("POST", "/resume", {}),
                                   ("POST", "/pause", {}), ("POST", "/skip", {}), ("POST", "/go-on", {}), ("DELETE", "", None)):
            with self.subTest((method, step, body)):
                check_in_id = self.make(now=datetime.now())
                self.assertEqual(self.call("DELETE", f"/v1/schedules/{check_in_id}"), {"ok": True})
                listed = self.call("GET", "/v1/check-ins")["check_ins"]
                self.assertEqual([(item["paused"], item["next"]) for item in listed], [(True, None)])
                self.call("GET", "/v1/schedules?all")
                answered = self.call(method, f"/v1/check-ins/{check_in_id}{step}", body)
                if step == "/resume":
                    self.assertEqual((answered["paused"], answered["next"] is None), (False, False))
                if check_in_run.find(check_in_id):
                    check_ins.delete(check_in_id)


if __name__ == "__main__":
    unittest.main()
