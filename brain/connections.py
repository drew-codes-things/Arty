import concurrent.futures
import contextlib
import contextvars
import http.client
import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import call_defaults
import engine_guard
import engine_key
import held_actions
import main_calls
import models
import online_replies
import online_sharing
import owner
import pc_takeover
import persona_state
import reply_steps
import secret_scrub
import sight_risk
import step_words
import tool_arguments
import tool_names
import tryout_memory
import tryout_tools
import turn_trace
import web_host

from environment import HUB_KEY
from settings import HUB_URL, ARTY_ENGINE_URL, CONFIG_FILE, HOMELAB_NAMES, OWN_APPS_FILE, STARFIRE_URL
from steering import thinking_for, with_thinking, with_homelab_names

log = logging.getLogger("brain")


SERVERS = ["memory", "time", "fetch", "sequential-thinking", "workspace", "research", "homelab"]
TOOL_RESULT_CHARS = 8000
_tool_seconds: contextvars.ContextVar = contextvars.ContextVar("tool_seconds", default=900)
_last_seen: contextvars.ContextVar = contextvars.ContextVar("last_seen", default="")
TOOL_ERROR_BODY_CHARS = 500
TOOL_ERROR_READ_BYTES = 64 * 1024
UNKNOWN_TOOL = "unknown tool "
TOOL_ERROR = "tool error "
TOOL_UNAVAILABLE = "tool unavailable: "
TOOL_FAILURE_STARTS = (UNKNOWN_TOOL, TOOL_ERROR, TOOL_UNAVAILABLE)
SPEC_REFRESH_SECONDS = 300
call_listeners: list = []
MEMORY_STORE_WRITES = frozenset({"memory__create_entities", "memory__create_relations", "memory__add_observations",
                                 "memory__delete_entities", "memory__delete_observations", "memory__delete_relations"})
MEMORY_WRITES_LOCK = threading.RLock()
ONLY_MOVES_THE_BROWSER = frozenset({"workspace__browser_open", "workspace__browser_back", "workspace__browser_scroll"})
USER_NAME = owner.configured_name(CONFIG_FILE)


def http_json(url, body=None, headers=None, timeout=600):
    if tryout_memory.takes(url):
        return tryout_memory.answered(url, body, lambda live: http_json(live, {}, headers, timeout))
    tryout_tools.stay_inside_the_hub(url, HUB_URL, body)
    if online_replies.takes(url, body):
        return online_replies.answered(body, load_config, lambda chosen: http_json(url, chosen, headers, timeout))

    def send(chosen):
        return call_defaults.written_again_if_cut_off(chosen, lambda asked: call_defaults.sent_without_tools_if_refused(
            asked, lambda tried: engine_or_plain_json(url, tried, headers, timeout)))
    return main_calls.sent(url, call_defaults.with_call_defaults(url, body), send)


def engine_or_plain_json(url, body=None, headers=None, timeout=600):
    body = engine_guard.marked_for_its_asker(url, online_sharing.on_its_way_out(url, body))
    if body is not None and engine_guard.is_generation(url):
        engine_guard.wait_for_manual_rpc(str(body.get("model") or ""))
    guard = engine_guard.current()
    if guard is not None and body is not None and engine_guard.is_generation(url):
        return engine_guard.guarded_call(url, body, guard, timeout)
    with engine_guard.outside_use(url):
        return plain_json(url, body, headers, timeout)


def plain_json(url, body=None, headers=None, timeout=600):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data=data, method="POST" if data is not None else "GET")
    request.add_header("Content-Type", "application/json")
    is_a_model_call = data is not None and engine_guard.is_generation(url)
    for key, value in {**(headers or {}), **(turn_trace.engine_headers() if is_a_model_call else {})}.items():
        request.add_header(key, value)
    with urllib.request.urlopen(engine_key.sign(request), timeout=timeout) as response:
        raw = response.read()
    answer = json.loads(raw) if raw else None
    if is_a_model_call:
        turn_trace.engine_answered(answer)
    return answer


def stream_chat(body, on_text, timeout=600, on_thinking=None):
    url = f"{ARTY_ENGINE_URL}/api/chat"
    if online_replies.takes(url, body):
        return online_replies.answered(body, load_config, lambda chosen: stream_chat(chosen, on_text, timeout, on_thinking),
                                       on_text)

    def send(chosen, hearing):
        return call_defaults.written_again_if_cut_off(chosen, lambda asked: call_defaults.sent_without_tools_if_refused(
            asked, lambda tried: engine_stream(tried, hearing, timeout, on_thinking)))
    return main_calls.streamed(url, call_defaults.with_call_defaults(url, body), on_text, send)


def engine_stream(body, on_text, timeout=600, on_thinking=None):
    url = f"{ARTY_ENGINE_URL}/api/chat"
    body = engine_guard.marked_for_its_asker(url, online_sharing.on_its_way_out(url, body))
    engine_guard.wait_for_manual_rpc(str(body.get("model") or ""))
    on_text, on_thinking = turn_trace.timing_tokens(on_text), turn_trace.timing_tokens(on_thinking)
    if (guard := engine_guard.current()) is not None:
        return engine_guard.guarded_call(url, body, guard, timeout, on_text, on_thinking)
    with engine_guard.outside_use(url):
        return plain_stream_chat(body, on_text, timeout, on_thinking)


class StoppableConnection(http.client.HTTPConnection):
    def __init__(self, *args, trace: turn_trace.TurnTrace, **kwargs):
        super().__init__(*args, **kwargs)
        self.trace = trace
        self.stream_socket = None

    def connect(self):
        super().connect()
        self.stream_socket = self.sock
        self.trace.hang_up_on_cancel(self.hang_up)

    def hang_up(self):
        if self.stream_socket is not None:
            with contextlib.suppress(OSError):
                self.stream_socket.shutdown(socket.SHUT_RDWR)


class StoppableHandler(urllib.request.HTTPHandler):
    def __init__(self, trace: turn_trace.TurnTrace):
        super().__init__()
        self.trace = trace
        self.made: list[StoppableConnection] = []

    def http_open(self, request):
        return self.do_open(self.connection, request)

    def connection(self, *args, **kwargs) -> StoppableConnection:
        made = StoppableConnection(*args, trace=self.trace, **kwargs)
        self.made.append(made)
        return made

    def forget(self) -> None:
        for made in self.made:
            self.trace.forget_hang_up(made.hang_up)


def opened_stream(request, timeout, handler: StoppableHandler | None):
    if handler is None:
        return urllib.request.urlopen(request, timeout=timeout)
    return urllib.request.build_opener(handler).open(request, timeout=timeout)


def plain_stream_chat(body, on_text, timeout=600, on_thinking=None):
    request = urllib.request.Request(f"{ARTY_ENGINE_URL}/api/chat", data=json.dumps({**body, "stream": True}).encode(), method="POST")
    request.add_header("Content-Type", "application/json")
    for key, value in turn_trace.engine_headers().items():
        request.add_header(key, value)
    trace = turn_trace.current()
    handler = StoppableHandler(trace) if trace is not None else None
    try:
        last, content, calls = read_engine_stream(opened_stream(engine_key.sign(request), timeout, handler), trace, on_text, on_thinking)
    except (OSError, http.client.HTTPException, ValueError):
        turn_trace.end_if_stopped(trace)
        raise
    finally:
        if handler is not None:
            handler.forget()
    turn_trace.end_if_stopped(trace)
    if calls and not last.get("done"):
        raise RuntimeError(engine_guard.STREAM_CUT)
    turn_trace.engine_answered(last)
    return {**last, "message": {"role": "assistant", "content": "".join(content), "tool_calls": calls}}


def read_engine_stream(opened, trace, on_text, on_thinking) -> tuple[dict, list, list]:
    content, calls, last = [], [], {}
    with opened as response:
        for line in response:
            turn_trace.end_if_stopped(trace)
            if not line.strip():
                continue
            last = json.loads(line)
            if last.get("error"):
                raise RuntimeError(f"model error: {last['error']}")
            piece = last.get("message") or {}
            calls += piece.get("tool_calls") or []
            if on_thinking and piece.get("thinking"):
                on_thinking(piece["thinking"])
            if piece.get("content"):
                content.append(piece["content"])
                on_text(piece["content"])
    return last, content, calls


SAFETY_PROMPT_NAME = "safety-prompt.md"


def safety_prompt_file(config: dict) -> str:
    return config.get("safety_prompt_file") or str(Path(config["system_prompt_file"]).with_name(SAFETY_PROMPT_NAME))


def load_config():
    return persona_state.applied_to(own_config())


def own_config():
    with open(CONFIG_FILE) as handle:
        config = json.load(handle)
    with open(config["system_prompt_file"]) as handle:
        config["system_prompt"] = handle.read().strip()
    config["safety_prompt"] = Path(safety_prompt_file(config)).read_text().strip()
    persona_file = config.get("persona_file")
    config["persona"] = Path(persona_file).read_text().strip() if persona_file and Path(persona_file).exists() else ""
    config["lookups"] = with_homelab_names(config.get("lookups", []), HOMELAB_NAMES)
    config["approval"] = with_own_app_hosts(config.get("approval", {}), own_app_hosts())
    return models.with_one_model(config)


def host_of(address) -> str:
    try:
        return web_host.host_of(address)
    except web_host.UnclearAddress:
        return ""


class UnreadableOwnApps(ValueError):
    pass


def read_own_apps(path: str) -> list:
    try:
        listed = json.loads(Path(path).read_text())
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as error:
        raise UnreadableOwnApps(f"couldn't read the own app addresses in {path}: {error}") from None
    return list(listed.values()) if isinstance(listed, dict) else []


def listed_own_apps(path: str) -> list:
    try:
        return read_own_apps(path)
    except UnreadableOwnApps as error:
        log.warning("%s", error)
        return []


def distinct_hosts(addresses: list) -> list[str]:
    hosts = []
    for address in addresses:
        try:
            host = web_host.host_of(address)
        except web_host.UnclearAddress as error:
            raise UnreadableOwnApps(f"an own app address can't be used: {error}") from None
        if host and host not in hosts:
            hosts.append(host)
    return hosts


def own_app_hosts(path: str | None = None, starfire_url: str | None = None) -> list[str]:
    starfire = STARFIRE_URL if starfire_url is None else starfire_url
    try:
        return distinct_hosts(listed_own_apps(path or OWN_APPS_FILE) + [starfire])
    except UnreadableOwnApps as error:
        log.warning("%s", error)
        return [host for host in (host_of(starfire),) if host]


def own_app_hosts_or_refuse() -> list[str]:
    return distinct_hosts(read_own_apps(OWN_APPS_FILE) + [STARFIRE_URL])


def is_own_app_address(url, hosts: list[str]) -> bool:
    return web_host.is_own_app_address(url, hosts)


def with_own_app_hosts(approval: dict, hosts: list[str]) -> dict:
    domains = list(approval.get("domains", []))
    return {**approval, "domains": domains + [host for host in hosts if host not in domains]}


PAGE_FETCH_TOOL = "fetch__fetch"
ASKS_THE_DESKTOP_SERVER = f"{HUB_URL}/workspace/screen_size"
ASKS_THE_SERVER_THAT_FETCHES_FILES = f"{HUB_URL}/homelab/nextcloud_get"
HUB_FAILED = 500
MAX_SCHEMA_DEPTH = 8


def inline_refs(node, schemas, depth=0):
    """Replace $ref pointers with the schemas they name, so the model sees nested shapes."""
    if depth > MAX_SCHEMA_DEPTH:
        return {}
    if isinstance(node, list):
        return [inline_refs(item, schemas, depth + 1) for item in node]
    if not isinstance(node, dict):
        return node
    ref = node.get("$ref")
    if ref:
        return inline_refs(schemas.get(ref.split("/")[-1], {}), schemas, depth + 1)
    return {key: inline_refs(value, schemas, depth + 1) for key, value in node.items() if key != "title"}


def may_change_something(name: str) -> bool:
    import pc_turn

    return pc_turn.is_an_action(name) and name not in ONLY_MOVES_THE_BROWSER


def busy_desktop_server(seconds: float) -> str | None:
    answers = {question: idle_answer(question, seconds) for question in (ASKS_THE_DESKTOP_SERVER, ASKS_THE_SERVER_THAT_FETCHES_FILES)}
    concurrent.futures.wait(answers.values(), seconds)
    return next((question for question, answer in answers.items() if not (answer.done() and answer.result())), None)


def idle_answer(question: str, seconds: float) -> concurrent.futures.Future:
    answer = concurrent.futures.Future()

    def ask():
        try:
            answer.set_result(is_server_idle(question, seconds))
        except Exception as error:
            answer.set_exception(error)
    threading.Thread(target=contextvars.copy_context().run, args=(ask,), daemon=True, name="idle-question").start()
    return answer


def is_server_idle(question: str, seconds: float) -> bool:
    try:
        http_json(question, body={}, headers={"Authorization": f"Bearer {HUB_KEY}"}, timeout=seconds)
    except urllib.error.HTTPError:
        return True
    except (OSError, http.client.HTTPException, ValueError, RecursionError) as error:
        return isinstance(getattr(error, "reason", error), ConnectionRefusedError)
    return True


@contextlib.contextmanager
def noting_a_step_left_running(name: str):
    try:
        yield
    except (OSError, http.client.HTTPException, turn_trace.StoppedByTheUser) as error:
        was_answered = isinstance(error, urllib.error.HTTPError) and error.code < HUB_FAILED
        if pc_takeover.is_on_the_pc(name) and not was_answered:
            pc_takeover.desk.lose_sight()
        raise


def tool_start(server: str) -> str:
    return f"{server.replace('-', '_')}__"


HOME_ADDRESS_HEADER = "X-Arty-Home-Address"
APPROVED_PRESS_HEADER = "X-Arty-Approved-Press"
LAST_SEEN_HEADER = "X-Arty-Last-Seen"
CLICK_BY_SIGHT = "workspace__browser_sight_click"


def sealed_approval(name: str, arguments: dict) -> dict:
    is_sent_along = name == CLICK_BY_SIGHT and sight_risk.APPROVAL in arguments
    return {sight_risk.APPROVAL: arguments[sight_risk.APPROVAL]} if is_sent_along else {}


class ToolList:
    def __init__(self):
        self.tools = []
        self.routes = {}
        self.silent_servers = frozenset()
        self.loaded_at = 0.0

    def refresh(self):
        if self.tools and time.time() - self.loaded_at < SPEC_REFRESH_SECONDS:
            return
        tools, routes = [], {}
        for server in SERVERS:
            try:
                spec = http_json(f"{HUB_URL}/{server}/openapi.json", headers={"Authorization": f"Bearer {HUB_KEY}"}, timeout=20)
            except (urllib.error.URLError, TimeoutError) as error:
                log.warning("tool server %s unavailable: %s", server, error)
                continue
            schemas = spec.get("components", {}).get("schemas", {})
            for path, methods in spec.get("paths", {}).items():
                operation = methods.get("post")
                if not operation:
                    continue
                name = f"{tool_start(server)}{path.strip('/')}"[:64]
                parameters = {"type": "object", "properties": {}}
                ref = (((operation.get("requestBody") or {}).get("content") or {}).get("application/json") or {}).get("schema", {}).get("$ref")
                if ref:
                    schema = inline_refs(schemas.get(ref.split("/")[-1], {}), schemas)
                    parameters = {"type": "object", "properties": schema.get("properties", {}), "required": tool_arguments.names_required(schema)}
                tools.append({"type": "function", "function": {"name": name, "description": (operation.get("description") or operation.get("summary") or "")[:1024], "parameters": parameters}})
                routes[name] = f"{HUB_URL}/{server}{path}"
        self.silent_servers = frozenset(server for server in SERVERS if not any(name.startswith(tool_start(server)) for name in routes))
        if tools:
            self.tools, self.routes, self.loaded_at = tools, routes, time.time()
            log.info("loaded %d tools", len(tools))

    def is_silent_about(self, name: str) -> bool:
        return name.startswith(tuple(map(tool_start, self.silent_servers)))


class ToolHub(ToolList):
    def __init__(self, tool_list: ToolList | None = None):
        super().__init__()
        self.__dict__ = vars(tool_list or self)

    def call(self, name, arguments, limit=TOOL_RESULT_CHARS, home_address="", approved_press=""):
        arguments = arguments or {}
        definition = next((tool for tool in self.tools if tool["function"]["name"] == name), None)
        given = tool_arguments.in_the_schema(arguments, definition)
        if missing := tool_arguments.told_what_is_missing(name, given, definition):
            return missing
        arguments = {**given, **sealed_approval(name, arguments)}
        beside = {header: value for header, value in ((HOME_ADDRESS_HEADER, home_address), (APPROVED_PRESS_HEADER, approved_press),
                                                          (LAST_SEEN_HEADER, _last_seen.get())) if value}
        with MEMORY_WRITES_LOCK if name in MEMORY_STORE_WRITES else contextlib.nullcontext():
            result = held_actions.scrubbed_result(self.answer_to(name, arguments, limit, beside))
        import leak_guard

        leak_guard.hear_from(name, result)
        return result

    def answer_to(self, name, arguments, limit, beside):
        route = self.routes.get(name)
        if not route:
            return f"{UNKNOWN_TOOL}{name}"
        import leak_guard
        import tool_sandbox

        if refused := tool_sandbox.refusal(name, arguments or {}) or leak_guard.refusal(name, arguments):
            return refused
        if kept_inside := tryout_tools.held(name, arguments):
            return kept_inside
        if name == PAGE_FETCH_TOOL:
            import shopping

            return tool_sandbox.run_confined(name, lambda: shopping.fetch_tool_text(arguments or {}), str)[:limit]
        tool_names.tell(name)
        with reply_steps.tool(name, arguments) as ran, pc_takeover.scope():
            try:
                if pc_takeover.is_on_the_pc(name):
                    pc_takeover.touch()
            except pc_takeover.PcNotFree as held:
                return ran.came_back(reply_steps.failed(str(held)))
            return ran.came_back(self.answer_of_the_tool(route, name, arguments, limit, beside))

    def answer_of_the_tool(self, route, name, arguments, limit, beside):
        import tool_sandbox

        headers = {"Authorization": f"Bearer {HUB_KEY}", **beside}
        try:
            def asked():
                return http_json(route, body=arguments or {}, headers=headers, timeout=_tool_seconds.get())

            def answered():
                return asked() if tryout_memory.takes(route) else tool_sandbox.run_confined(name, asked, reply_steps.failed)
            with noting_a_step_left_running(name):
                result = answered() if may_change_something(name) else turn_trace.ended_by_a_stop(answered)
        except urllib.error.HTTPError as error:
            body = secret_scrub.scrubbed(error.read(TOOL_ERROR_READ_BYTES).decode(errors="replace"))
            return reply_steps.failed(f"{TOOL_ERROR}{error.code}: {body[:TOOL_ERROR_BODY_CHARS]}")
        except (urllib.error.URLError, TimeoutError) as error:
            return reply_steps.failed(f"{TOOL_UNAVAILABLE}{secret_scrub.error_text(error)}")
        text = held_actions.scrubbed_result(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))
        tell_call_listeners(name, arguments, text)
        reply_steps.came_back_whole(text)
        return text[:limit]


@contextlib.contextmanager
def tools_answer_within(seconds: float):
    token = _tool_seconds.set(seconds)
    try:
        yield
    finally:
        _tool_seconds.reset(token)


@contextlib.contextmanager
def only_if_still(last_seen: str):
    token = _last_seen.set(last_seen)
    try:
        yield
    finally:
        _last_seen.reset(token)


def is_tool_failure(text) -> bool:
    return isinstance(text, str) and text.startswith(TOOL_FAILURE_STARTS)


def tell_call_listeners(name, arguments, text: str):
    for listener in call_listeners:
        try:
            listener(name, arguments, text)
        except Exception:  # noqa: BLE001
            log.exception("a tool call listener failed after %s", name)


tool_list = ToolList()
hub = ToolHub(tool_list)


PLAIN_COMPLETION_TOKENS = 1500


def complete_text(prompt: str, json_mode: bool = False, think: bool | None = None) -> str:
    """One plain model call (no persona, memory or tools), for writing jobs like lecture notes and research."""
    config = load_config()
    options = {"temperature": 0.2, "num_predict": PLAIN_COMPLETION_TOKENS,
               "repeat_penalty": config.get("options", {}).get("repeat_penalty", 1.1)}  # small models can loop on one line
    body = models.for_runner(config, {"model": config["model"], "stream": False, "options": options,
                                      "keep_alive": config.get("keep_alive", "10m"), "messages": [{"role": "user", "content": prompt}],
                                      **({"format": "json"} if json_mode else {})})
    wanted = (not json_mode and thinking_for(config, writing_job=True)) if think is None else think
    body = with_thinking(body, wanted)
    with main_calls.writing_the_reply(), reply_steps.step(step_words.ANSWERS):
        return (http_json(f"{ARTY_ENGINE_URL}/api/chat", body=body).get("message") or {}).get("content") or ""


def complete_without_thinking(prompt: str, json_mode: bool = False) -> str:
    return complete_text(prompt, json_mode, think=False)


def classify_text(prompt: str) -> str:
    with reply_steps.checking():
        return complete_text(prompt, think=False)
