import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
RUNNER = REPO / "brain" / "tests" / "run_each_alone.py"
WORKFLOW = REPO / ".github" / "workflows" / "tests.yml"
sys.path.insert(0, str(RUNNER.parent))

import run_each_alone  # noqa: E402

PASSES = "import unittest\nclass A(unittest.TestCase):\n    def test_a(self):\n        pass\n"
FAILS = PASSES.replace("pass", "self.fail('red on purpose')")
LEAVES_SOMETHING = "import os\nos.environ['LEFT_BEHIND'] = '1'\n" + PASSES
NEEDS_A_CLEAN_START = PASSES.replace("pass", "import os; self.assertNotIn('LEFT_BEHIND', os.environ)")
NEVER_ENDS = PASSES.replace("pass", "import time; time.sleep(60)")


@pytest.fixture
def folder(tmp_path):
    def with_files(**files):
        for name, text in files.items():
            (tmp_path / f"test_{name}.py").write_text(text)
        return tmp_path
    return with_files


def run(folder, *options):
    return subprocess.run([sys.executable, str(RUNNER), str(folder), *options], capture_output=True, text=True)


def test_every_file_runs_apart_from_the_others(folder):
    done = run(folder(a=LEAVES_SOMETHING, b=NEEDS_A_CLEAN_START), "--at-once", "1")
    assert (done.returncode, done.stdout.splitlines()[-1]) == (0, "2 files, 2 tests, failed: none")


def test_one_red_file_makes_the_run_red_and_shows_why(folder):
    done = run(folder(a=PASSES, b=FAILS))
    assert done.returncode == 1
    assert "red on purpose" in done.stdout and "failed: test_b" in done.stdout


@pytest.mark.parametrize("text", ["import nothing_of_that_name\n", "raise SystemExit(0)\n"])
def test_a_file_that_never_gets_to_its_tests_is_red(folder, text):
    assert run(folder(a=text)).returncode == 1


def test_an_empty_folder_is_red(folder):
    assert run(folder()).returncode == 1


def test_a_file_that_never_ends_is_stopped_and_red(folder):
    assert run_each_alone.run_alone(folder(a=NEVER_ENDS) / "test_a.py", seconds=1) == (False, "stopped after 1 seconds")


def test_the_parts_of_the_workflow_hold_every_file_once():
    job = yaml.safe_load(WORKFLOW.read_text())["jobs"]["brain"]
    parts = job["strategy"]["matrix"]["part"]
    assert parts == list(range(1, len(parts) + 1)) and not job["strategy"]["fail-fast"]
    command = next(step["run"] for step in job["steps"] if step.get("name") == "Run the brain tests")
    assert f"--part ${{{{ matrix.part }}}} --parts {len(parts)}" in command
    tests = REPO / "brain" / "tests"
    held = [file for part in parts for file in run_each_alone.files_of_part(tests, part, len(parts))]
    assert sorted(held) == sorted(tests.glob("test_*.py")) and len(held) == len(set(held))
