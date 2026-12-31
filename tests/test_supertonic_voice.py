import array
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import supertonic_voice  # noqa: E402
import voice_rubric  # noqa: E402

DOCS = (HERE.parent / "docs" / "scores.md").read_text(encoding="utf-8")
PINS = (HERE / "requirements-supertonic.txt").read_text(encoding="utf-8")
SHA256 = re.compile(r"\b[0-9a-f]{64}\b")


class Settings:
    def __init__(self, **given):
        self.__dict__.update(given)

    def validate(self):
        return True


class RefusedSettings(Settings):
    def validate(self):
        return False


class StandInEngine:
    samples = [0.0, 0.5, -0.5]

    def __init__(self, settings):
        self.settings = settings
        self.asked = []

    def generate(self, text, how):
        self.asked.append((text, how))
        return types.SimpleNamespace(samples=self.samples, sample_rate=44100)


def stand_in_package(settings=Settings):
    return types.SimpleNamespace(OfflineTts=StandInEngine, OfflineTtsConfig=settings, OfflineTtsModelConfig=Settings,
                                 OfflineTtsSupertonicModelConfig=Settings, GenerationConfig=lambda: Settings(extra={}))


class TheAdapter(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name in supertonic_voice.FILES.values():
            (self.folder / name).write_bytes(b"made up")
        self.use(stand_in_package())

    def use(self, package):
        self.enterContext(unittest.mock.patch.dict(sys.modules, {"sherpa_onnx": package}))

    def test_the_text_goes_to_the_engine_in_english_on_the_processor(self):
        voice = supertonic_voice.SupertonicVoice(self.folder)
        voice.wav("Hello there.")
        [(text, how)] = voice.engine.asked
        self.assertEqual((text, how.extra, how.sid, how.num_steps, how.speed), ("Hello there.", {"lang": "en"}, 5, 8, 1.0))
        model = voice.engine.settings.model
        self.assertEqual((model.provider, model.num_threads), ("cpu", supertonic_voice.cores()))
        self.assertEqual(vars(model.supertonic), {part: str(self.folder / name) for part, name in supertonic_voice.FILES.items()})

    def test_the_sound_is_the_kind_the_service_makes(self):
        sound = voice_rubric.read_sound(supertonic_voice.SupertonicVoice(self.folder).wav("Hello."))
        self.assertEqual((sound.samples.tolist(), sound.rate), ([0, 16383, -16383], 44100))

    def test_sound_over_full_scale_counts_as_clipped(self):
        with unittest.mock.patch.object(StandInEngine, "samples", [1.5, 2.0, 1.0, -1.5, 0.0]):
            sound = voice_rubric.read_sound(supertonic_voice.SupertonicVoice(self.folder).wav("Hello."))
        self.assertEqual(sound.samples, array.array("h", [32767, 32767, 32767, -32767, 0]))
        self.assertEqual(voice_rubric.clipped_percent(sound), 80.0)

    def test_no_sound_is_an_error(self):
        with unittest.mock.patch.object(StandInEngine, "samples", []):
            with self.assertRaisesRegex(RuntimeError, "made no sound"):
                supertonic_voice.SupertonicVoice(self.folder).wav("Hello.")

    def test_a_missing_file_is_named_before_the_engine_starts(self):
        (self.folder / "voice.bin").unlink()
        with unittest.mock.patch.object(StandInEngine, "__init__", side_effect=AssertionError("the engine was started")):
            with self.assertRaises(supertonic_voice.NotInstalled) as caught:
                supertonic_voice.SupertonicVoice(self.folder)
        self.assertEqual(str(caught.exception), f"missing: voice.bin in {self.folder}; docs/scores.md says how to get it")

    def test_a_missing_package_and_a_missing_folder_are_told_in_one_sentence(self):
        self.use(None)
        with self.assertRaises(supertonic_voice.NotInstalled) as caught:
            supertonic_voice.SupertonicVoice(self.folder / "none")
        self.assertEqual(str(caught.exception),
                         f"missing: the package sherpa-onnx and the folder {self.folder / 'none'}; docs/scores.md says how to get it")

    def test_a_package_that_is_there_and_broken_keeps_its_own_words(self):
        with unittest.mock.patch.object(supertonic_voice.importlib, "import_module", side_effect=ModuleNotFoundError("No other", name="other")):
            with self.assertRaisesRegex(ModuleNotFoundError, "No other"):
                supertonic_voice.SupertonicVoice(self.folder)

    def test_settings_the_engine_refuses_start_nothing(self):
        self.use(stand_in_package(RefusedSettings))
        with self.assertRaisesRegex(RuntimeError, "refused the files"):
            supertonic_voice.SupertonicVoice(self.folder)

    def test_the_folder_comes_from_the_setting(self):
        with unittest.mock.patch.dict(os.environ, {"SUPERTONIC_MODEL": str(self.folder)}):
            voice = supertonic_voice.installed_voice()
        self.assertEqual(voice.engine.settings.model.supertonic.voice_style, str(self.folder / "voice.bin"))


class TheFiles(unittest.TestCase):
    def test_the_folder_and_the_files_are_those_of_the_archive(self):
        with unittest.mock.patch.dict(os.environ), unittest.mock.patch.object(supertonic_voice, "SupertonicVoice", lambda folder: folder):
            os.environ.pop("SUPERTONIC_MODEL", None)
            self.assertEqual(supertonic_voice.installed_voice(), Path("/opt/ai-arty/models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11"))
        self.assertEqual(supertonic_voice.FILES, {
            "duration_predictor": "duration_predictor.int8.onnx", "text_encoder": "text_encoder.int8.onnx",
            "vector_estimator": "vector_estimator.int8.onnx", "vocoder": "vocoder.int8.onnx", "tts_json": "tts.json",
            "unicode_indexer": "unicode_indexer.bin", "voice_style": "voice.bin"})


class TheCores(unittest.TestCase):
    def cores_with(self, siblings):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for processor, text in siblings.items():
            place = folder / f"cpu{processor}" / "topology"
            place.mkdir(parents=True)
            (place / "thread_siblings_list").write_text(text, encoding="utf-8")
        with unittest.mock.patch.object(supertonic_voice, "PROCESSORS", folder), \
                unittest.mock.patch.object(supertonic_voice.os, "sched_getaffinity", lambda _: {0, 1, 2, 3}, create=True):
            return supertonic_voice.cores()

    def test_two_threads_of_one_core_count_once(self):
        self.assertEqual(self.cores_with({0: "0,2\n", 1: "1,3\n", 2: "0,2\n", 3: "1,3\n", 4: "4\n"}), 2)

    def test_without_that_information_every_processor_counts(self):
        self.assertEqual(self.cores_with({}), 4)


class TheDownload(unittest.TestCase):
    def test_pip_checks_every_package_the_page_lists(self):
        listed = re.findall(r"^\| \[`(sherpa-onnx(?:-core)?)`\]\S+ (\S+?),? .*`([0-9a-f]{64})` \|$", DOCS, re.MULTILINE)
        pinned = [(name, version, one) for name, version, rest in re.findall(r"^(\S+)==(\S+) ((?:\\\n +--hash=\S+ ?)+)$", PINS, re.MULTILINE)
                  for one in SHA256.findall(rest)]
        self.assertEqual(len(pinned), 3)
        self.assertEqual(pinned, listed)
        [install] = re.findall(r"^.* -m pip install .*$", DOCS, re.MULTILINE)
        self.assertRegex(install, r"--require-hashes .*-r tests/requirements-supertonic\.txt$")

    def test_a_model_with_another_sum_is_never_unpacked(self):
        commands = re.search(r"```bash\n(MODEL=.*?)```", DOCS, re.DOTALL)[1]
        [listed] = re.findall(r"^\| \[`sherpa-onnx-supertonic.*`([0-9a-f]{64})` \|$", DOCS, re.MULTILINE)
        self.assertEqual(SHA256.findall(commands), [listed])
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        tools = home / "tools"
        tools.mkdir()
        for name, does in (("curl", 'echo damaged > "$3"'), ("tar", f'touch "{home}/unpacked"')):
            (tools / name).write_text(f"#!/bin/sh\n{does}\n", encoding="utf-8")
            (tools / name).chmod(0o755)
        surroundings = {"HOME": str(home), "PATH": f"{tools}:{os.environ['PATH']}", "LC_ALL": "C"}
        done = subprocess.run(["bash", "-c", commands], env=surroundings, capture_output=True, text=True)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(f"{Path(supertonic_voice.DEFAULT_FOLDER).name}.tar.bz2: FAILED", done.stdout)
        self.assertFalse((home / "unpacked").exists())


class TheService(unittest.TestCase):
    def test_nothing_in_use_knows_the_second_engine(self):
        for place in ("voice", "brain", "install", "deploy.sh", "provision.sh"):
            found = HERE.parent / place
            for path in [found] if found.is_file() else [*found.rglob("*.py"), *found.rglob("*.sh"), *found.rglob("*.txt")]:
                with self.subTest(path=str(path.relative_to(HERE.parent))):
                    self.assertNotRegex(path.read_text(encoding="utf-8", errors="replace").lower(), "supertonic|sherpa")


if __name__ == "__main__":
    unittest.main()
