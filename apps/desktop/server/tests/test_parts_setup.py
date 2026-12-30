import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from parts_parent import HELLO, KEY, Parent, StandInBrain, data_folder, unpacked_parts

posix_only = pytest.mark.skipif(os.name != "posix", reason="folder rights are read on POSIX systems only")


@pytest.fixture
def folder(tmp_path):
    return unpacked_parts(tmp_path / "parts")


@pytest.fixture
def answer_to(folder):
    brain, parent = StandInBrain(), Parent(folder)
    parent.send(HELLO)
    assert parent.next()["type"] == "ready"

    def answer(**changed):
        parent.send({**brain.setup(parent.data), **changed})
        return parent.next()

    answer.brain, answer.parent = brain, parent
    yield answer
    parent.close()
    brain.close()


def unset(why):
    return {"type": "unset", "why": why}


def wrong_folders(folder, beside):
    (beside / "a-file").write_text("x")
    (beside / "a-link").symlink_to(folder)
    (beside / "open").mkdir()
    (beside / "open").chmod(0o750)
    inside = Path(data_folder(folder / "data"))
    return [str(folder), str(inside), str(beside / "a-link"), str(beside / "a-link" / "data"), str(beside / "a-file"),
            str(beside / "gone"), str(beside / "open"), "data", "", f"{beside}/../parts/data"]


@posix_only
def test_a_folder_that_is_not_only_for_this_user_or_in_the_parts_is_refused(answer_to, folder):
    folder.chmod(0o700)
    for wrong in wrong_folders(folder, answer_to.parent.beside):
        assert answer_to(data=wrong) == unset("data"), wrong
    assert answer_to() == {"type": "set"}


def test_an_unknown_voice_is_named(answer_to):
    assert answer_to(voice="bm_nobody") == unset("voice")
    assert answer_to(voice="bm_george") == {"type": "set"}


def test_a_key_arty_does_not_know_is_named_and_never_sent(answer_to):
    assert answer_to(key="another-key") == unset("key")
    assert not any(sent for _path, sent in answer_to.brain.looked_up)
    assert answer_to() == {"type": "set"}
    assert ("/v1/models", f"Bearer {KEY}") in answer_to.brain.looked_up


@pytest.mark.parametrize("status,kind", [(401, "KeyNotAccepted"), (403, "KeyNotAccepted"), (500, "NotArty"), (200, "NotArty")])
def test_what_arty_answers_is_told_apart(status, kind):
    from process import connection

    answer = SimpleNamespace(status_code=status, json=dict)
    with pytest.raises(getattr(connection, kind)):
        connection.check(connection.Connection("https://arty.example.com/v1", KEY), get=lambda *_place, **_more: answer)


def test_an_arty_that_is_off_is_unreachable_and_can_be_tried_again(answer_to):
    assert answer_to(address="http://127.0.0.1:9/v1") == unset("unreachable")
    assert answer_to() == {"type": "set"}


def test_the_program_still_answers_while_arty_is_slow(answer_to):
    answer_to.brain.lookup_delay = 1.0
    answer_to.parent.send(answer_to.brain.setup(answer_to.parent.data), {"type": "ping"})
    assert [answer_to.parent.next(), answer_to.parent.next()] == [{"type": "pong"}, {"type": "set"}]


def test_the_version_and_the_answer_to_the_settings_come_before_anything_slow(folder):
    brain, parent = StandInBrain(), Parent(folder, STAND_IN_LOAD_SECONDS="6")
    started = time.monotonic()
    parent.send(HELLO, brain.setup(parent.data), {"type": "ping"})
    ready = parent.next()
    assert (ready["type"], ready["version"]) == ("ready", 2)
    assert {parent.next()["type"], parent.next()["type"]} == {"pong", "set"}
    parent.send({"type": "ping"})
    assert parent.next() == {"type": "pong"}
    assert time.monotonic() - started < 6
    parent.send({"type": "allow", "use": "listen", "mode": "once", "id": 1})
    assert parent.noted("microphone opened")
    assert time.monotonic() - started >= 6
    parent.close()
    brain.close()


def test_nothing_slow_is_loaded_to_say_hello(folder):
    script = ("import sys\nsys.path.insert(0, 'server')\nimport parts\n"
              "print(sorted(set(sys.modules) & {'numpy', 'requests', 'yaml', 'openai', 'sounddevice'}))")
    done = subprocess.run([sys.executable, "-c", script], cwd=folder, capture_output=True, text=True, check=True)
    assert done.stdout == "[]\n"


def test_settings_that_cannot_be_read_name_the_folder(answer_to):
    settings = Path(answer_to.parent.data) / "arty_config.yaml"
    settings.write_text("brain: [")
    assert answer_to() == unset("data")
    settings.unlink()
    assert answer_to() == {"type": "set"}


def everything_in(folder):
    return {path: path.stat().st_mtime_ns for path in folder.rglob("*")}


def test_a_whole_use_leaves_the_parts_folder_as_it_was_and_the_history_beside_it(answer_to, folder):
    before = everything_in(folder)
    assert answer_to() == {"type": "set"}
    answer_to.parent.send({"type": "allow", "use": "listen", "mode": "once", "id": 1})
    assert answer_to.parent.next() == {"type": "used", "use": "listen", "id": 1}
    assert answer_to.parent.close() == 0
    assert everything_in(folder) == before
    data = Path(answer_to.parent.data)
    assert {"chat_history.json", "arty_config.yaml"} <= {path.name for path in data.iterdir()}
    assert "All is well." in (data / "chat_history.json").read_text()
    if os.name == "posix":
        assert all(path.stat().st_mode & 0o077 == 0 for path in data.iterdir())
