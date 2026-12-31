import socket
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import arty_code_reports  # noqa: E402

import arty_code  # noqa: E402
import arty_code_checks  # noqa: E402
import arty_code_jobs  # noqa: E402
import arty_code_keeper  # noqa: E402
import arty_code_request  # noqa: E402
import arty_code_server  # noqa: E402
import arty_code_verdict  # noqa: E402
import arty_code_worker  # noqa: E402
import secret_scrub  # noqa: E402

SHOP = "/srv/projects/web shop"
MEGABYTE = 1_000_000
MOST_SECONDS = 0.2
LONGEST_LINE = arty_code_verdict.MOST_LINE_CHARS


def ending_of(said, **event):
    listener = arty_code_worker.Listener(unittest.mock.Mock(), SHOP)
    listener.hear({"type": "result", "is_error": False, "result": said, **event})
    return listener.ending


class WhatItsReportSays(unittest.TestCase):
    def test_only_a_verdict_of_done_without_a_remark_is_called_finished(self):
        for said in arty_code_reports.FINISHED:
            with self.subTest(said[:80]):
                self.assertEqual((ending_of(said).state, ending_of(said).why), (arty_code_worker.DONE, ""))

    def test_any_other_verdict_is_shown_in_its_own_words(self):
        for said, line in arty_code_reports.IN_DOUBT.items():
            with self.subTest(said[:80]):
                self.assertEqual((ending_of(said).state, ending_of(said).why), (arty_code_worker.NOT_ALL_DONE, f'ArtyCode says: "{line}".'))

    def test_every_done_word_and_every_remark(self):
        for word in ("done", "complete", "completed", "finished", "success", "succeeded", "passed", "ok"):
            self.assertEqual(arty_code_verdict.line_in_doubt(f"Status: {word}"), "")
        for remark in ("not", "no longer", "but", "except", "partial", "partially", "partly", "blocked", "failed", "failing", "untested", "unverified",
                       "incomplete", "unfinished", "todo", "missing"):
            self.assertEqual(arty_code_verdict.line_in_doubt(f"Status: done, {remark} x"), f"done, {remark} x")

    def test_the_card_starts_with_its_line_and_never_calls_the_job_finished(self):
        words = arty_code_jobs.ending_words(ending_of("Fixed.\nOutcome: DONE, tests not passing"), SHOP, [], "")
        self.assertEqual(words.split("\n\n")[:2], ['ArtyCode says: "DONE, tests not passing".', 'It reported: "Fixed.\nOutcome: DONE, tests not passing"'])
        self.assertNotIn(arty_code_jobs.FINISHED, words)
        self.assertTrue(arty_code_jobs.ending_words(ending_of("Outcome: DONE"), SHOP, [], "").startswith(arty_code_jobs.FINISHED))

    def test_private_parts_of_the_shown_line_are_hidden(self):
        key = "sk-" + "Ab1" * 12
        for told, shown in ((f"PARTIAL, {key} is wrong", f"PARTIAL, {secret_scrub.MASK} is wrong"), ("PARTIAL, see /home/ann/x.log", "PARTIAL, see x.log"),
                            ("/home/ann/x is missing", "x is missing"), (r"PARTIAL, C:\Users\ann\x is left", "PARTIAL, x is left"),
                            (f"PARTIAL, {SHOP}/src/app.py is left", "PARTIAL, src/app.py is left"), ("BLOCKED by nas.lan", f"BLOCKED by {secret_scrub.MASK}")):
            for said in (f"Outcome: {told}", f"Outcome\n\n{told}", f"| Task | Outcome |\n|---|---|\n| | {told} |"):
                with self.subTest(said):
                    self.assertEqual(ending_of(said).why, f'ArtyCode says: "{shown}".')

    def test_a_hostile_line_is_shown_short_and_without_odd_signs(self):
        self.assertEqual(ending_of("Outcome: PAR\x1b[2J\u202eTIAL\x00").why, 'ArtyCode says: "PAR[2JTIAL".')
        why = ending_of("Outcome: " + "PARTIAL, " * MEGABYTE).why
        self.assertLess(len(why), arty_code_worker.OWN_WORDS_CHARS + 30)
        self.assertTrue(why.endswith('...".'))

    def test_too_many_verdicts_to_read_are_never_done(self):
        most = arty_code_verdict.MOST_VERDICTS
        self.assertEqual(ending_of("Outcome: DONE\n" * most).state, arty_code_worker.DONE)
        self.assertEqual(ending_of("Outcome: DONE\n" * (most + 1)).why, 'ArtyCode says: "...".')

    def test_a_verdict_in_the_middle_of_a_very_long_report_counts_and_the_word_alone_does_not(self):
        filler = "It reads the page again.\n" * 4_000
        for between, line in (("**PARTIAL**\n", "PARTIAL"), ("Outcome: Not done\n", "Not done"), ("## Outcome\n\nNot done\n", "Not done"),
                              ("The partial page and the outcome of blocked mail.\n", "")):
            with self.subTest(between):
                self.assertEqual(arty_code_verdict.line_in_doubt(filler + between + filler + "Outcome: DONE"), line)

    def test_a_verdict_far_down_a_long_report_counts(self):
        filler = "It reads the page again.\n" * 20_000
        for said in (filler + "Outcome: PARTIAL", "Outcome: PARTIAL\n" + filler, filler + "Outcome: PARTIAL\n" + filler):
            self.assertEqual(ending_of(said).state, arty_code_worker.NOT_ALL_DONE)

    def test_a_million_letters_are_read_in_no_time(self):
        for unit in ("_", "*", " ", ":", "\n", "|", "-\n", "z", "Outcome:\n", "outcome: done\n", "|outcome|\n|-|\n|done|\n\n", "|outcome|\n|-|\n", "|a|\n|-|\n", "DONE\n",
                     "outcome\n*\n", "a|b\n", "no "):
            for lead in ("", "Outcome: ", "Outcome: DONE\n", "|outcome|\n|-|\n"):
                with self.subTest(unit=unit, lead=lead):
                    said = lead + (unit * MEGABYTE)[:MEGABYTE] + "."
                    began = time.thread_time()
                    ending = ending_of(said)
                    self.assertLess(time.thread_time() - began, MOST_SECONDS)
                    self.assertLess(len(ending.said), MEGABYTE / 2)
                    began = time.thread_time()
                    arty_code_checks.cleaned(said, arty_code_jobs.REPORT_CHARS)
                    self.assertLess(time.thread_time() - began, MOST_SECONDS)

    def test_last_words_of_a_million_letters_are_read_in_no_time(self):
        listener = arty_code_worker.Listener(unittest.mock.Mock(), "/")
        listener.hear({"type": "text", "text": "a: " * (MEGABYTE // 3)})
        began = time.thread_time()
        listener.hear({"type": "ended"})
        self.assertLess(time.thread_time() - began, MOST_SECONDS)

    def test_a_plan_that_makes_no_sense_is_left_out(self):
        for plan in ({"steps_done": "1", "steps_total": 3}, {"steps_done": 1, "steps_total": "3"}, {"steps_done": None, "steps_total": 3}, {}, [1, 3], "1 of 3"):
            with self.subTest(plan):
                self.assertEqual(ending_of("Fixed.", plan=plan).state, arty_code_worker.DONE)


class HowFarItIsRead(unittest.TestCase):
    def line(self, said):
        return arty_code_verdict.line_in_doubt(said)

    def test_every_row_of_a_table_is_read(self):
        rows = "| Task | Outcome |\n|---|---|\n" + "| a | DONE |\n" * 200
        self.assertEqual(self.line(rows), "")
        self.assertEqual(self.line(rows + "| logout | PARTIAL |"), "logout | PARTIAL")

    def test_the_limit_of_a_line(self):
        self.assertEqual(self.line("Outcome: DONE" + " " * LONGEST_LINE + "not"), "")
        self.assertEqual(self.line("Outcome: DONE" + " " * (LONGEST_LINE - 20) + "not")[-3:], "not")
        self.assertEqual(self.line("Outcome:" + " " * LONGEST_LINE + "DONE"), "Outcome")

    def test_a_label_far_into_a_long_line_is_running_text(self):
        self.assertEqual(self.line("x " * LONGEST_LINE + "Outcome: PARTIAL\nOutcome: DONE"), "")

    def test_a_row_without_the_column_is_in_doubt(self):
        self.assertEqual(self.line("| Task | Outcome |\n|---|---|\n| login |"), "login")


class WhichFolderAndWhichProcess(unittest.TestCase):
    def test_a_path_is_not_found_in_the_middle_of_another(self):
        shop = str(Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "webshop")
        Path(shop).mkdir()
        place = arty_code.Place(("arty",), "arty-code", folders=(shop,))
        self.assertEqual(arty_code_request.folders_named("Fix the bug in src/app.py in webshop", place), {shop})
        self.assertEqual(arty_code_request.folders_named(f"Fix the bug in /old{shop}", place), {""})

    def test_a_name_with_spaces_and_brackets_keeps_its_parent(self):
        with unittest.mock.patch.object(Path, "read_text", return_value="12 (my own) job x) S 77 12 12 0"):
            self.assertEqual(arty_code_server.name_and_parent("12"), ("my own) job x", 77))
            self.assertEqual(arty_code_keeper.parent_of(Path("/proc/12")), 77)

    def test_one_empty_look_is_not_enough_for_the_keeper(self):
        looks = iter([[], [4321]])
        with unittest.mock.patch.object(arty_code_keeper, "children", lambda: next(looks, [])), \
                unittest.mock.patch.object(arty_code_keeper.sys, "stdin"), unittest.mock.patch.object(arty_code_keeper.time, "sleep"), \
                unittest.mock.patch.object(arty_code_keeper.os, "kill") as killed, unittest.mock.patch.object(arty_code_keeper.os, "_exit"):
            arty_code_keeper.end_with_the_brain()
        self.assertEqual([call.args[0] for call in killed.call_args_list], [4321])


class HowLongAnAnswerMayTake(unittest.TestCase):
    MOST_SECONDS, TRICKLED = 1, 30

    def trickle(self, listening):
        line, _address = listening.accept()
        with line:
            try:
                line.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
                for _ in range(self.TRICKLED):
                    line.sendall(b" ")
                    time.sleep(0.1)
            except OSError:
                return

    def asked(self, is_stopped):
        listening = self.enterContext(socket.create_server(("127.0.0.1", 0)))
        answering = threading.Thread(target=self.trickle, args=(listening,))
        answering.start()
        self.addCleanup(answering.join)
        api = arty_code_server.Api(f"http://127.0.0.1:{listening.getsockname()[1]}/v1", "key")
        began = time.monotonic()
        try:
            api.asked("GET", "/sessions", seconds=self.MOST_SECONDS, is_stopped=is_stopped)
        finally:
            self.assertLess(time.monotonic() - began, self.MOST_SECONDS + 1)

    def test_the_limit_holds_whatever_the_question_for_a_stop_does(self):
        is_over = threading.Event()
        self.addCleanup(is_over.set)
        for is_stopped in (arty_code_server.never, unittest.mock.Mock(side_effect=OSError("no file handle is free")), lambda: is_over.wait(30)):
            with self.subTest(is_stopped), self.assertRaises(TimeoutError):
                self.asked(is_stopped)

    def test_a_stop_is_noticed_after_a_question_that_failed(self):
        with unittest.mock.patch.object(arty_code_server, "LOOK_SECONDS", 0.05), self.assertRaises(arty_code_server.Stopped):
            self.asked(unittest.mock.Mock(side_effect=[OSError("no file handle is free"), True]))

    def test_nothing_watches_once_the_answer_is_there(self):
        asks, ours = threading.Event(), self.enterContext(socket.socket())

        def slow_to_say():
            asks.set()
            time.sleep(0.2)
            return False
        with unittest.mock.patch.object(arty_code_server, "LOOK_SECONDS", 0.3):
            with arty_code_server.cut_off_at(time.monotonic() + 30, ours, slow_to_say):
                self.assertTrue(asks.wait(5))
            self.assertEqual([thread.name for thread in threading.enumerate() if thread.name.startswith("arty-code-")], [])

    def test_its_threads_never_hold_up_the_end_of_the_brain_and_end_with_the_answer(self):
        before = set(threading.enumerate())
        with arty_code_server.cut_off_at(time.monotonic() + 30, self.enterContext(socket.socket())):
            started = set(threading.enumerate()) - before
            self.assertEqual([thread.daemon for thread in started], [True, True])
        for thread in started:
            thread.join(5)
            self.assertFalse(thread.is_alive())

    def test_a_stop_while_it_starts_is_a_stop(self):
        server = unittest.mock.Mock(**{"api.side_effect": arty_code_server.Stopped})
        self.assertEqual(arty_code_worker.attempt(server, SHOP, "", unittest.mock.Mock(), arty_code_worker.Limits()).state, arty_code_worker.STOPPED)


class HowItsChecksAreShown(unittest.TestCase):
    def shown(self, command, state="passed"):
        return arty_code_checks.own_checks_words(((command, state),), SHOP)

    def test_only_paths_inside_the_project_are_whole(self):
        for command, words in ((f"cd '{SHOP}' && /home/ann/.venv/bin/python -m pytest {SHOP}/tests/a.py", "cd '.' && python -m pytest tests/a.py"),
                               ("python3 -m pytest tests/unit/a.py -k 'not slow'", "python3 -m pytest tests/unit/a.py -k 'not slow'"),
                               ("make -C/home/ann/other -f ../ann/Makefile ~/ann/x", "make -Cother -f Makefile x"),
                               ("ruff --config=/home/ann/ruff.toml src/../../ann/b.py", "ruff --config=ruff.toml b.py"),
                               ("bash -c \"cd /home/ann/x && npm test\"", "bash -c \"cd x && npm test\""),
                               ("pytest '/home/ann lee/my tests'", "pytest 'my tests'"), ("pytest /home/ann\\ lee/tests", "pytest tests"),
                               ("$HOME/ann/run ${HOME}/ann/go file:///home/ann/z", "run ${HOME}go file:z"), (f"pytest {SHOP}-old/tests", "pytest web shop-old/tests"),
                               ("npm test -- @types/node https://example.invalid/a/b", "npm test -- @types/node https://example.invalid/a/b")):
            with self.subTest(command):
                self.assertEqual(self.shown(command), f"ArtyCode's own record of its last checks: `{words}` passed.")

    def test_a_path_outside_shows_only_its_last_name_however_it_is_written(self):
        for command, words in (("cat FILE:///home/ann/x", "cat FILE:x"), ("cat x#/home/ann/y", "cat x#y"),
                               ("db sqlite:////home/ann/db", "db sqlite:db"), ("db sqlite://home/ann/db", "db sqlite:db"),
                               ("cat FILE://nas/home/ann/x", "cat FILE:x"), (r"type \\server\share\ann\x", "type x"),
                               (r'type "\\server\my share\ann\x"', 'type "x"'), (r"type \\\\server\\share\\ann\\x", "type x"),
                               (r"cl -IC:\Users\ann\inc /IC:\Users\ann\more a.c", "cl -Iinc /Imore a.c"), (r"grep \\bfix\\b app.py", r"grep \\bfix\\b app.py"),
                               ("psql postgres://db.example.invalid/shop", "psql postgres://db.example.invalid/shop"),
                               (r"type C:\Users\ann\x", "type x"),
                               (r'type "C:\Users\ann lee\x"', 'type "x"'), (r"type C:\\Users\\ann\\x", "type x"),
                               (r"type \\?\C:\Users\ann\x", "type x"), (r'type "\\?\UNC\nas\ann lee\x"', 'type "x"'), (r"type \\s\c\Users\ann\x", "type x"),
                               (r"type \\\\?\\C:\\Users\\ann\\x", "type x"), (r"type \\.\C:\Users\ann\x", "type x"),
                               (r"grep -P '\\d\d' f", r"grep -P '\\d\d' f"), (r"grep -P \\d\d\d f", r"grep -P \\d\d\d f"),
                               (r"grep -E '\\?\d' f", r"grep -E '\\?\d' f"),
                               ('sh -c "curl http://example.invalid/a && cat /home/ann/y"', 'sh -c "curl http://example.invalid/a && cat y"'),
                               (f"cat /mnt/old{SHOP.replace(' ', '')}/a.py", "cat a.py")):
            with self.subTest(command):
                self.assertEqual(self.shown(command), f"ArtyCode's own record of its last checks: `{words}` passed.")

    def test_the_project_is_not_cut_out_of_the_middle_of_another_path(self):
        self.assertEqual(arty_code_checks.command_shown("cat /mnt/old/srv/shop/a.py", "/srv/shop"), "cat a.py")

    def test_a_key_in_a_command_is_hidden(self):
        key = "sk-" + "Ab1" * 12
        self.assertNotIn(key, self.shown(f"API_KEY={key} make test"))
        self.assertIn(secret_scrub.MASK, self.shown(f"API_KEY={key} make test"))

    def test_each_state_has_its_own_words(self):
        for state, words in (("passed", "passed"), ("failed", "failed"), ("unrun", "not run again after the last change"), ("could_not_run", "could not run"),
                             ("something new", "no result"), ("", "no result")):
            self.assertTrue(self.shown("make test", state).endswith(f"`make test` {words}."), state)

    def test_a_long_command_is_cut(self):
        self.assertLess(len(self.shown("make " + "x " * MEGABYTE)), 300)


if __name__ == "__main__":
    unittest.main()
