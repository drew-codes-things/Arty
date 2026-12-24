import contextvars
import json
import subprocess
import sys
import unittest.mock
import zipfile

from skill_world import SEARCH, SkillWorld

import background_tasks
import code_sandbox
import connections
import plugin_package
import plugin_store
import plugins
import settings
import store

RUNNER = "http://runner.test:8790"
HOST = "api.dice.example.org"
ROLL = "import json, sys\ngiven = json.load(sys.stdin)\nprint(json.dumps({'result': 'rolled ' + str(given['arguments']['sides'])}))\n"
TOOL = {"name": "roll", "about": "Rolls one die.", "file": "roll.py",
        "inputs": {"sides": {"type": "integer", "about": "how many sides", "needed": True}}}
ROLL_TOOL = "plugin__dice_roller__roll"
SKILL = {"name": "train time to note", "topics": ["train", "time"], "steps": [
    {"tool": SEARCH, "inputs": {"query": "request"}, "fixed": {}, "again": False},
    {"tool": "note_save", "inputs": {"text": "earlier"}, "fixed": {}, "again": False}]}


def manifest_of(files, **changes):
    manifest = {"format": 1, "name": "dice-roller", "version": "1.0.0", "about": "Rolls dice for games.", "permissions": {},
                "tools": [TOOL], "skills": [], **changes}
    return {"content_hash": plugin_package.content_hash(manifest, files), **manifest}


def package_files(code=ROLL, extra=None, **changes):
    files = {"roll.py": code, **(extra or {})}
    return {**files, "plugin.json": json.dumps(manifest_of(files, **changes))}


def zipped(path, files):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in files.items():
            archive.writestr(name, text)
    return path


def run_here(unit, _seconds):
    ran = contextvars.Context().run(subprocess.run, [sys.executable, "-I", "-c", unit.code], input=unit.stdin, capture_output=True,
                                    text=True, timeout=60)
    if ran.returncode:
        return {"status": "failed", "step": "run", "problem": ran.stderr, "checked": ["syntax"], "notes": []}
    return {"status": "passed", "checked": ["syntax", "run"], "notes": [], "stdout": ran.stdout}


def saying(*answers):
    left = [json.dumps(answer) for answer in answers]
    return lambda unit, _seconds: {"status": "passed", "checked": ["run"], "notes": [], "stdout": left.pop(0) if len(left) > 1 else left[0]}


def with_folder_limits(hub):
    offered = type(hub).tools

    class KeepsInside(type(hub)):
        reader_properties = {"path": {"type": "string"}, "only_inside": {"type": "array", "items": {"type": "string"}}}

        @property
        def tools(self):
            tools = offered.fget(self)
            for tool in tools:
                if tool["function"]["name"] == "workspace__read_file":
                    tool["function"]["parameters"]["properties"] = self.reader_properties
            return tools
    hub.__class__ = KeepsInside


class PluginWorld(SkillWorld):
    def setUp(self):
        super().setUp()
        with_folder_limits(self.hub)
        self.placed = self.folder / "plugins"
        self.placed.mkdir()
        self.runner = unittest.mock.Mock(side_effect=run_here)
        for patch in (unittest.mock.patch.object(code_sandbox, "checked_unit", self.runner),
                      unittest.mock.patch.object(connections, "hub", self.hub),
                      unittest.mock.patch.object(settings, "CODE_RUNNER_URL", RUNNER),
                      unittest.mock.patch.object(plugins.notify, "send", return_value="sent")):
            patch.start()
            self.addCleanup(patch.stop)

    def switch_on(self):
        plugin_store.switch(True)

    def ask(self, code=ROLL, extra=None, **changes):
        zipped(self.placed / "dice.zip", package_files(code, extra, **changes))
        return plugins.answer("POST", [], {"file": "dice.zip"})

    def decide(self, task_id, action="approve"):
        status, _ = background_tasks.decide_task(task_id, action)
        self.assertEqual(status, 200)
        background_tasks.process_task(store.claim_next_task())
        return store.get_task(task_id)["result"]

    def install(self, code=ROLL, extra=None, **changes):
        self.switch_on()
        status, asked = self.ask(code, extra, **changes)
        self.assertEqual(status, 202, asked)
        return self.decide(asked["task_id"])


__all__ = ["HOST", "ROLL", "ROLL_TOOL", "SKILL", "TOOL", "PluginWorld", "manifest_of", "package_files", "run_here", "saying", "zipped"]
