import json
import logging
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import named_model
import notify
from settings import CONFIG_FILE, ARTY_ENGINE_URL

CACHE_SECONDS = 60
MOST_REMEMBERED_ENGINE_NAMES = 256
PULL_TIMEOUT_SECONDS = 6 * 3600
MODEL_NAME = re.compile(r"^[a-z0-9][a-z0-9._/-]*(:[a-z0-9._-]+)?$")
DROPDOWN_PREFIX = "arty/"
SOLO_PREFIX = "solo/"
REMOTE_PREFIX = "remote/"
OFFLINE_MARK = "offline"
CODER_MARK = "coder"
VRAM_BUDGET_MB = 11500
LOAD_OVERHEAD = 1.2
UNLOAD_WAIT_SECONDS = 30
UNLOAD_POLL_SECONDS = 0.5
SOLO_LABEL = "{name} (on its own: no Arty, no memory)"
SOLO_DESCRIPTION = "Talks straight to the model, like starfire. Nothing is saved to Arty's memory."

log = logging.getLogger("brain.models")
_cache = {"at": 0.0, "models": []}
_cache_lock = threading.Lock()
_alias_warning = {"refused": None}
_refresh_lock = threading.Lock()
_pulls: set[str] = set()
_engine_names: dict[str, tuple[float, str]] = {}


def manual_rpc_names() -> set[str]:
    try:
        with open(CONFIG_FILE) as handle:
            config = json.load(handle)
    except (OSError, ValueError):
        return set()
    listed = config.get("manual_rpc_models", []) if isinstance(config, dict) else []
    return {name for name in listed if isinstance(name, str)} if isinstance(listed, list) else set()


def rpc_runner_alias(arguments: list[str]) -> str:
    if "--rpc" not in arguments or "-a" not in arguments:
        return ""
    index = arguments.index("-a") + 1
    return arguments[index] if index < len(arguments) else ""


def manual_rpc_models_running(proc_root=None) -> set[str]:
    names = manual_rpc_names()
    if not names:
        return set()
    running = set()
    for path in (Path(proc_root) if proc_root is not None else Path("/proc")).glob("[0-9]*/cmdline"):
        try:
            arguments = path.read_bytes().decode(errors="replace").split("\0")
        except OSError:
            continue
        if (alias := rpc_runner_alias(arguments)) in names:
            running.add(alias)
    return running


def manual_rpc_in_use(proc_root=None) -> bool:
    return bool(manual_rpc_models_running(proc_root))


def _engine(path: str, body: dict | None = None, timeout: int = 30):
    if body is not None and path in ("/api/chat", "/api/generate"):
        import engine_guard
        engine_guard.wait_for_manual_rpc(str(body.get("model") or ""))
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(f"{ARTY_ENGINE_URL}{path}", data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read() or b"{}")


def _parameter_billions(details: dict) -> float:
    match = re.match(r"([\d.]+)\s*([BM])", str(details.get("parameter_size", "")).upper())
    if not match:
        return 0.0
    value = float(match.group(1))
    return value / 1000 if match.group(2) == "M" else value


def installed(refresh: bool = False) -> list[dict]:
    """Installed models: name, size in billions of parameters, and whether they support tools/vision."""
    with _cache_lock:
        if not refresh and time.time() - _cache["at"] < CACHE_SECONDS:
            return _cache["models"]
        stale = _cache["models"] if _cache["at"] and not refresh else None
    if not _refresh_lock.acquire(blocking=stale is None):
        return stale
    try:
        return _refresh_installed()
    finally:
        _refresh_lock.release()


TRAINED_CONTEXT_SUFFIX = ".context_length"


def trained_context(model_info: dict) -> int:
    sizes = [value for key, value in model_info.items() if str(key).endswith(TRAINED_CONTEXT_SUFFIX) and is_token_count(value)]
    return max(sizes, default=0)


def _refresh_installed() -> list[dict]:
    models = []
    for entry in _engine("/api/tags").get("models", []):
        try:
            shown = _engine("/api/show", {"model": entry["name"]})
        except (urllib.error.URLError, TimeoutError):
            continue
        capabilities = shown.get("capabilities") or []
        models.append({
            "name": entry["name"],
            "bytes": entry.get("size", 0),
            "billions": _parameter_billions(shown.get("details") or entry.get("details") or {}),
            "tools": "tools" in capabilities,
            "vision": "vision" in capabilities,
            "audio": "audio" in capabilities,
            "embedding": "embedding" in capabilities,
            "thinking": "thinking" in capabilities,
            "context_length": trained_context(shown.get("model_info") or {}),
            "available": entry.get("available") is not False,
            "digest": entry.get("digest") or "",
            "label": entry.get("label") if isinstance(entry.get("label"), str) else "",
            "restricted": entry.get("restricted") is True,
        })
    with _cache_lock:
        _cache.update(at=time.time(), models=models)
    return models


def toolless_allowed() -> bool:
    """brain.json "allow_toolless_models": let models without tool support run Arty (chat, persona and memory only)."""
    with open(CONFIG_FILE) as handle:
        return bool(json.load(handle).get("allow_toolless_models", False))


def arty_models() -> list[str]:
    with open(CONFIG_FILE) as handle:
        return list(json.load(handle).get("arty_models") or [])


def model_labels() -> dict:
    with open(CONFIG_FILE) as handle:
        labels = json.load(handle).get("model_labels")
    return labels if isinstance(labels, dict) else {}


def model_aliases() -> dict[str, tuple]:
    try:
        with open(CONFIG_FILE) as handle:
            aliases, refused = named_model.alias_lists(json.load(handle).get("model_aliases"))
    except (OSError, ValueError) as error:
        log.warning("couldn't read the model aliases: %s", error)
        return {}
    warn_about_left_out_aliases(refused)
    return aliases


def warn_about_left_out_aliases(refused: list[str]):
    with _cache_lock:
        if not refused or _alias_warning["refused"] == refused:
            return
        _alias_warning["refused"] = list(refused)
    log.warning("model_aliases leaves out %s: an alias is plain words that don't start with an article, end with "
                "model or one, or equal main, default, remote or an everyday word such as it or okay", refused)


def display_name(name: str) -> str:
    try:
        labelled = model_labels().get(name)
    except (OSError, ValueError) as error:
        log.warning("couldn't read the model labels: %s", error)
        return name
    if isinstance(labelled, str) and labelled.strip():
        return labelled
    return engine_label(name) or name


def engine_label(name: str) -> str:
    try:
        found = find(name)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("couldn't read the engine's label for %s: %s", name, error)
        return ""
    label = found.get("label") if found else ""
    return label.strip() if isinstance(label, str) else ""


ONE_MODEL_REFUSAL = ("Only one model runs on this server ({main}), so there is no other model to hand this to. "
                     "Do the job yourself.")


def main_sees(name: str) -> bool:
    try:
        found = find(name)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("couldn't ask the engine whether %s can see pictures: %s", name, error)
        return False
    return bool(found and found.get("vision") and found.get("tools"))


def with_one_model(config: dict) -> dict:
    if config.get("one_model") is not True or not config.get("model"):
        return config
    main = config["model"]
    seeing = {"vision_model": main} if main_sees(main) else {}
    return {**config, "coding_model": main, "model_strengths": {}, **seeing}


def solo_models() -> list[str]:
    with open(CONFIG_FILE) as handle:
        return list(json.load(handle).get("solo_models") or [])


def solo_installed() -> list[tuple[str, dict]]:
    return [(name, model) for name in solo_models() if (model := find(name))]


def solo_choice(requested: str) -> dict | None:
    if not requested.startswith(SOLO_PREFIX):
        return None
    wanted = requested.removeprefix(SOLO_PREFIX)
    return next((model for name, model in solo_installed() if wanted in (name, model["name"])), None)


def solo_entries() -> list[dict]:
    entries = []
    for _name, model in solo_installed():
        entries.append({"id": f"{SOLO_PREFIX}{model['name']}", "name": SOLO_LABEL.format(name=display_name(model["name"])),
                        "label": display_name(model["name"]), "restricted": is_restricted(model),
                        "object": "model", "owned_by": "home", "model": model["name"], "description": SOLO_DESCRIPTION})
    return entries


def is_restricted(model: dict) -> bool:
    return model.get("restricted") is True


def _named_in(model: dict, names: list[str]) -> bool:
    return model["name"] in names or model["name"].removesuffix(":latest") in names


def in_arty(model: dict) -> bool:
    allowed = arty_models()
    return not allowed or _named_in(model, allowed)


def kept_solo(model: dict) -> bool:
    return _named_in(model, solo_models()) and not _named_in(model, arty_models())


def separate_models() -> set[str]:
    return set()


def is_separate(model: dict) -> bool:
    return _named_in(model, list(separate_models())) and not _named_in(model, arty_models())


def helper_models() -> list[str]:
    try:
        with open(CONFIG_FILE) as handle:
            listed = json.load(handle).get("helper_models") or []
    except (OSError, ValueError) as error:
        log.warning("couldn't read helper_models from %s: %s", CONFIG_FILE, error)
        return []
    return [name for name in listed if isinstance(name, str)] if isinstance(listed, list) else []


def is_helper(model: dict) -> bool:
    return _named_in(model, helper_models())


def chat_models() -> list[dict]:
    allowed = toolless_allowed()
    return [model for model in installed() if not model["embedding"] and (model["tools"] or allowed) and in_arty(model)
            and not is_separate(model) and not is_helper(model)]


def downloaded_chat_models() -> list[dict]:
    return [model for model in installed() if not model["embedding"] and not kept_solo(model) and not is_separate(model)
            and not is_helper(model)]


def is_picked_remote(model: dict | None) -> bool:
    return bool(model) and is_remote(model["name"]) and not model["embedding"] and (model["tools"] or toolless_allowed())


def remote_chat_models() -> list[dict]:
    return [model for model in installed() if is_picked_remote(model) and not in_arty(model)]


def usable(model: dict | None) -> bool:
    return (bool(model) and not model["embedding"] and (model["tools"] or toolless_allowed()) and in_arty(model)
            and not is_separate(model))


NOT_ARTY_REFUSAL = ("{name} isn't one of my models ({allowed}). It's still there as a plain chat in starfire, "
                    "or add it to arty_models in brain.json.")
TOOLLESS_REFUSAL = ("{name} can't use tools, so I'd lose memory saving, my computer and the browser. "
                    "You can allow it anyway with `ai-toolless on` on the AI server.")


def is_available(model: dict) -> bool:
    return model.get("available") is not False


def summary(model: dict) -> str:
    parts = ["" if is_available(model) else OFFLINE_MARK,
             f"{model['billions']:g}B" if model.get("billions") else "",
             "thinks when needed" if model.get("thinking") else "",
             "all tools" if model.get("tools") else "chat only, no tools",
             "sees images" if model.get("vision") else ""]
    return " · ".join(part for part in parts if part)


DEFAULT_CONTEXT_TOKENS = 12288
LATEST_TAG = ":latest"


def is_token_count(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def own_window(config: dict, model: str) -> int | None:
    table = config.get("model_windows") or {}
    if not model or table.get("enabled") is not True:
        return None
    sizes = table.get("num_ctx") or {}
    size = next((sizes[name] for name in (model, model.removesuffix(LATEST_TAG), model + LATEST_TAG) if name in sizes), None)
    return size if is_token_count(size) else None


def context_tokens(config: dict, model: str = "") -> int:
    if own := own_window(config, model):
        return own
    size = config.get("options", {}).get("num_ctx")
    return size if is_token_count(size) else DEFAULT_CONTEXT_TOKENS


DEFAULT_REPLY_TOKENS = 2048


def reply_tokens(config: dict) -> int:
    size = {**config.get("options", {}), **(config.get("agent_options") or {})}.get("num_predict")
    return size if isinstance(size, int) and size > 0 else DEFAULT_REPLY_TOKENS


SHIFTS_CONTEXT = False


def for_runner(config: dict, body: dict) -> dict:
    return {**body, "options": {**(body.get("options") or {}), "num_ctx": context_tokens(config, body.get("model", ""))},
            "shift": SHIFTS_CONTEXT}


CARD_ARM = "card"
STEADY_ARM = "steady"
SAMPLING_ARMS = (CARD_ARM, STEADY_ARM)
DEFAULT_SAMPLING = "default"
PLAIN_REPLY_SAMPLING = "without_thinking"
NOT_SENT_AS_OPTIONS = ("sampling", "models", STEADY_ARM, "num_ctx")
EXACT_COPY_OPTIONS = ("repeat_penalty",)


def sampling_arm(config: dict) -> str:
    arm = (config.get("agent_options") or {}).get("sampling", CARD_ARM)
    if arm in SAMPLING_ARMS:
        return arm
    log.warning("brain.json agent_options.sampling must be one of %s, not %r; using %s", ", ".join(SAMPLING_ARMS), arm, CARD_ARM)
    return CARD_ARM


def sampling_for(config: dict, model: str, thinks: bool) -> dict:
    agent = config.get("agent_options") or {}
    if sampling_arm(config) == STEADY_ARM:
        return dict(agent.get(STEADY_ARM) or {})
    entries = agent.get("models") or {}
    entry = entries.get(model) or entries.get(model.removesuffix(":latest")) or entries.get(DEFAULT_SAMPLING) or {}
    chosen = {key: value for key, value in entry.items() if key != PLAIN_REPLY_SAMPLING}
    if not thinks:
        chosen.update(entry.get(PLAIN_REPLY_SAMPLING) or {})
    return chosen


def agent_options(config: dict, model: str = "", thinks: bool = True) -> dict:
    flat = {key: value for key, value in (config.get("agent_options") or {}).items() if key not in NOT_SENT_AS_OPTIONS}
    exact_copy = {key: flat[key] for key in EXACT_COPY_OPTIONS if key in flat}
    return {**config.get("options", {}), **flat, **sampling_for(config, model, thinks), **exact_copy,
            "num_predict": reply_tokens(config)}


def agent_sampling(config: dict, model: str) -> dict:
    return {"arm": sampling_arm(config), "thinking": sampling_for(config, model, True),
            PLAIN_REPLY_SAMPLING: sampling_for(config, model, False)}


def is_for_coding(name: str, coding_name: str) -> bool:
    is_coding_model = bool(coding_name) and name in (coding_name, f"{coding_name}:latest")
    return is_coding_model or CODER_MARK in name


def _listed_as(listed: list[dict], name: str) -> dict | None:
    return next((model for model in listed if model["name"] == name or model["name"] == f"{name}:latest"), None)


def engine_name_of(name: str) -> str:
    with _cache_lock:
        known = _engine_names.get(name)
    if known and time.time() - known[0] < CACHE_SECONDS:
        return known[1]
    try:
        answer = _engine(f"/v1/models/{urllib.parse.quote(name, safe='/:')}")
    except urllib.error.HTTPError:
        answer = {}
    served = answer.get("id") if isinstance(answer, dict) and isinstance(answer.get("id"), str) else ""
    with _cache_lock:
        _engine_names.pop(name, None)
        _engine_names[name] = (time.time(), served)
        while len(_engine_names) > MOST_REMEMBERED_ENGINE_NAMES:
            del _engine_names[next(iter(_engine_names))]
    return served


def find(name: str) -> dict | None:
    listed = installed()
    found = _listed_as(listed, name)
    if found or not name or is_remote(name):
        return found
    try:
        served = engine_name_of(name)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.info("couldn't ask the engine which model %s names now: %s", name, error)
        return None
    return _listed_as(listed, served) if served and served != name else None


def budget_for(config: dict, model_name: str) -> int:
    """How many tools to show this model at once (0 = all)."""
    budget = config.get("tool_budget", "auto")
    if budget != "auto":
        return int(budget)
    model = find(model_name)
    billions = model["billions"] if model else 0.0
    if not billions:
        return 0
    for limit, size_budget in sorted(((float(k), v) for k, v in config.get("tool_budget_by_size", {}).items())):
        if billions <= limit:
            return int(size_budget)
    return 0


def _write_main_model(name: str):
    with open(CONFIG_FILE) as handle:
        raw = json.load(handle)
    raw["model"] = name
    temporary = f"{CONFIG_FILE}.tmp"
    with open(temporary, "w") as handle:
        handle.write(json.dumps(raw, indent=2) + "\n")
    os.replace(temporary, CONFIG_FILE)


def describe(model: dict) -> str:
    size = f"{model['billions']:g}B" if model["billions"] else "size unknown"
    extras = (", can see images" if model["vision"] else "") + ("" if model["tools"] else ", no tools")
    return f"{model['name']} ({size}{extras})"


def list_text(current: str) -> str:
    models = chat_models()
    if not models:
        return "No tool-capable models are installed."
    lines = [f"{'* ' if m['name'] == current else '  '}{describe(m)}" for m in models]
    return "Models I can run on (* = my main model):\n" + "\n".join(lines)


REMOTE_MAIN_REFUSAL = "a remote model can't be my main model, as it runs on someone else's server."


def switch(name: str, current: str, notify_send) -> str:
    """Make `name` Arty's main model, downloading it first if needed (in the background)."""
    name = name.strip().lower()
    if not MODEL_NAME.match(name):
        return f"'{name}' doesn't look like a model name (e.g. qwen2.5:7b)."
    if is_remote(name):
        return f"Not switching: {REMOTE_MAIN_REFUSAL}"
    if name in (current, f"{current}:latest") or current == f"{name}:latest":
        return f"I'm already running on {current}."
    if not in_arty({"name": name}):
        return f"Not switching: {NOT_ARTY_REFUSAL.format(name=name, allowed=', '.join(arty_models()))}"
    model = find(name)
    if model:
        if not usable(model):
            return "Not switching: " + TOOLLESS_REFUSAL.format(name=name)
        _write_main_model(model["name"])
        return f"Switched my main model to {describe(model)}, from {current}. It applies from the next message."
    if name in _pulls:
        return f"{name} is already downloading; I'll switch when it's done."
    _pulls.add(name)
    threading.Thread(target=_pull_then_switch, args=(name, current, notify_send), daemon=True).start()
    return f"{name} isn't downloaded yet. I've started downloading it and will switch (and notify you) when it's ready."


def _pull_then_switch(name: str, previous: str, notify_send):
    try:
        _engine("/api/pull", {"model": name, "stream": False}, timeout=PULL_TIMEOUT_SECONDS)
        model = find(name) or (installed(refresh=True) and find(name))
        if not model:
            notify_send("Arty: model download failed", f"{name} didn't install.", category=notify.ARTY)
        elif not usable(model):
            notify_send("Arty: model not usable", f"{name} downloaded, but I'm staying on {previous}: " + TOOLLESS_REFUSAL.format(name=name), category=notify.ARTY)
        else:
            _write_main_model(model["name"])
            notify_send("Arty: model switched", f"Now running on {describe(model)} (was {previous}).", category=notify.ARTY)
    except (urllib.error.URLError, TimeoutError) as error:
        log.error("pull of %s failed: %s", name, error)
        notify_send("Arty: model download failed", f"{name}: {error}", category=notify.ARTY)
    finally:
        _pulls.discard(name)


def is_positive_megabytes(value) -> bool:
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    return is_number and math.isfinite(value) and value > 0


def vram_budget(config: dict) -> int:
    budget_mb = config.get("vram_budget_mb", VRAM_BUDGET_MB)
    if not is_positive_megabytes(budget_mb):
        log.warning("brain.json vram_budget_mb must be a positive number of MB, not %r; using %s", budget_mb,
                    VRAM_BUDGET_MB)
        budget_mb = VRAM_BUDGET_MB
    return int(budget_mb * 1024 * 1024)


def _size_on_card(name: str, budget_bytes: int) -> int:
    found = next((m for m in installed() if m["name"] == name), None)
    return int(found["bytes"] * LOAD_OVERHEAD) if found and found.get("bytes") else budget_bytes


def is_loaded(name: str) -> bool:
    try:
        running = _engine("/api/ps").get("models", [])
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("couldn't ask the engine which models are loaded: %s", error)
        return False
    wanted = {name, f"{name}:latest"}
    return any(model.get("name") in wanted or model.get("model") in wanted for model in running)


def _wait_until_gone(names: list[str]) -> None:
    deadline = time.monotonic() + UNLOAD_WAIT_SECONDS
    while time.monotonic() < deadline:
        still = {m["name"] for m in _engine("/api/ps").get("models", [])} & set(names)
        if not still:
            return
        time.sleep(UNLOAD_POLL_SECONDS)
    log.warning("the engine still holds %s %s s after being asked to unload it", ", ".join(names), UNLOAD_WAIT_SECONDS)


def is_remote(name: str) -> bool:
    return name.startswith(REMOTE_PREFIX)


def make_room(name: str, budget_bytes: int) -> list[str]:
    if is_remote(name):
        return []
    try:
        running = _engine("/api/ps").get("models", [])
        if any(m["name"] == name for m in running):
            return []
        in_use = sum(int(m.get("size_vram", 0)) for m in running)
        if in_use + _size_on_card(name, budget_bytes) <= budget_bytes:
            return []
        others = [m["name"] for m in running]
        for other in others:
            _engine("/api/generate", {"model": other, "keep_alive": 0}, timeout=60)
        _wait_until_gone(others)
        return others
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("couldn't make room on the GPU for %s, leaving it to the engine: %s", name, error)
        return []


def handoff_tool(config: dict, definition: dict) -> dict:
    strengths = config.get("model_strengths", {})
    if not strengths:
        return definition
    try:
        others = [name for name in arty_models() if name != config["model"] and find(name) is not None]
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        log.warning("couldn't list models for the handoff tool: %s", error)
        return definition
    lines = [f"{name}: {strengths[name]}" for name in others if name in strengths]
    if not lines:
        return definition
    function = definition["function"]
    description = f"{function['description']} Models to hand jobs to, and what each is best at: " + "; ".join(lines) + "."
    return {**definition, "function": {**function, "description": description}}


def ask(name: str, prompt: str, config: dict, keep_alive=0) -> str:
    """One-shot question to another installed model (no tools, no memory), for delegating a job."""
    if not prompt.strip():
        return "Give the other model the full job to do."
    if config.get("one_model") is True and name.strip() != config.get("model"):
        return ONE_MODEL_REFUSAL.format(main=display_name(config.get("model", "")))
    model = find(name.strip())
    if not model:
        return f"{name} isn't installed. {list_text(config['model'])}"
    if not in_arty(model):
        return NOT_ARTY_REFUSAL.format(name=model["name"], allowed=", ".join(arty_models()))
    if model["embedding"]:
        return f"{name} is a search-index model and can't answer questions."
    options = {key: value for key, value in config.get("options", {}).items() if key in ("num_predict", "repeat_penalty")}
    make_room(model["name"], vram_budget(config))
    try:
        reply = _engine("/api/chat", for_runner(config, {"model": model["name"], "messages": [{"role": "user", "content": prompt}],
                                                         "stream": False, "options": options, "keep_alive": keep_alive}),
                        timeout=900)
    except (urllib.error.URLError, TimeoutError) as error:
        return f"{name} didn't answer: {error}"
    return f"{model['name']} says:\n{(reply.get('message') or {}).get('content', '').strip()}"
