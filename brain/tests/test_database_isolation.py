import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import database_probe

TESTS = Path(__file__).resolve().parent
AT_ONCE = 2
FEWEST_THAT_REACH_THE_STORE = 320
MOST_THAT_LEAVE_STATE_LIVE = 137
LIVE_DATABASE = "/srv/ai/brain/state/arty.db"
SAFE = "import isolated_state\nisolated_state.isolate()\n"


def probed(modules: list[str], more_tests: str = "") -> dict[str, dict]:
    with tempfile.TemporaryDirectory() as folder:
        environment = {"BRAIN_API_KEY": "test", "MCPO_API_KEY": "test", "HOME": folder, "TMPDIR": folder,
                       "PATH": os.environ.get("PATH", ""),
                       "PYTHONPATH": os.pathsep.join(filter(None, (str(TESTS), str(TESTS.parent), more_tests)))}
        probes = [subprocess.Popen([sys.executable, database_probe.__file__, *modules[start::AT_ONCE]], cwd=TESTS.parent,
                                   env=environment, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                  for start in range(AT_ONCE)]
        found = {}
        for probe in probes:
            found |= json.loads(probe.communicate()[0])
    return {module: {**seen, "database": "inside" if Path(seen["database"]).is_relative_to(folder) else seen["database"]}
            for module, seen in found.items() if seen}


class NoTestOpensTheLiveDatabase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.found = probed(sorted(path.stem for path in TESTS.glob("test_*.py")))

    def test_every_module_names_a_database_in_its_temporary_folder_before_the_store_is_loaded(self):
        self.assertGreater(len(self.found), FEWEST_THAT_REACH_THE_STORE)
        self.assertEqual({module: seen["database"] for module, seen in self.found.items() if seen["database"] != "inside"}, {})

    def test_an_isolated_module_leaves_no_state_file_on_its_live_path(self):
        left_live = {module: seen["live_state"] for module, seen in self.found.items() if seen["live_state"]}
        self.assertEqual([module for module in left_live if "isolated_state" in (TESTS / f"{module}.py").read_text(encoding="utf-8")], [])
        self.assertLessEqual(len(left_live), MOST_THAT_LEAVE_STATE_LIVE, "a new test module needs isolated_state.isolate()")


class TheCheckItself(unittest.TestCase):
    def probe(self, source: str) -> dict:
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "test_planted.py").write_text(source, encoding="utf-8")
            return probed(["test_planted"], folder).get("test_planted", {})

    def test_a_store_loaded_only_inside_a_test_is_seen(self):
        for lazy in ("import store", "from store import connect", "import personal"):
            with self.subTest(lazy=lazy):
                self.assertEqual(self.probe(f"def test():\n    {lazy}\n")["database"], database_probe.NOT_SET)
                self.assertEqual(self.probe(f"{SAFE}def test():\n    {lazy}\n")["database"], "inside")

    def test_a_database_pointed_elsewhere_after_the_store_is_loaded_is_seen(self):
        for repointed in (f"store.DB_FILE = '{LIVE_DATABASE}'", f"setattr(store, 'DB_FILE', '{LIVE_DATABASE}')"):
            with self.subTest(repointed=repointed):
                self.assertEqual(self.probe(f"{SAFE}import store\n{repointed}\n")["database"], LIVE_DATABASE)
        in_a_test = f"def test():\n    with patch.object(store, 'DB_FILE', '{LIVE_DATABASE}'):\n        pass\n"
        self.assertEqual(self.probe(f"{SAFE}import store\nfrom unittest.mock import patch\n{in_a_test}")["database"], LIVE_DATABASE)

    def test_a_state_file_left_on_its_live_path_is_seen(self):
        self.assertIn("QUIET_HOURS_STATE", self.probe("import os\nos.environ['BRAIN_DB'] = os.environ['HOME'] + '/a.db'\nimport store\n")["live_state"])
        self.assertEqual(self.probe(f"{SAFE}import store\n")["live_state"], [])


if __name__ == "__main__":
    unittest.main()
