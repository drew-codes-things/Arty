import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest

from process.tools import registry, win_system

NEEDING = {name: spec["parameters"]["required"] for name, _run, _is_on, spec in registry.SPECS if spec["parameters"].get("required")}


@pytest.mark.parametrize("name", NEEDING)
def test_no_tool_acts_on_a_default_in_place_of_what_it_needs(name, monkeypatch):
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nowhere/bus")
    run, _is_on = registry._HANDLERS[name]
    monkeypatch.setitem(registry._HANDLERS, name, (run, lambda: True))
    told = registry.run(name, "{}")
    assert told.startswith(f"Wrong arguments for {name}") and all(needed in told for needed in NEEDING[name])


def test_do_not_disturb_on_windows_needs_to_be_told_which_way():
    with pytest.raises(TypeError, match="'on'"):
        win_system.system_do_not_disturb()
