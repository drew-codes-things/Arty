import json
import os
import shutil
import stat
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))

import arty_whatsapp as bot_module  # noqa: E402
import whatsapp_linking as linking  # noqa: E402
import whatsapp_setup as setup  # noqa: E402
from test_linked_route import HERE, OWNER, STRANGER, clock, world  # noqa: E402, F401

SPARE = "4915550003333"
CODE = {"say": "code", "code": "ABCD-1234"}
READY = {"WHATSAPP_OWNER_NUMBER": OWNER, "ARTY_API_KEY": "k"}


def linked_to(number):
    return {"say": "number", "id": number}


def written(settings):
    return "".join(f"{name}={value}\n" for name, value in settings.items())


def answers(*typed):
    left = list(typed)
    return lambda question: left.pop(0)


@pytest.fixture
def tools(tmp_path, monkeypatch):
    folder, tools = tmp_path / "bot", tmp_path / "tools"
    (folder / "linked_helper").mkdir(parents=True)
    (folder / "linked_helper" / "go.sum").touch()
    tools.mkdir()
    (tools / "cc").write_text("#!/bin/sh\n")
    go = f"""#!{sys.executable}
import json, os, pathlib, shutil, sys
here = pathlib.Path({str(tools)!r})
plan = json.loads((here / "plan.json").read_text())
if sys.argv[1] == "env":
    print(plan.get("go", "go1.24.4"))
    sys.exit()
(here / "built.json").write_text(json.dumps([sys.argv[1:], os.getcwd(), dict(os.environ)]))
if plan.get("fails"):
    sys.exit("first line\\nno room left")
built = pathlib.Path(sys.argv[sys.argv.index("-o") + 1])
built.write_text("#!{sys.executable}\\n" + {(HERE / "stand_in_helper.py").read_text()!r})
(built.parent / "plan.json").write_text(json.dumps(plan))
"""
    (tools / "go").write_text(go)
    for tool in tools.iterdir():
        tool.chmod(0o755)
    monkeypatch.setenv("PATH", str(tools))

    def plan(**given):
        (tools / "plan.json").write_text(json.dumps(given))

    plan(says=[CODE, linked_to(SPARE)], why="linked")
    return folder, tools, plan


def test_setup_builds_the_helper_and_shows_the_linking_code(tools, monkeypatch):
    monkeypatch.setenv("ARTY_API_KEY", "secret")
    folder, place, _ = tools
    told = []
    assert setup.run(folder / "config.env", answers("2", "yes", "+49 155 5000 3333"), told.append) == "linked"
    asked, where, settings = json.loads((place / "built.json").read_text())
    assert asked[0] == "build" and "-mod=readonly" in asked and where == str(folder / "linked_helper")
    assert settings["GOTOOLCHAIN"] == "local" and "ARTY_API_KEY" not in settings
    assert any("ABCD-1234" in text and "Linked devices" in text for text in told) and linking.LINKED in told
    assert f"WHATSAPP_LINKED_NUMBER={SPARE}" in (folder / "config.env").read_text()
    assert stat.S_IMODE((folder / "linked").stat().st_mode) == 0o700 and stat.S_IMODE((folder / "linked" / "helper").stat().st_mode) == 0o700


def test_the_warning_says_what_can_happen():
    for words in ("against WhatsApp's terms", "ban your number", "spare number", "never tested with a real number", "Type yes"):
        assert words in setup.LINKED_WARNING


@pytest.mark.parametrize("change, said", [
    (lambda folder, place, plan: (place / "cc").unlink(), "still needs a C compiler"),
    (lambda folder, place, plan: (place / "go").unlink(), "still needs Go 1.24"),
    (lambda folder, place, plan: plan(go="go1.23.9"), "still needs Go 1.24"),
    (lambda folder, place, plan: plan(go="nonsense"), "still needs Go 1.24"),
    (lambda folder, place, plan: (folder / "linked_helper" / "go.sum").unlink(), "source of the link's helper is missing"),
    (lambda folder, place, plan: plan(fails=True), "couldn't be built: no room left"),
    (lambda folder, place, plan: plan(why="no_code"), "gave no linking code"),
    (lambda folder, place, plan: plan(why="in_use"), "Stop it first"),
    (lambda folder, place, plan: plan(why="is_linked"), "helper was built anew"),
    (lambda folder, place, plan: plan(dies=True), "the helper stopped")])
def test_setup_says_in_one_sentence_why_nothing_was_linked(tools, change, said):
    folder, place, plan = tools
    change(folder, place, plan)
    told = []
    setup.run(folder / "config.env", answers("2", "yes", SPARE), told.append)
    assert len([text for text in told if said in text]) == 1 and linking.LINKED not in told
    assert "WHATSAPP_LINKED_NUMBER" not in (folder / "config.env").read_text()


@pytest.mark.parametrize("number, said", [(OWNER, setup.NOT_YOUR_OWN), ("0155 5000", setup.NOT_A_NUMBER), ("", setup.NOT_A_NUMBER), ("me", setup.NOT_A_NUMBER)])
def test_only_a_spare_number_is_linked(tools, number, said):
    folder, place, _ = tools
    (folder / "config.env").write_text(f"WHATSAPP_OWNER_NUMBER='+{OWNER}'\n")
    told = []
    setup.run(folder / "config.env", answers("2", "yes", number), told.append)
    assert said in told and not (place / "built.json").exists()


@pytest.mark.parametrize("why, said", [("taken_off", linking.UNLINKED), ("not_linked", linking.UNLINKED), ("not_taken_off", linking.UNLINKED_ONLY_HERE), ("bad_state", linking.UNLINKED_ONLY_HERE)])
def test_unlinking_removes_everything_that_was_kept(world, why, said):
    config, told = world.folder / "config.env", []
    config.write_text(f"ARTY_API_KEY=k\nWHATSAPP_ROUTE=linked\nWHATSAPP_LINKED_RISK_ACCEPTED=yes\nWHATSAPP_LINKED_NUMBER={SPARE}\n")
    world.plan(why=why)
    assert setup.run(config, answers("3"), told.append) == "" and told == [said]
    assert not world.state.exists() and SPARE not in config.read_text()
    assert setup.settings_in(config) == {"ARTY_API_KEY": "k", "WHATSAPP_ROUTE": "", "WHATSAPP_LINKED_RISK_ACCEPTED": "", "WHATSAPP_LINKED_NUMBER": ""}


def test_unlinking_leaves_the_official_route_as_it_is(world):
    config = world.folder / "config.env"
    official = {**READY, "WHATSAPP_ROUTE": "official", **dict.fromkeys(setup.OFFICIAL_SETTINGS, "x")}
    config.write_text(written({**official, "WHATSAPP_LINKED_NUMBER": SPARE}))
    world.plan(why="taken_off")
    setup.run(config, answers("3"), lambda text: None)
    settings = setup.settings_in(config)
    assert settings == {**official, "WHATSAPP_LINKED_RISK_ACCEPTED": "", "WHATSAPP_LINKED_NUMBER": ""}
    assert bot_module.why_not_ready(settings) == "" and isinstance(bot_module.chosen_route(settings, world.folder), bot_module.OfficialRoute)


@pytest.mark.parametrize("number, planned", [(SPARE, {"why": "no_code"}), (SPARE, {"why": "in_use"}), (SPARE, {"dies": True}), (SPARE, {"fails": True}),
                                             (SPARE, {"go": "go1.23.9"}), (OWNER, {}), ("me", {})])
def test_after_a_failed_link_nobody_is_told_to_start_the_bot(tools, number, planned):
    folder, _, plan = tools
    (folder / "config.env").write_text(written(READY))
    plan(**planned)
    told = []
    setup.run(folder / "config.env", answers("2", "yes", number), told.append)
    assert told and not any("start the bot" in text for text in told)


def test_a_link_that_only_missed_its_first_connection_is_finished_by_a_second_run(tools):
    folder, _, plan = tools
    config, first, second = folder / "config.env", [], []
    config.write_text(written(READY))
    plan(says=[CODE, linked_to(SPARE)], why="not_reached")
    setup.run(config, answers("2", "yes", SPARE), first.append)
    assert first[-1] == linking.LINK_UNFINISHED.format(reason=linking.REASONS["not_reached"]) and "Run the setup again" in first[-1]
    plan(says=[linked_to(SPARE)], why="is_linked")
    setup.run(config, answers("2", "yes", STRANGER), second.append)
    assert second[-2] == linking.STILL_LINKED and "start the bot" in second[-1]
    assert setup.settings_in(config)["WHATSAPP_LINKED_NUMBER"] == SPARE and bot_module.why_not_ready(setup.settings_in(config)) == ""


@pytest.mark.parametrize("why", ["linked", "is_linked", "not_reached"])
def test_the_number_that_is_really_linked_may_not_be_the_owners(tools, why):
    folder, _, plan = tools
    config, told = folder / "config.env", []
    config.write_text(written(READY))
    plan(says=[linked_to(OWNER)], why=why)
    setup.run(config, answers("2", "yes", SPARE), told.append)
    assert told[-1] == setup.LINKED_YOUR_OWN and not any("start the bot" in text for text in told)
    assert "Link a spare one" in bot_module.why_not_ready(setup.settings_in(config))


def test_nothing_is_removed_while_the_bot_runs(world):
    config, told = world.folder / "config.env", []
    config.write_text("WHATSAPP_ROUTE=linked\n")
    world.plan(why="in_use")
    setup.run(config, answers("3"), told.append)
    assert told == [linking.IN_USE] and world.state.is_dir() and config.read_text() == "WHATSAPP_ROUTE=linked\n"


def test_nothing_built_is_in_the_repository():
    assert not any(path.suffix in ("", ".exe", ".so") and path.name != "NOTICE" for path in (HERE / "linked_helper").iterdir())
    assert shutil.which("helper", path=str(HERE / "linked_helper")) is None


def test_the_notice_names_every_module_at_its_version():
    required = [line.split()[:2] for line in (HERE / "linked_helper" / "go.mod").read_text().splitlines() if line.startswith("\t")]
    notice = (HERE / "NOTICE").read_text()
    assert len(required) == 20 and [name for name, version in required if f"- {name} {version}" not in notice] == []
