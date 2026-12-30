import os
import re
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from test_ai_scripts import TOOLS_MODEL, FakeEngine
from test_provision_engine import DOWN_ENGINE_URL, SCRIPT, step_body

SUGGESTION_STEP = re.compile(r'^echo "== CT \$CT: a main model that fits[^\n]*\npct exec \$CT -- bash -s <<\'INNER\'[^\n]*\n(.*?)^INNER$',
                             re.S | re.M)
SUGGESTED = {"suggested": {"model": "some-model:8b-q4_K_M", "installed": False, "pull": "some-model:8b-q4_K_M"},
             "why": "some-model:8b-q4_K_M comes first as the best expected quality among the models that fit", "models": []}
CAREFUL_TIER = "Every model starts in the careful tier"
MIB = 1024 * 1024


class SuggestionStep(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.engine = FakeEngine([TOOLS_MODEL])
        self.addCleanup(self.engine.stop)
        self.tools = self.folder / "bin"
        self.tools.mkdir()
        self.env = {**os.environ, "ARTY_ENGINE_URL": self.engine.url, "PATH": f"{self.tools}:{os.environ['PATH']}",
                    "SYSFS_ROOT": str(self.folder / "sys"), "MEMINFO_FILE": str(self.folder / "meminfo")}
        self.has_nvidia_cards()
        self.has_memory(6144)

    def has_nvidia_cards(self, *sizes_mb: int):
        listed = "\\n".join(map(str, sizes_mb))
        tool = self.tools / "nvidia-smi"
        tool.write_text(f"#!/bin/sh\nprintf '{listed}\\n'\nexit {0 if sizes_mb else 9}\n")
        tool.chmod(0o755)

    def has_an_amd_card(self, size_mb: int):
        device = self.folder / "sys" / "class" / "drm" / "card0" / "device"
        device.mkdir(parents=True)
        (device / "mem_info_vram_total").write_text(f"{size_mb * MIB}\n")

    def has_memory(self, size_mb: int):
        (self.folder / "meminfo").write_text(f"MemTotal: {size_mb * 1024} kB\nMemFree: 1 kB\n")

    def run_step(self) -> str:
        finished = subprocess.run(["bash", "-s"], input=step_body(SUGGESTION_STEP), env=self.env, capture_output=True,
                                  text=True, timeout=60)
        self.assertEqual(0, finished.returncode, finished.stderr)
        return finished.stdout

    def tearDown(self):
        self.assertEqual([], self.engine.posted("/api/pull"))

    def test_the_engines_own_suggestion_and_its_reason_are_shown_and_nothing_is_downloaded(self):
        self.engine.suggestion = SUGGESTED
        said = self.run_step()
        self.assertIn("ArtyEngine suggests some-model:8b-q4_K_M (not installed)", said)
        self.assertIn(f"why: {SUGGESTED['why']}", said)
        self.assertIn("nothing was downloaded", said)
        self.assertIn(CAREFUL_TIER, said)
        self.assertNotIn("memory alone", said)
        self.assertEqual(1, len(self.engine.posted("/api/suggest")))

    def test_an_installed_model_is_told_as_installed(self):
        self.engine.suggestion = {**SUGGESTED, "suggested": {**SUGGESTED["suggested"], "installed": True}}
        self.assertIn("some-model:8b-q4_K_M (installed)", self.run_step())

    def test_an_engine_that_finds_nothing_that_fits_says_why_and_no_other_model_is_named(self):
        self.has_nvidia_cards(12288)
        self.engine.suggestion = {"suggested": None, "why": "no model the engine knows the size of fits in the 900 MiB usable on the card"}
        said = self.run_step()
        self.assertIn("suggests no model: no model the engine knows the size of fits in the 900 MiB", said)
        self.assertNotIn("suggested:", said)

    def test_a_suggestion_that_cannot_be_read_falls_back_to_the_memory_without_an_error(self):
        self.has_nvidia_cards(12288)
        for answer in ({"suggested": "some-model:8b", "why": "x"}, {"suggested": {}, "why": "x"}, {"suggested": {"model": 7}, "why": "x"},
                       {"suggested": {"model": " "}, "why": "x"}, {"suggested": [1], "why": "x"}, {"suggested": None}, {"why": "x"}, ["suggested"], "text", 7):
            with self.subTest(answer=answer):
                self.engine.suggestion = answer
                finished = subprocess.run(["bash", "-s"], input=step_body(SUGGESTION_STEP), env=self.env, capture_output=True, text=True, timeout=60)
                self.assertEqual((0, ""), (finished.returncode, finished.stderr))
                self.assertIn("suggested: bonsai2.5-27b-ptq1", finished.stdout)
                self.assertNotIn("ArtyEngine suggests", finished.stdout)

    def test_control_characters_in_the_engines_words_never_reach_the_terminal(self):
        self.engine.suggestion = {**SUGGESTED, "why": "good\u001b[2J\nsuggested: another"}
        said = self.run_step()
        self.assertNotIn("\u001b", said)
        self.assertIn("why: good [2J suggested: another", said)

    def test_the_engines_key_goes_with_the_question_and_is_never_shown(self):
        self.engine.suggestion = SUGGESTED
        settings = self.folder / "engine.env"
        settings.write_text(f"ARTY_ENGINE_KEY=made-up-engine-key-0123456789\nARTY_ENGINE_URL={self.engine.url}\n")
        self.env.pop("ARTY_ENGINE_URL")
        self.env["ARTY_ENGINE_ENV"] = str(settings)
        self.assertNotIn("made-up-engine-key", self.run_step())
        self.assertEqual(["Bearer made-up-engine-key-0123456789"], self.engine.keys_sent)

    def test_without_the_engines_suggestion_the_card_decides_and_the_reason_names_its_memory(self):
        for size_mb, suggested in ((24576, "a 27B to 32B model at 4-bit"), (12288, "bonsai2.5-27b-ptq1"), (8192, "a 7B to 8B model at 4-bit"),
                                   (4096, "a 3B to 4B model at 4-bit\n")):
            with self.subTest(card=size_mb):
                self.has_nvidia_cards(size_mb)
                said = self.run_step()
                self.assertIn("memory alone", said)
                self.assertIn(f"suggested: {suggested}", said)
                self.assertRegex(said, rf"why: [^\n]*{size_mb} MiB")
                self.assertIn(CAREFUL_TIER, said)

    def test_an_engine_that_is_not_there_yet_does_not_stop_the_suggestion(self):
        self.env["ARTY_ENGINE_URL"] = DOWN_ENGINE_URL
        self.has_nvidia_cards(4096, 12288)
        self.assertIn("suggested: bonsai2.5-27b-ptq1", self.run_step())

    def test_an_amd_card_is_read_from_the_system_files(self):
        self.has_an_amd_card(16368)
        self.assertRegex(self.run_step(), r"suggested: bonsai2\.5-27b-ptq1\n   why: the card has 16368 MiB")

    def test_without_a_card_the_memory_decides_and_too_little_of_both_suggests_nothing(self):
        self.assertIn("on the processor and slow", self.run_step())
        self.has_memory(2048)
        said = self.run_step()
        self.assertIn("suggested: none", said)
        self.assertIn("0 MiB and this container 2048 MiB", said)

    def test_a_failure_never_stops_provisioning_and_the_step_holds_no_download(self):
        self.assertRegex(SCRIPT.read_text(), r"(?m)^pct exec \$CT -- bash -s <<'INNER' \|\| echo \"   WARNING: no model could be suggested")
        self.assertNotRegex(step_body(SUGGESTION_STEP), r"/api/pull|ai-pull|/api/(?:create|load|chat|generate)")


if __name__ == "__main__":
    unittest.main()
