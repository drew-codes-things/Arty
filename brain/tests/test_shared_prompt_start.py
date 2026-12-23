import json
import os
import sys
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-shared-start-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json"),
                  ("ROOM_NOTES_STATE", "room-notes.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import brain  # noqa: E402
import connections  # noqa: E402
import main_calls  # noqa: E402
import models  # noqa: E402
import prompting  # noqa: E402
import revision_plan  # noqa: E402

BRAIN_DIR = Path(__file__).resolve().parents[1]
MAIN = "nova-27b:latest"
MAIN_MODEL = {"name": MAIN, "billions": 27.0, "tools": True, "thinking": True, "vision": False}
CONFIG = {**json.loads((BRAIN_DIR / "brain.json").read_text()), "model": MAIN,
          "system_prompt": (BRAIN_DIR / "system-prompt.md").read_text().strip(),
          "safety_prompt": (BRAIN_DIR / "safety-prompt.md").read_text().strip(),
          "persona": "You are Arty, Robin's assistant on the homelab-host.", "own_memories": "Robin likes tea.",
          "auto_memory": True, "fact_check": False}
HUB_TOOLS = ("memory__create_entities", "memory__add_observations", "memory__search_nodes", "research__web_search",
             "fetch__fetch")
FIRST_CHAT = "Give me one short fun fact about otters."
NEXT_CHAT = "Give me one short fun fact about owls."
THINKING_CHAT = "Can you explain step by step how to compare two job offers?"
REASONING_LINE = "Reasoning effort is set to xhigh."
FACT = "Otters hold hands while they sleep."


def hub_tool(name):
    return {"type": "function", "function": {"name": name, "description": f"The {name} tool.",
                                             "parameters": {"type": "object", "properties": {"query": {"type": "string"}}}}}


class FakeHub:
    def __init__(self):
        self.tools = [hub_tool(name) for name in HUB_TOOLS]
        self.routes = {name: "x" for name in HUB_TOOLS}

    def refresh(self):
        pass

    def call(self, name, arguments, limit=None):
        return ""


class EngineThatTakesToolsBesideAFormat:
    def __init__(self):
        self.bodies = []

    def json(self, url, body=None, headers=None, timeout=600):
        self.bodies.append(body)
        if body.get("format") is not None:
            return {"message": {"role": "assistant", "content": json.dumps({"false_claims": [], "facts": []})},
                    "done": True, "done_reason": "stop"}
        return {"message": {"role": "assistant", "content": FACT}, "done": True, "done_reason": "stop", "eval_count": 9}


class RightAway:
    def __init__(self, target=None, args=(), kwargs=None, daemon=None, name=None):
        self.run = lambda: target(*args, **(kwargs or {}))

    def start(self):
        self.run()


THREADS_RIGHT_AWAY = SimpleNamespace(**{**{name: getattr(threading, name) for name in dir(threading) if not name.startswith("__")},
                                        "Thread": RightAway})


def rendered_tools_first(body: dict, reasoning_line_first: bool = False) -> str:
    system = body["messages"][0]
    tools = "".join("\n" + json.dumps(tool, separators=(",", ":")) for tool in body.get("tools") or [])
    reasoning = f"{REASONING_LINE}\n\n" if reasoning_line_first and body.get("think") else ""
    text = f"<|im_start|>system\n{reasoning}# Tools\n<tools>{tools}\n</tools>\n\n{system['content']}<|im_end|>\n"
    for message in body["messages"][1:]:
        text += f"<|im_start|>{message['role']}\n{message.get('content') or ''}<|im_end|>\n"
    opened = "<think>\n" if body.get("think") else "<think>\n\n</think>\n\n"
    return text + f"<|im_start|>assistant\n{opened}"


def shared_length(first: str, second: str) -> int:
    return next((index for index, (left, right) in enumerate(zip(first, second)) if left != right), min(len(first), len(second)))


def system_turn_end(text: str) -> int:
    return text.index("<|im_end|>") + len("<|im_end|>")


class EveryModelCallInAChatStartsTheSame(unittest.TestCase):
    def setUp(self):
        self.engine = EngineThatTakesToolsBesideAFormat()
        for patch in (unittest.mock.patch.object(connections, "hub", FakeHub()),
                      unittest.mock.patch.object(connections, "engine_or_plain_json", side_effect=self.engine.json),
                      unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(CONFIG)),
                      unittest.mock.patch.object(main_calls, "read_main", return_value=None),
                      unittest.mock.patch.object(models, "find", return_value=MAIN_MODEL),
                      unittest.mock.patch.object(brain, "archive_turn", lambda *args, **kwargs: None),
                      unittest.mock.patch.object(brain, "note_follow_ups", lambda *args, **kwargs: None),
                      unittest.mock.patch.object(revision_plan, "after_reply", lambda *args, **kwargs: None),
                      unittest.mock.patch.object(brain, "threading", THREADS_RIGHT_AWAY),
                      unittest.mock.patch.object(prompting, "recent_exchanges", return_value="")):
            patch.start()
            self.addCleanup(patch.stop)

    def chat_bodies(self, text: str) -> list[dict]:
        start = len(self.engine.bodies)
        answer = brain.run_turn([{"role": "user", "content": text}])[0]
        self.assertEqual(answer, FACT)
        return self.engine.bodies[start:]

    def chat(self, text: str) -> list[str]:
        return [rendered_tools_first(body) for body in self.chat_bodies(text)]

    def test_the_side_jobs_and_the_next_chat_reuse_the_whole_set_up_of_the_first_chat(self):
        first_chat = self.chat(FIRST_CHAT)
        next_chat = self.chat(NEXT_CHAT)
        main = first_chat[0]
        stable = prompting.system_prompt(CONFIG).removesuffix(prompting.request_instructions())
        self.assertIn(stable, main)
        self.assertEqual(len(first_chat), 3)
        for later in first_chat[1:] + next_chat[:1]:
            self.assertGreaterEqual(shared_length(main, later), system_turn_end(main))
            self.assertGreater(system_turn_end(main), main.index(stable) + len(stable))

    def test_a_thinking_reply_shares_its_whole_set_up_with_its_side_jobs_on_the_live_runtime(self):
        bodies = self.chat_bodies(THINKING_CHAT)
        self.assertTrue(bodies[0]["think"])
        self.assertTrue(all(body["think"] is False for body in bodies[1:]))
        main = rendered_tools_first(bodies[0])
        for body in bodies[1:]:
            self.assertGreaterEqual(shared_length(main, rendered_tools_first(body)), system_turn_end(main))

    def test_the_renderer_catches_a_reasoning_line_written_before_the_tools(self):
        bodies = self.chat_bodies(THINKING_CHAT)
        main = rendered_tools_first(bodies[0], reasoning_line_first=True)
        side = rendered_tools_first(bodies[1], reasoning_line_first=True)
        self.assertLess(shared_length(main, side), main.index(REASONING_LINE) + len(REASONING_LINE))


if __name__ == "__main__":
    unittest.main()
