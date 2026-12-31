import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
from parts_parent import HELLO, Parent, StandInBrain, unpacked_parts

SCRIPT = Path(__file__).resolve().parents[2] / "build-voice-parts.py"
LISTEN = {"type": "allow", "use": "listen", "mode": "once", "id": 1}
URL = "https://example.com/arty-parts-linux-x64.tar.gz"
SITE = "python/lib/python3.12/site-packages"


def script():
    spec = importlib.util.spec_from_file_location("build_voice_parts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def stage(tmp_path):
    stage = unpacked_parts(tmp_path / "stage", models_in=tmp_path / "stage")
    files = {"python/bin/python3.12": "program", "python/bin/pip": "x", "extension/background.js": "x", "server/arty_server.py": "x",
             "server/tests/test_x.py": "x", f"{SITE}/numpy/a.py": "numbers", f"{SITE}/numpy/__pycache__/a.pyc": "x",
             f"{SITE}/fastapi/a.py": "x", f"{SITE}/uvicorn-1.0.dist-info/METADATA": "x", f"{SITE}/fastapi_like/a.py": "x"}
    for name, text in files.items():
        path = stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    (stage / "python/bin/python3.12").chmod(0o755)
    (stage / "python/bin/python3").symlink_to("python3.12")
    (stage / SITE / "linked").symlink_to("numpy")
    return stage


def packed(stage, out, **options):
    return script().pack("linux-x64", stage, out, URL, **options)


def members_of(out):
    with tarfile.open(out) as archive:
        return archive.getmembers()


def test_the_archive_holds_plain_files_and_folders_sorted_without_links(stage, tmp_path):
    packed(stage, tmp_path / "a.tar.gz")
    members = members_of(tmp_path / "a.tar.gz")
    names = [member.name for member in members]
    assert names == sorted(names)
    assert all(member.isfile() or member.isdir() for member in members)
    assert {(member.mtime, member.uid, member.gid, member.uname, member.gname) for member in members} == {(0, 0, 0, "", "")}
    assert not any(name.startswith("/") or ".." in name.split("/") for name in names)
    assert {"python/bin/python3", f"{SITE}/linked/a.py", f"{SITE}/fastapi_like/a.py", "server/parts.py"} <= set(names)
    assert next(member for member in members if member.name == "python/bin/python3").mode == 0o755
    left_out = ("arty_server", "server/tests", "/fastapi/", "uvicorn", "__pycache__", "bin/pip")
    assert not any(part in name for part in left_out for name in names)
    assert not any(name.split("/")[0] == "models" for name in names)


def test_pythons_library_is_packed_once(stage, tmp_path):
    library, second_name = stage / "python/lib/libpython3.12.so.1.0", stage / "python/lib/libpython3.12.so"
    library.write_bytes(b"library")
    (stage / "python/lib/libpython3.so").write_bytes(b"a small one that names the other")
    second_name.symlink_to(library.name)
    packed(stage, tmp_path / "a.tar.gz")
    names = [member.name for member in members_of(tmp_path / "a.tar.gz")]
    assert [name for name in names if "libpython" in name] == ["python/lib/libpython3.12.so.1.0", "python/lib/libpython3.so"]
    second_name.unlink()
    library.rename(second_name)
    packed(stage, tmp_path / "b.tar.gz")
    assert "python/lib/libpython3.12.so" in [member.name for member in members_of(tmp_path / "b.tar.gz")]


def test_the_same_folder_gives_the_same_bytes(stage, tmp_path):
    first, second = tmp_path / "a.tar.gz", tmp_path / "b.tar.gz"
    entry, _sizes = packed(stage, first)
    os.utime(stage / "server/parts.py", (1, 1))
    assert packed(stage, second)[0] == entry
    assert first.read_bytes() == second.read_bytes()
    assert first.read_bytes()[4:8] == bytes(4)


def test_the_entry_says_what_is_in_the_archive(stage, tmp_path):
    module, out = script(), tmp_path / "a.tar.gz"
    entry, _sizes = packed(stage, out)
    models = entry.pop("models")
    assert all(list(model) == ["url", "bytes", "sha256", "path"] for model in models)
    assert entry == {"url": URL, "bytes": out.stat().st_size, "sha256": module.sha256_of(out),
                     "unpackedBytes": sum(member.size for member in members_of(out)),
                     "programSha256": hashlib.sha256(b"program").hexdigest(),
                     "program": "python/bin/python3", "args": ["server/parts.py"]}


def test_models_are_named_or_inside(stage, tmp_path):
    module, out = script(), tmp_path / "a.tar.gz"
    models = packed(stage, out)[0]["models"]
    assert [model["path"] for model in models] == ["models/kokoro/kokoro-v1.0.onnx", "models/kokoro/voices-v1.0.bin",
                                                   "models/whisper/base.en/config.json", "models/whisper/base.en/model.bin",
                                                   "models/whisper/base.en/tokenizer.json", "models/whisper/base.en/vocabulary.txt"]
    assert models[0]["url"].endswith("/model-files-v1.0/kokoro-v1.0.onnx")
    assert models[0]["sha256"] == module.sha256_of(stage / models[0]["path"])
    assert "models" not in packed(stage, out, with_models=True)[0]
    assert "models/whisper/base.en/model.bin" in [member.name for member in members_of(out)]


@pytest.mark.parametrize("target", ["/etc/hostname", "../../outside", "gone", "."])
def test_a_link_that_leaves_the_folder_or_loops_stops_it(stage, tmp_path, target):
    (tmp_path / "outside").write_text("x")
    (stage / "server" / "link").symlink_to(target)
    with pytest.raises(Exception, match="leads"):
        packed(stage, tmp_path / "a.tar.gz")


@pytest.mark.parametrize("name", ["con.txt", "a:b", "ends.", "back\\slash", "caf\u00e9", "n" * 101])
def test_a_name_the_app_would_refuse_stops_it(stage, tmp_path, name):
    (stage / "server" / name).write_text("x")
    with pytest.raises(Exception, match="name|too long"):
        packed(stage, tmp_path / "a.tar.gz")


@pytest.mark.parametrize("name", ["/etc/passwd", "../x", "a/../x", "a//x", "./x", "a/.", ""])
def test_absolute_names_and_steps_up_are_refused(name):
    module = script()
    with pytest.raises(module.CannotPack):
        module.check_name(name)


def test_the_script_prints_the_entry_and_nothing_when_it_fails(stage, tmp_path):
    out = tmp_path / "a.tar.gz"
    command = [sys.executable, str(SCRIPT), "linux-x64", "--stage", str(stage), "--out", str(out), "--url", URL]
    done = subprocess.run(command, capture_output=True, text=True, check=True)
    assert json.loads(done.stdout)["linux-x64"]["bytes"] == out.stat().st_size
    assert [model["path"].split("/")[0] for model in json.loads(done.stdout)["linux-x64"]["models"]] == ["models"] * 6
    assert "MB  library numpy" in done.stderr
    (stage / "python/bin/python3").unlink()
    done = subprocess.run(command, capture_output=True, text=True)
    assert (done.returncode, done.stdout) == (1, "")
    assert not out.exists()


def test_the_program_starts_from_the_unpacked_archive(stage, tmp_path):
    out, folder = tmp_path / "a.tar.gz", tmp_path / "unpacked"
    packed(stage, out)
    with tarfile.open(out) as archive:
        archive.extractall(folder, filter="data")
    parent = Parent(folder)
    parent.send(HELLO)
    assert parent.next()["type"] == "ready"
    assert parent.close() == 0


@pytest.mark.parametrize("are_inside", [False, True])
def test_the_program_finds_every_model_where_its_path_says(stage, tmp_path, are_inside):
    out, app = tmp_path / "a.tar.gz", tmp_path / "app"
    entry, _sizes = packed(stage, out, with_models=are_inside)
    with tarfile.open(out) as archive:
        archive.extractall(app / "installed", filter="data")
    for model in entry.get("models", ()):
        place = app / model["path"]
        place.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(stage / model["path"], place)
    brain, parent = StandInBrain(), Parent(app / "installed")
    parent.send(HELLO, brain.setup(parent.data, voice="bm_nobody"), brain.setup(parent.data), LISTEN)
    assert [parent.next()["type"], parent.next(), parent.next()] == ["ready", {"type": "unset", "why": "voice"}, {"type": "set"}]
    assert parent.next() == {"type": "used", "use": "listen", "id": 1}
    assert not any(kind == "note" for kind, _words in parent.told)
    assert "said by bf_emma" in parent.all_notes()
    parent.close()
    brain.close()
