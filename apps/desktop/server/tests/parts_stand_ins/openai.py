import os
from pathlib import Path
from types import SimpleNamespace

from note import note


def _next_of(name, otherwise):
    waiting = Path(f"{os.environ['STAND_IN_NOTES']}.{name}")
    lines = waiting.read_text().splitlines() if waiting.exists() else []
    if lines:
        waiting.write_text("\n".join(lines[1:]))
    return lines[0] if lines else otherwise


class OpenAI:
    def __init__(self, base_url, **_options):
        self.base_url = base_url
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._answer))

    def _answer(self, messages, model, **_options):
        note(f"picture sent to {model}")
        asked = messages[0]["content"][0]["text"]
        if asked.startswith("Find "):
            text = _next_of("spots", '{"x": 500, "y": 500}')
        elif "keyboard focus" in asked:
            text = '{"label": "Note", "kind": "text"}'
        else:
            text = os.environ.get("STAND_IN_SCREEN", "A plain page.")
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])
