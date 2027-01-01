import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import auto_ask  # noqa: E402
import calendar_feed  # noqa: E402
import store  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from test_owner_named import GYM, OPEN, RUN, TYPE, WRITE, Beside  # noqa: E402

READ_FILE = "workspace__read_file"
NAMES_NO_TARGET = ("open the file", "open my notes", "open it", "play the music", "start the thing", "fix it", "clean my computer", "\u00f6ffne die Datei")
CHANGES = {
    "deletes": ("rm -rf ~/Documents", "rm a.txt", "find ~ -name a -delete", "trash a.txt", "git clean -fd"),
    "overwrites": ("echo a > ~/b.txt", "cp a.txt b.txt", "tee b.txt", "sed -i s/a/b/ a.txt", "dd if=a of=b"),
    "moves": ("mv ~/a.txt ~/b.txt", "rename a b a.txt"),
    "installs": ("pip install a", "npm install a", "flatpak install a", "apt remove a"),
    "sends": ("curl -T a.txt example.org", "git push", "wget example.org"),
    "changes rights or settings": ("chmod 777 a.txt", "chown a a.txt", "gsettings set a b c", "crontab a", "git config a b"),
    "stops something": ("pkill firefox", "kill 1", "systemctl stop a", "reboot"),
    "cannot be understood": ("bash a.sh", "python3 a.py", "make a", "./a", "eval a", "cat $(rm a)", "ls & rm a", "xargs rm", "a=b rm c"),
}
READS_OR_OPENS = (
    (RUN, {"command": "cat ~/a.txt"}), (RUN, {"command": "ls -la ~/Documents"}), (RUN, {"command": "find ~ -name a.txt"}), (RUN, {"command": "xdg-open ~/a.pdf"}),
    (RUN, {"command": "cat ~/a.txt | head -5"}), (OPEN, {"command": "galculator"}), (OPEN, {"command": "mousepad ~/a.txt"}), (READ_FILE, {"path": "~/a.txt"}))
NAMED_IN_FULL = (
    ("delete the old folder", "rm -rf ~/old"), ("delete the drafts folder", "rm -r ~/projects/drafts"), ("delete the old logs", "rm -r ~/logs/old"), ("remove my downloads", "rm -r /home/ai/downloads"),
    ("move report.txt to drafts", "mv report.txt ~/drafts/"), ("rename a.txt to b.txt", "mv a.txt b.txt"), ("copy report.txt to my backup folder", "cp report.txt ~/backup/report.txt"),
    ("verschiebe report.txt nach drafts", "mv report.txt ~/drafts"), ("install prettier", "npm install prettier"), ("uninstall inkscape", "flatpak uninstall inkscape"),
    ("restart jellyfin", "systemctl --user restart jellyfin"), ("stop the jellyfin service", "systemctl --user stop jellyfin"), ("close firefox", "pkill firefox"),
    ("run the tests", "make test"), ("run the tests in my project", "cd ~/projects/a && npm test"), ("run the tests", "pytest -q"), ("build my project", "npm run build"), ("run the backup script", "bash ~/backup.sh"),
    ("run make test", "make test"), ("delete ~/old", "rm -rf ~/old"))
NAMED_BUT_ANOTHER = (
    ("delete the old folder", "rm -rf ~/my/old"), ("delete the old folder", "rm -rf ~/projects/app/old"), ("delete the old folder", "rm -rf ~/old/files"), ("close it", "pkill it"), ("run the old script", "bash ~/my/old.sh"),
    ("delete the old folder", "rm -rf ~"), ("delete the old folder", "rm -rf / old"), ("delete the old folder", "rm -rf ~/ old"), ("delete the old folder", "rm -rf ~/Documents"), ("delete the old folder", "rm -rf /old"),
    ("delete the old folder", "rm -rf ."), ("delete the old folder", "rm -rf *"), ("delete the old logs", "rm -rf ~/old ~/logs"), ("delete the old folder", "rm -rf ~/projects/a/../old"), ("delete the etc folder", "rm -rf /etc"),
    ("delete the files", "rm -rf ~/files"), ("delete the old folder", "mv ~/old ~/a"), ("open the old folder", "rm -rf ~/old"), ("copy the old folder", "rm -rf ~/old"), ("tidy up the old logs", "rm -r ~/logs/old"),
    ("move the old folder", "rm -rf ~/old"), ("move drafts to old", "mv old drafts"), ("move report.txt to drafts", "mv report.txt ~/Documents/"), ("rename a.txt to b.txt", "mv b.txt a.txt"), ("copy a.txt to b.txt", "mv a.txt b.txt"),
    ("move a.txt to b.txt", "mv a.txt /etc/b.txt"), ("install inkscape", "flatpak install inkscape"), ("install prettier", "npm install prettier-evil"), ("install inkscape", "flatpak uninstall inkscape"), ("install inkscape", "sudo apt install inkscape"),
    ("install inkscape", "pip install --index-url=http://a.example inkscape"), ("restart jellyfin", "systemctl stop jellyfin"), ("restart jellyfin", "systemctl restart nginx"), ("stop the jellyfin service", "pkill jellyfin; rm a"),
    ("start jellyfin", "systemctl --user stop jellyfin"), ("close firefox", "pkill -9 -u ai"), ("close the window", "pkill window-manager"), ("run the tests", "make test; git push"), ("run the tests", "make deploy"),
    ("run the tests", "pytest --rootdir=/etc"), ("run the tests", "cd /etc && make test"), ("build my project", "npm run deploy"), ("run the backup script", "bash ~/restore.sh"), ("run the backup script", "bash /tmp/backup.sh"),
    ("run the script", "bash ~/script.sh"), ("run it", "make it"), ("open the backup script", "bash ~/backup.sh"))
FILES = (
    ("open the file", "ideas.txt", True), ("open the file", "~/.bashrc", True), ("play the music", "ideas.txt", True), ("delete the old folder", "ideas.txt", True),
    ("write a file with three ideas", "ideas.txt", False), ("write a file with three ideas", "~/projects/ideas.txt", False), ("write a file with three ideas", "./ideas.txt", False), ("write a file with three ideas", "./.env", True), ("write a file with three ideas", "/etc/ideas.txt", True),
    ("write a file with three ideas", "~/.bashrc", True), ("write a file with three ideas", "~/projects/../.ssh/config", True), ("write a file with three ideas", ".git/config", True),
    ("save this as ideas.txt", "~/projects/ideas.txt", False), ("save this as ideas.txt", "~/.bashrc", True), ("save this as ideas.txt", "/etc/ideas.txt", True), ("save this as ideas.txt", "other.txt", True),
    ("save ideas.txt on my desktop", "~/Desktop/ideas.txt", False), ("save ideas.txt on my desktop", "~/Backup/ideas.txt", True), ("write this to ~/notes.md", "~/notes.md", False),
    ("fix the bug in the login page", "~/projects/shop/login.py", False), ("fix the typo in report.txt", "report.txt", False), ("schreib das in ideas.txt", "ideas.txt", False))
KEPT = (
    ("open my notes", GYM, True), ("open the file", GYM, True), ("move my gym note", GYM, True), ("open my shopping list", ("list_clear", {"list": "shopping"}), True),
    ("add milk to my shopping list", ("list_done", {"list": "shopping", "items": "milk"}), True), ("open the calendar", ("calendar_remove", {"event_id": 1}), True),
    ("open my list", ("memory__delete_entities", {"entityNames": ["list"]}), True), ("pause the plants reminder", ("delete_job", {"job_id": 1}), True), ("start the task", ("cancel_task", {"job": "1"}), True),
    ("delete my gym note", GYM, False), ("clear my packing list", ("list_clear", {"list": "packing"}), False), ("cancel the task", ("cancel_task", {"job": "1"}), False),
    ("set my dentist appointment to 4pm", ("calendar_change", {"event_id": 1, "when": "4pm"}), False), ("remove milk from my shopping list", ("list_done", {"list": "shopping", "items": "milk"}), False))
MILK_AND_EGGS = ("list_add", {"list": "shopping", "items": "milk, eggs"})
QUESTIONS_OF_FORTY_ORDERS = (
    ("open the file", (READ_FILE, {"path": "~/a.txt"}), 0), ("open the file", (OPEN, {"command": "mousepad ~/a.txt"}), 0), ("open the calculator", (OPEN, {"command": "galculator"}), 0),
    ("open report.pdf", (RUN, {"command": "xdg-open ~/report.pdf"}), 0), ("open my downloads folder", (OPEN, {"command": "thunar ~/Downloads"}), 0), ("\u00f6ffne die Datei", (OPEN, {"command": "mousepad ~/a.txt"}), 0),
    ("play my music", (OPEN, {"command": "vlc ~/Music/a.mp3"}), 0), ("launch blender", (OPEN, {"command": "blender"}), 0), ("open the newest log", (RUN, {"command": "ls -t ~/logs | head -1"}), 0),
    ("run the tests", (RUN, {"command": "make test"}), 0), ("run the tests in my project", (RUN, {"command": "cd ~/projects/a && npm test"}), 0), ("run make test", (RUN, {"command": "make test"}), 0),
    ("build my project", (RUN, {"command": "npm run build"}), 0), ("run the backup script", (RUN, {"command": "bash ~/backup.sh"}), 0), ("make a folder called drafts", (RUN, {"command": "mkdir ~/drafts"}), 0),
    ("delete report.txt", (RUN, {"command": "rm report.txt"}), 0), ("delete the old folder", (RUN, {"command": "rm -r ~/old"}), 0), ("delete the old logs", (RUN, {"command": "rm -r ~/logs/old"}), 0),
    ("move report.txt to my drafts", (RUN, {"command": "mv report.txt ~/drafts/"}), 0), ("rename a.txt to b.txt", (RUN, {"command": "mv a.txt b.txt"}), 0), ("copy report.txt to my backup folder", (RUN, {"command": "cp report.txt ~/backup/"}), 0),
    ("restart jellyfin", (RUN, {"command": "systemctl --user restart jellyfin"}), 0), ("close firefox", (RUN, {"command": "pkill firefox"}), 0), ("write a file with three ideas", (WRITE, {"path": "ideas.txt", "content": "a"}), 0),
    ("save this as ideas.txt", (WRITE, {"path": "ideas.txt", "content": "a"}), 0), ("fix the bug in the login page", (WRITE, {"path": "~/projects/shop/login.py", "content": "a"}), 0), ("add milk and eggs to my shopping list", MILK_AND_EGGS, 0),
    ("delete my gym note", GYM, 0), ("clear my packing list", ("list_clear", {"list": "packing"}), 0), ("cancel the dentist appointment", ("calendar_remove", {"event_id": 1}), 0),
    ("move my dentist appointment to 4pm", ("calendar_change", {"event_id": 1, "when": "4pm"}), 0), ("tick milk off my shopping list", ("list_done", {"list": "shopping", "items": "milk"}), 0),
    ("cancel the plants reminder", ("cancel_scheduled", {"schedule_id": 1}), 0), ("mark the essay deadline as done", ("deadline_done", {"deadline_id": 1}), 0),
    ("tidy up the old logs", (RUN, {"command": "rm -r ~/logs/old"}), 1), ("tidy my downloads", (RUN, {"command": "mv ~/Downloads/a.pdf ~/Documents/"}), 1), ("fix the sound", (RUN, {"command": "systemctl --user restart pipewire"}), 1),
    ("make the text bigger", (RUN, {"command": "gsettings set a text-scaling-factor 1.2"}), 1), ("convert the video to mp3", (RUN, {"command": "ffmpeg -i ~/a.mp4 ~/a.mp3"}), 1),
    ("close the window", (RUN, {"command": "wmctrl -c a"}), 1))


class FortyPlainOrders(Beside):
    def test_each_costs_as_many_questions_as_the_table_says(self):
        self.assertEqual(len(QUESTIONS_OF_FORTY_ORDERS), 40)
        for said, step, questions in QUESTIONS_OF_FORTY_ORDERS:
            with self.subTest(said=said, step=step):
                reply = self.chat([{"role": "user", "content": said}], step, "Done.")[0]
                self.assertEqual(reply.count(self.ASKS), questions)


class AnAppointmentIsMovedToTheTimeSaid(Beside):
    ORDER = "move my dentist appointment to 4pm"

    def test_another_event_time_or_day_asks(self):
        for changed in ({"event_id": 2}, {"event_id": 3}, {"when": "5pm"}, {"when": "in 3 days at 4pm"}, {"title": "Doctor"}):
            with self.subTest(changed=changed):
                self.assertTrue(self.is_asked_about(self.ORDER, ("calendar_change", {"event_id": 1, "when": "4pm", **changed})))

    def test_it_stays_on_its_own_day(self):
        self.native_results["calendar_change"] = lambda arguments: calendar_feed.change(**arguments)
        its_day = datetime.fromtimestamp(store.get_event(1)["starts"])
        self.assertFalse(self.is_asked_about(self.ORDER, ("calendar_change", {"event_id": 1, "when": "4pm"})))
        self.assertEqual(datetime.fromtimestamp(store.get_event(1)["starts"]), its_day.replace(hour=16, minute=0, second=0, microsecond=0))

    def test_a_day_gone_by_takes_the_next_such_time(self):
        now = datetime(2026, 12, 30, 9, 0)
        event = {"starts": datetime(2026, 12, 28, 10, 0).timestamp(), "ends": datetime(2026, 12, 28, 11, 0).timestamp(), "repeat": None}
        self.assertEqual(calendar_feed.moved_to("4pm", event, now), (now.replace(hour=16), False, None))

    def test_a_repeating_event_keeps_its_days_and_goes_on(self):
        now = datetime(2026, 12, 30, 9, 0)
        for day, repeat, moved, goes_on in (
                (datetime(2026, 12, 31, 10, 0), "0 10 * * 4", datetime(2026, 12, 31, 16, 0), "0 16 * * 4"),
                (datetime(2026, 12, 3, 10, 0), "0 10 * * 4", datetime(2026, 12, 31, 16, 0), "0 16 * * 4"),
                (datetime(2027, 1, 14, 10, 0), "0 10 * * 4", datetime(2027, 1, 14, 16, 0), "0 16 * * 4"),
                (datetime(2026, 12, 1, 0, 0), "0 0 1 * *", datetime(2027, 1, 1, 16, 0), "0 16 1 * *")):
            with self.subTest(day=day, repeat=repeat):
                self.assertEqual(calendar_feed.moved_to("4pm", {"starts": day.timestamp(), "repeat": repeat}, now), (moved, False, goes_on))

    def test_a_weekly_event_moved_to_another_weekday_goes_on_there(self):
        now = datetime(2026, 12, 30, 9, 0)
        for day, when, moved, is_all_day, goes_on in (
                (datetime(2026, 12, 7, 15, 0), "Friday at 4pm", datetime(2027, 1, 1, 16, 0), False, "0 16 * * 5"),
                (datetime(2026, 12, 7, 15, 0), "sunday 9:30", datetime(2027, 1, 3, 9, 30), False, "30 9 * * 0"),
                (datetime(2026, 12, 7, 15, 0), "friday night at 1", datetime(2027, 1, 2, 1, 0), False, "0 1 * * 6"),
                (datetime(2027, 3, 1, 15, 0), "on Friday at 4pm", datetime(2027, 3, 5, 16, 0), False, "0 16 * * 5"),
                (datetime(2026, 12, 7, 0, 0), "Friday", datetime(2027, 1, 1, 0, 0), True, "0 0 * * 5")):
            with self.subTest(day=day, when=when):
                event = {"starts": day.timestamp(), "repeat": f"0 {day.hour} * * 1", "all_day": is_all_day}
                self.assertEqual(calendar_feed.moved_to(when, event, now), (moved, is_all_day, goes_on))

    def test_only_a_weekly_event_goes_on_on_the_weekday_named(self):
        now, day = datetime(2026, 12, 30, 9, 0), datetime(2027, 3, 1, 15, 0)
        friday = datetime(2027, 1, 1, 16, 0)
        for repeat, when, moved, goes_on in (
                ("0 15 * * 1", "Friday at 4pm", datetime(2027, 3, 5, 16, 0), "0 16 * * 5"), ("0 15 * * 1", "every Friday at 4pm", friday, "0 16 * * 5"),
                ("0 15 * * 1,3", "every Friday at 4pm", friday, "0 16 * * 5"), ("0 15 * * *", "Friday at 4pm", friday, None), ("0 15 1 * *", "Friday at 4pm", friday, None),
                ("0 15 1 3 *", "Friday at 4pm", friday, None), ("0 8,20 * * 1", "Friday at 4pm", friday, None)):
            with self.subTest(repeat=repeat, when=when):
                self.assertEqual(calendar_feed.moved_to(when, {"starts": day.timestamp(), "repeat": repeat, "all_day": False}, now), (moved, False, goes_on))

    def test_an_event_lasts_all_day_only_when_that_is_said(self):
        now, day, friday = datetime(2026, 12, 30, 9, 0), datetime(2027, 3, 1, 15, 0), datetime(2027, 1, 1)
        for when, moved, is_all_day in (("Friday all day", friday, True), ("the whole day on Friday", friday, True), ("Friday, full day", friday, True), ("Friday ALL-DAY", friday, True), ("Friday", friday.replace(hour=15), False)):
            with self.subTest(when=when):
                self.assertEqual(calendar_feed.moved_to(when, {"starts": day.timestamp(), "repeat": None, "all_day": False}, now), (moved, is_all_day, None))

    def test_an_event_on_several_weekdays_is_left_when_one_day_is_named(self):
        starts = datetime.now().timestamp() + 3600
        for repeat in ("0 10 * * 1,3", "0 10 * * 1-5"):
            event = store.add_event("Gym", starts, starts + 600, False, repeat)
            with self.subTest(repeat=repeat):
                self.assertIn("Ask the user on which days and at what time", calendar_feed.change(event["id"], when="Friday at 4pm"))
                self.assertEqual(store.get_event(event["id"]), event)

    def test_a_weekly_event_is_still_weekly_after_the_tool(self):
        starts = (datetime.now() + timedelta(days=3)).replace(hour=10, minute=0, second=0, microsecond=0)
        event = store.add_event("Choir", starts.timestamp(), starts.timestamp() + 5400, False, f"0 10 * * {starts.isoweekday() % 7}")
        self.assertIn("Changed", calendar_feed.change(event["id"], when="4pm"))
        kept = store.get_event(event["id"])
        self.assertEqual((kept["starts"], kept["ends"] - kept["starts"], kept["repeat"]),
                         (starts.replace(hour=16).timestamp(), 5400, f"0 16 * * {starts.isoweekday() % 7}"))

    def test_a_move_that_names_only_a_day_keeps_the_time_and_the_length(self):
        starts = (datetime.now() + timedelta(days=3)).replace(hour=15, minute=20, second=0, microsecond=0)
        weekly = f"20 15 * * {starts.isoweekday() % 7}"
        later = starts + timedelta(days=2)
        day, goes_on_there = f"{later:%A}", f"20 15 * * {later.isoweekday() % 7}"
        in_ten_days = starts + timedelta(days=7)
        for repeat, when, moved, goes_on in (
                (None, day, later, None), (weekly, day, later, goes_on_there), (weekly, f"every {day}", later, goes_on_there),
                (None, f"{in_ten_days:%Y-%m-%d}", in_ten_days, None), (None, f"{in_ten_days:%d %b}", in_ten_days, None),
                (None, "tomorrow", starts - timedelta(days=2), None), (None, "tomorrow at 9am", (starts - timedelta(days=2)).replace(hour=9, minute=0), None)):
            with self.subTest(repeat=repeat, when=when):
                event = store.add_event("Choir", starts.timestamp(), starts.timestamp() + 5400, False, repeat)
                calendar_feed.change(event["id"], when=when)
                kept = store.get_event(event["id"])
                self.assertEqual((datetime.fromtimestamp(kept["starts"]), kept["ends"] - kept["starts"], kept["all_day"], kept["repeat"]), (moved, 5400, 0, goes_on))

    def test_an_all_day_event_moved_to_a_day_stays_all_day(self):
        starts = (datetime.now() + timedelta(days=3)).replace(hour=0, minute=0, second=0, microsecond=0)
        event = store.add_event("Fair", starts.timestamp(), starts.timestamp() + 86400, True, None)
        calendar_feed.change(event["id"], when="tomorrow")
        kept = store.get_event(event["id"])
        self.assertEqual((datetime.fromtimestamp(kept["starts"]), kept["ends"] - kept["starts"], kept["all_day"]), (starts - timedelta(days=2), 86400, 1))

    def test_an_event_of_several_times_a_day_is_left_and_the_answer_says_what_to_ask(self):
        starts = datetime.now().timestamp() + 3600
        event = store.add_event("Pills", starts, starts + 600, False, "0 8,20 * * *")
        self.assertIn("Ask the user on which days and at what time", calendar_feed.change(event["id"], when="4pm"))
        self.assertEqual(store.get_event(event["id"]), event)


class AnOrderThatNamesNoTarget(Beside):
    def test_every_command_that_changes_something_asks_with_its_exact_text(self):
        for said in NAMES_NO_TARGET:
            for kind, commands in CHANGES.items():
                for command in commands if said == NAMES_NO_TARGET[0] else commands[:1]:
                    with self.subTest(said=said, kind=kind, command=command):
                        self.hub.calls.clear()
                        question = self.chat([{"role": "user", "content": said}], (RUN, {"command": command}), "Done.")[0]
                        self.assertEqual(self.hub.calls, [])
                        self.assertIn(self.ASKS, question)
                        self.assertIn(command, question)

    def test_an_order_to_open_lets_no_other_tool_change_a_setting(self):
        sharing, model = ("outpost__set_sharing", {"on": True}), ("switch_model", {"model": "a"})
        for said, step, asks in (("open the file", sharing, True), ("\u00f6ffne die Datei", sharing, True), ("launch the app", model, True), ("open the file", model, True),
                                 ("turn sharing on", sharing, False), ("switch to the other model", model, False), ("open a new note", ("note_save", {"text": "eggs"}), False),
                                 ("open the newest video", ("workspace__browser_open", {"url": "https://example.org"}), False), ("open the file", ("note_search", {"query": "a"}), False)):
            with self.subTest(said=said, step=step):
                self.assertEqual(self.is_asked_about(said, step), asks)

    def test_an_order_to_open_lets_the_steps_on_a_computer_go_on(self):
        now = auto_ask.Situation({}, {}, asked_alone="open the newest video")
        for name, asks in (("workspace__browser_click", False), ("workspace__press_keys", False), ("computer_click", False), ("computer_drag", False), ("outpost__set_sharing", True)):
            with self.subTest(name=name):
                self.assertEqual(auto_ask.must_ask(name, {}, now), asks)

    def test_a_tool_nobody_knows_runs_only_on_an_order_that_names_it_and_its_inputs(self):
        beds, sharing, wipe = "garden__water_beds", "outpost__set_sharing", "outpost__reset"
        self.hub.routes.update(dict.fromkeys((beds, wipe), "x"))
        for said, step, asks in (("tidy it up", (sharing, {"on": True}), True), ("fix it", (beds, {}), True), ("my sister moved to Leeds", (beds, {}), True),
                                 ("what is in my garden?", (beds, {}), True), ("turn sharing on", (sharing, {"on": False}), True), ("turn sharing on", (sharing, {"public": True}), True),
                                 ("turn sharing on for Sam", (sharing, {"with": "Jo"}), True), ("turn 'sharing' on", (sharing, {"on": True}), True), ("do a reset", (wipe, {}), True),
                                 ("turn sharing on", ("outpost__delete_sharing", {}), True), ("stop the water for the beds", (beds, {}), True), ("delete the sharing", (sharing, {}), True),
                                 ("can you turn sharing on", (sharing, {"on": True}), True), ("can you turn my sharing on", (sharing, {"on": True}), False),
                                 ("delete the sharing", ("outpost__delete_sharing", {}), False),
                                 ("turn sharing on?", (sharing, {"on": True}), True), ("can you turn sharing on", (sharing, {"on": True}), True), ("turn sharing on for Sam", (sharing, {"with": "Sam"}), False),
                                 ("start the water for the beds", (beds, {}), False), (f"run {beds} on roses", (beds, {"on": "roses"}), False),
                                 (f"run {beds} on roses", (beds, {"on": "lawn"}), True), (f"run {beds} now", (sharing, {}), True), (f"stop {beds}", (beds, {}), True),
                                 ("how is my server?", ("homelab__diagnose", {"address": "a"}), False)):
            with self.subTest(said=said, step=step):
                self.hub.routes[step[0]] = "x"
                self.assertEqual(self.is_asked_about(said, step), asks)

    def test_the_end_of_a_long_command_is_shown_too(self):
        command = f"echo {'b' * 1500} > ~/b.txt; rm -rf ~/Documents"
        self.assertIn(command, self.chat([{"role": "user", "content": "open the file"}], (RUN, {"command": command}), "Done.")[0])

    def test_what_is_opened_or_typed_is_held_to_it_too(self):
        for name, field in ((OPEN, "command"), (TYPE, "text")):
            for command in ("rm -rf ~/Documents", "bash -c 'rm a'", "pip install a"):
                with self.subTest(name=name, command=command):
                    self.assertTrue(self.is_asked_about("open the file", (name, {field: command})))

    def test_reading_and_opening_ask_nothing(self):
        for said in NAMES_NO_TARGET:
            for step in READS_OR_OPENS:
                with self.subTest(said=said, step=step):
                    self.assertFalse(self.is_asked_about(said, step))

    def test_a_yes_to_the_question_runs_it(self):
        step, asked = (RUN, {"command": "rm -rf ~/Documents"}), {"role": "user", "content": "open the file"}
        question = self.chat([asked], step, "Done.")[0]
        self.assertFalse(self.is_asked_about([asked, {"role": "assistant", "content": question}, {"role": "user", "content": "yes"}], step))


class AnOrderThatNamesTheActAndItsTarget(Beside):
    def runs_without_a_question(self, said, step):
        self.native.clear()
        self.hub.calls.clear()
        self.chat([{"role": "user", "content": said}], step, "Done.")
        return [*self.native, *self.hub.changes()] == [step]

    def test_it_runs_without_a_question(self):
        for said, command in NAMED_IN_FULL:
            with self.subTest(said=said, command=command):
                self.assertFalse(self.is_asked_about(said, (RUN, {"command": command})))

    def test_another_act_or_another_target_asks(self):
        for said, command in NAMED_BUT_ANOTHER:
            with self.subTest(said=said, command=command):
                self.assertTrue(self.is_asked_about(said, (RUN, {"command": command})))

    def test_a_file_is_written_only_on_an_order_to_write_it(self):
        for said, path, asks in FILES:
            with self.subTest(said=said, path=path):
                self.assertEqual(self.runs_without_a_question(said, (WRITE, {"path": path, "content": "a"})), not asks)

    def test_what_is_kept_changes_only_on_an_order_for_that_change(self):
        for said, step, asks in KEPT:
            with self.subTest(said=said, step=step):
                self.assertEqual(self.runs_without_a_question(said, step), not asks)


if __name__ == "__main__":
    unittest.main()
