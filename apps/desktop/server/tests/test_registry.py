import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from process.tools import registry


def test_coding_requests_get_the_work_tools(monkeypatch):
    monkeypatch.setattr(registry, "_last_used", {})
    for request in ["fix the bug in my website project", "why is the build failing?", "refactor the login function"]:
        assert registry.WORK_TOOLS <= registry.wanted_tools(request), request


def test_follow_ups_keep_the_tools_used_recently(monkeypatch):
    monkeypatch.setattr(registry, "_last_used", {})
    assert not registry.WORK_TOOLS & registry.wanted_tools("yes, go ahead")
    monkeypatch.setattr(registry, "_last_used", {"computer_edit_file": registry.time.time()})
    assert registry.WORK_TOOLS <= registry.wanted_tools("yes, go ahead")
    monkeypatch.setattr(registry, "_last_used", {"computer_edit_file": registry.time.time() - registry.STICKY_SECONDS - 1})
    assert not registry.WORK_TOOLS & registry.wanted_tools("yes, go ahead")


@pytest.mark.parametrize("name,arguments,shown", [
    ("computer_type", '{"text": 42}', "typing “42”"),
    ("computer_run_command", '{"command": 5}', "running `5`"),
    ("chrome_open", '{"url": 2026}', "opening 2026 in your browser"),
    ("computer_open", '{"app": 7}', "opening 7"),
])
def test_a_number_where_a_string_belongs_is_described_not_fatal(name, arguments, shown):
    assert registry.describe(name, arguments)[0] == shown


def string_parameters():
    found = []
    for name, _handler, _offered, spec in registry.SPECS:
        for parameter, shape in spec["parameters"].get("properties", {}).items():
            if shape.get("type") == "string":
                found.append((name, parameter))
    return found


@pytest.mark.parametrize("after_a_web_page", [False, True])
@pytest.mark.parametrize("name,parameter", string_parameters())
def test_a_number_where_a_string_belongs_never_breaks_the_question_or_the_label(monkeypatch, name, parameter,
                                                                                after_a_web_page):
    monkeypatch.setitem(registry._reply, "read_a_web_page", after_a_web_page)
    arguments = json.dumps({parameter: 7})
    registry.describe(name, arguments)
    question = registry.needs_ok(name, arguments, set())
    assert question is None or isinstance(question, str)


@pytest.mark.parametrize("name,parameter", [("computer_open", "app"), ("computer_run_command", "command"),
                                            ("computer_run_command", "cwd"), ("computer_write_file", "path")])
def test_a_number_for_an_app_command_or_path_is_asked_about_as_that_text(name, parameter):
    as_number = registry.needs_ok(name, json.dumps({parameter: 7}), set())
    assert as_number == registry.needs_ok(name, json.dumps({parameter: "7"}), set())
