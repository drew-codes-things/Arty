import ast
import contextvars
import importlib
import os
import sys
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path

BRAIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN))
sys.path.insert(0, str(Path(__file__).resolve().parent))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_picture_helper_for_picked_models import CONFIG, FOUND, HELPER, MAIN, SEEING_PICK  # noqa: E402

import attachments  # noqa: E402
import connections  # noqa: E402
import main_calls  # noqa: E402
import media  # noqa: E402
import media_tools  # noqa: E402
import models  # noqa: E402
import native_calls  # noqa: E402
import tool_sandbox  # noqa: E402
import turn_trace  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

PER_THREAD, PER_CONTEXT = "local", "ContextVar"
BELONGS_TO_ONE_THREAD = {("tool_sandbox", "inside_the_watch"), ("turn_trace", "_lines")}
MARK = "said by the turn"


def called(node) -> str:
    if not isinstance(node, ast.Call):
        return ""
    return node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")


def kept_by_a_module(tree: ast.Module) -> list[tuple[str, str]]:
    named = [(node.targets if isinstance(node, ast.Assign) else [node.target], node.value) for node in tree.body
             if isinstance(node, (ast.Assign, ast.AnnAssign))]
    return [(targets[0].id, called(value)) for targets, value in named if called(value) in (PER_THREAD, PER_CONTEXT)]


def per_thread_values() -> tuple[list[tuple[str, str, str]], int]:
    found, mentioned = [], 0
    for path in sorted(BRAIN.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found += [(path.stem, name, kind) for name, kind in kept_by_a_module(tree)]
        mentioned += sum(called(node) in (PER_THREAD, PER_CONTEXT) for node in ast.walk(tree))
    return found, mentioned


def in_a_look_up(work):
    with turn_trace.tracing(turn_trace.TurnTrace()):
        return turn_trace.ended_by_a_stop(work)


class EveryValueOfTheTurnReachesALookUp(unittest.TestCase):
    def test_every_per_thread_value_of_the_brain_is_carried(self):
        found, mentioned = per_thread_values()
        self.assertEqual(len(found), mentioned, "a per-thread value is made inside a function or class, where this test can't reach it")
        self.assertGreater(len(found), 20)
        self.assertLessEqual(BELONGS_TO_ONE_THREAD, {(module, name) for module, name, _ in found})
        for module, name, kind in found:
            if (module, name) in BELONGS_TO_ONE_THREAD:
                continue
            with self.subTest(module=module, name=name):
                self.assertEqual(self.seen(getattr(importlib.import_module(module), name), kind), MARK)

    def seen(self, value, kind):
        if value is turn_trace._current:
            return MARK if in_a_look_up(turn_trace.current) is not None else None
        if kind == PER_THREAD:
            value.mark_of_this_test = MARK
            try:
                return in_a_look_up(lambda: getattr(value, "mark_of_this_test", None))
            finally:
                del value.mark_of_this_test
        return contextvars.copy_context().run(lambda: (value.set(MARK), in_a_look_up(value.get))[1])

    def test_a_value_that_stays_behind_is_noticed(self):
        self.assertIsNone(self.seen(threading.local(), PER_THREAD))

    def test_what_the_model_calls_go_by_is_the_same_in_a_look_up(self):
        def is_here():
            return True
        with main_calls.answering_while(is_here), main_calls.only_the_main(), main_calls.sharing_the_card():
            self.assertEqual(in_a_look_up(lambda: (main_calls.client_watch(), main_calls.is_pinned_to_the_main(),
                                                   main_calls.may_use_the_card_mate(), main_calls.is_a_reply())),
                             (is_here, True, True, False))
            with main_calls.writing_the_reply():
                self.assertEqual(in_a_look_up(lambda: (main_calls.is_a_reply(), main_calls.may_use_the_card_mate())), (True, False))
        self.assertEqual((main_calls.client_watch(), main_calls.is_pinned_to_the_main(), main_calls.may_use_the_card_mate()), (None, False, False))


class APictureIsLookedAtByThePickedModel(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        picture = {"kind": "image", "path": str(folder / "x.png"), "name": "x.png"}
        for patch in (unittest.mock.patch.object(connections, "load_config", return_value=dict(CONFIG)),
                      unittest.mock.patch.object(models, "find", side_effect=FOUND.get),
                      unittest.mock.patch.object(models, "helper_models", return_value=[HELPER]),
                      unittest.mock.patch.object(models, "installed", return_value=list(FOUND.values())),
                      unittest.mock.patch.object(tool_sandbox, "policy_for", return_value=None),
                      unittest.mock.patch.object(media_tools, "stored_file", return_value=picture),
                      unittest.mock.patch.object(media, "image_preview", return_value=b"picture"),
                      unittest.mock.patch.object(connections, "http_json", side_effect=self.answered)):
            self.enterContext(patch)
        self.asked = []

    def answered(self, _url, body=None, **_named):
        self.asked.append(body["model"])
        return {"message": {"content": "a red kettle"}}

    def test_each_picture_tool_asks_the_model_the_person_picked(self):
        for name, arguments in (("look_at_attachment", {"file_id": "x", "question": "What is it?"}), ("read_image_text", {"file_id": "x"})):
            for picked in (SEEING_PICK, MAIN):
                with self.subTest(name=name, picked=picked), attachments.describing_for_the_turn(), turn_trace.tracing(turn_trace.TurnTrace()):
                    self.asked.clear()
                    attachments.turn_runs_on(picked)
                    native_calls.run_native(name, arguments, {}, False, None)
                    self.assertEqual(set(self.asked), {picked})


if __name__ == "__main__":
    unittest.main()
