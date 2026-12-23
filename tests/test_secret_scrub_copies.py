from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BRAIN_COPY = ROOT / "brain" / "secret_scrub.py"
COPIES = tuple(ROOT / folder / "secret_scrub.py" for folder in ("hub", "doclib", "code-runner"))
GUARDED_PROGRAMS = ("brain/brain.py", "hub/tool_hub.py", "doclib/server.py", "doclib/refresh.py", "code-runner/runner.py")
HUB = ROOT / "hub" / "tool_hub.py"


@pytest.mark.parametrize("copy", COPIES, ids=lambda path: path.parent.name)
def test_every_part_carries_the_brains_own_scrubber(copy):
    assert copy.read_bytes() == BRAIN_COPY.read_bytes()


@pytest.mark.parametrize("program", GUARDED_PROGRAMS)
def test_every_program_guards_its_log_and_its_output(program):
    source = (ROOT / program).read_text()
    assert "secret_scrub.guard_logging()" in source
    assert "secret_scrub.guard_output()" in source.split('if __name__ == "__main__":')[1]


def test_the_code_runner_ships_the_scrubber():
    script = (ROOT / "code-runner" / "deploy.sh").read_text()
    copied = next(line for line in script.splitlines() if line.startswith("cp runner.py"))
    installed = next(line for line in script.splitlines() if line.startswith("install -m 644 runner.py"))
    assert "secret_scrub.py" in copied
    assert "secret_scrub.py" in installed


def test_the_hub_scrubs_its_log_and_its_error_answers():
    source = HUB.read_text()
    assert "secret_scrub.guard_logging()" in source
    assert "payload = secret_scrub.scrubbed_value(payload)" in source
