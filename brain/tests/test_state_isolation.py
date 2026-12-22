import os
import re
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()

import fail_cases  # noqa: E402
import memory_doubts  # noqa: E402
import memory_evidence  # noqa: E402
import memory_facts  # noqa: E402
import memory_versions  # noqa: E402
import person_memory  # noqa: E402
import persona_state  # noqa: E402
import recall_left_out  # noqa: E402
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
ISOLATES = ("isolated_state.isolate()", "tearDownModule = isolated_state.clear")


class NoTestTouchesTheLiveForgettingStore(unittest.TestCase):
    def test_the_left_out_file_its_key_the_learned_log_and_the_memory_versions_resolve_to_a_temporary_folder(self):
        for path in (recall_left_out.left_out_file(), recall_left_out.key_file(), memory_facts.LEARNED_LOG,
                     memory_versions.versions_file(), fail_cases.cases_dir(), memory_evidence.evidence_file(),
                     memory_doubts.doubts_file(), person_memory.person_memory_file(), persona_state.state_file()):
            with self.subTest(path=path):
                self.assertFalse(str(path).startswith(LIVE_ROOT))
                self.assertTrue(path.is_relative_to(isolated_state.FOLDER))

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
