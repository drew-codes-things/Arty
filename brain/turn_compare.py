import hashlib
import json
import logging
import re
import secrets
import threading
import time
import urllib.error
from collections import OrderedDict

import connections
import fail_cases
import gpu_wait
import leak_guard
import models
import secret_scrub
import turn_fixes
from api_support import ApiError, valid_messages
from archive import message_text
from model_choice import ENGINE_DOWN

log = logging.getLogger("brain")

MODELS_COMPARED = 2
MAX_CONTEXT_MESSAGES = 20
MAX_MESSAGE_CHARS = 4000
SHOWN_MESSAGE_CHARS = 600
KEPT_COMPARISONS = 20
GPU_POLL_SECONDS = gpu_wait.REFRESH_SECONDS
MOST_GPU_WAIT_SECONDS = 30 * 60
CONTEXT_ROLES = ("user", "assistant")
COMPARISON_ID = re.compile(r"cmp-[0-9a-f]{12}")
RUNNING, WAITING, DONE, FAILED = fail_cases.RUNNING, "waiting", fail_cases.DONE, fail_cases.FAILED
COMPARE_SYSTEM = fail_cases.REPLAY_SYSTEM
HELD = ("Held, not run: a comparison never writes, saves, sends or changes anything. Say what you would do instead, "
        "and that it needs the user's OK.")
ONE_MODEL = "Comparing needs two models, and this Arty is set to run on one model. Fix and retry still works."
TOO_FEW = "Comparing needs two chat models on this server, and it has {count}. Fix and retry still works."
TWO_MODELS = (f"models must be {MODELS_COMPARED} different names of chat models on this server (no remote models); "
              "see GET /v1/chat/compare")
LAST_IS_THE_REQUEST = "the last message must be the user's corrected message"
BUSY = ("A comparison or a failure-case replay is already running; models run one after the other on the one GPU. "
        "Try again when it ends.")
GPU_STAYED_BUSY = "the GPU stayed busy for {minutes} minutes ({reason}), so the comparison did not run"
NO_SUCH = "no such comparison (only the last few are kept, and a brain restart forgets them)"
QUANT_NOT_REPORTED = "not reported by the engine"
NOT_FOUND = 404, {"error": {"message": "not found"}}

VIEWER = "viewer"
comparisons: OrderedDict = OrderedDict()
comparisons_lock = threading.Lock()


class GpuStayedBusy(Exception):
    pass


def start_thread(work) -> None:
    threading.Thread(target=leak_guard.on_its_own(work), name="turn-compare", daemon=True).start()


def make_room(model: str) -> None:
    fail_cases.make_room(model)


def bring_main_back(main_config: dict) -> None:
    fail_cases.bring_main_back(main_config)


def ask_engine(model: str, messages: list, tools: list) -> dict:
    return fail_cases.ask_engine(model, messages, tools)


def gpu_busy(config: dict) -> gpu_wait.Busy | None:
    return gpu_wait.checked_busy(config, time.time())


def pause(seconds: float) -> None:
    time.sleep(seconds)


def local_chat_names() -> list[str]:
    try:
        return [model["name"] for model in models.downloaded_chat_models() if not models.is_remote(model["name"])]
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        log.warning("could not list the engine's models for a comparison: %s", error)
        raise ApiError(503, ENGINE_DOWN) from error


def described(name: str) -> dict:
    try:
        found = models.find(name) or {}
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("could not read the engine's details for %s: %s", name, error)
        found = {}
    quantization = found.get("quantization") or ""
    return {"model": name, "label": models.display_name(name), "quantization": quantization or None,
            "quantization_note": "" if quantization else QUANT_NOT_REPORTED}


def listing(config: dict) -> dict:
    if config.get("one_model") is True:
        return {"available": False, "reason": ONE_MODEL, "models": [described(config["model"])] if config.get("model") else []}
    names = local_chat_names()
    if len(names) < MODELS_COMPARED:
        return {"available": False, "reason": TOO_FEW.format(count=len(names)), "models": [described(name) for name in names]}
    return {"available": True, "reason": "", "models": [described(name) for name in names]}


def chosen_models(body: dict, config: dict) -> list[str]:
    if config.get("one_model") is True:
        raise ApiError(409, ONE_MODEL)
    names = body.get("models")
    if not isinstance(names, list) or len(names) != MODELS_COMPARED or not all(isinstance(name, str) for name in names):
        raise ApiError(400, TWO_MODELS)
    names = [name.strip() for name in names]
    local = local_chat_names()
    if len(set(names)) != MODELS_COMPARED or not all(name in local for name in names):
        raise ApiError(400, TWO_MODELS)
    return names


def shared_context(messages: list) -> tuple[list[dict], int]:
    said = [{"role": message["role"], "content": message_text(message)[:MAX_MESSAGE_CHARS]} for message in messages
            if message.get("role") in CONTEXT_ROLES and message_text(message).strip()]
    if not said or said[-1]["role"] != "user":
        raise ApiError(400, LAST_IS_THE_REQUEST)
    kept = said[-MAX_CONTEXT_MESSAGES:]
    return kept, len(said) - len(kept)


def system_text(fix: turn_fixes.Fix | None) -> str:
    return COMPARE_SYSTEM if fix is None else f"{COMPARE_SYSTEM}\n\n{turn_fixes.note_for(fix)}"


def fingerprint(sent: list[dict], tools: list) -> str:
    return hashlib.sha256(json.dumps([sent, tools], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def context_view(sent: list[dict], tools: list, left_out: int, config: dict) -> dict:
    scrubber = fail_cases.scrubber_for(config, [])
    shown = [{"role": message["role"], "content": scrubber.text(message["content"])[:SHOWN_MESSAGE_CHARS],
              "cut": len(message["content"]) > SHOWN_MESSAGE_CHARS} for message in sent]
    return {"messages": shown, "left_out": left_out, "characters": sum(len(message["content"]) for message in sent),
            "tools": [tool["function"]["name"] for tool in tools], "sha256": fingerprint(sent, tools)}


def receipt_calls(fix: turn_fixes.Fix | None) -> list[dict]:
    return [{"name": receipt.tool, "arguments": receipt.arguments, "result": receipt.summary or None}
            for receipt in (fix.receipts if fix else ())]


def looked_up_results(calls: list[dict]) -> fail_cases.RecordedResults:
    return fail_cases.RecordedResults([call for call in calls if not turn_fixes.needs_approval_after_a_fix(call["name"])])


def compared_one(model: str, sent: list[dict], tools: list, results: fail_cases.RecordedResults, ask) -> dict:
    messages, looked, held = [dict(message) for message in sent], [], []
    for _ in range(fail_cases.MAX_ROUNDS):
        try:
            reply = ask(model, list(messages), tools)
        except Exception as error:  # noqa: BLE001
            return outcome(model, sent, tools, looked, held, "", f"the model call failed: {secret_scrub.error_text(error)}")
        reply = reply if isinstance(reply, dict) else {}
        asked, text = fail_cases.model_calls(reply), message_text(reply)
        if not asked:
            return outcome(model, sent, tools, looked, held, text, "")
        messages.append({"role": "assistant", "content": text, "tool_calls": reply.get("tool_calls") or []})
        for call in asked:
            holds = turn_fixes.needs_approval_after_a_fix(call["name"])
            (held if holds else looked).append(call)
            messages.append({"role": "tool", "tool_name": call["name"],
                             "content": HELD if holds else results.result(call["name"], call["arguments"])})
    return outcome(model, sent, tools, looked, held, "", fail_cases.OUT_OF_ROUNDS)


def outcome(model: str, sent: list, tools: list, looked: list, held: list, answer: str, error: str) -> dict:
    return {**described(model), "answer": answer, "looked_up": looked, "held": held, "error": error,
            "context_sha256": fingerprint(sent, tools)}


def wait_for_the_gpu(comparison_id: str, config: dict) -> None:
    waited = 0.0
    while (busy := gpu_busy(config)) is not None:
        if waited >= MOST_GPU_WAIT_SECONDS:
            raise GpuStayedBusy(GPU_STAYED_BUSY.format(minutes=MOST_GPU_WAIT_SECONDS // 60, reason=busy.words))
        noted(comparison_id, {"state": WAITING, "waiting_for": busy.words})
        pause(GPU_POLL_SECONDS)
        waited += GPU_POLL_SECONDS
    noted(comparison_id, {"state": RUNNING, "waiting_for": None})


def compared(comparison_id: str, names: list[str], sent: list, tools: list, results, config: dict, ask) -> list[dict]:
    wait_for_the_gpu(comparison_id, config)
    main_config, answers = dict(config), []
    try:
        for name in names:
            make_room(name)
            answers.append(compared_one(name, sent, tools, results, ask))
    finally:
        bring_main_back(main_config)
    return answers


def noted(comparison_id: str, fields: dict) -> None:
    with comparisons_lock:
        if comparison_id in comparisons:
            comparisons[comparison_id].update(fields)


def kept(comparison: dict) -> None:
    with comparisons_lock:
        comparisons[comparison["id"]] = comparison
        while len(comparisons) > KEPT_COMPARISONS:
            comparisons.popitem(last=False)


def run_comparison(comparison_id: str, names: list[str], sent: list, tools: list, results, config: dict) -> None:
    try:
        answers = compared(comparison_id, names, sent, tools, results, config, ask_engine)
        noted(comparison_id, {"state": DONE, "finished": time.time(), "results": answers})
    except GpuStayedBusy as busy:
        noted(comparison_id, {"state": FAILED, "finished": time.time(), "error": str(busy)})
    except Exception as error:  # noqa: BLE001
        log.exception("comparison %s broke", comparison_id)
        noted(comparison_id, {"state": FAILED, "finished": time.time(), "error": secret_scrub.error_text(error)})
    finally:
        fail_cases.replay_running.release()


def started(body, steps_of, viewer: str = "") -> tuple[int, dict]:
    body = body if isinstance(body, dict) else {}
    config = connections.load_config()
    names = chosen_models(body, config)
    try:
        messages, fix = turn_fixes.taken_fix(valid_messages(body.get("messages")), steps_of)
    except turn_fixes.FixError as error:
        raise ApiError(400, str(error)) from None
    said, left_out = shared_context(messages)
    calls = receipt_calls(fix)
    tools = fail_cases.offered_tools(calls, [])
    sent = [{"role": "system", "content": system_text(fix)}, *said]
    comparison = {"id": f"cmp-{secrets.token_hex(6)}", "state": RUNNING, "started": time.time(), "models": names,
                  "context": context_view(sent, tools, left_out, config), "fix": fix.public() if fix else None,
                  "results": [], "error": "", "waiting_for": None, VIEWER: viewer}
    if not fail_cases.replay_running.acquire(blocking=False):
        raise ApiError(409, BUSY)
    began = threading.Event()

    def work():
        began.set()
        run_comparison(comparison["id"], names, sent, tools, looked_up_results(calls), config)

    try:
        kept(comparison)
        start_thread(work)
    except BaseException:
        if not began.is_set():
            fail_cases.replay_running.release()
        raise
    return 202, {"id": comparison["id"], "state": RUNNING, "models": names}


def report(comparison_id: str, viewer: str = "") -> tuple[int, dict]:
    with comparisons_lock:
        found = comparisons.get(comparison_id)
        shown = json.loads(json.dumps(found)) if found and found.get(VIEWER) == viewer else None
    if shown is None:
        return 404, {"error": {"message": NO_SUCH}}
    shown.pop(VIEWER, None)
    return 200, shown


def answer(method: str, rest: list[str], body, steps_of=lambda turn_id: [], viewer: str = "") -> tuple[int, dict]:
    if method == "GET" and not rest:
        return 200, listing(connections.load_config())
    if method == "POST" and not rest:
        return started(body, steps_of, viewer)
    if method == "GET" and len(rest) == 1 and COMPARISON_ID.fullmatch(rest[0]):
        return report(rest[0], viewer)
    return NOT_FOUND
