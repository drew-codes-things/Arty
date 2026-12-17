import os
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
WORKFLOW = REPO / ".github" / "workflows" / "tests.yml"
PYTHON_TEST_FILE = re.compile(r"^test_.*\.py$")
FOLDERS_NEVER_SEARCHED = {"node_modules", "__pycache__", "venv", "site-packages"}
MATRIX_FOLDER = re.compile(r"\$\{\{\s*matrix\.(\w+)\s*\}\}")
COMMAND_WORD_SPLIT = re.compile(r"[\s'\"=;&|()]+")


def is_searched(folder_name):
    return not folder_name.startswith(".") and folder_name not in FOLDERS_NEVER_SEARCHED


def folders_with_python_tests(repo=REPO):
    found = set()
    for folder, subfolders, files in os.walk(repo):
        subfolders[:] = [name for name in subfolders if is_searched(name)]
        if any(PYTHON_TEST_FILE.match(name) for name in files):
            found.add(Path(folder).relative_to(repo).as_posix())
    return found


def tracked_folders_with_python_tests(repo=REPO):
    listed = subprocess.run(["git", "-C", str(repo), "ls-files"], capture_output=True, text=True, check=True).stdout
    return {str(PurePosixPath(path).parent) for path in listed.splitlines() if PYTHON_TEST_FILE.match(PurePosixPath(path).name)}


def job_folders(job):
    folder = job.get("defaults", {}).get("run", {}).get("working-directory", "")
    from_matrix = MATRIX_FOLDER.fullmatch(folder.strip())
    if from_matrix:
        return [str(value) for value in job["strategy"]["matrix"][from_matrix.group(1)]]
    return [folder]


def folders_run_by(job):
    commands = " ".join(step.get("run", "") for step in job["steps"])
    words = [word.rstrip("/") for word in COMMAND_WORD_SPLIT.split(commands) if word and not word.startswith("-")]
    covered = set()
    for base in job_folders(job):
        if base:
            covered.add(base)
        covered |= {os.path.normpath(os.path.join(base, word)) for word in words}
    return covered


def test_every_folder_of_python_tests_is_run_by_a_job():
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    covered = set().union(*(folders_run_by(job) for job in jobs.values()))
    assert sorted(folders_with_python_tests() - covered) == []


@pytest.mark.skipif(shutil.which("git") is None or not (REPO / ".git").exists(), reason="needs a git checkout")
def test_the_search_finds_every_folder_git_tracks_tests_in():
    assert sorted(tracked_folders_with_python_tests() - folders_with_python_tests()) == []


def test_a_new_folder_of_python_tests_is_noticed_until_a_job_runs_it(tmp_path):
    (tmp_path / "new-part" / "tests").mkdir(parents=True)
    (tmp_path / "new-part" / "tests" / "test_new.py").write_text("")
    (tmp_path / "node_modules" / "lib").mkdir(parents=True)
    (tmp_path / "node_modules" / "lib" / "test_vendor.py").write_text("")
    assert folders_with_python_tests(tmp_path) == {"new-part/tests"}
    job = {"defaults": {"run": {"working-directory": "new-part"}},
           "steps": [{"run": "python -m unittest discover -s tests"}]}
    assert "new-part/tests" in folders_run_by(job)
