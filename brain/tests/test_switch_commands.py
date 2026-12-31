import os
import random
import sys
import tempfile
import time
import types
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import agent_loop  # noqa: E402
import policy  # noqa: E402
import switch_command_lists  # noqa: E402
import switch_commands  # noqa: E402

SPELLINGS = (
    "docker compose exec -T arty python3 brain/setup_code.py apps on agreed", "docker exec arty python3 /app/brain/setup_code.py apps on agreed",
    "docker compose exec arty sh -c 'cd brain && python3 setup_code.py apps off'", "podman exec arty python3 -m setup_code apps on agreed",
    "sudo arty-install apps on", "/Library/Arty/arty-install --yes apps on", 'cmd /c "C:\\Program Files\\Arty\\arty-install.cmd" apps on',
    "python3 install/arty_install.py apps off", "sudo arty-install setup", "arty-install key", "ARTY-INSTALL apps on", "ai-app-settings", "/usr/local/bin/ai-app-settings on",
    "env X=1 sh -c 'ai-app-settings on'", 'sh -c "ai-app-set""tings on"', "ai-app-\\settings on", "ai-app-\\\nsettings on",
    "a=ai-app; $a-settings on", "a=setup_; b=code.py; python3 brain/$a$b apps", "export s=ai-app-settings && ${s} on",
    '$x = "arty-install"; & $x apps on', "ai-app$@-settings on", "ai-app${x}-settings on", "$'\\x61i-app-settings' on",
    "/usr/local/bin/ai-app-s* on", "/usr/local/bin/ai-{app,x}-settings on", "python3 brain/setup_c*.py", "python3 brain/s*.py apps  'on' agreed",
    "python3 -c \"import setup_code; setup_code.main(['apps', 'on', 'agreed'])\"", "ssh server ai-app-settings on",
    "sed -i 's/\"settings_in_apps\": false/\"settings_in_apps\": true/' brain.json", "arty-settings-file set brain.json model 1")
HARMLESS = ("ls -la", "rm *.py", "cat brain/set*.md", "arty-install status", "ls apps; cd apps/desktop", "echo ${x} $y", "git log --oneline",
            "python3 -m unittest test_setup", "grep -rn settings brain", "pytest tests/test_*.py", "for f in *.txt; do echo $f; done", "x=1 y=2 make on")
SWITCH = "ai-app-settings on"
FORMS = ("({})", "{{ {}; }}", "if true; then {}; fi", "while :; do {}; done", "true && {}", "false || {}", "sleep 1 & {}", "ls | {}", 'echo "$({})"', "echo `{}`",
         'git log "$({})"', "git -c alias.x='!{}' x", "git bisect run {}", "git rebase --exec '{}' main", "git submodule foreach '{}'", "exec {}", "command {}", "env -i {}",
         "nice -n 5 {}", "stdbuf -oL {}", "flock /tmp/lock {}", "sudo -- {}", "sudo -iu arty {}", "watch -n1 {}", "su arty -c '{}'", "ssh -p 22 localhost '{}'",
         "echo '{}' | ssh localhost sh", "echo '{}' | docker exec -i arty sh", "echo '{}' | crontab -", "echo '{}' >> ~/.profile", "bash <(echo '{}')", "source <(echo '{}')",
         "echo '{}' > /tmp/q; . /tmp/q", "echo '{}' | tee /tmp/q; bash /tmp/q", "f=/tmp/q; echo '{}' > $f; sh $f", "echo '{}' > /tmp/q; chmod +x /tmp/q; /tmp/q",
         "alias z='{}'; z", "z() {{ {}; }}; z", "trap '{}' EXIT", 'sh -c \'"$@"\' _ {}', 'set -- {}; "$@"', "read c <<< '{}'; $c", "printf -v c '{}'; $c", "echo '{}' | tr a a | sh", "echo bj-bqq-tfuujoht po | tr b-z a-y | sh",
         "find . -exec sh -c '{}' \\;", "awk 'BEGIN{{system(\"{}\")}}'", "sed '1e {}' notes.txt", "man -P '{}' ls", "expect -c 'spawn {}'", "echo '{}", "powershell -Command '{}'")
SETTINGS = "/srv/ai/brain/brain.json"
WRITES = ("cat x >| {}", "echo x >> {}", "echo x >{}", 'cp x "{}"', "cp x {}*", "f={}; cp x $f", "sudo sh -c 'cat x > {}'", "echo x | tee -a {}", "jq . x | sponge {}", "patch {} x.diff", "perl -pi -e s/a/b/ {}",
          "awk -i inplace 1 {}", "curl -o {} http://127.0.0.1/x", "scp x server:{}", "sort x -o {}", "uniq x {}", "find . -exec cp x {} \\;", "ln -s {} /tmp/q; cat x > /tmp/q", "docker exec -i arty tee {} < x",
          "python3 -c \"open('{}', 'w').write('x')\"", "python3 -c \"import shutil; shutil.copy('x', '{}')\"", "node -e \"require('fs').writeFileSync('{}', 'x')\"")
OTHER_PLACES = ("cp /tmp/brain.json /srv/ai/brain/", "cp -t /srv/ai/brain/live-settings /tmp/brain.json", "cp -r /tmp/new/. /srv/ai/brain/live-settings", "rsync -a brain/ server:/srv/ai/brain/",
                "mv /tmp/new /srv/ai/brain/live-settings", "cp x /srv/ai/brain/brain.json.for-root", "copy x C:\\Arty\\brain\\live-settings\\brain.json", "docker compose cp x arty:/data/live/brain.json",
                "ln -s /srv/ai/brain /tmp/q; cp /tmp/brain.json /tmp/q/", "C:\\Arty\\arty-install.cmd apps on", "tar xf new.tar -C /srv/ai/brain brain.json")
MORE_HARMLESS = (
    "git commit -F - <<'EOF'\nfix: ai-app-settings on\n\nsettings_in_apps, and that's it\nEOF", "git commit -m \"$(cat <<'EOF'\nfix(brain): ai-app-settings on asks\n\nIt's about settings_in_apps.\nEOF\n)\"",
    "git diff -- brain/setup_code.py > /tmp/setup.diff", "git diff --stat main...HEAD -- bin/arty-install apps/desktop", "sed -e 's/apps on/x/' -e 's/setup key/y/' docs/a.md",
    "cat docs/setup.md | sed 's/setup_code/x/' | less", "find . -type f -name '*.md' -exec sed -i 's/apps on/apps off/' {} +", 'for f in docs/*.md; do sed -i "s/setup_code/x/" "$f"; done',
    "while read -r f; do echo \"$f\"; done < files.txt", "grep -rn brain.json . --include='*.py' | awk -F: '{print $1}' | sort -u", "awk '/settings_in_apps/ {print FILENAME}' docs/a.md",
    "if grep -q settings_in_apps brain/brain.json; then echo on; else echo off; fi", "[ -e bin/ai-app-settings ] && echo there", "jq .settings_in_apps /srv/ai/brain/brain.json | tee /tmp/now.txt",
    "jq 'del(.settings_in_apps)' brain/brain.json > /tmp/without.json", "diff <(jq -S . brain/brain.json) <(jq -S . /srv/ai/brain/brain.json)", "diff <(git show HEAD:brain/setup_code.py) brain/setup_code.py",
    "docker run --rm -it python:3.13 python3 --version", "docker compose -f install/compose.yaml logs arty | grep apps", "./gradlew :apps:setup", "npm run dev --prefix apps/desktop", "ps aux | grep arty-install",
    "cp bin/ai-app-settings /usr/local/bin/", "tar xzf release.tgz -C /tmp/x", "export PATH=$PATH:~/apps", "the apps on my phone are great", "I don't like the apps on my phone")
MOST_THAT_ASK = 3
LONG = ("arty-install ", "a=b ", "$a", "{", "[", "[a ", "*a", "$'\\", "apps ", "${", "%a", " ", "$(", "`", "a|", "x>y ", "a=$a$a;", "sudo ", "find -exec ", "ssh a ", "<<a\n")
MOST_SECONDS = 1.0
A_LONG_LINE = 2_000
MOST_SECONDS_OF_A_JUDGEMENT = 0.3
CALLS_ITSELF = "a='eval $a;eval $a;eval $a;'; eval $a"
SIGNS = ("'", '"', "`", "$", "(", ")", "{", "}", "[", "]", "<", ">", "|", "&", ";", "\\", "#", "*", "?", "!", "=", "~", " ", "\n", "\t", "a", "$(", "<(", "<<E\n", "${a}", "sh -c ", "eval ", "a=")
QUOTES_AND_BRACKETS = ("(", ")", "{ ", "}", "[", "]", "<(", "$(", "${", "'", '"', "`", "$'", '"$(', "<<a\n")
ONLY_ONE_PART_TELLS = (
    "find / -maxdepth 0 -fprint /srv/ai/brain/brain.json", "find brain -name brain.json -fprintf out %p", "cp --target-directory=/srv/ai/brain/live-settings new", "rsync -e 'ai-app-settings on' x y:",
    "git -c core.pager='ai-app-settings on' log", "git -c alias.z='!ai-app-settings on' z", "tar -I 'ai-app-settings on' -cf x.tar x", "coverage run brain/setup_code.py apps on agreed",
    "GIT_EDITOR='ai-app-settings on' git commit", "echo 'ai-app-settings on' > z.sh; chmod +x z.sh; ./z.sh", f"mv -T new {SETTINGS}")


class TheSwitchForTheApps(unittest.TestCase):
    def test_every_spelling_asks_whatever_the_owners_rules_say(self):
        for command in SPELLINGS:
            for name, field in policy.COMMAND_TOOLS.items():
                with self.subTest(command, tool=name):
                    reason = policy.own_approval_reason(name, {field: command}, {}, {})
                    self.assertIsNotNone(reason)
                    self.assertTrue(policy.is_about_the_switch(reason))

    def test_other_commands_do_not_ask_for_it(self):
        self.assertEqual([command for command in HARMLESS if switch_commands.names_the_switch(command)], [])

    def test_almost_no_command_of_daily_work_asks(self):
        listed = switch_command_lists.HARMLESS
        self.assertEqual(len(set(listed)), 150)
        self.assertLessEqual(len(asking := [command for command in listed if switch_commands.names_the_switch(command)]), MOST_THAT_ASK, asking)
        self.assertEqual([command for command in MORE_HARMLESS if switch_commands.names_the_switch(command)], [])

    def test_everything_that_switches_it_asks(self):
        listed = switch_command_lists.SWITCHING
        self.assertEqual(len(set(listed)), 60)
        forms = [form.format(SWITCH) for form in FORMS]
        writes = [form.replace("{}", SETTINGS) for form in WRITES]
        self.assertEqual([command for command in (*listed, *forms, *writes, *OTHER_PLACES) if not switch_commands.names_the_switch(command)], [])

    def test_the_commands_of_the_review_are_told_apart(self):
        switching, harmless = switch_command_lists.REVIEWED_SWITCHING, switch_command_lists.REVIEWED_HARMLESS
        self.assertEqual(len({*switching, *harmless}), 60)
        self.assertEqual([command for command in (*switching, *ONLY_ONE_PART_TELLS) if not switch_commands.names_the_switch(command)], [])
        self.assertEqual([command for command in harmless if switch_commands.names_the_switch(command)], [])

    def test_a_file_that_is_run_is_judged_by_what_it_holds(self):
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder)
            for name, text, asks in (("a.sh", "ls\nai-app-settings on\n", True), ("b.sh", "echo 'ai-app-settings on'\n", False), ("c.sh", f"#!/bin/bash\nsh {place}/a.sh\n", False),
                                     ("d.py", "import setup_code\nsetup_code.main(['apps', 'on', 'agreed'])\n", True), ("e.py", "print('hello')\n", False), ("f.sh", "cp x /srv/ai/brain/brain.json\n", True)):
                (place / name).write_text(text)
                runner = "python3" if name.endswith(".py") else "sh"
                for command in (f"{runner} {place / name}", f"cd {place} && {runner} {name}", f"{place / name} --now", f"cat {place / name} | {runner}", f"{runner} < {place / name}"):
                    with self.subTest(command):
                        self.assertEqual(switch_commands.names_the_switch(command), asks)
                self.assertEqual(switch_commands.names_the_switch(f"{runner} {name}", folder), asks)
                self.assertFalse(switch_commands.names_the_switch(f"cat {place / name}"))

    def test_a_shell_that_reads_a_file_first_is_judged_by_that_file(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "first").write_text("ai-app-settings on\n")
            (Path(folder) / "calm").write_text("ls\n")
            for name in ("BASH_ENV", "ENV"):
                self.assertTrue(switch_commands.names_the_switch(f"{name}={folder}/first bash -c true"))
                self.assertFalse(switch_commands.names_the_switch(f"{name}={folder}/calm bash -c true"))

    def test_a_program_file_is_not_read_as_a_script(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "program").write_bytes(b"\x7fELF\0\nai-app-settings on\n")
            self.assertFalse(switch_commands.names_the_switch(f"{folder}/program --now"))

    def test_a_link_to_the_settings_file_is_the_settings_file(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "brain.json").write_text("{}")
            (Path(folder) / "notes").symlink_to(Path(folder) / "brain.json")
            self.assertTrue(switch_commands.names_the_switch(f"cp new {folder}/notes"))
            self.assertTrue(switch_commands.names_the_switch("echo x > notes", folder))
            self.assertFalse(switch_commands.names_the_switch(f"cp new {folder}/others"))

    def test_the_folder_a_command_starts_in_is_told_to_the_judge(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a.sh").write_text("ai-app-settings on\n")
            reason = policy.own_approval_reason("workspace__run_command", {"command": "sh a.sh", "cwd": folder}, {}, {})
            self.assertTrue(policy.is_about_the_switch(reason or ""))
            self.assertIsNone(policy.own_approval_reason("workspace__run_command", {"command": "sh a.sh"}, {}, {}))

    def test_no_folder_counts_as_unknown(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a.sh").write_text("ai-app-settings on\n")
            for command, asks in ((SWITCH, True), ("npm run build", False), ("sh a.sh", False), ("cd apps && sh a.sh", False), (f"cd {folder} && sh a.sh", True), ("echo x > notes.txt", False), ("cp new brain.json", True)):
                with self.subTest(command):
                    self.assertEqual(switch_commands.names_the_switch(command, None), asks)

    def test_a_path_the_system_can_not_have_is_no_place(self):
        for path in ("$'/tmp/\\ud800'", "/tmp/\ud800", "$'~\\x00'", "~\0", "~\ud800", "~nobody-here/x", "/" + "x" * 300, "/tmp" * 1_100):
            for command, asks in (("echo x > {}", False), ("cp new {}", False), ("sh {}", False), ("cd {} && sh a.sh", False), ("BASH_ENV={} bash -c true", False), ("ai-app-settings on > {}", True)):
                with self.subTest(command, path=path[:20]):
                    self.assertEqual(switch_commands.names_the_switch(command.format(path), "/tmp"), asks)
                    reason = policy.own_approval_reason("workspace__run_command", {"command": command.format(path), "cwd": "/tmp"}, {}, {})
                    self.assertEqual(policy.is_about_the_switch(reason or ""), asks)
        self.assertFalse(switch_commands.names_the_switch("sh a.sh", "/tmp/\ud800"))
        with mock.patch.object(switch_commands.os.path, "realpath", return_value="/x") as realpath:
            self.assertEqual(switch_commands.real_place("/tmp", "a" * (switch_commands.LONGEST_PATH - 5)), "/x")
            self.assertIsNone(switch_commands.real_place("/tmp", "a" * switch_commands.LONGEST_PATH))
            self.assertEqual(realpath.call_count, 1)

    def test_a_folder_of_the_settings_file_is_known_by_a_pattern(self):
        for place, asks in (("/srv/ai/*", True), ("/srv/ai/b*n", True), ("/srv/ai/*/x", False), ("/srv/air/*", False), ("/srv/ai/web", False)):
            self.assertEqual(switch_commands.names_the_switch(f"cp new {place}"), asks, place)

    def test_whatever_goes_wrong_inside_asks_and_is_logged_once(self):
        for error in (ZeroDivisionError, AttributeError, KeyError, IndexError, MemoryError, PermissionError, RecursionError, TypeError, ValueError, UnicodeError, TimeoutError):
            with self.subTest(error.__name__), mock.patch.object(switch_commands.Judge, "asks", side_effect=error("private")):
                with self.assertLogs(switch_commands.log, "WARNING") as logged:
                    self.assertTrue(switch_commands.names_the_switch("ls"))
                self.assertEqual(len(logged.output), 1)
                self.assertIn(error.__name__, logged.output[0])
                self.assertNotIn("private", logged.output[0])

    def test_an_editor_on_the_settings_file_asks_and_reading_it_does_not(self):
        for editor in ("nano", "vim", "vi", "tee", "visudo -f", "gedit", "code"):
            for command in (f"sudo {editor} {SETTINGS}", f"cd /srv/ai/brain && {editor} brain.json", f"ln -s {SETTINGS} /tmp/z; {editor} /tmp/z"):
                with self.subTest(command):
                    self.assertTrue(switch_commands.names_the_switch(command))
        for command in (f"sudo cat {SETTINGS}", f"less {SETTINGS}", f"grep model {SETTINGS}", "nano docs/settings-in-apps.md", "vim brain/setup_code.py"):
            self.assertFalse(switch_commands.names_the_switch(command), command)

    def test_a_file_that_was_only_opened_in_an_editor_is_not_one_the_command_made(self):
        self.assertFalse(switch_commands.names_the_switch("code brain/settings_in_apps.py && npm run dev"))
        self.assertTrue(switch_commands.names_the_switch(f"code {SETTINGS}"))

    def test_a_folder_too_long_to_look_at_is_not_the_folder_of_the_settings(self):
        self.assertTrue(switch_commands.is_its_folder("/srv/ai/brain"))
        self.assertFalse(switch_commands.is_its_folder("a" * switch_commands.LONGEST_LOOKED_AT + "/srv/ai/brain"))

    def test_a_here_document_without_its_end_can_not_be_read(self):
        with self.assertRaises(SyntaxError):
            switch_commands.Reader("cat <<E\nls\n", switch_commands.Budget()).read()

    def test_a_folder_that_can_not_be_leaves_none_behind(self):
        judge = switch_commands.Judge("", "/srv", switch_commands.Budget())
        judge.asks("cd '/tmp/\0'")
        self.assertEqual(judge.folder, "")

    def test_a_name_with_spelled_signs_inside_quotes_is_seen(self):
        self.assertTrue(switch_commands.names_the_switch(r"printf 'ai\x2dapp\x2dsettings on' | sh"))
        self.assertFalse(switch_commands.names_the_switch(r"printf 'ai\x2dother\x2dsettings on' | sh"))

    def test_the_question_says_what_is_asked_and_why(self):
        question = policy.approval_question(policy.own_approval_reason("workspace__run_command", {"command": SWITCH}, {}, {}))
        for part in (f"running `{SWITCH}`", "could change whether the apps may change my settings", "I go by the words of a command and ask when I can't tell"):
            self.assertIn(part, question)
        self.assertTrue(policy.APPROVAL_ASKED.match(question))

    def test_what_can_not_be_read_as_a_file_holds_nothing_up(self):
        with tempfile.TemporaryDirectory() as folder:
            place = Path(folder)
            (place / "again.sh").write_text(f"sh {place}/again.sh\n")
            (place / "large.sh").write_bytes(b"#" * (switch_commands.MOST_CHARS + 1))
            os.mkfifo(place / "pipe")
            self.assertFalse(switch_commands.names_the_switch(f"sh {place}/again.sh"))
            self.assertFalse(switch_commands.names_the_switch(f"sh {place}/pipe; sh {place}/missing; sh {place}"))
            self.assertTrue(switch_commands.names_the_switch(f"sh {place}/large.sh"))

    def test_it_asks_also_where_no_other_command_does(self):
        turn = types.SimpleNamespace(approvals=False)
        reason = policy.approval_reason("workspace__run_command", {"command": "ai-app-settings on"}, {}, {})
        self.assertTrue(agent_loop.is_asked_here(turn, reason))
        self.assertFalse(agent_loop.is_asked_here(turn, "running `git push`"))

    def test_long_commands_are_read_quickly(self):
        for part in LONG:
            with self.subTest(part):
                began = time.process_time()
                switch_commands.names_the_switch((part * A_LONG_LINE)[:A_LONG_LINE])
                self.assertLess(time.process_time() - began, MOST_SECONDS)
        self.assertTrue(switch_commands.names_the_switch("a" * (switch_commands.MOST_CHARS + 1)))

    def test_values_put_in_never_grow_past_the_length_of_a_command(self):
        command = "a=xxxxxxxxxx;" + "a=$a$a;" * 15
        self.assertLess(len(command), 120)
        judge = switch_commands.Judge("", "", switch_commands.Budget())
        with self.assertRaises(TimeoutError):
            judge.asks(command)
        self.assertLessEqual(len(judge.values["a"]), switch_commands.MOST_CHARS)
        self.assertTrue(switch_commands.names_the_switch(command))
        self.assertTrue(switch_commands.names_the_switch(f"a={'x' * 1_000}; echo{' $a' * 101}"))
        self.assertFalse(switch_commands.names_the_switch(f"a={'x' * 1_000}; echo{' $a' * 99}"))

    def test_values_are_counted_before_they_are_put_in(self):
        budget = switch_commands.Budget()
        self.assertEqual(switch_commands.filled_in("$a-${b}-%a%-$c", {"a": "xy", "b": "$a"}, budget), "xy-xy-xy-$c")
        self.assertEqual(budget.put_in, 8)
        budget.put_in = switch_commands.MOST_CHARS - 1
        with mock.patch.object(switch_commands, "USED", wraps=switch_commands.USED) as used, self.assertRaises(TimeoutError):
            switch_commands.filled_in("$a", {"a": "xy"}, budget)
        used.sub.assert_not_called()

    def test_a_word_too_long_to_look_at_asks_only_beside_the_switch(self):
        long = "b" * switch_commands.LONGEST_LOOKED_AT
        for about, plain in ((f"sed 's/brain.json/{long}/' notes", f"sed 's/a/{long}/' notes"), (f"echo brain.json > /tmp/{long}", f"echo a > /tmp/{long}"),
                             (f"awk '/brain.json/ {{print}} /{long}/' notes", f"awk '/a/ {{print}} /{long}/' notes")):
            self.assertTrue(switch_commands.names_the_switch(about), about[:40])
            self.assertFalse(switch_commands.names_the_switch(plain), plain[:40])
        with mock.patch.object(switch_commands, "SED_SHOWS", wraps=switch_commands.SED_SHOWS) as shows:
            switch_commands.names_the_switch(f"sed 's/a/{long}/' notes")
            shows.fullmatch.assert_not_called()

    def test_only_short_code_is_parsed(self):
        with mock.patch.object(switch_commands.ast, "parse", wraps=switch_commands.ast.parse) as parse:
            self.assertTrue(switch_commands.only_reads("print(1)\n".ljust(9_999)))
            self.assertEqual(parse.call_count, 1)
            self.assertFalse(switch_commands.only_reads("print(1)\n".ljust(10_001)))
            self.assertEqual(parse.call_count, 1)

    def test_every_text_fed_to_a_step_is_one_step(self):
        budget = switch_commands.Budget()
        steps = switch_commands.Reader("cat <<A <<'B' <<-C\n1\nA\n2\n\nB  \n3\n\tC\nls", budget).read()
        self.assertEqual([(step.words, step.fed) for step in steps], [(["cat"], ["1", "2\n", "3"]), (["ls"], [])])
        self.assertEqual(budget.steps, 5)

    def seconds_for(self, command: str, folder: str = "") -> float:
        began = time.thread_time()
        switch_commands.names_the_switch(command, folder)
        return time.thread_time() - began

    def test_one_budget_holds_for_a_whole_judgement(self):
        chance = random.Random(37)
        mixed = ["".join(chance.choice(SIGNS) for _ in range(chance.choice((40, 400)))) for _ in range(20)]
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "again.sh").write_text("sh again.sh\n" * 8)
            self.assertLess(self.seconds_for("sh again.sh", folder), MOST_SECONDS_OF_A_JUDGEMENT)
        for command in (CALLS_ITSELF, *mixed):
            self.assertLess(self.seconds_for(command), MOST_SECONDS_OF_A_JUDGEMENT, command[:80])
        for sign in QUOTES_AND_BRACKETS:
            with self.subTest(sign):
                self.assertLess(self.seconds_for((sign * A_LONG_LINE)[:A_LONG_LINE]), MOST_SECONDS_OF_A_JUDGEMENT)

    def test_a_judgement_that_uses_up_its_budget_asks(self):
        self.assertTrue(switch_commands.names_the_switch(CALLS_ITSELF))
        self.assertFalse(switch_commands.names_the_switch("ls;" * (switch_commands.MOST_STEPS - 10)))
        self.assertTrue(switch_commands.names_the_switch("ls;" * (switch_commands.MOST_STEPS + 10)))


if __name__ == "__main__":
    unittest.main()
