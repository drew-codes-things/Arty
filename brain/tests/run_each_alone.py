import argparse
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BRAIN = Path(__file__).resolve().parents[1]
LONGEST_FILE_SECONDS = 2400
MADE_UP_KEYS = {"BRAIN_API_KEY": "abcdefghijklmnopqrstuvwxyz0123456789", "MCPO_API_KEY": "k"}
TESTS_RAN = re.compile(r"^Ran (\d+) tests?", re.MULTILINE)


def files_of_part(folder: Path, part: int, parts: int) -> list[Path]:
    return sorted(folder.glob("test_*.py"))[part - 1::parts]


def run_alone(file: Path, seconds: int = LONGEST_FILE_SECONDS) -> tuple[bool, str]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        own = {"HOME": home, "TMPDIR": home, "PYTHONPATH": os.pathsep.join((str(file.parent), str(BRAIN)))}
        try:
            done = subprocess.run([sys.executable, "-m", "unittest", file.stem], cwd=BRAIN, env={**os.environ, **MADE_UP_KEYS, **own},
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace", timeout=seconds)
        except subprocess.TimeoutExpired:
            return False, f"stopped after {seconds} seconds"
    return done.returncode == 0 and TESTS_RAN.search(done.stdout) is not None, done.stdout


def run_all(files: list[Path], at_once: int) -> list[str]:
    failed, ran = [], 0
    with ThreadPoolExecutor(at_once) as pool:
        for file, (passed, output) in zip(files, pool.map(run_alone, files)):
            ran += sum(int(count) for count in TESTS_RAN.findall(output))
            print("ok  " if passed else "FAIL", file.stem, flush=True)
            if not passed:
                failed.append(file.stem)
                print(output, flush=True)
    print(f"{len(files)} files, {ran} tests, failed: {' '.join(failed) or 'none'}")
    return failed


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run each test file in a process and home folder of its own")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--part", type=int, default=1)
    parser.add_argument("--parts", type=int, default=1)
    parser.add_argument("--at-once", type=int, default=2)
    chosen = parser.parse_args(arguments)
    if not 1 <= chosen.part <= chosen.parts:
        parser.error("--part must be between 1 and --parts")
    files = files_of_part(chosen.folder.resolve(), chosen.part, chosen.parts)
    if not files:
        print(f"no test files in {chosen.folder}")
        return 1
    return 1 if run_all(files, chosen.at_once) else 0


if __name__ == "__main__":
    sys.exit(main())
