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
    every_file = [file for place in run_each_alone.folders_run_with(tests) for file in place.glob("test_*.py")]
    assert sorted(held) == sorted(every_file) and len(held) == len(set(held))


@pytest.fixture
def brain_folder(tmp_path, monkeypatch):
    for name in ("tests", "local_addon/tests"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "tests" / "test_a.py").write_text(PASSES)
    monkeypatch.setattr(run_each_alone, "BRAIN", tmp_path)
    monkeypatch.setattr(run_each_alone, "ADD_ON_TESTS", tmp_path / "local_addon" / "tests")
    return tmp_path


def test_the_add_on_s_tests_run_too_and_the_counts_say_from_where(brain_folder, capsys):
    (brain_folder / "local_addon" / "tests" / "test_b.py").write_text(FAILS)
    assert run_each_alone.main([str(brain_folder / "tests")]) == 1
    said = capsys.readouterr().out
    assert "files run: 1 from tests, 1 from local_addon/tests" in said
    assert said.splitlines()[-1] == "2 files, 2 tests, failed: test_b"


def test_a_copy_without_the_add_on_runs_only_its_own_tests(brain_folder, capsys):
    (brain_folder / "local_addon" / "tests").rmdir()
    assert run_each_alone.main([str(brain_folder / "tests")]) == 0
    said = capsys.readouterr().out
    assert "files run: 1 from tests\n" in said and "local_addon" not in said


def test_another_folder_runs_alone(brain_folder, capsys):
    (brain_folder / "local_addon" / "tests" / "test_b.py").write_text(FAILS)
    (brain_folder / "other").mkdir()
    (brain_folder / "other" / "test_c.py").write_text(PASSES)
    assert run_each_alone.main([str(brain_folder / "other")]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "1 files, 1 tests, failed: none"
