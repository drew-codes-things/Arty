import contextlib
import ctypes
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import machine_look
import setup_code
import setup_parts
import setup_settings
import setup_state

BRAIN = Path(__file__).resolve().parents[1]
NOW = 1_000_000.0


class OwnFolder(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        settings = mock.patch.dict(os.environ, {
            setup_state.FOLDER_SETTING: str(self.folder / "secrets"), setup_settings.SETTINGS_SETTING: str(self.folder / "live" / "brain.json"),
            setup_settings.TALKS_SETTING: str(self.folder / "talks")})
        settings.start()
        self.addCleanup(settings.stop)


class Code(OwnFolder):
    def test_a_code_works_once(self):
        code = setup_state.new_code()
        self.assertFalse(setup_state.use_code("AAAA-BBBB-CCCC-DDDD-EEEE"))
        self.assertTrue(setup_state.use_code(f" {code.lower().replace('-', ' ')} "))
        self.assertFalse(setup_state.use_code(code))

    def test_a_code_runs_out_after_a_day(self):
        code = setup_state.new_code(clock=lambda: NOW)
        self.assertFalse(setup_state.use_code(code, clock=lambda: NOW + setup_state.CODE_SECONDS))
        self.assertTrue(setup_state.use_code(code, clock=lambda: NOW + setup_state.CODE_SECONDS - 1))

    def test_a_new_code_ends_the_one_before(self):
        first, second = setup_state.new_code(), setup_state.new_code()
        self.assertFalse(setup_state.use_code(first))
        self.assertTrue(setup_state.use_code(second))

    def test_the_code_itself_is_never_saved(self):
        code = setup_state.new_code()
        saved = (setup_state.folder() / setup_state.CODE_NAME).read_text()
        self.assertNotIn(code, saved)
        self.assertNotIn(setup_state.plain(code), saved)

    def test_without_a_code_nothing_opens(self):
        for code in ("", None, "A"):
            with self.subTest(code):
                self.assertFalse(setup_state.use_code(code))

    def test_no_code_is_made_for_a_finished_setup_unless_it_is_opened_again(self):
        setup_state.finish([])
        with mock.patch("builtins.print"):
            self.assertEqual(setup_code.main([]), 1)
            self.assertFalse(setup_state.has_code())
            self.assertEqual(setup_code.main(["again"]), 0)
        self.assertTrue(setup_state.has_code())
        self.assertFalse(setup_state.is_done())

    def test_a_finished_setup_stays_finished_when_the_new_code_can_not_be_made(self):
        setup_state.finish([])
        with mock.patch.object(setup_state, "write", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError):
            setup_code.main(["again"])
        self.assertTrue(setup_state.is_done())

    def test_what_it_is_asked_for_is_all_it_prints(self):
        for words, code, said in ((["key"], 0, setup_state.keys()["ARTY_API_KEY"]), (["other"], 2, None), ([], 0, "Setup code")):
            with self.subTest(words), mock.patch("builtins.print") as printed:
                self.assertEqual(setup_code.main(words), code)
                self.assertIn(said or setup_code.USAGE, printed.call_args.args[0])


class SettingsFromTheApps(OwnFolder):
    SWITCH = "settings_in_apps"

    def setUp(self):
        super().setUp()
        setup_settings.bring_up_to_date()
        setup_state.finish([])

    def saved(self) -> dict:
        return json.loads(setup_settings.live_file().read_text(encoding="utf-8"))

    def told(self, *words: str, typed: str = "", at_a_terminal: bool = True) -> tuple[int, str]:
        output = io.StringIO()
        with mock.patch.object(setup_code.sys, "stdin", mock.Mock(isatty=lambda: at_a_terminal)), mock.patch("builtins.input", return_value=typed), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            return setup_code.main(["apps", *words]), output.getvalue()

    def test_a_person_at_a_terminal_switches_it_on_and_off(self):
        before = self.saved()
        self.assertEqual(self.told()[0], 0)
        self.assertIn("is off. To switch it on: sudo arty-install apps on", self.told()[1])
        self.assertEqual(self.saved(), before)
        code, said = self.told("on", typed=" Allow it ")
        self.assertEqual((code, self.saved()), (0, {**before, self.SWITCH: True}))
        self.assertIn("Whoever has Arty's own key", said)
        self.assertIn("is on. To switch it off: sudo arty-install apps off", said)
        self.assertEqual(self.told("off", at_a_terminal=False)[0], 0)
        self.assertEqual(self.saved(), {**before, self.SWITCH: False})

    def test_nothing_else_switches_it_on(self):
        before = self.saved()
        for words, typed, at_a_terminal in ((("on",), "allow it", False), (("on",), "yes", True), (("on",), "", True), (("true",), "allow it", True),
                                            (("on", "please"), "allow it", True), (("agreed",), "allow it", True)):
            with self.subTest(words=words, typed=typed, at_a_terminal=at_a_terminal):
                self.assertNotEqual(self.told(*words, typed=typed, at_a_terminal=at_a_terminal)[0], 0)
                self.assertEqual(self.saved(), before)
        with self.assertRaises(setup_code.Refused):
            setup_code.answer(["apps", "on"])
        self.assertEqual(self.saved(), before)

    def test_the_end_of_what_is_typed_changes_nothing(self):
        before, said = self.saved(), io.StringIO()
        with mock.patch.object(setup_code.sys, "stdin", mock.Mock(isatty=lambda: True)), mock.patch("builtins.input", side_effect=EOFError), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
            self.assertEqual(setup_code.main(["apps", "on"]), 1)
        self.assertEqual((said.getvalue(), self.saved()), (f"{setup_code.NOT_ALLOWED}\n", before))

    def test_only_true_itself_is_told_as_on(self):
        for value in ("yes", 1, None):
            with self.subTest(value):
                setup_settings.change({self.SWITCH: value})
                self.assertIn("is off", self.told()[1])

    def test_while_the_setup_pages_are_open_they_ask_it(self):
        setup_state.open_again()
        before = self.saved()
        for words in ((), ("on",), ("off",)):
            with self.subTest(words):
                self.assertEqual(self.told(*words, typed="allow it"), (1, f"{setup_code.ABOUT_APPS}\n" * (words == ("on",)) + f"{setup_code.NOT_FINISHED}\n"))
        self.assertEqual(self.saved(), before)

    def test_a_settings_file_that_can_not_be_used_is_left_alone(self):
        setup_settings.live_file().write_text("{broken", encoding="utf-8")
        code, said = self.told("off")
        self.assertEqual((code, setup_settings.live_file().read_text(encoding="utf-8")), (1, "{broken"))
        self.assertIn("Nothing was changed", said)

    def test_docker_gets_its_own_command(self):
        with mock.patch.dict(os.environ, {setup_state.CONTAINER_SETTING: "1"}):
            self.assertIn("docker compose exec arty python3 brain/setup_code.py apps on", self.told()[1])


class Keys(OwnFolder):
    def test_keys_are_made_once_and_differ(self):
        made = setup_state.keys({})
        self.assertEqual(len(set(made.values())), len(setup_state.KEY_NAMES))
        self.assertTrue(made["ARTY_API_KEY"].startswith("sk-arty-"))
        self.assertEqual(setup_state.keys({}), made)

    def test_a_key_that_was_given_is_used_and_not_written_down(self):
        made = setup_state.keys({"ARTY_API_KEY": "given-by-the-owner"})
        self.assertEqual(made["ARTY_API_KEY"], "given-by-the-owner")
        self.assertNotIn("given-by-the-owner", (setup_state.folder() / setup_state.KEYS_NAME).read_text())


class Settings(OwnFolder):
    def live(self) -> dict:
        return json.loads(setup_settings.live_file().read_text(encoding="utf-8"))

    def test_nothing_of_the_author_is_in_the_first_settings(self):
        shipped = json.loads((BRAIN / "brain.json").read_text(encoding="utf-8"))
        fresh = json.dumps(setup_settings.shipped_settings()).replace(str(BRAIN), "")
        for model in setup_settings.names_in(shipped):
            with self.subTest(model):
                self.assertNotIn(model, fresh)
        for personal in filter(None, (shipped.get("user_name"), *shipped["expiry_watch"]["domains"], shipped.get("desktop_console"))):
            with self.subTest(personal):
                self.assertNotIn(f'"{personal}', fresh)

    def test_the_safety_settings_come_along_unchanged(self):
        shipped, fresh = json.loads((BRAIN / "brain.json").read_text(encoding="utf-8")), setup_settings.shipped_settings()
        for name in ("approval", "remote_tools", "remote_desktop_tools", "unrestricted_models", "unrestricted_approvals"):
            with self.subTest(name):
                self.assertEqual(fresh[name], shipped[name])

    def test_an_update_brings_new_values_and_keeps_what_the_owner_changed(self):
        setup_settings.change({"user_name": "Sam", "model": "quill:8b"})
        setup_settings.private_files.write_json(setup_settings.live_file(), {**self.live(), "own_setting": 5})
        newer = {**setup_settings.shipped_settings(), "recent_exchanges": 9, "new_setting": {"a": 1}}
        with mock.patch.object(setup_settings, "shipped_settings", return_value=newer):
            self.assertTrue(setup_settings.bring_up_to_date())
            self.assertFalse(setup_settings.bring_up_to_date())
        live = self.live()
        self.assertEqual((live["user_name"], live["model"], live["own_setting"]), ("Sam", "quill:8b", 5))
        self.assertEqual((live["recent_exchanges"], live["new_setting"]), (9, {"a": 1}))

    def test_a_setting_the_owner_took_out_stays_out(self):
        self.assertEqual(setup_settings.carried_over({"a": 1, "b": {"c": 1, "d": 1}}, {"b": {"c": 1}}, {"a": 2, "b": {"c": 2, "d": 2}}), {"b": {"c": 2}})

    def test_the_owners_persona_is_never_written_over(self):
        setup_settings.bring_up_to_date()
        setup_settings.persona_file().write_text("My own words")
        setup_settings.bring_up_to_date()
        self.assertEqual(setup_settings.persona_file().read_text(), "My own words")


class Machine(unittest.TestCase):
    EMPTY = Path("/there/is/no/such/folder")
    CARD = {"memory_mb": 32000, "cards": [{"name": "Made-up card", "memory_mb": 12288}]}

    def test_the_size_that_suits_follows_the_card_then_the_memory(self):
        self.assertEqual(machine_look.fit(self.CARD, 14), machine_look.ON_THE_CARD)
        self.assertEqual(machine_look.fit(self.CARD, 32), machine_look.IN_MEMORY)
        self.assertEqual(machine_look.fit(self.CARD, 70), machine_look.TOO_BIG)
        self.assertEqual(machine_look.fit(self.CARD, 3), machine_look.TOO_SMALL)
        self.assertEqual(machine_look.fit(self.CARD, 0), machine_look.NOT_KNOWN)
        self.assertEqual(machine_look.fit({"memory_mb": 24000, "cards": [{"name": "c", "memory_mb": 24576}]}, 32), machine_look.ON_THE_CARD)

    def test_a_small_machine_is_told_that_nothing_suits(self):
        self.assertEqual(machine_look.largest_that_fits({"memory_mb": 4096, "cards": []}), (0, machine_look.TOO_BIG))

    def test_the_largest_on_the_card_is_suggested_and_the_smallest_in_memory(self):
        def rated(*sizes, machine):
            return [{"name": f"{size}b", "billions": size, "fit": machine_look.fit(machine, size)} for size in sizes]
        self.assertEqual(machine_look.best_of(self.CARD, rated(3, 8, 14, 32, machine=self.CARD)), "14b")
        no_card = {"memory_mb": 32000, "cards": []}
        self.assertEqual(machine_look.best_of(no_card, rated(3, 8, 14, machine=no_card)), "8b")
        self.assertEqual(machine_look.best_of(no_card, rated(3, machine=no_card)), "")

    def test_the_memory_and_an_amd_card_are_read_from_the_system(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "proc").mkdir()
            (root / "proc/meminfo").write_text("MemTotal:       16384000 kB\nMemFree: 1 kB\n")
            card = root / "sys/class/drm/card0/device"
            card.mkdir(parents=True)
            (card / "mem_info_vram_total").write_text(str(16 * 1024 ** 3))
            seen = machine_look.look(root, run=mock.Mock(side_effect=FileNotFoundError))
        self.assertEqual((seen["memory_mb"], seen["cards"]), (16000, [{"name": machine_look.AMD_CARD, "memory_mb": 16384}]))

    def test_the_memory_of_a_mac_and_of_windows_is_asked_from_the_system(self):
        told = {"SC_PAGE_SIZE": 16384, "SC_PHYS_PAGES": 1048576}
        with mock.patch.object(machine_look.sys, "platform", "darwin"), mock.patch.object(machine_look.os, "sysconf", told.__getitem__, create=True):
            self.assertEqual(machine_look.memory_mb(self.EMPTY), 16384)

        def fill_in(status):
            self.assertEqual(status._obj.size, 64)
            status._obj.memory = 32 * 1024 ** 3
            return 1
        for answer, expected in ((fill_in, 32768), (lambda _: 0, 0)):
            library = mock.Mock(GlobalMemoryStatusEx=answer)
            with self.subTest(expected), mock.patch.object(machine_look.sys, "platform", "win32"), \
                    mock.patch.object(ctypes, "WinDLL", lambda *_, library=library, **__: library, create=True):
                self.assertEqual(machine_look.memory_mb(self.EMPTY), expected)

    def test_memory_that_no_system_tells_is_not_known(self):
        with mock.patch.object(machine_look.sys, "platform", "linux"):
            self.assertEqual(machine_look.memory_mb(self.EMPTY), 0)
        with mock.patch.object(machine_look.sys, "platform", "darwin"), mock.patch.object(machine_look.os, "sysconf", side_effect=ValueError, create=True):
            self.assertEqual(machine_look.memory_mb(self.EMPTY), 0)

    def test_every_part_names_its_packages_for_both_families(self):
        for part in setup_parts.PARTS:
            with self.subTest(part.name):
                self.assertEqual(set(part.packages), {setup_parts.DEBIAN, setup_parts.FEDORA, setup_parts.HOMEBREW})
                self.assertTrue(part.programs and all(part.packages.values()))


if __name__ == "__main__":
    unittest.main()
