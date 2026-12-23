import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import brain  # noqa: E402
import models  # noqa: E402

SHORT = "qwen3.8-27b-q2:latest"
OLD = "hf.co/Someone/Qwen3.8-27B-GGUF:UD-Q2_K_XL"
ENGINE_LABEL = "Qwen3.8 27B Q2"
UNLABELLED = "gemma4-12b-q4:latest"
FLAGGED = "odd-8b-ara-q4km:latest"
ODD_FLAG = "text-1b-q8:latest"


class FakeEngine:
    def __init__(self, aliases=None):
        self.aliases = aliases or {OLD: SHORT}
        self.asked = []

    def __call__(self, path, body=None, timeout=30):
        self.asked.append(path)
        if path == "/api/tags":
            return {"models": [{"name": SHORT, "size": 1, "label": ENGINE_LABEL}, {"name": UNLABELLED, "size": 1},
                               {"name": FLAGGED, "size": 1, "restricted": True}, {"name": ODD_FLAG, "size": 1, "restricted": "yes"}]}
        if path == "/api/show":
            return {"capabilities": ["completion", "tools"], "details": {"parameter_size": "27B"}}
        if path.startswith("/v1/models/"):
            asked = urllib.parse.unquote(path[len("/v1/models/"):])
            if asked in self.aliases:
                return {"id": self.aliases[asked], "object": "model"}
            raise urllib.error.HTTPError(path, 404, "not found", {}, None)
        raise AssertionError(f"unexpected engine call {path}")


class EngineNamesTestCase(unittest.TestCase):
    def setUp(self):
        self.engine = FakeEngine()
        patches = [mock.patch.object(models, "_engine", self.engine),
                   mock.patch.dict(models._cache, {"at": 0.0, "models": []}),
                   mock.patch.object(models, "_engine_names", {}, create=True)]
        for patch in patches:
            patch.start()
        self.addCleanup(mock.patch.stopall)


class TheEngineLabelShowsWhenNoneWasSetByHand(EngineNamesTestCase):
    def test_the_installed_list_carries_the_engine_label(self):
        labels = {model["name"]: model["label"] for model in models.installed(refresh=True)}
        self.assertEqual(labels, {SHORT: ENGINE_LABEL, UNLABELLED: "", FLAGGED: "", ODD_FLAG: ""})

    def test_a_model_without_a_hand_label_shows_the_engine_label(self):
        with mock.patch.object(models, "model_labels", return_value={}):
            self.assertEqual(models.display_name(SHORT), ENGINE_LABEL)

    def test_a_hand_label_wins_over_the_engine_label(self):
        with mock.patch.object(models, "model_labels", return_value={SHORT: "Picked by hand"}):
            self.assertEqual(models.display_name(SHORT), "Picked by hand")

    def test_a_model_with_no_label_anywhere_shows_its_name(self):
        with mock.patch.object(models, "model_labels", return_value={}):
            self.assertEqual(models.display_name(UNLABELLED), UNLABELLED)

    def test_an_engine_that_cannot_be_reached_still_gives_the_name(self):
        with mock.patch.object(models, "_engine", side_effect=urllib.error.URLError("down")), \
                mock.patch.object(models, "model_labels", return_value={}):
            self.assertEqual(models.display_name(SHORT), SHORT)


class TheEngineRestrictedFlagIsPassedOn(EngineNamesTestCase):
    def test_the_installed_list_keeps_only_a_true_flag(self):
        flags = {model["name"]: model["restricted"] for model in models.installed(refresh=True)}
        self.assertEqual(flags, {SHORT: False, UNLABELLED: False, FLAGGED: True, ODD_FLAG: False})

    def test_every_listed_entry_of_a_flagged_model_carries_the_flag(self):
        config_folder = tempfile.TemporaryDirectory()
        self.addCleanup(config_folder.cleanup)
        empty_config = Path(config_folder.name) / "brain.json"
        empty_config.write_text("{}")
        with mock.patch.object(models, "CONFIG_FILE", str(empty_config)), \
                mock.patch.object(models, "solo_installed", return_value=[("solo", {"name": FLAGGED, "restricted": True})]), \
                mock.patch.object(brain, "local_addon", None):
            entries = brain.picker_entries({"model": SHORT}, wants_remote=False)
        flags = {entry["id"]: entry.get("restricted") for entry in entries if entry.get("model") == FLAGGED}
        self.assertEqual(flags, {f"{models.DROPDOWN_PREFIX}{FLAGGED}": True, f"{models.SOLO_PREFIX}{FLAGGED}": True})
        plain = [entry for entry in entries if entry.get("model") == SHORT and entry["id"] != brain.MODEL_ID]
        self.assertTrue(plain and all(entry.get("restricted") is False for entry in plain))


class AnOldNameStillFindsItsModel(EngineNamesTestCase):
    def test_an_old_download_name_finds_the_renamed_model(self):
        self.assertEqual(models.find(OLD)["name"], SHORT)

    def test_the_old_name_answer_is_remembered(self):
        models.find(OLD)
        models.find(OLD)
        self.assertEqual(sum(path.startswith("/v1/models/") for path in self.engine.asked), 1)

    def test_the_remembered_old_names_are_capped_and_the_oldest_go_first(self):
        for number in range(models.MOST_REMEMBERED_ENGINE_NAMES + 5):
            models.engine_name_of(f"unknown-{number}:latest")
        self.assertEqual(len(models._engine_names), models.MOST_REMEMBERED_ENGINE_NAMES)
        self.assertNotIn("unknown-0:latest", models._engine_names)
        self.assertIn(f"unknown-{models.MOST_REMEMBERED_ENGINE_NAMES + 4}:latest", models._engine_names)

    def test_a_listed_name_never_asks_the_engine_which_model_it_is(self):
        self.assertEqual(models.find(SHORT)["name"], SHORT)
        self.assertFalse(any(path.startswith("/v1/models/") for path in self.engine.asked))

    def test_a_name_the_engine_does_not_know_finds_nothing(self):
        self.assertIsNone(models.find("never-pulled:1b"))

    def test_a_remote_name_is_never_looked_up_as_an_old_name(self):
        self.assertIsNone(models.find("remote/starfire/other-model"))
        self.assertFalse(any(path.startswith("/v1/models/") for path in self.engine.asked))

    def test_an_engine_that_drops_while_looking_up_finds_nothing(self):
        def tags_then_down(path, body=None, timeout=30):
            if path.startswith("/v1/models/"):
                raise urllib.error.URLError("down")
            return self.engine(path, body, timeout)
        with mock.patch.object(models, "_engine", side_effect=tags_then_down):
            self.assertIsNone(models.find(OLD))


if __name__ == "__main__":
    unittest.main()
