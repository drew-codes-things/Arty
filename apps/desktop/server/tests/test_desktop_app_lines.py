import hashlib
import importlib.util
import json
import threading
import time
from pathlib import Path

import pytest
from parts_parent import SERVER
from process import config, parts_setup
from process.parts_questions import MOST_CARDS_A_MINUTE, MOST_TITLE, MOST_WORDS, SECONDS_BETWEEN, Questions, can_be_shown
from process.parts_session import SETTINGS, VERSION, Session, message_in
from process.parts_told import Teller
from process.parts_uses import Uses
from process.tools import computer, registry

FILE = Path(__file__).resolve().parent / "desktop_app_lines.json"
SAME_IN_BOTH_REPOSITORIES = {2: "3389c3ad67132aa6ccd3bb4e7abf63c869c434b67b33241e2959c3b4fc34a0d3"}
LINES = json.loads(FILE.read_text(encoding="utf-8"))
TO_THE_PROGRAM, TO_THE_APP, MODELS = LINES["to the program"], LINES["to the app"], LINES["models"]
HELD_BACK = ("ask with a title of 81", "ask with words of 1001", "ask with empty words", "ask that turns the text around",
             "ask with an invisible character", "ask with a blank looking character", "ask with a tab", "ask with a carriage return")
ALSO_REFUSED_BY_THE_APP = ("\u303f", "\ufffc", "\U00013441", "\U00013442", "\U0001da7f", "\U0001da80", "\u0915\u093e\u093e\u093e\u093e")


def named(entries):
    return pytest.mark.parametrize("line", [pytest.param(entry["line"], id=entry["name"]) for entry in entries])


def as_sent(line):
    return (line if isinstance(line, str) else json.dumps(line)).encode() + b"\n"


def right(name):
    return next(entry["line"] for entry in TO_THE_APP["right"] if entry["name"] == name)


def test_the_copy_belongs_to_the_version_spoken_here():
    assert LINES["version"] == VERSION
    assert hashlib.sha256(FILE.read_bytes()).hexdigest() == SAME_IN_BOTH_REPOSITORIES[VERSION]


@named(TO_THE_PROGRAM["right"])
def test_every_right_line_of_the_app_is_understood(line):
    assert message_in(as_sent(line)) == line


@named(TO_THE_PROGRAM["wrong"])
def test_every_wrong_line_of_the_app_is_not(line):
    assert message_in(as_sent(line)) is None


def test_the_pause_between_two_cards_and_the_most_in_a_minute_are_the_agreed_ones():
    assert LINES["limits"] == {"seconds between cards": SECONDS_BETWEEN, "cards in a minute": MOST_CARDS_A_MINUTE}


def test_a_voice_is_taken_by_the_agreed_rule():
    voices = LINES["voices"]
    assert [voice for voice in voices["right"] + voices["wrong"] if SETTINGS["voice"](voice)] == voices["right"]


class Program:
    def __init__(self, why=None):
        self.said, self.begun = [], []
        self.questions = Questions(self.said.append)
        self.uses = Uses(self.said.append, self.begun.append, self.questions.withdraw)
        self.session = Session(self.said.append, self.uses, lambda _settings, answer: answer(why), self.questions.answer,
                               self.questions.wait)

    def take(self, *names):
        for name in names:
            line = next(entry["line"] for entry in TO_THE_PROGRAM["right"] if entry["name"] == name)
            assert self.session.take(as_sent(line)) is True
        return self

    def ask(self, line):
        asking = threading.Thread(target=self.questions.ask, args=(self.begun[0], [], line["title"], line["words"], line["read"], lambda: False))
        before = len(self.said)
        asking.start()
        deadline = time.monotonic() + 5
        while len(self.said) == before and time.monotonic() < deadline:
            time.sleep(0.005)
        return asking


@pytest.mark.parametrize("why", [None, "address", "key", "voice", "data", "unreachable"])
def test_the_answers_to_the_settings_are_the_agreed_ones(why):
    answered = right(f"unset {why}" if why else "set")
    assert Program(why).take("hello", "setup", "ping").said == [right("ready"), answered, right("pong")]


@pytest.mark.parametrize("name", ["ask after nothing", "ask after a look", "ask when it cannot tell"])
def test_a_question_and_its_end_are_the_agreed_lines(name):
    program = Program().take("hello", "allow once")
    asking = program.ask(right(name))
    program.take("stop")
    asking.join(10)
    assert program.said == [right("ready"), right(name), right("withdraw"), right("stopped")]


def test_the_end_of_one_use_is_the_agreed_line():
    program = Program().take("hello", "allow once")
    program.uses.end(program.begun[0])
    assert program.said[-1] == right("used")


@pytest.mark.parametrize("kind", ["heard", "answer", "note"])
def test_what_is_told_is_the_agreed_line(kind):
    said, line = [], right(f"told {kind}")
    Teller(said.append).tell(kind, line["words"])
    assert said == [line]


@pytest.mark.parametrize("name", HELD_BACK)
def test_a_question_the_app_would_refuse_is_never_asked(name):
    line = next(entry["line"] for entry in TO_THE_APP["wrong"] if entry["name"] == name)
    assert not (can_be_shown(line["title"], MOST_TITLE) and can_be_shown(line["words"], MOST_WORDS))


@pytest.mark.parametrize("refused", ALSO_REFUSED_BY_THE_APP, ids=ascii)
def test_a_right_question_with_what_the_app_refuses_is_never_asked(refused):
    line = right("ask after nothing")
    assert can_be_shown(line["title"], MOST_TITLE) and can_be_shown(line["words"], MOST_WORDS)
    assert not can_be_shown(line["title"] + refused, MOST_TITLE)
    assert not can_be_shown(line["words"] + refused, MOST_WORDS)


def test_what_was_read_is_named_with_the_agreed_words():
    assert list(registry.SOURCES) == right("ask when it cannot tell")["read"]


@pytest.fixture
def beside_the_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "REPO_ROOT", tmp_path / "installed")
    monkeypatch.setitem(config._models_beside, "folder", None)
    parts_setup.find_models_beside_the_parts()
    return tmp_path


@pytest.mark.parametrize("path", MODELS["right"])
def test_a_model_is_looked_for_at_its_path_beside_the_parts(beside_the_parts, path):
    assert config.resolve(path) == beside_the_parts / path


@pytest.mark.parametrize("path", MODELS["wrong"])
def test_the_script_never_names_a_model_by_another_kind_of_path(path):
    spec = importlib.util.spec_from_file_location("build_voice_parts", SERVER.parent / "build-voice-parts.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    try:
        script.check_name(path)
    except script.CannotPack:
        return
    assert script.named_models({path: FILE}) == []


@pytest.mark.parametrize("name", LINES["windows"])
def test_the_apps_own_window_is_known_by_each_of_its_names(monkeypatch, name):
    from process import parts_voice

    monkeypatch.setattr(computer, "ARTYS_OWN_APPS", set())
    computer.count_as_own(parts_voice.OWN_WINDOWS)
    assert computer.is_artys_own_window((name, "Settings"))
