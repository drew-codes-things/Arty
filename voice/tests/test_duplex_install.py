import ast
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

DUPLEX = Path(__file__).resolve().parents[1] / "duplex"
TRIAL = DUPLEX / "trial"
OWN_FOLDERS = (TRIAL, DUPLEX, DUPLEX.parent / "assistant", DUPLEX.parent / "tests", DUPLEX.parents[1] / "brain")
PACKAGE_OF = {"haru": "haru-speech", "piper": "piper-tts", "webrtcvad": "webrtcvad-wheels"}
ONLY_WHEN_ASKED_FOR = {"kokoro-onnx"}
sys.path.insert(0, str(DUPLEX))

import pins

SHA = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64


def line(name, version, *hashes):
    return f"{name}=={version} \\\n" + " \\\n".join(f"    --hash={value}" for value in hashes) + "\n"


def test_a_lock_that_holds_every_written_checksum_is_taken():
    locked = line("Some_Package", "1.0", OTHER, SHA) + line("another", "2", OTHER)
    assert pins.problems_of(line("some-package", "1.0", SHA) + "loose\n", locked) == []


@pytest.mark.parametrize("locked", [line("some-package", "1.0", OTHER), line("some-package", "1.1", SHA), "", line("some-package", "1.0", SHA) + "bare==2\n"])
def test_a_lock_with_another_checksum_or_version_is_refused(locked):
    assert pins.problems_of(line("some-package", "1.0", SHA), locked)


def test_a_version_written_without_a_checksum_is_locked_with_those_of_the_index():
    locked = line("some-package", "1.0", OTHER, SHA)
    assert pins.problems_of("some-package==1.0\n", locked) == []
    assert pins.only_written("some-package==1.0\n", locked) == locked


@pytest.mark.parametrize("locked", ["", line("some-package", "1.1", SHA), "some-package==1.0\n"])
def test_a_version_written_without_a_checksum_must_still_be_locked_with_one(locked):
    assert pins.problems_of("some-package==1.0\n", locked)


def test_every_package_the_service_names_has_a_version_and_a_checksum():
    text = (DUPLEX / "requirements.txt").read_text(encoding="utf-8")
    names = [row for row in text.splitlines() if not row.startswith(" ")]
    assert len(pins.pins_in(text)) == len(names) >= 10
    assert all(hashes and all(re.fullmatch(r"sha256:[0-9a-f]{64}", value) for value in hashes) for hashes in pins.pins_in(text).values())


def test_the_trial_speaks_and_hears_with_the_versions_of_the_voice_service():
    trial = pins.pins_in((DUPLEX / "trial" / "requirements.txt").read_text(encoding="utf-8"))
    service = (DUPLEX.parent / "requirements.txt").read_text(encoding="utf-8")
    assert all(f"{name}=={version}" in service for name, version in trial)


def modules_imported_by(tree):
    names = {node.targets[0].id: node.value.value for node in tree.body
             if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and isinstance(node.value, ast.Constant)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield node.module
        elif isinstance(node, ast.Call) and ast.unparse(node.func) == "importlib.import_module" and isinstance(node.args[0], ast.Name):
            yield from (names[name] for name in [node.args[0].id] if name in names)


def packages_the_trial_needs():
    waiting, seen, packages = [*TRIAL.glob("*.py"), DUPLEX / "service.py"], set(), set()
    while waiting:
        path = waiting.pop()
        if path in seen:
            continue
        seen.add(path)
        for module in {name.split(".")[0] for name in modules_imported_by(ast.parse(path.read_text(encoding="utf-8")))}:
            own = next((folder / f"{module}.py" for folder in OWN_FOLDERS if (folder / f"{module}.py").is_file()), None)
            if own:
                waiting.append(own)
            elif module not in sys.stdlib_module_names:
                packages.add(PACKAGE_OF.get(module, module.replace("_", "-")))
    return packages


def test_every_package_the_trial_imports_is_in_one_of_its_requirement_files():
    written = "".join((folder / "requirements.txt").read_text(encoding="utf-8") for folder in (DUPLEX, TRIAL))
    named = set(re.findall(r"^[a-z][a-z0-9-]*", written, re.M))
    needed = packages_the_trial_needs()
    assert {"aiohttp", "faster-whisper", "moonshine-voice", "piper-tts", "webrtcvad-wheels"} <= needed
    assert needed - named <= ONLY_WHEN_ASKED_FOR


def stand_in_tools(folder, model, uv_lock):
    tools = folder / "tools"
    tools.mkdir()
    scripts = {
        "uv": f'#!/bin/bash\necho "$@ config=$UV_NO_CONFIG" >> "{folder}/uv.log"\nwhile [ $# -gt 0 ]; do [ "$1" = --output-file ] && cp "{uv_lock}" "$2"; shift; done\nexit 0\n',
        "python3.12": f'#!/bin/bash\nexec "{sys.executable}" "$@"\n',
        "curl": f'#!/bin/bash\nwhile [ $# -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done\ncp "{model}/$(basename "$1")" "$out"\n'}
    for name, text in scripts.items():
        (tools / name).write_text(text)
        (tools / name).chmod(0o755)
    return tools


@pytest.fixture
def workshop(tmp_path):
    model = tmp_path / "shelf"
    model.mkdir()
    sizes = {}
    for name in ("config.json", "tokenizer.json", "model.safetensors"):
        (model / name).write_bytes(name.encode() * 10)
        sizes[name] = (len(name) * 10, hashlib.sha256(name.encode() * 10).hexdigest())
    copy = tmp_path / "duplex"
    copy.mkdir()
    for name in ("pins.py", "requirements.txt", "requirements-fast.txt"):
        (copy / name).write_text((DUPLEX / name).read_text(encoding="utf-8"), encoding="utf-8")
    script = (DUPLEX / "install.sh").read_text(encoding="utf-8")
    for name, (size, checksum) in sizes.items():
        script = re.sub(rf'"{re.escape(name)} \d+ \S+"', f'"{name} {size} sha256:{checksum}"', script)
    (copy / "install.sh").write_text(script, encoding="utf-8")
    lock = tmp_path / "good.lock"
    lock.write_text((DUPLEX / "requirements.txt").read_text(encoding="utf-8"), encoding="utf-8")

    def install(*options, answer="yes\n", compiler="no-such-compiler", more=()):
        tools = tmp_path / "tools"
        if not tools.exists():
            stand_in_tools(tmp_path, model, lock)
        env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "CC": compiler}
        return subprocess.run(["bash", str(copy / "install.sh"), *options, str(tmp_path / "target"), *more], env=env, input=answer, capture_output=True, text=True, timeout=30)

    return tmp_path, model, lock, install


def test_it_installs_only_with_checksums_and_into_one_folder(workshop):
    folder, _, _, install = workshop
    ran = install()
    assert ran.returncode == 0, ran.stderr
    calls = (folder / "uv.log").read_text()
    assert "--require-hashes --no-build" in calls and "--exclude-newer 2026-12-24" in calls
    assert sorted(path.name for path in (folder / "target" / "model").iterdir()) == ["config.json", "model.safetensors", "tokenizer.json"]


def test_the_packages_for_the_fast_sound_are_named_and_locked_only_when_a_compiler_is_there(workshop):
    folder, _, lock, install = workshop
    without = install()
    assert without.returncode == 0, without.stderr
    assert "requirements-fast.txt" not in without.stdout + (folder / "uv.log").read_text() and "no C compiler" in without.stdout
    (folder / "uv.log").unlink()
    lock.write_text(lock.read_text() + line("triton", "3.9.0", OTHER) + line("flash-linear-attention", "0.6.2", SHA))
    ran = install(compiler="bash")
    assert ran.returncode == 0, ran.stderr
    assert "requirements-fast.txt" in ran.stdout and "no C compiler" not in ran.stdout
    assert "requirements-fast.txt" in (folder / "uv.log").read_text().splitlines()[0]
    assert pins.pins_in((folder / "target" / "requirements.lock").read_text())[("triton", "3.9.0")] == {OTHER}


def test_another_version_of_a_fast_package_in_the_lock_installs_nothing(workshop):
    folder, _, lock, install = workshop
    lock.write_text(lock.read_text() + line("triton", "3.8.0", OTHER) + line("flash-linear-attention", "0.6.2", SHA))
    ran = install(compiler="bash")
    assert ran.returncode == 1 and "triton" in ran.stderr
    assert "venv" not in (folder / "uv.log").read_text()


def oldest_system_named_under(heading):
    page = (DUPLEX.parents[1] / "docs" / "talking-at-the-same-time.md").read_text(encoding="utf-8")
    return set(re.findall(r"glibc (\d+\.\d+)", page.split(f"\n## {heading}\n")[1].split("\n## ")[0]))


def test_only_the_trial_needs_the_newer_system_and_the_page_says_so(workshop):
    folder, _, lock, install = workshop
    assert install().returncode == 0
    lock.write_text(lock.read_text() + (TRIAL / "requirements.txt").read_text(encoding="utf-8"))
    ran = install(more=[str(TRIAL / "requirements.txt")])
    assert ran.returncode == 0, ran.stderr
    platforms = re.findall(r"--python-platform x86_64-manylinux_(\d+)_(\d+) ", (folder / "uv.log").read_text())
    assert platforms == [("2", "28"), ("2", "34")]
    assert oldest_system_named_under("Switching it on") == {"2.28"}
    assert oldest_system_named_under("The trial on a rented card") == {"2.34"}


def test_the_packages_for_the_fast_sound_have_exact_versions():
    found = pins.pins_in((DUPLEX / "requirements-fast.txt").read_text(encoding="utf-8"))
    assert set(found) == {("triton", "3.9.0"), ("flash-linear-attention", "0.6.2")}


def test_it_asks_first_and_names_what_it_takes_from_where_and_how_much(workshop):
    folder, _, _, install = workshop
    for answer in ("", "no\n", "y\n", "\n"):
        ran = install(answer=answer)
        assert ran.returncode == 1 and "nothing was installed" in ran.stderr
    assert not (folder / "uv.log").exists() and not (folder / "target").exists()
    for words in ("https://huggingface.co/", "higurashi-ai/Haru-4B", "https://pypi.org/simple", "45 GB", str(folder / "target"), "Type yes"):
        assert words in ran.stdout


def test_the_question_names_the_real_size_of_the_model():
    ran = subprocess.run(["bash", str(DUPLEX / "install.sh"), "--ask", "/nowhere"], input="yes\n", capture_output=True, text=True, timeout=10)
    assert ran.returncode == 0 and "10.6 GB" in ran.stdout and not Path("/nowhere").exists()


def test_yes_can_be_given_beforehand(workshop):
    _, _, _, install = workshop
    assert install("--yes", answer="").returncode == 0


def test_only_the_named_index_and_no_settings_of_the_user_are_used(workshop):
    folder, _, _, install = workshop
    assert install().returncode == 0
    calls = (folder / "uv.log").read_text().splitlines()
    assert len(calls) == 3 and all(call.endswith("config=1") for call in calls)
    assert all("--default-index https://pypi.org/simple" in call for call in calls if "pip" in call)


def test_the_model_is_fetched_at_one_fixed_revision():
    notice = (DUPLEX.parent / "NOTICE").read_text(encoding="utf-8")
    revision = re.search(r"Haru-4B at revision ([0-9a-f]{40})", notice)[1]
    assert f"https://huggingface.co/higurashi-ai/Haru-4B/resolve/{revision}}}" in (DUPLEX / "install.sh").read_text(encoding="utf-8")


def test_only_the_written_checksums_reach_the_install(workshop):
    folder, _, lock, install = workshop
    written = (DUPLEX / "requirements.txt").read_text(encoding="utf-8")
    lock.write_text(written.replace("--hash=", f"--hash={OTHER} \\\n    --hash=", 1) + line("indirect", "3", OTHER) + "    # via torch\n")
    assert install().returncode == 0
    locked = pins.pins_in((folder / "target" / "requirements.lock").read_text())
    assert {name: found for name, found in locked.items() if name[0] != "indirect"} == pins.pins_in(written)
    assert locked[("indirect", "3")] == {OTHER}


def test_a_lock_keeps_its_shape_when_checksums_are_taken_out():
    locked = line("Some_Package", "1.0", OTHER, SHA, OTHER) + "    # via another\n" + line("another", "2", OTHER)
    wanted = line("Some_Package", "1.0", SHA) + "    # via another\n" + line("another", "2", OTHER)
    assert pins.only_written(line("some-package", "1.0", SHA), locked) == wanted


def packages_without_a_checksum(text):
    pinned = {name for (name, _), hashes in pins.pins_in(text).items() if hashes}
    return {row for row in re.findall(r"^[a-z][a-z0-9-]*", text, re.M) if row not in pinned}


def test_the_page_names_every_package_without_a_checksum():
    loose = [packages_without_a_checksum((DUPLEX / name).read_text(encoding="utf-8")) for name in ("requirements-fast.txt", "trial/requirements.txt")]
    page = (DUPLEX.parents[1] / "docs" / "talking-at-the-same-time.md").read_text(encoding="utf-8")
    assert loose == [{"triton", "flash-linear-attention"}, {"webrtcvad-wheels"}]
    assert all(f"`{name}`" in page for names in loose for name in names)


def test_the_unit_reaches_nothing_but_this_machine():
    unit = (DUPLEX.parents[1] / "services" / "optional" / "arty-duplex.service").read_text(encoding="utf-8").splitlines()
    assert "IPAddressDeny=any" in unit and [row for row in unit if row.startswith("IPAddressAllow")] == ["IPAddressAllow=localhost"]


def test_a_changed_model_file_is_deleted_and_stops_the_install(workshop):
    folder, model, _, install = workshop
    (model / "model.safetensors").write_bytes(b"x" * 170)
    ran = install()
    assert ran.returncode == 1 and "deleted" in ran.stderr
    assert not (folder / "target" / "model" / "model.safetensors").exists()


def test_a_lock_without_the_written_checksums_installs_nothing(workshop):
    folder, _, lock, install = workshop
    lock.write_text(line("torch", "2.16.0", OTHER))
    ran = install()
    assert ran.returncode == 1 and "torch" in ran.stderr
    assert "venv" not in (folder / "uv.log").read_text()


def test_the_small_file_is_checked_by_its_git_name(tmp_path):
    path = tmp_path / "config.json"
    path.write_bytes(b"what is up, doc?")
    assert pins.matches(path, 16, "blob:bd9dbf5aae1a3862dd1526723246b20206e5fc37")
    assert not pins.matches(path, 16, "blob:" + "0" * 40) and not pins.matches(path, 15, "blob:bd9dbf5aae1a3862dd1526723246b20206e5fc37")
