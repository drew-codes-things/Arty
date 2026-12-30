import contextlib
import ctypes
import json
import struct
import subprocess
import sys
import threading
import unittest
from itertools import count
from types import SimpleNamespace
from unittest import mock

from pretend_linux import NEWER, ROOT, SCRIPT, installer
from pretend_service import CODE_SHOWN, OnAPretendSystem, PretendWindows, SameOnEverySystem, arty_windows, options, own_service, plain

import windows_service

import easy_start
import setup_state


class OnWindows(SameOnEverySystem, OnAPretendSystem):
    SERVICE, SYSTEM = arty_windows.Windows, PretendWindows

    def prepare(self) -> None:
        self.live_at(self.root / "Users/owner")
        self.profiles_deleted, self.is_profile_free = [], iter(())
        self.patch(arty_windows, "delete_profile", self.delete_profile)

    def delete_profile(self, identity: str) -> bool:
        self.profiles_deleted.append((identity, self.system.service, self.system.running))
        return next(self.is_profile_free, True)

    def live_at(self, home) -> None:
        self.patch(arty_windows, "profiles", lambda: [str(home)])

    def test_a_python_in_a_home_elsewhere_is_refused(self):
        far = self.folder()
        self.live_at(far)
        self.service.python = str(far / "python.exe")
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("for all users", self.told())

    def account(self) -> str:
        return self.system.account

    def check_nothing_is_left(self) -> None:
        self.assertIsNone(self.system.service)
        self.assertFalse(self.at("").exists())
        self.assertIsNone(self.system.running)

    def words_with(self, *start: str) -> list[tuple[str, ...]]:
        return [words for words in self.system.ran if plain(words)[:len(start)] == start]

    def test_the_service_has_an_account_of_its_own_and_one_privilege(self):
        self.service.install(options())
        made = self.words_with("sc.exe", "create")[0]
        self.assertEqual(made[made.index("obj=") + 1], r"NT SERVICE\ArtyBrain")
        self.assertNotIn("password=", made)
        self.assertEqual(self.words_with("sc.exe", "privs"), [(r"C:\Windows\System32\sc.exe", "privs", "ArtyBrain", "SeChangeNotifyPrivilege")])

    def test_rights_are_given_in_its_own_folder_only(self):
        self.service.install(options())
        rights = self.words_with("icacls.exe")
        self.assertTrue(all(words[1].startswith("C:\\Program Files\\Arty") for words in rights))
        can_change = {words[1].removeprefix("C:\\Program Files\\Arty\\data\\").replace("\\", "/") for words in rights
                      if any(word.startswith(r"NT SERVICE\ArtyBrain:") and word.endswith("M") for word in words)}
        self.assertEqual(can_change, set(own_service.ACCOUNT_FOLDERS))
        data = next(words for words in rights if words[1].endswith("\\data"))
        self.assertIn("/inheritance:r", data)

    def test_a_link_deep_in_the_data_stops_it_before_the_service_is_touched(self):
        self.with_chats()
        self.at("data/brain/files/far").symlink_to(self.folder(), target_is_directory=True)
        self.system.ran.clear()
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("files\\far is a link now", self.told())
        self.assertEqual((self.rights_given(), self.words_with("sc.exe", "stop")), ([], []))
        self.assertTrue(self.system.running)

    def test_a_link_deep_in_the_data_that_comes_while_it_stops_is_seen(self):
        self.with_chats()
        self.system.ran.clear()
        outside = self.folder()
        self.when_it_stops(lambda: self.at("data/brain/files/far").symlink_to(outside, target_is_directory=True))
        with self.assertRaisesRegex(own_service.Failed, r"files\\far is a link now"):
            self.service.install(options())
        self.assertEqual(self.rights_given(), [])

    def test_a_place_where_a_link_leads_is_named_before_the_data_goes(self):
        self.with_chats()
        far = self.folder()
        (far / "film").write_text("mine")
        self.at("data/brain/files/far").symlink_to(far, target_is_directory=True)
        self.at("data/brain/files/nowhere").symlink_to(self.root / "gone")
        with self.assertRaisesRegex(own_service.Failed, "no data was deleted") as refused:
            self.service.remove(options(data=True))
        link = self.at("data/brain/files/far")
        self.assertIn(f"the link {link} in your data leads to {far}", self.told())
        self.assertIn(f"Delete the link itself, and leave {far} as it is", self.told())
        self.assertIn("delete the links named above", str(refused.exception))
        self.assertNotIn("move what", str(refused.exception))
        self.assertNotIn(f"{self.root / 'gone'}", self.told())
        self.assertTrue(self.system.running)
        self.at("data/brain/files/far").unlink()
        self.service.remove(options(data=True))
        self.check_nothing_is_left()
        self.assertEqual((far / "film").read_text(), "mine")

    def test_a_folder_that_can_not_be_looked_into_gets_no_rights(self):
        self.with_chats()
        self.system.ran.clear()
        real, closed = own_service.Path.iterdir, self.at("data/memory")

        def iterdir(place):
            if place == closed:
                raise PermissionError(13, "Access is denied")
            return real(place)
        self.when_it_stops(lambda: self.patch(own_service.Path, "iterdir", iterdir))
        with self.assertRaisesRegex(own_service.Failed, "can't be looked into"):
            self.service.install(options())
        self.assertEqual(self.rights_given(), [])

    def test_rights_are_changed_on_a_link_itself_and_never_behind_it(self):
        self.service.install(options())
        self.assertEqual([words for words in self.rights_given() if "/L" not in words], [])

    def test_a_process_that_outlives_the_service_stops_every_change(self):
        for name in ("outlives_the_service", "names_no_process"):
            for act in (lambda: self.service.install(options()), lambda: self.service.remove(options(data=True))):
                with self.subTest(name):
                    self.fresh()
                    self.with_chats()
                    self.system.ran.clear()
                    setattr(self.system, name, True)
                    with self.assertRaisesRegex(own_service.Failed, "still runs"):
                        act()
                    self.assertEqual((self.rights_given(), self.words_with("sc.exe", "delete")), ([], []))
                    self.assertEqual(self.chats().read_text(), "mine")

    UNKNOWN_OWNERS = ('"python.exe","77","Services","0","9 K","Unknown","N/A","0:00:00","N/A"', '"python.exe","77","Dienste","0","9 K","?","Nicht zutreffend","0:00:00","x"')

    def test_a_process_of_the_account_or_a_list_that_was_cut_stops_every_change(self):
        for row in ('"python.exe","77"', '"python.exe","77","Services","0","9 K","Unknown","nt service\\ARTYBRAIN","0:00:00","N/A"'):
            for act in (lambda: self.service.install(options()), lambda: self.service.remove(options(data=True))):
                with self.subTest(row):
                    self.refused_beside(row, act)

    def refused_beside(self, row: str, act) -> None:
        self.fresh()
        self.with_chats()
        self.system.ran.clear()
        self.system.more_processes = [row]
        with self.assertRaisesRegex(own_service.Failed, r"still runs.*python\.exe \(77\)"):
            act()
        self.assertEqual((self.rights_given(), self.words_with("sc.exe", "delete")), ([], []))
        self.assertEqual(self.chats().read_text(), "mine")

    def test_no_data_is_deleted_beside_a_process_whose_owner_windows_does_not_tell(self):
        for row in self.UNKNOWN_OWNERS:
            with self.subTest(row):
                self.refused_beside(row, lambda: self.service.remove(options(data=True)))
                self.service.remove(options())
                self.assertEqual(self.chats().read_text(), "mine")

    def test_a_process_whose_owner_windows_does_not_tell_is_named_before_anything_stops(self):
        for row in (*self.UNKNOWN_OWNERS, '"python.exe","77"'):
            with self.subTest(row):
                self.fresh()
                self.with_chats()
                self.system.more_processes = [row]
                before = self.everything()
                self.service.remove(options(data=True, dry_run=True))
                self.assertRegex(self.told(), r"It can't go ahead because of these:\n.*python\.exe \(77\)")
                self.said.clear()
                self.service.remove(options(dry_run=True))
                self.assertNotIn("python.exe (77)", self.told())
                self.system.ran.clear()
                with self.assertRaisesRegex(own_service.Failed, r"python\.exe \(77\)"):
                    self.service.remove(options(data=True))
                self.assertEqual(self.everything(), before)
                self.assertEqual({words[1] for words in self.system.ran if plain(words)[0] == "sc.exe"} - {"query"}, set())
                self.assertEqual((self.system.service["start"], bool(self.system.running)), ("auto", True))

    def test_a_process_of_the_running_service_does_not_stop_its_removal(self):
        self.with_chats()
        self.assertIn("4321", self.system.processes())
        self.service.remove(options(data=True, dry_run=True))
        self.assertNotIn("It can't go ahead", self.told())

    def test_a_process_without_an_owner_that_comes_later_leaves_the_service_off_and_says_so(self):
        self.with_chats()
        self.when_it_stops(lambda: self.system.more_processes.append(self.UNKNOWN_OWNERS[0]))
        with self.assertRaisesRegex(own_service.Failed, r"nothing was deleted.*python\.exe \(77\)"):
            self.service.remove(options(data=True))
        self.assertIn("the service ArtyBrain is stopped and switched off. To start Arty again: ", self.told())
        self.service.install(options())
        self.assertEqual((self.chats().read_text(), self.system.service["start"]), ("mine", "auto"))

    def test_a_service_that_does_not_stop_but_is_switched_off_is_told(self):
        self.with_chats()
        real = self.system.obey
        self.system.obey = lambda words, given: (5, "refused") if words[:2] == ("sc.exe", "stop") else real(words, given)
        with self.assertRaisesRegex(own_service.Failed, "still runs"):
            self.service.remove(options())
        self.assertIn("the service ArtyBrain still runs, but is switched off. To start Arty again: ", self.told())

    def test_a_service_that_is_still_stopping_is_not_called_stopped(self):
        for is_off, told in ((True, "the service ArtyBrain is still stopping, and is switched off"), (False, "the service ArtyBrain is still stopping")):
            with self.subTest(is_off):
                self.fresh()
                self.with_chats()
                self.system.service["start"] = "disabled" if is_off else "auto"
                real = self.system.obey
                self.system.obey = lambda words, given, real=real: (0, "        STATE              : 3  STOP_PENDING\n") if words[:2] == ("sc.exe", "query") else real(words, given)
                self.assertEqual(self.service.what_is_stopped(), told)

    def test_a_process_whose_owner_windows_does_not_tell_never_stops_an_install(self):
        for row in self.UNKNOWN_OWNERS:
            with self.subTest(row):
                self.fresh()
                self.system.more_processes = [row]
                self.service.install(options())
                self.use(NEWER)
                self.service.install(options())
                self.assertTrue(self.system.answers(8081))

    def test_what_windows_runs_for_itself_never_stops_a_removal(self):
        self.with_chats()
        self.system.more_processes = [f'"{name}","{number}","Services","0","9 K","Unknown","N/A","0:00:00","N/A"' for number, name in
                                      enumerate(("Registry", "Secure System", "Memory Compression", "vmmem", "vmmemWSL"), 88)]
        self.service.remove(options(data=True))
        self.check_nothing_is_left()

    def test_who_runs_a_process_is_looked_at_before_its_name(self):
        def row(name, number, owner, title="N/A"):
            return f'"{name}","{number}","Services","0","9 K","Unknown","{owner}","0:00:00","{title}"'
        self.patch(arty_windows, "identity_of", lambda owner: arty_windows.IDENTITY if owner == r"NT-DIENST\Hirn" else b"\x01")
        brain = r"NT SERVICE\ArtyBrain"
        ours = (row("Registry", 4321, brain), row("Secure System", 4321, brain), row("Memory Compression", 4321, brain), row("System", 4, brain),
                row("System Idle Process", 0, brain), row("python.exe", 77, r"nt service\ARTYBRAIN"), row("python.exe", 77, f" {brain} "),
                row("python.exe", 77, r"NT-DIENST\ArtyBrain"), row("python.exe", 77, r"NT-DIENST\Hirn"), row("python.exe", 77, r"СЛУЖБА NT\ArtyBrain"),
                row("python.exe", 77, arty_windows.IDENTITY_IN_WORDS), row("python.exe", 77, arty_windows.IDENTITY_IN_WORDS.lower()),
                '"python.exe","4', '"python.exe', '"python.exe","77"', r'"python.exe","77","Services","0","9 K","Unknown","NT SERVICE\Arty',
                row("notepad.exe", 5, r"PC\owner", '"') + "\n" + row("python.exe", 4321, brain))
        others = (row("System", 4, "N/A"), row("System Idle Process", 0, "Nicht zutreffend"), row("Registry", 88, r"NT-AUTORITÄT\SYSTEM"), row("python.exe", 77, r"PC\owner"),
                  row("python.exe", 77, r"AUTORITE NT\Système"), row("ArtyBrain", 77, r"PC\owner", brain), row("python.exe", 77, r"NT SERVICE\ArtyBrain2"),
                  row("a.exe", 5, r"PC\owner", 'one","two'), row("Registry", 88, "N/A"), row("vmmem", 90, ""), "")
        not_told = (row("python.exe", 77, "S-1-5-80-1-2-3-4-5"), row("Registre", 88, "Non disponible"), row("python.exe", 77, "Nicht zutreffend"),
                    row("python.exe", 77, ""), row("python.exe", 77, "NT SERVICE\\"), row("python.exe", 77, r"\owner"), row("python.exe", 40, "N/A"))
        for is_ours, may_be_ours, rows in ((True, True, ours), (False, True, not_told), (False, False, others)):
            for text in rows:
                with self.subTest(text):
                    self.system.more_processes = [text]
                    self.assertEqual((self.service.runs_nothing(), self.service.runs_nothing(arty_windows.may_be_ours)), (not is_ours, not may_be_ours))
        for answer in ("", "\n", "INFO: made up"):
            with self.subTest(answer), mock.patch.object(self.system, "processes", lambda answer=answer: answer):
                self.assertFalse(self.service.runs_nothing())

    def test_a_process_of_the_account_with_the_name_of_a_part_of_windows_stops_every_change(self):
        for act in (lambda: self.service.install(options()), lambda: self.service.remove(options(data=True))):
            with self.subTest(act):
                self.fresh()
                self.with_chats()
                self.system.ran.clear()
                self.system.more_processes = [r'"Registry","4321","Services","0","9 K","Unknown","NT SERVICE\ArtyBrain","0:00:00","N/A"']
                with self.assertRaisesRegex(own_service.Failed, r"still runs.*Registry \(4321\)"):
                    act()
                self.assertEqual((self.rights_given(), self.words_with("sc.exe", "delete")), ([], []))
                self.assertEqual(self.chats().read_text(), "mine")

    def test_a_row_that_was_cut_after_the_name_is_named_too(self):
        self.with_chats()
        self.system.more_processes = ['"python.exe']
        with self.assertRaisesRegex(own_service.Failed, r"python\.exe \(not known\)"):
            self.service.install(options())

    def test_only_a_whole_list_and_a_service_that_has_ended_count(self):
        real = self.system.obey
        for told, answer in ((("sc.exe", "query"), (0, "        STATE              : 3  STOP_PENDING\n")), (("tasklist.exe", "/V"), (1, self.system.processes()))):
            with self.subTest(told):
                self.system.obey = lambda words, given, told=told, answer=answer: answer if words[:2] == told else real(words, given)
                self.assertFalse(self.service.is_stopped())
        self.system.obey = real
        self.system.more_processes = ["INFO: made up"]
        self.assertTrue(self.service.is_stopped())

    def test_what_it_waits_for_is_named_without_the_others(self):
        self.with_chats()
        self.system.outlives_the_service = True
        with self.assertRaisesRegex(own_service.Failed, r"It may be: python\.exe \(4321\)$"):
            self.service.install(options())

    def test_it_waits_for_an_answer_that_comes_later(self):
        self.with_chats()
        late, fill_in = [], self.system.fill_in
        self.system.fill_in = late.append
        self.service.clock.sleep = lambda _: fill_in(late.pop())
        self.said.clear()
        self.service.key(options())
        self.assertIn(CODE_SHOWN, self.told())

    def test_two_runs_at_once_are_refused(self):
        for handle, error, is_alone in ((5, 0, True), (5, 183, False), (None, 5, False)):
            kernel = mock.Mock(**{"CreateMutexW.return_value": handle})
            with self.subTest(error), mock.patch.object(ctypes, "WinDLL", lambda *_, kernel=kernel, **__: kernel, create=True), \
                    mock.patch.object(ctypes, "get_last_error", lambda error=error: error, create=True):
                with contextlib.nullcontext() if is_alone else self.assertRaisesRegex(own_service.Failed, "another run"), self.service.the_only_run():
                    self.assertTrue(is_alone)

    def test_nothing_can_start_it_again_until_the_rights_are_right(self):
        self.with_chats()
        self.system.setup_done().write_text("{}")
        self.system.ran.clear()
        self.service.install(options())
        wanted = [words for words in self.system.ran if words[0].endswith("icacls.exe") or words[1] in ("stop", "start") or "start=" in words]
        self.assertEqual((wanted[0][3:], wanted[1][1]), (("start=", "disabled"), "stop"))
        self.assertEqual([words[words.index("start=") + 1] if "start=" in words else words[1] for words in wanted[-2:]], ["auto", "start"])
        self.assertEqual({plain(words)[0] for words in wanted[2:-2]}, {"icacls.exe"})

    def test_the_data_is_closed_to_everybody_but_these(self):
        self.service.install(options())
        data, account = r"C:\Program Files\Arty\data", r"NT SERVICE\ArtyBrain"
        given = {words[1]: words[2:] for words in self.rights_given()}
        self.assertEqual(given[data], ("/inheritance:r", "/grant:r", "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F", f"{account}:(RX)", "/L"))
        self.assertEqual({given[rf"{data}\{name}"] for name in own_service.SHARED_FOLDERS}, {("/grant:r", f"{account}:(RX)", "/L")})
        self.assertEqual(given[r"C:\Program Files\Arty"], ("/grant:r", f"{account}:(OI)(CI)RX", "/L"))

    def test_the_profile_windows_made_for_the_account_goes_with_the_data_only(self):
        self.with_chats()
        self.service.remove(options())
        self.assertEqual(self.profiles_deleted, [])
        self.service.install(options())
        self.service.remove(options(data=True))
        self.assertEqual(self.profiles_deleted, [(arty_windows.IDENTITY_IN_WORDS, None, None)])
        self.assertIn("profile", self.told())
        self.assertNotIn("Left alone", self.told())

    def test_a_profile_that_is_still_held_is_tried_again_and_then_told(self):
        for answers, is_told in (([False], False), ([False] * 50, True)):
            with self.subTest(is_told):
                self.fresh()
                self.with_chats()
                self.service.clock = SimpleNamespace(monotonic=count().__next__, sleep=lambda _: None)
                self.is_profile_free = iter(answers)
                self.service.remove(options(data=True))
                self.assertEqual("Left alone: the profile" in self.told(), is_told)
                self.check_nothing_is_left()

    def test_the_command_for_later_is_read_whole_before_a_removal_deletes_it(self):
        self.service.install(options())
        command = (self.root / arty_windows.Windows.COMMAND).read_bytes().decode()
        self.assertRegex(command, r'^@\(goto\) 2>nul & "/opt/python/bin/python3" -IB "C:\\Program Files\\Arty\\releases\\[0-9a-f]{16}\\install\\arty_install\.py" %\*\r\n$')

    def test_what_a_person_types_works_in_both_terminals_of_windows(self):
        self.service.python = r"C:\Program Files (x86)\Python313-32\python.exe"
        self.system.has_zones = False
        for python in (self.service.python, r"C:\R&D\python.exe", r"C:\O'Brien & Co\python.exe"):
            with self.subTest(python):
                self.service.python = python
                in_quotes = python.replace("'", "''")
                self.assertIn(f"""powershell -NoProfile -Command "& '{in_quotes}' -m pip install tzdata\"""", "".join(self.service.system_stops()))
        own = self.service.command_for_later()
        self.assertRegex(own, r'^cmd /c "[^"&<>()@^|]* [^"&<>()@^|]*"$')
        guide = (ROOT / "docs/easy-install.md").read_text(encoding="utf-8")
        self.assertIn(own, guide)
        self.assertEqual(guide.count("arty-install.cmd"), guide.count(own))
        self.assertIn("""in PowerShell `cmd /c 'rmdir "<the link>"'`, in cmd `rmdir "<the link>"`""", guide)
        self.assertNotIn('cmd /c rmdir "', guide)

    def test_the_steps_are_not_taken_for_commands_to_type(self):
        self.service.install(options(dry_run=True))
        self.assertIn("The installer runs these commands itself: there is nothing to type.", self.said)

    def test_an_end_with_an_error_starts_it_again(self):
        self.service.install(options())
        self.assertEqual([words[1:] for words in self.words_with("sc.exe", "failureflag")], [("failureflag", "ArtyBrain", "1")])
        self.assertEqual(self.words_with("sc.exe", "failure")[0][3:], ("reset=", "86400", "actions=", "restart/5000/restart/5000/restart/60000"))

    def test_the_service_makes_the_code_itself_and_answers_in_a_file_it_can_not_swap(self):
        self.with_chats()
        outside = self.becomes_a_link("secrets/brain")
        before = sorted(outside.rglob("*"))
        self.system.ran.clear()
        self.system.wishes.clear()
        self.service.key(options())
        self.assertEqual([wish["words"] for wish in self.system.wishes], [["key"]])
        self.assertEqual([plain(words)[:2] for words in self.system.ran],
                         [("sc.exe", "query"), ("icacls.exe", r"C:\Program Files\Arty\data\answer.json"), ("sc.exe", "control")])
        self.assertEqual(self.rights_given()[0][2:], ("/grant:r", r"NT SERVICE\ArtyBrain:(R,W)", "/L"))
        self.assertEqual(sorted(outside.rglob("*")), before)
        self.assertFalse(self.at("question.json").exists() or self.at("data/answer.json").exists())

    def test_a_link_in_the_place_of_the_answer_is_not_followed(self):
        self.with_chats()
        outside = self.folder() / "theirs"
        outside.write_text("theirs")
        self.at("data/answer.json").symlink_to(outside)
        self.service.key(options())
        self.assertEqual(outside.read_text(), "theirs")

    def test_an_answer_that_is_still_held_open_counts(self):
        self.with_chats()
        real = own_service.Path.unlink

        def unlink(place, **given):
            if place.name == "answer.json" and place.exists() and place.read_text():
                raise PermissionError(13, "used by another process")
            return real(place, **given)
        self.said.clear()
        with mock.patch.object(own_service.Path, "unlink", unlink):
            self.service.key(options())
        self.assertIn(CODE_SHOWN, self.told())
        self.service.key(options())
        self.assertFalse(self.at("data/answer.json").exists())

    def hold_the_answer(self, refusals) -> None:
        real = own_service.Path.unlink

        def unlink(place, **given):
            if place.name == "answer.json" and place.exists() and place.read_text() and next(refusals, None) is not None:
                raise PermissionError(13, "used by another process")
            return real(place, **given)
        self.patch(own_service.Path, "unlink", unlink)

    def test_an_answer_that_is_let_go_a_little_later_does_not_stay(self):
        self.with_chats()
        self.service.clock = SimpleNamespace(monotonic=count().__next__, sleep=lambda _: None)
        self.hold_the_answer(iter(range(3)))
        self.said.clear()
        self.service.key(options())
        self.assertFalse(self.at("data/answer.json").exists())
        self.assertNotIn("answer.json", self.told())

    def test_an_answer_that_is_never_let_go_is_named_after_a_while(self):
        self.with_chats()
        self.service.clock = SimpleNamespace(monotonic=count().__next__, sleep=lambda _: None)
        refusals = count()
        self.hold_the_answer(refusals)
        self.said.clear()
        self.service.key(options())
        self.assertIn(CODE_SHOWN, self.told())
        self.assertIn(r"delete C:\Program Files\Arty\data\answer.json", self.told())
        self.assertLess(next(refusals), 20)

    def test_only_the_answer_with_the_number_of_the_question_counts(self):
        self.with_chats()
        real = self.system.fill_in
        for change in ({"number": "0" * 32}, {"number": None}, {"number": ""}):
            self.system.fill_in = lambda text, change=change: real(json.dumps({**json.loads(text), **change}))
            self.said.clear()
            with self.subTest(change), self.assertRaisesRegex(own_service.Failed, "did not answer"):
                self.service.key(options())
            self.assertNotIn(CODE_SHOWN, self.told())
        self.system.fill_in = lambda text: real(json.dumps({"said": CODE_SHOWN}))
        with self.assertRaisesRegex(own_service.Failed, "did not answer"):
            self.service.key(options())

    def test_every_question_has_a_number_of_its_own_that_nobody_guesses(self):
        self.with_chats()
        for _ in range(3):
            self.service.key(options())
        numbers = [wish["number"] for wish in self.system.wishes]
        self.assertEqual(len(set(numbers)), len(numbers))
        for number in numbers:
            self.assertRegex(number, r"^[0-9a-f]{32}$")

    def test_a_service_that_does_not_answer_or_run_is_told(self):
        self.with_chats()
        self.system.has_room = False
        with self.assertRaisesRegex(own_service.Failed, r"did not answer.*arty\.log"):
            self.service.key(options())
        self.system.running = None
        with self.assertRaisesRegex(own_service.Failed, "does not run.*run the installer again"):
            self.service.key(options())

    def test_the_real_service_gives_the_installer_a_code_that_works(self):
        self.with_chats()
        self.system.setup_done().write_text("{}")
        host = windows_service.Service(lambda *_: None, self.at(""))
        real = self.system.obey
        self.system.obey = lambda words, given: (0, host.answer() or "") if words[:2] == ("sc.exe", "control") else real(words, given)
        with mock.patch.dict(setup_state.os.environ, {setup_state.FOLDER_SETTING: str(self.at("data/secrets/brain"))}):
            self.service.setup(options())
            code = self.told().rpartition(": ")[2]
            self.assertFalse(setup_state.is_done())
            self.assertTrue(setup_state.use_code(code))

    def test_what_it_would_not_start_with_is_told_first(self):
        self.system.has_zones = False
        self.service.python = str(self.root / "Users/owner/python.exe")
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertIn("for all users", self.told())
        self.assertIn("pip install tzdata", self.told())

    def test_a_service_of_somebody_else_is_left_alone(self):
        self.system.service = {"line": "theirs"}
        with self.assertRaisesRegex(own_service.Failed, "nothing was changed"):
            self.service.install(options())
        self.assertEqual(self.system.service, {"line": "theirs"})

    def test_an_old_answer_of_a_look_does_not_count(self):
        self.service.install(options())
        self.service.check(options())
        self.system.refuses = lambda words: plain(words)[:2] == ("sc.exe", "control")
        with self.assertRaises(own_service.Failed):
            self.service.check(options())
        self.system.refuses, self.system.obey = lambda words: False, lambda words, _: (0, "4  RUNNING")
        with self.assertRaisesRegex(own_service.Failed, "proves nothing"):
            self.service.check(options())
        self.assertFalse(self.at("question.json").exists() or self.at("data/answer.json").exists())


class TheIdentity(unittest.TestCase):
    def test_it_is_made_from_the_name_of_the_service_as_windows_does(self):
        known = (956008885, 3418522649, 1831038044, 1853292631, 2271478464)
        self.assertEqual(arty_windows.identity_of_service("TrustedInstaller"), struct.pack("<BB6s6L", 1, 6, b"\0\0\0\0\0\5", 80, *known))
        self.assertEqual(arty_windows.IDENTITY, arty_windows.identity_of_service("ArtyBrain"))
        self.assertEqual(arty_windows.in_words(arty_windows.identity_of_service("TrustedInstaller")), f"S-1-5-80-{'-'.join(map(str, known))}")

    def test_windows_tells_it_for_a_name(self):
        def lookup(_, name, room, *__):
            room[:len(arty_windows.IDENTITY)] = arty_windows.IDENTITY
            return name == "known"
        library = mock.Mock(LookupAccountNameW=lookup)
        with mock.patch.object(ctypes, "WinDLL", lambda *_, **__: library, create=True), mock.patch.object(arty_windows, "IS_WINDOWS", True):
            self.assertTrue(arty_windows.identity_of("known").startswith(arty_windows.IDENTITY))
            self.assertEqual(arty_windows.identity_of("gone"), b"")


class TheProfiles(unittest.TestCase):
    def test_a_profile_is_deleted_by_its_identity_and_one_that_is_not_there_counts_as_gone(self):
        for is_deleted, error, is_gone in ((1, 0, True), (0, 2, True), (0, 5, False), (0, 32, False)):
            library = mock.Mock(**{"DeleteProfileW.return_value": is_deleted})
            with self.subTest(error), mock.patch.object(ctypes, "WinDLL", lambda *_, library=library, **__: library, create=True), \
                    mock.patch.object(ctypes, "get_last_error", lambda error=error: error, create=True):
                self.assertEqual(arty_windows.delete_profile("S-1-5-80-1"), is_gone)
                library.DeleteProfileW.assert_called_once_with("S-1-5-80-1", None, None)

    def test_they_come_from_the_list_of_windows_and_only_people_count(self):
        listed = {"S-1-5-18": r"%systemroot%\system32\config\systemprofile", "S-1-5-21-1-2-3-1001": r"D:\People\owner", "S-1-5-80-7": r"C:\Windows\ServiceProfiles\x",
                  "S-1-12-1-9-8": r"%SystemDrive%\Users\work", "S-1-5-21-1-2-3-1002": None}

        def value(key, name):
            if listed[key] is None:
                raise FileNotFoundError(2, "not there")
            return listed[key], 2
        registry = mock.MagicMock(HKEY_LOCAL_MACHINE="machine", KEY_READ=1, KEY_WOW64_64KEY=2, QueryValueEx=value,
                                  EnumKey=lambda _, number: list(listed)[number], QueryInfoKey=lambda _: (len(listed), 0, 0),
                                  ExpandEnvironmentStrings=lambda text: text.replace("%SystemDrive%", "C:"))
        registry.OpenKey.side_effect = lambda above, name, *_: mock.MagicMock(__enter__=lambda _: name)
        with mock.patch.dict(sys.modules, {"winreg": registry}):
            self.assertEqual(arty_windows.profiles(), [r"D:\People\owner", r"C:\Users\work"])
        self.assertEqual(registry.OpenKey.call_args_list[0].args[:2], ("machine", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList"))


class TheServiceItself(OnAPretendSystem):
    SERVICE, SYSTEM = arty_windows.Windows, PretendWindows

    def test_the_name_of_the_account_comes_from_the_program_of_windows(self):
        asked = []

        def run(words, **_):
            asked.append(words)
            return subprocess.CompletedProcess(words, 0, "NT SERVICE\\ArtyBrain\n", "")
        with mock.patch.object(windows_service.subprocess, "run", run), \
                mock.patch.object(windows_service.system_tools, "windows_folder", lambda: r"D:\Windows"):
            self.assertEqual(windows_service.account_name(), r"nt service\artybrain")
        self.assertEqual(asked, [[r"D:\Windows\System32\whoami.exe"]])

    def prepare(self) -> None:
        self.reported, self.home = [], self.folder()
        (self.home / "data/cache").mkdir(parents=True)
        self.host = windows_service.Service(lambda state, code: self.reported.append((state, code)), self.home)

    def run_with(self, work) -> list[tuple[int, int]]:
        with mock.patch.object(easy_start, "set_up_and_run", work), mock.patch.object(windows_service.setup_state, "is_done", lambda: True):
            self.host.main()
        return self.reported

    def test_it_runs_until_it_is_told_to_stop(self):
        def work(is_stopping, _):
            threading.Timer(0.05, self.host.control, [windows_service.STOP]).start()
            return 0 if is_stopping.wait(5) else 1
        self.assertEqual(self.run_with(work), [(windows_service.RUNNING, 0), (windows_service.STOP_PENDING, 0), (windows_service.STOPPED, 0)])

    def test_an_end_by_itself_counts_as_a_crash(self):
        self.assertEqual(windows_service.FAILED, 1066)
        def breaks(*_):
            raise RuntimeError("made up")
        for work in (lambda *_: 1, breaks):
            self.reported.clear()
            with self.subTest(work), self.assertLogs("arty.service") if work is breaks else self.subTest():
                self.assertEqual(self.run_with(work)[-1], (windows_service.STOPPED, windows_service.FAILED))

    def test_it_looks_at_the_places_it_is_asked_about_as_itself(self):
        letter = self.root / "Users/owner/letter"
        question = {"number": "n", "own": str(self.home), "places": [str(letter), str(self.root / "gone")]}
        (self.home / windows_service.QUESTION).write_text(json.dumps(question))
        (self.home / windows_service.ANSWER).touch()
        with mock.patch.object(windows_service, "account_name", lambda: "nt service\\artybrain"):
            self.host.answer()
        self.assertEqual(json.loads((self.home / windows_service.ANSWER).read_text()),
                         {"account": "nt service\\artybrain", "reads_its_own": True, "opened": [str(letter)], "number": "n"})

    def test_an_answer_that_nobody_waits_for_any_more_is_not_written(self):
        (self.home / windows_service.QUESTION).write_text(json.dumps({"number": "n", "own": str(self.home), "places": []}))
        with mock.patch.object(windows_service, "account_name", lambda: "x"), self.assertLogs("arty.service"):
            self.host.answer()
        self.assertFalse((self.home / windows_service.ANSWER).exists())

    def test_a_question_reaches_it_through_windows(self):
        asked = threading.Event()
        with mock.patch.object(self.host, "answer", asked.set):
            self.host.control(200)
            self.assertTrue(asked.wait(5))
        self.assertEqual(self.reported, [])

    def test_opening_the_setup_again_does_not_cut_its_end_short(self):
        ended = []

        def work(is_stopping, _):
            is_stopping.wait(5)
            threading.Event().wait(0.3)
            ended.append("all programs")
            return 0
        is_done = iter([True])
        threading.Timer(0.05, self.host.control, [windows_service.STOP]).start()
        with mock.patch.object(easy_start, "set_up_and_run", work), mock.patch.object(windows_service.setup_state, "is_done", lambda: next(is_done, False)), \
                mock.patch.object(windows_service, "SECONDS_BETWEEN_LOOKS", 0.01):
            self.host.main()
        self.assertEqual(ended, ["all programs"])

    def test_a_setup_that_ends_while_it_runs_counts_and_pages_that_are_open_do_not_hold_it_up(self):
        for answers, is_waited_for in (([False, True], True), ([], False)):
            ended, told = [], iter(answers)

            def work(is_stopping, _, ended=ended):
                is_stopping.wait(5)
                threading.Event().wait(0.5)
                ended.append("all programs")
                return 0
            threading.Timer(0.1, self.host.control, [windows_service.STOP]).start()
            with self.subTest(is_waited_for), mock.patch.object(easy_start, "set_up_and_run", work), \
                    mock.patch.object(windows_service.setup_state, "is_done", lambda told=told: next(told, False)), \
                    mock.patch.object(windows_service, "SECONDS_BETWEEN_LOOKS", 0.01):
                self.host.main()
                self.assertEqual(bool(ended), is_waited_for)
            self.host.is_stopping.clear()

    def test_it_tells_windows_how_it_stands_when_asked(self):
        self.host.control(windows_service.INTERROGATE)
        self.assertEqual(self.reported, [(windows_service.RUNNING, 0)])

    def test_a_short_log_stays(self):
        place = self.home / "data/cache/arty.log"
        place.write_text("old")
        windows_service.open_log(self.home).close()
        self.assertEqual(place.read_text(), "old")

    def test_its_settings_come_from_its_file(self):
        (self.home / "service.json").write_text(json.dumps({"BRAIN_PORT": "9009"}))
        found = []
        with mock.patch.dict(windows_service.os.environ), mock.patch.object(windows_service.sys, "stdout"), \
                mock.patch.object(windows_service.sys, "stderr"):
            windows_service.start(self.home, lambda home, output: found.append((home, output.name, windows_service.os.environ["BRAIN_PORT"])))
        self.assertEqual(found, [(self.home, str(self.home / "data/cache/arty.log"), "9009")])

    def test_a_long_log_makes_room(self):
        place = self.home / "data/cache/arty.log"
        place.write_text("old")
        with mock.patch.object(windows_service, "MOST_LOG_BYTES", 2):
            windows_service.open_log(self.home).close()
        self.assertEqual((place.read_text(), place.with_suffix(".old").read_text()), ("", "old"))


class TheCommandLine(unittest.TestCase):
    def test_every_system_can_be_looked_at_from_here_and_only_looked_at(self):
        for system, names in (("macos", ("_arty", "launchctl bootstrap", "sandbox.sb")), ("windows", (r"NT SERVICE\ArtyBrain", "icacls.exe", "sc.exe start"))):
            with self.subTest(system):
                done = subprocess.run([sys.executable, "-IB", str(SCRIPT), "--system", system, "--dry-run"], capture_output=True, text=True, timeout=60)
                self.assertEqual((done.returncode, done.stderr), (0, ""))
                for name in names:
                    self.assertIn(name, done.stdout)

    @unittest.skipUnless(installer.IS_LINUX, "on the system itself it would go ahead")
    def test_it_never_installs_for_another_system(self):
        done = subprocess.run([sys.executable, "-IB", str(SCRIPT), "--system", "macos", "--yes"], capture_output=True, text=True, timeout=60)
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertIn("only --dry-run works here", done.stderr)

    def test_the_drive_of_windows_is_not_taken_from_the_caller(self):
        with mock.patch.dict(installer.os.environ, {"SystemDrive": "Z:"}), mock.patch.object(installer.sys, "platform", "win32"), \
                mock.patch.object(installer.system_tools, "windows_folder", lambda: r"D:\Windows"):
            self.assertEqual(str(installer.service_for("windows").root), "D:\\")

    def test_the_system_it_runs_on_chooses_the_module(self):
        for platform, system in (("darwin", "macos"), ("win32", "windows"), ("linux", "")):
            with self.subTest(platform), mock.patch.object(installer.sys, "platform", platform):
                self.assertEqual(installer.other_system(installer.read_options(["remove"])), system)
                self.assertEqual(installer.other_system(installer.read_options(["--root", "folder"])), "")


if __name__ == "__main__":
    unittest.main()
