import json
import os
import sys
import tempfile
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
_scratch = tempfile.mkdtemp(prefix="arty-weekly-recap-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("LEARNED_LOG", "learned.jsonl"),
                  ("CALENDAR_REMINDED", "calendar-reminded.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import memory_facts  # noqa: E402
import memory_tidy  # noqa: E402
import native_calls  # noqa: E402
import notify  # noqa: E402
import scheduler  # noqa: E402
import store  # noqa: E402
import policy  # noqa: E402
import weekly_recap  # noqa: E402


def archive_folder(*records):
    folder = Path(tempfile.mkdtemp(prefix="arty-recap-archive-"))
    lines = [json.dumps({"time": when.isoformat(timespec="seconds"), "user": user, "assistant": answer, "tools": []})
             for when, user, answer in records]
    (folder / f"{datetime.now():%Y-%m}.jsonl").write_text("\n".join(lines) + "\n")
    return {"conversations_dir": str(folder)}


class WithAFreshStore(unittest.TestCase):
    def setUp(self):
        store.init()
        for row in store.list_schedules():
            store.update_schedule(row["id"], enabled=0, next_run=None)
        self.learned = Path(tempfile.mkdtemp(prefix="arty-learned-")) / "learned.jsonl"
        patcher = unittest.mock.patch.object(memory_facts, "LEARNED_LOG", self.learned)
        patcher.start()
        self.addCleanup(patcher.stop)


class TheRecapSaysWhatFailedAndWhatWasLearned(WithAFreshStore):
    def test_failed_answers_failed_tasks_and_learned_facts_are_in_it(self):
        an_hour_ago = datetime.now() - timedelta(hours=1)
        config = archive_folder((an_hour_ago, "what's the weather", "Sunny."),
                                (an_hour_ago, "turn on the telly", "I couldn't reach the TV just now."))
        failed = store.create_task("Back up the photos", "x", "chat")
        store.update_task(failed["id"], status="failed", result="failed: disk full")
        memory_facts.note_learned("Robin", "Plays five-a-side on Tuesdays")
        memory_facts.note_learned("Robin", "Old fact", now=time.time() - weekly_recap.WEEK_SECONDS - 60)
        recap = native_calls.week_recap(config)
        self.assertIn("What didn't work this week:\n- task: Back up the photos", recap)
        self.assertIn("turn on the telly (my answer: I couldn't reach the TV", recap)
        self.assertNotIn("what's the weather (my answer", recap)
        self.assertIn("What you learned about the user this week:\n- Robin: Plays five-a-side on Tuesdays", recap)
        self.assertNotIn("Old fact", recap)
        self.assertIn("what's the weather", recap)

    def test_a_quiet_week_says_so(self):
        with unittest.mock.patch.object(store, "list_tasks", return_value=[]):
            recap = native_calls.week_recap(archive_folder())
        self.assertIn("- nothing failed", recap)
        self.assertIn("- nothing new", recap)

    def test_saving_a_fact_notes_it_for_the_recap(self):
        graph = {"entities": [{"name": "Robin", "observations": []}]}
        with unittest.mock.patch.object(memory_facts.connections, "http_json", return_value=graph):
            memory_facts.save_facts([{"about": "Robin", "fact": "Supports Leeds"}])
        self.assertEqual(memory_facts.learned_since(time.time() - 60), ["Robin: Supports Leeds"])

    def test_a_forgotten_fact_leaves_the_recap(self):
        memory_facts.note_learned("Robin", "Has a hospital scan on Friday")
        memory_facts.note_learned("Robin", "Supports Leeds United")
        graph = {"entities": [{"name": "Robin", "observations": ["Has a hospital scan on Friday", "Supports Leeds United"]}]}
        with unittest.mock.patch.object(memory_facts.connections, "http_json", return_value=graph):
            self.assertIn("forgotten", memory_facts.forget_reply("forget that I have a hospital scan"))
        with unittest.mock.patch.object(store, "list_tasks", return_value=[]):
            recap = native_calls.week_recap(archive_folder())
        self.assertNotIn("hospital scan", recap)
        self.assertIn("Supports Leeds United", recap)

    def test_a_fact_saved_under_another_case_is_logged_under_the_saved_name_and_forgotten(self):
        graph = {"entities": [{"name": "Robin", "observations": []}]}
        with unittest.mock.patch.object(memory_facts.connections, "http_json", return_value=graph):
            memory_facts.save_facts([{"about": "robin", "fact": "Has a hospital scan on Friday"}])
        self.assertEqual(memory_facts.learned_since(time.time() - 60), ["Robin: Has a hospital scan on Friday"])
        memory_facts.note_learned("ROBIN", "Supports  leeds united")
        memory_facts.drop_learned([("Robin", "has a hospital scan on friday"), ("robin", "Supports Leeds United")])
        self.assertEqual(memory_facts.learned_since(0), [])

    def test_facts_the_memory_tidy_replaces_leave_the_log(self):
        memory_facts.note_learned("Robin", "Lives in Leeds")
        memory_facts.note_learned("Robin", "Supports Leeds United")
        graph = {"entities": [{"name": "Robin", "entityType": "person", "observations": ["Lives in Leeds", "Lives in York",
                                                                                       "Supports Leeds United"]}]}
        calls = []

        def call(name, arguments):
            calls.append(name)
            return graph if name == "read_graph" else {}

        folder = Path(tempfile.mkdtemp(prefix="arty-tidy-"))
        with unittest.mock.patch.object(memory_tidy, "replaced", return_value=[("Lives in Leeds", "replaced")]):
            memory_tidy.tidy(call, None, archive_file=folder / "archive.jsonl", state_file=folder / "state.json",
                             on_removed=memory_facts.drop_learned)
        self.assertIn("delete_observations", calls)
        self.assertEqual(memory_facts.learned_since(0), ["Robin: Supports Leeds United"])

    def test_the_scheduled_tidy_drops_replaced_facts_from_the_log(self):
        with unittest.mock.patch.object(scheduler.memory_tidy, "due", return_value=True), \
                unittest.mock.patch.object(scheduler.connections, "load_config", return_value={}), \
                unittest.mock.patch.object(scheduler.gpu_queue, "is_quiet", return_value=True), \
                unittest.mock.patch.object(scheduler, "start_background") as started:
            scheduler.start_memory_tidy()
        self.assertIn(memory_facts.drop_learned, started.call_args.args)

    def test_saves_close_together_keep_every_line(self):
        threads = [threading.Thread(target=memory_facts.note_learned, args=("Robin", f"fact {number}")) for number in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(len(memory_facts.learned_since(0)), 20)

    def test_the_learned_log_keeps_only_the_newest(self):
        with unittest.mock.patch.object(memory_facts, "LEARNED_MOST_LINES", 3):
            for number in range(5):
                memory_facts.note_learned("Robin", f"fact {number}")
        self.assertEqual(memory_facts.learned_since(0), ["Robin: fact 2", "Robin: fact 3", "Robin: fact 4"])

    def test_the_learned_log_keeps_eight_days_however_busy(self):
        now = time.time()
        memory_facts.note_learned("Robin", "nine days ago", now - 9 * 86400)
        memory_facts.note_learned("Robin", "seven days ago", now - 7 * 86400)
        for number in range(400):
            memory_facts.note_learned("Robin", f"today {number}", now)
        learned = memory_facts.learned_since(0)
        self.assertEqual((learned[0], len(learned)), ("Robin: seven days ago", 401))


class TheWeeklyRecapIsOptIn(WithAFreshStore):
    def test_it_is_off_by_default(self):
        self.assertEqual(weekly_recap.active_recaps(), [])

    def test_asking_for_it_schedules_one_for_sunday_evening(self):
        self.assertEqual(weekly_recap.switch_reply("send me a weekly recap every week"), weekly_recap.TURNED_ON)
        recaps = weekly_recap.active_recaps()
        self.assertEqual(len(recaps), 1)
        self.assertEqual(datetime.fromtimestamp(recaps[0]["next_run"]).strftime("%A %H:%M"), "Sunday 18:00")
        self.assertEqual(weekly_recap.switch_reply("turn on the weekly recap"), weekly_recap.ALREADY_ON)

    def test_stopping_it(self):
        self.assertEqual(weekly_recap.switch_reply("stop the weekly recap"), weekly_recap.NOT_ON)
        weekly_recap.switch_reply("send me a weekly recap every week")
        self.assertEqual(weekly_recap.switch_reply("stop the weekly recap"), weekly_recap.TURNED_OFF)
        self.assertEqual(weekly_recap.active_recaps(), [])

    def test_negations_questions_and_quotes_never_switch(self):
        for said in ("don't send me a weekly recap", "did you send me a weekly recap last sunday?",
                     "can you send me the weekly recap now?", "how do I stop the weekly recap?",
                     "what does 'send me a weekly recap' do", "I told Sam to send me a weekly recap"):
            with self.subTest(said=said):
                reply = weekly_recap.switch_reply(said)
                self.assertNotEqual(reply, weekly_recap.TURNED_ON)
                self.assertEqual(weekly_recap.active_recaps(), [])
        weekly_recap.switch_reply("send me a weekly recap every week")
        for said in ("never stop the weekly recap", "how do I stop the weekly recap?"):
            with self.subTest(said=said):
                self.assertIsNone(weekly_recap.switch_reply(said))
                self.assertEqual(len(weekly_recap.active_recaps()), 1)

    def test_only_every_week_or_turn_on_phrasing_switches_it_on(self):
        for said in ("send me a recap every Sunday", "turn on the weekly recap", "give me a weekly recap each week",
                     "set up a weekly recap", "send me recaps weekly on Sundays"):
            with self.subTest(said=said):
                for row in weekly_recap.active_recaps():
                    weekly_recap.store.update_schedule(row["id"], enabled=0, next_run=None)
                self.assertEqual(weekly_recap.switch_reply(said), weekly_recap.TURNED_ON)

    def test_asking_for_the_recap_now_goes_to_the_recap_not_the_schedule(self):
        config = {"tool_budget": 1, "tool_groups": {"recap": {"tools": ["week_recap"], "keywords": ["recap"]}}}
        tools = [{"function": {"name": "week_recap"}}, {"function": {"name": "weather"}}]
        for said in ("give me my weekly recap", "send me the weekly recap now", "send me a weekly recap",
                     "give me the recap"):
            with self.subTest(said=said):
                self.assertIsNone(weekly_recap.switch_reply(said))
                self.assertEqual(weekly_recap.active_recaps(), [])
                self.assertEqual([tool["function"]["name"] for tool in policy.select_tools(tools, config, said, set())],
                                 ["week_recap"])

    def test_dont_send_me_a_weekly_recap_switches_it_off(self):
        weekly_recap.switch_reply("turn on the weekly recap")
        self.assertEqual(weekly_recap.switch_reply("don't send me a weekly recap"), weekly_recap.TURNED_OFF)
        self.assertEqual(weekly_recap.active_recaps(), [])

    def test_other_messages_are_left_alone(self):
        for said in ("how was my week?", "give me a recap of the film", "stop"):
            with self.subTest(said=said):
                self.assertIsNone(weekly_recap.switch_reply(said))

    def test_the_scheduler_sends_it_in_the_background(self):
        weekly_recap.switch_reply("send me a weekly recap every week")
        row = weekly_recap.active_recaps()[0]
        with unittest.mock.patch.object(scheduler, "start_background") as started:
            scheduler.run_schedule(row, datetime.now())
        self.assertEqual(started.call_args.args[1], "weekly-recap")

    def test_the_sent_notice_says_nothing_personal(self):
        sent = []
        memory_facts.note_learned("Robin", "Has a hospital scan on Friday")
        weekly_recap.send_weekly_recap(send=lambda title, text, **options: sent.append((title, text, options["category"])))
        self.assertEqual(sent, [(weekly_recap.SENT_TITLE, weekly_recap.READY_MESSAGE, notify.ARTY)])
        self.assertNotIn("scan", sent[0][1])


if __name__ == "__main__":
    unittest.main()
