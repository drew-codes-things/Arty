import os
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

BRAIN = Path(__file__).resolve().parents[1]
MODULES = sorted(path.stem for path in BRAIN.glob("*.py"))
AT_A_TIME = 3
SECONDS_FOR_ONE = 120
NOT_INSTALLED = re.compile(r"^ModuleNotFoundError: No module named '([^'.]+)", re.MULTILINE)


def environment(folder: str) -> dict:
    kept = {name: value for name, value in os.environ.items() if name != "PYTHONDONTWRITEBYTECODE"}
    return {**kept, "BRAIN_API_KEY": "test", "MCPO_API_KEY": "test", "HOME": folder, "TMPDIR": folder, "BRAIN_DB": f"{folder}/arty.db",
            "PYTHONPYCACHEPREFIX": f"{folder}/compiled"}


def problem_loading(module: str, folder: str) -> str:
    ran = subprocess.run([sys.executable, "-c", f"import {module}"], cwd=BRAIN, env=environment(folder), capture_output=True, text=True,
                         timeout=SECONDS_FOR_ONE)
    if ran.returncode == 0:
        return ""
    missing = NOT_INSTALLED.search(ran.stderr)
    return "" if missing and missing.group(1) not in MODULES else ran.stderr.strip().splitlines()[-1]


class EveryModuleLoadsAlone(unittest.TestCase):
    def test_no_module_needs_another_one_loaded_before_it(self):
        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(AT_A_TIME) as pool:
            problems = dict(zip(MODULES, pool.map(lambda module: problem_loading(module, folder), MODULES)))
        self.assertEqual({module: problem for module, problem in problems.items() if problem}, {})


if __name__ == "__main__":
    unittest.main()
