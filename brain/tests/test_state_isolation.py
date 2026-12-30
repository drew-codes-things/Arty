import importlib
import os
import re
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-state-isolation-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("APP_ACTIONS_STATE", "app-actions.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import isolated_state  # noqa: E402

isolated_state.isolate()

import fail_cases  # noqa: E402
import memory_doubts  # noqa: E402
import memory_evidence  # noqa: E402
import memory_fact_ids  # noqa: E402
import memory_facts  # noqa: E402
import memory_versions  # noqa: E402
import person_memory  # noqa: E402
import persona_state  # noqa: E402
import recall_left_out  # noqa: E402
import store  # noqa: E402
import turn_sources  # noqa: E402

TESTS = Path(__file__).resolve().parent
LIVE_ROOT = "/srv/"
REACHES_THE_FORGETTING_STORE = re.compile(
    r"forget_reply|forget_recent|forget_window|memory_edits\.(?:edit|delete)|drop_forgotten|leave_out\(|forget that|"
    r"forget_that|recall_left_out|delete_facts|/v1/memory/(?:delete|edit|forget-recent)|call_hub_tool|change that to|"
    r"memory__delete_observations|note_learned|save_facts|memory_edits\.add|LEARNED_LOG|extract_memories|"
    r"remember_reply|/v1/memory/add|from now on|memory_text|memory_versions|/v1/memory/(?:text|versions)|"
    r"memory_tidy\.(?:tidy|restore_last_run)|(?:memory_evidence|memory_doubts|memory_questions|memory_guard|person_memory)\.|"
    r"persona_share|persona_state|/v1/persona")
BRAIN = TESTS.parent
DATABASE = "BRAIN_DB"
READS_A_STATE_FILE = re.compile(r'(\w+) = .*os\.environ\.get\("(\w+)", "/srv/ai/(?:brain/(?:state/|files|shares)|memory/)')
ISOLATES = ("isolated_state.isolate()", "tearDownModule = isolated_state.clear")


def state_files_read_when_imported() -> list[tuple[str, str, str]]:
    return [(path.stem, constant, setting) for path in sorted(BRAIN.glob("*.py"))
            for constant, setting in READS_A_STATE_FILE.findall(path.read_text(encoding="utf-8")) if setting != DATABASE]


class NoTestTouchesTheLiveForgettingStore(unittest.TestCase):
    def test_the_left_out_file_its_key_the_learned_log_and_the_memory_versions_resolve_to_a_temporary_folder(self):
        for path in (recall_left_out.left_out_file(), recall_left_out.key_file(), memory_facts.LEARNED_LOG,
                     memory_versions.versions_file(), fail_cases.cases_dir(), memory_evidence.evidence_file(),
                     memory_doubts.doubts_file(), memory_fact_ids.ids_file(), person_memory.person_memory_file(), persona_state.state_file()):
            with self.subTest(path=path):
                self.assertFalse(str(path).startswith(LIVE_ROOT))
                self.assertTrue(path.is_relative_to(isolated_state.FOLDER))

    def test_isolating_repoints_every_state_file_also_when_it_was_read_before(self):
        settings = {setting for _, _, setting in state_files_read_when_imported()}
        self.assertGreater(len(settings), 10)
        self.assertLessEqual({"MEMORY_ARCHIVE_FILE", "BRAIN_FILES", "BRAIN_SHARES"}, settings)
        for name, constant, setting in state_files_read_when_imported():
            module = importlib.import_module(name)
            with self.subTest(module=name), unittest.mock.patch.object(module, constant, Path(LIVE_ROOT) / "ai" / "brain" / "state" / name):
                isolated_state.isolate()
                self.assertEqual(str(getattr(module, constant)), os.environ[setting])
                self.assertFalse(os.environ[setting].startswith(LIVE_ROOT))

    def test_isolating_moves_every_path_anywhere_in_the_live_folder(self):
        for folder in ("ai", "ai/brain", "ai/memory", "ai/secrets"):
            live = f"{LIVE_ROOT}{folder}/kept.json"
            for setting, (name, constant) in isolated_state.READ_WHEN_IMPORTED.items():
                with self.subTest(folder=folder, setting=setting), unittest.mock.patch.dict(os.environ, {setting: live}), \
                        unittest.mock.patch.object(importlib.import_module(name), constant, Path(live)):
                    isolated_state.isolate()
                    self.assertFalse(os.environ[setting].startswith(LIVE_ROOT))
                    self.assertFalse(str(getattr(sys.modules[name], constant)).startswith(LIVE_ROOT))
            with self.subTest(folder=folder), unittest.mock.patch.object(store, "DB_FILE", live), \
                    unittest.mock.patch.dict(os.environ, {DATABASE: live}):
                isolated_state.isolate()
                self.assertFalse(store.DB_FILE.startswith(LIVE_ROOT) or os.environ[DATABASE].startswith(LIVE_ROOT))

    def test_isolating_moves_a_live_database_and_clearing_keeps_it(self):
        live = f"{LIVE_ROOT}ai/brain/state/arty.db"
        with unittest.mock.patch.object(store, "DB_FILE", live), unittest.mock.patch.dict(os.environ, {DATABASE: live}), \
                unittest.mock.patch.object(isolated_state, "DATABASE", Path(tempfile.mkdtemp(prefix="arty-moved-")) / "arty.db"):
            isolated_state.isolate()
            self.assertEqual(store.DB_FILE, os.environ[DATABASE])
            self.assertFalse(store.DB_FILE.startswith(LIVE_ROOT))
            store.init()
            isolated_state.clear()
            self.assertEqual(store.list_tasks(), [])

    def test_clearing_keeps_the_files_other_modules_made_when_they_were_imported(self):
        for path in isolated_state.WRITTEN_BY_MANY_MODULES.values():
            self.assertFalse(path.is_relative_to(isolated_state.FOLDER))

    def test_isolating_keeps_a_temporary_path_another_module_already_chose(self):
        chosen = str(isolated_state.FOLDER.parent / "chosen-before.json")
        for setting in isolated_state.READ_WHEN_IMPORTED:
            with self.subTest(setting=setting), unittest.mock.patch.dict(os.environ, {setting: chosen}):
                isolated_state.isolate()
                self.assertEqual(os.environ[setting], chosen)

    def test_isolating_repoints_a_learned_log_read_before_it(self):
        with unittest.mock.patch.object(memory_facts, "LEARNED_LOG", Path("/srv/ai/brain/state/learned.jsonl")):
            isolated_state.isolate()
            self.assertTrue(memory_facts.LEARNED_LOG.is_relative_to(isolated_state.FOLDER))

    def test_clearing_leaves_the_next_module_an_empty_record_of_earlier_replies_not_a_lost_one(self):
        isolated_state.clear()
        record = turn_sources.known()
        self.assertFalse(record.is_lost)
        self.assertFalse(record.is_incomplete)

    def test_every_test_module_that_can_forget_isolates_the_store_and_clears_it_after(self):
        missing = [path.name for path in sorted(TESTS.glob("test_*.py"))
                   if REACHES_THE_FORGETTING_STORE.search(path.read_text(encoding="utf-8"))
                   and not all(line in path.read_text(encoding="utf-8") for line in ISOLATES)]
        self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
