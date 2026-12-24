import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

BIN = Path(__file__).resolve().parents[2] / "bin"
FIELDS = ("OWN_CALENDAR_URL", "OWN_CALENDAR_USER", "OWN_CALENDAR_PASSWORD", "OWN_DRIVE_URL", "OWN_DRIVE_USER",
          "OWN_DRIVE_PROXY_SECRET", "OWN_DRIVE_PUBLIC_URL", "OWN_TASKS_URL", "OWN_TASKS_KEY", "OWN_READ_LATER_URL",
          "OWN_READ_LATER_KEY", "OWN_KEEP_URL", "OWN_KEEP_KEY",
          "OWN_MAIL_SORTER_URL", "OWN_MAIL_SORTER_KEY", "OWN_API_WATCHTOWER_URL", "OWN_API_WATCHTOWER_KEY",
          "OWN_HOME_ASSISTANT_URL", "OWN_HOME_ASSISTANT_KEY", "OWN_HOME_ASSISTANT_DEVICES",
          "OWN_HOME_ASSISTANT_CHANGES", "OWN_HOME_ASSISTANT_THERMOSTATS")
SAVED = """OWN_CALENDAR_URL=http://calendar.example.test/dav/robin/personal/
OWN_CALENDAR_USER=robin
OWN_CALENDAR_PASSWORD=calendar-secret
OWN_CALENDAR_TIME_ZONE=Europe/London
# kept by hand
OWN_DRIVE_URL=http://drive.example.test
OWN_DRIVE_USER=robin
OWN_DRIVE_PROXY_SECRET=drive-secret
OWN_DRIVE_PUBLIC_URL=https://drive.example.test
OWN_TASKS_URL=http://tasks.example.test
OWN_TASKS_KEY=tasks-secret
SOMETHING_ELSE=left-alone
"""


class SetOwnApps(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "own-apps.env"

    def run_script(self, **answers):
        typed = "".join(f"{answers.get(field, '')}\n" for field in FIELDS)
        environment = {**os.environ, "OWN_APPS_LOCAL": "1", "SECRETS_FILE": str(self.file)}
        done = subprocess.run(["bash", str(BIN / "set-own-apps")], input=typed, text=True, capture_output=True, env=environment,
                              timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def saved_lines(self):
        return self.file.read_text().splitlines()

    def test_pressing_enter_everywhere_changes_nothing(self):
        self.file.write_text(SAVED)
        self.file.chmod(0o600)
        output = self.run_script()
        self.assertIn("Nothing changed.", output)
        self.assertEqual(self.file.read_text(), SAVED)

    def test_adding_one_app_keeps_every_other_line_including_unknown_ones(self):
        self.file.write_text(SAVED)
        self.run_script(OWN_KEEP_URL="http://keep.example.test", OWN_KEEP_KEY="keep-secret")
        lines = self.saved_lines()
        self.assertEqual(lines[:-2], SAVED.splitlines())
        self.assertEqual(lines[-2:], ["OWN_KEEP_URL=http://keep.example.test", "OWN_KEEP_KEY=keep-secret"])
        self.assertIn("OWN_CALENDAR_TIME_ZONE=Europe/London", lines)
        self.assertIn("# kept by hand", lines)
        self.assertIn("SOMETHING_ELSE=left-alone", lines)

    def test_home_assistant_is_saved_with_the_picked_devices_and_its_token_is_not_printed(self):
        output = self.run_script(OWN_HOME_ASSISTANT_URL="http://home.example.test:8123", OWN_HOME_ASSISTANT_KEY="home-secret",
                                 OWN_HOME_ASSISTANT_DEVICES="light.desk,climate.study", OWN_HOME_ASSISTANT_CHANGES="lock.front",
                                 OWN_HOME_ASSISTANT_THERMOSTATS="climate.study:17-21")
        self.assertEqual(self.saved_lines(), ["OWN_HOME_ASSISTANT_URL=http://home.example.test:8123", "OWN_HOME_ASSISTANT_KEY=home-secret",
                                              "OWN_HOME_ASSISTANT_DEVICES=light.desk,climate.study", "OWN_HOME_ASSISTANT_CHANGES=lock.front",
                                              "OWN_HOME_ASSISTANT_THERMOSTATS=climate.study:17-21"])
        self.assertNotIn("home-secret", output)
        self.assertIn("WARNING: heating, cooking, water, gas, locks", output)

    def test_changing_one_secret_keeps_the_others_and_replaces_in_place(self):
        self.file.write_text(SAVED)
        self.run_script(OWN_CALENDAR_PASSWORD="new-calendar-secret")
        expected = SAVED.replace("calendar-secret", "new-calendar-secret")
        self.assertEqual(self.file.read_text(), expected)

    def test_a_first_run_with_no_file_writes_only_what_was_typed(self):
        self.run_script(OWN_TASKS_URL="http://tasks.example.test", OWN_TASKS_KEY="tasks-secret")
        self.assertEqual(self.saved_lines(), ["OWN_TASKS_URL=http://tasks.example.test", "OWN_TASKS_KEY=tasks-secret"])

    def test_the_two_read_only_sources_are_saved_without_printing_their_keys(self):
        typed = {"OWN_MAIL_SORTER_URL": "http://sorter.example.test", "OWN_MAIL_SORTER_KEY": "sorter-secret",
                 "OWN_API_WATCHTOWER_URL": "http://watchtower.example.test", "OWN_API_WATCHTOWER_KEY": "watchtower-secret"}
        output = self.run_script(**typed)
        self.assertEqual(self.saved_lines(), [f"{name}={value}" for name, value in typed.items()])
        self.assertNotIn("-secret", output)

    def test_the_saved_file_is_private_even_after_a_wider_leftover_temp_file(self):
        self.file.write_text(SAVED)
        leftover = Path(str(self.file) + ".tmp")
        leftover.write_text("stale")
        leftover.chmod(0o644)
        self.run_script(OWN_TASKS_KEY="another-secret")
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o600)
        self.assertFalse(leftover.exists())

    def test_secrets_are_not_printed(self):
        self.file.write_text(SAVED)
        output = self.run_script(OWN_TASKS_KEY="another-secret", OWN_CALENDAR_PASSWORD="new-calendar-secret")
        for secret in ("another-secret", "new-calendar-secret", "calendar-secret", "tasks-secret", "drive-secret"):
            self.assertNotIn(secret, output)


class WhatLeavesTheBrainContainer(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "own-apps.env"
        self.file.write_text(SAVED)

    def shown(self):
        done = subprocess.run(["python3", str(BIN / "merge-own-apps"), str(self.file), "--show"], capture_output=True, text=True,
                              timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.splitlines()

    def test_the_view_has_addresses_and_user_names_but_no_secret_and_no_unknown_line(self):
        shown = self.shown()
        self.assertIn("OWN_TASKS_URL=http://tasks.example.test", shown)
        self.assertIn("OWN_CALENDAR_USER=robin", shown)
        self.assertIn("OWN_TASKS_KEY=<set>", shown)
        text = "\n".join(shown)
        for secret in ("calendar-secret", "drive-secret", "tasks-secret", "left-alone", "Europe/London"):
            self.assertNotIn(secret, text)

    def test_the_view_shows_which_home_devices_were_picked_but_not_the_token(self):
        picked = ["OWN_HOME_ASSISTANT_DEVICES=light.desk,climate.study", "OWN_HOME_ASSISTANT_CHANGES=lock.front",
                  "OWN_HOME_ASSISTANT_THERMOSTATS=climate.study:17-21"]
        self.file.write_text("\n".join(["OWN_HOME_ASSISTANT_KEY=home-secret", *picked]) + "\n")
        self.assertEqual(self.shown(), ["OWN_HOME_ASSISTANT_KEY=<set>", *picked])

    def test_the_merge_runs_without_the_script_file_when_given_as_a_command(self):
        script = (BIN / "merge-own-apps").read_text()
        done = subprocess.run(["python3", "-c", script, str(self.file), "--show"], capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("OWN_TASKS_URL=http://tasks.example.test", done.stdout)

    def test_a_wrong_call_changes_nothing(self):
        done = subprocess.run(["python3", str(BIN / "merge-own-apps"), str(self.file), "--other"], capture_output=True, text=True,
                              timeout=30)
        self.assertEqual(done.returncode, 2)
        self.assertEqual(self.file.read_text(), SAVED)


if __name__ == "__main__":
    unittest.main()
