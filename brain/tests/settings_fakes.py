import collections
import json
import tempfile
import unittest.mock
from pathlib import Path

import isolated_state

isolated_state.isolate()

from online_fakes import OnlineCase  # noqa: E402
from test_review_brain import KEY, Server  # noqa: E402

import brain  # noqa: E402
import connection_test  # noqa: E402
import connections  # noqa: E402
import models  # noqa: E402
import settings_versions  # noqa: E402

SHIPPED = Path(__file__).resolve().parents[1] / "brain.json"
MAIN, SEER, FREE, SMALL, EMBEDDER = "home:14b", "looker:7b", "home-abl:9b", "tiny:1b", "embed:latest"


def model(name, **abilities):
    return {"name": name, "bytes": 1, "billions": 7.0, "quantization": "", "tools": True, "vision": False, "audio": False,
            "embedding": False, "thinking": False, "context_length": 40960, "available": True, "digest": "", "label": "",
            "restricted": False, **abilities}


INSTALLED = [model(MAIN), model(SEER, vision=True), model(FREE), model(SMALL, tools=False), model(EMBEDDER, embedding=True)]


class SettingsCase(OnlineCase, Server):
    def setUp(self):
        OnlineCase.setUp(self)
        Server.setUp(self)
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config_file = folder / "brain.json"
        for name in ("system-prompt.md", "safety-prompt.md"):
            (folder / name).write_text("Be kind.")
        shipped = json.loads(SHIPPED.read_text(encoding="utf-8"))
        self.write_config({**shipped, "settings_in_apps": True, "unrestricted_models": ["*-abl"], "model": MAIN, "arty_models": [MAIN, SEER], "vision_model": SEER,
                           "coding_model": MAIN, "helper_models": [], "manual_rpc_models": [], "model_labels": {MAIN: "Home"},
                           "model_windows": {"enabled": True, "num_ctx": {MAIN: 8192}}, "agent_options": {"models": {}},
                           "system_prompt_file": str(folder / "system-prompt.md"), "persona_file": ""})
        self.patch(models, "CONFIG_FILE", str(self.config_file))
        self.patch(connections, "CONFIG_FILE", str(self.config_file))
        self.patch(models, "engine_models", lambda refresh=False: INSTALLED)
        self.patch(models, "engine_name_of", lambda name: "")
        self.patch(brain, "local_addon", None)
        self.patch(connection_test, "_recent", collections.deque())
        self.enterContext(unittest.mock.patch.dict("os.environ", {settings_versions.FILE_SETTING: str(folder / "state" / "versions.json")}))
        self.folder = folder

    def patch(self, target, name, value):
        self.enterContext(unittest.mock.patch.object(target, name, value))

    def write_config(self, config):
        self.config_file.write_text(json.dumps(config), encoding="utf-8")

    def config(self):
        return json.loads(self.config_file.read_text(encoding="utf-8"))

    def ask(self, method, path, body=None, **options):
        status, answer = self.request(method, f"/v1/settings{path}", body, **options)
        return status, json.loads(answer)

    def view(self, group):
        status, view = self.ask("GET", f"/{group}")
        self.assertEqual(status, 200, view)
        return view

    def value(self, name, group):
        return next(setting["value"] for setting in self.view(group)["settings"] if setting["name"] == name)

    def save(self, group, values, **more):
        body = {"revision": self.view(group)["revision"], "values": values, "via": "iphone", **more}
        return self.ask("PUT", f"/{group}", body)

    def save_agreed(self, group, values, **more):
        status, plan = self.ask("POST", f"/{group}/check", {"values": values})
        self.assertEqual(status, 200, plan)
        return self.save(group, values, agreed=[ask["sentence"] for ask in plan["asks"]], owner_key=KEY, **more)

    def try_connection(self, draft):
        status, answer = self.ask("POST", "/connections/test", draft)
        if answer.get("type") != "needs_yes":
            return status, answer
        return self.ask("POST", "/connections/test", {**draft, "agreed": [ask["sentence"] for ask in answer["asks"]]})

    def versions(self):
        return self.ask("GET", "/versions")[1]["versions"]

    def undo(self, version, **more):
        status, plan = self.ask("POST", f"/versions/{version}/check", {"keys": more.get("keys", {})})
        if status != 200:
            return status, plan
        return self.ask("POST", f"/versions/{version}/undo", {"revision": plan["revision"], "via": "iphone", "owner_key": KEY,
                                                             "agreed": [ask["sentence"] for ask in plan["asks"]], **more})
