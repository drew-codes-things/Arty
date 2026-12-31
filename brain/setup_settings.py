import json
import os
from pathlib import Path

import private_files
import settings_file

CODE = Path(__file__).parent
SHIPPED_FILE, SHIPPED_PERSONA = "brain.json", "persona.example.md"
SETTINGS_SETTING, LIVE_SETTINGS = "BRAIN_CONFIG", "/srv/ai/brain/live-settings/brain.json"
BASE_ENDING = ".shipped"
PERSONA_NAME = "persona.md"
TALKS_FOLDER = "/srv/ai/memory/conversations"
TALKS_SETTING = "ARTY_CONVERSATIONS"
NEUTRAL = {
    "arty_models": [], "solo_models": [], "weather": {"place": "London", "latitude": 51.507, "longitude": -0.128},
    "expiry_watch": {"domains": [], "certificates": []}, "user_name": "", "desktop_console": "", "starter_deck": [],
}
PERSONAL_LOOK = "persona"
MODEL_SETTINGS = ("model", "coding_model", "vision_model")
MODEL_LISTS = ("arty_models", "helper_models", "manual_rpc_models", "solo_models")
MODEL_TABLES = ("model_labels", "model_aliases")
SHARE_OF_THE_CARD = 0.95
MISSING = object()


def live_file() -> Path:
    return Path(os.environ.get(SETTINGS_SETTING) or LIVE_SETTINGS)


def base_file() -> Path:
    live = live_file()
    return live.with_name(live.name + BASE_ENDING)


def persona_file() -> Path:
    return live_file().with_name(PERSONA_NAME)


def names_in(shipped: dict) -> frozenset[str]:
    listed = [shipped.get(name) for name in MODEL_SETTINGS]
    listed += [name for setting in MODEL_LISTS for name in shipped.get(setting) or []]
    listed += [name for setting in MODEL_TABLES for name in shipped.get(setting) or {}]
    return frozenset(name for name in listed if isinstance(name, str) and name)


def without_models(value, models: frozenset[str]):
    if isinstance(value, dict):
        return {key: without_models(kept, models) for key, kept in value.items() if key not in models}
    if isinstance(value, list):
        return [without_models(kept, models) for kept in value if not (isinstance(kept, str) and kept in models)]
    return "" if isinstance(value, str) and value in models else value


def shipped_settings() -> dict:
    shipped = json.loads((CODE / SHIPPED_FILE).read_text(encoding="utf-8"))
    fresh = {**without_models(shipped, names_in(shipped)), **NEUTRAL, "system_prompt_file": str(CODE / "system-prompt.md"),
             "persona_file": str(persona_file()), "conversations_dir": os.environ.get(TALKS_SETTING) or TALKS_FOLDER}
    if isinstance(fresh.get("desktop_look"), dict):
        fresh["desktop_look"] = {key: value for key, value in fresh["desktop_look"].items() if key != PERSONAL_LOOK}
    return fresh


def carried_over(base, live, new):
    if isinstance(live, dict) and isinstance(new, dict):
        base = base if isinstance(base, dict) else {}
        merged = {key: carried_over(base.get(key, MISSING), live.get(key, MISSING), new.get(key, MISSING)) for key in [*live, *new]}
        return {key: value for key, value in merged.items() if value is not MISSING}
    return new if live == base else live


def read(path: Path) -> dict:
    found = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(found, dict):
        raise ValueError(f"{path} doesn't hold a settings object")
    return found


def current() -> dict:
    return read(live_file()) if live_file().exists() else shipped_settings()


def held():
    live_file().parent.mkdir(mode=private_files.FOLDER_MODE, parents=True, exist_ok=True)
    return settings_file.held(live_file())


def bring_up_to_date() -> bool:
    with held():
        return brought_up_to_date()


def brought_up_to_date() -> bool:
    new = shipped_settings()
    if not persona_file().exists():
        private_files.write_text(persona_file(), (CODE / SHIPPED_PERSONA).read_text(encoding="utf-8"))
    Path(new["conversations_dir"]).mkdir(mode=private_files.FOLDER_MODE, parents=True, exist_ok=True)
    live = read(live_file()) if live_file().exists() else {}
    base = read(base_file()) if base_file().exists() else {}
    merged = carried_over(base, live, new)
    if merged != live:
        private_files.write_json(live_file(), merged)
    if new != base:
        private_files.write_json(base_file(), new)
    return merged != live


def change(answers: dict) -> None:
    with held():
        bring_up_to_date()
        private_files.write_json(live_file(), {**read(live_file()), **answers})


def answers_for_a_model(name: str, settings: dict, context_tokens: int, has_tools: bool, card_mb: int) -> dict:
    answers = {**{setting: name for setting in MODEL_SETTINGS}, "allow_toolless_models": not has_tools}
    if context_tokens:
        windows = settings.get("model_windows") or {}
        answers["model_windows"] = {**windows, "num_ctx": {**(windows.get("num_ctx") or {}), name: context_tokens}}
        answers["options"] = {**(settings.get("options") or {}), "num_ctx": context_tokens}
    if card_mb:
        answers["vram_budget_mb"] = int(card_mb * SHARE_OF_THE_CARD)
    return answers
