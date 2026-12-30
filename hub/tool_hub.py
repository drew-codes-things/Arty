import argparse
import asyncio
import contextlib
import hmac
import json
import logging
import os
import queue
import re
import signal
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Iterator, TextIO

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import MCPError
from mcp.types import ImageContent, PaginatedRequestParams, TextContent
from mcp.types.jsonrpc import CONNECTION_CLOSED

import public_proxy
import secret_scrub
import sight_risk
import tool_account
import web_host

KEY_VARIABLE = "MCPO_API_KEY"
SERVER_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
CALL_TIMEOUT_SECONDS = 900
CALL_GRACE_SECONDS = 30
STARTUP_WAIT_SECONDS = 60
PING_EVERY_SECONDS = 30
PING_TIMEOUT_SECONDS = 20
RESTART_DELAYS_SECONDS = (1, 2, 5, 10, 30)
MAX_BODY_BYTES = 16 * 1024 * 1024
STDERR_LINE_CHARS = 1024 * 1024
KEY_BLOCK_LINES = 64
KEY_BLOCK_CHARS = 16 * 1024
LINE_CUT = " [line cut]"
KEY_START = re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----")
KEY_END = re.compile(r"-----END [A-Z ]{0,40}PRIVATE KEY-----")
KEY_BODY_LINE = re.compile(r"[A-Za-z0-9+/=]{16,}\s*")
HELD_KEY_LINE = re.compile(r"(?:[A-Za-z0-9+/=]*|(?:Proc-Type|DEK-Info|Comment|Content-Domain): .*)\s*")
KEY_HOLD_SECONDS = 3.0
QUEUED_STDERR_LINES = 16
ERROR_STATUS = 400
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
MCP_ERROR_STATUS = {METHOD_NOT_FOUND: 404, INVALID_PARAMS: 422}
LOCAL_DEFINITIONS = ("$defs", "definitions")
WEB_READING_TOOLS = {("fetch", "fetch"): "url", ("research", "read_document"): "path_or_url"}
WEB_SCHEMES = ("http://", "https://")
CLICK_BY_SIGHT = ("workspace", "browser_sight_click")
OWN_APP_REFUSAL = "{host} is one of the user's own apps behind the starfire sign-in, so the tools never read it"
SENT_BESIDE = {"X-Arty-Home-Address": "arty/home_address", "X-Arty-Approved-Press": "arty/approved_press",
               "X-Arty-Last-Seen": "arty/last_seen"}
PUBLIC_PROXY_MARK = "{public_proxy}"
ENGINE_URL = "http://127.0.0.1:11438"
ENGINE_URL_VARIABLE, ENGINE_KEY_VARIABLE = "ARTY_ENGINE_URL", "ARTY_ENGINE_KEY"
ENGINE_URL_MARK, ENGINE_KEY_MARK = "{engine_url}", "{engine_key}"
OWN_APPS_UNREADABLE = ("the list of the user's own app addresses can't be read, so no web address is read until it is "
                       "fixed")

log = logging.getLogger("tool_hub")


class ServerUnavailable(Exception):
    pass


class UnknownTool(Exception):
    pass


def text_items(value, label: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{label} must be a list of strings")
    return value


def text_mapping(value, label: str) -> dict[str, str]:
    if not isinstance(value, dict) or not all(isinstance(key, str) and isinstance(item, str) for key, item in value.items()):
        raise ValueError(f"{label} must map names to string values")
    return value


def server_parameters(name: str, spec) -> StdioServerParameters:
    if not SERVER_NAME.match(name):
        raise ValueError(f"tool server name {name!r} may only hold letters, digits, - and _")
    if not isinstance(spec, dict) or not isinstance(spec.get("command"), str) or not spec["command"]:
        raise ValueError(f"tool server {name} needs a command (only servers started over stdio are supported)")
    return StdioServerParameters(command=spec["command"], args=text_items(spec.get("args", []), f"{name} args"),
                                 env=text_mapping(spec.get("env", {}), f"{name} env"))


def load_servers(config_path: Path) -> dict[str, StdioServerParameters]:
    try:
        config = json.loads(Path(config_path).read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"can't read the tool hub config {config_path}: {error}") from error
    servers = config.get("mcpServers") if isinstance(config, dict) else None
    if not isinstance(servers, dict) or not servers:
        raise ValueError(f"{config_path} needs an mcpServers object naming at least one server")
    is_on = tool_account.is_key_proxy_on(os.environ)
    return {name: server_parameters(name, tool_account.behind_key_proxy(name, spec, os.environ.get(tool_account.TOOLS_SOCKET, "")) if is_on else spec)
            for name, spec in servers.items()}


def uses_the_public_proxy(parameters: dict[str, StdioServerParameters]) -> bool:
    return any(PUBLIC_PROXY_MARK in argument for server in parameters.values() for argument in server.args)


def through_the_public_proxy(parameters: dict[str, StdioServerParameters], proxy_url: str) -> dict[str, StdioServerParameters]:
    return {name: server.model_copy(update={"args": [argument.replace(PUBLIC_PROXY_MARK, proxy_url) for argument in server.args]})
            for name, server in parameters.items()}


def is_an_open_engine(url: str, key: str) -> bool:
    try:
        return not key and not web_host.is_this_machine(url)
    except web_host.UnclearAddress:
        return True


def with_the_engine(parameters: dict[str, StdioServerParameters], settings) -> dict[str, StdioServerParameters]:
    url, key = settings.get(ENGINE_URL_VARIABLE) or ENGINE_URL, (settings.get(ENGINE_KEY_VARIABLE) or "").strip()
    if is_an_open_engine(url, key):
        raise ValueError(f"{ENGINE_URL_VARIABLE} names an engine on another machine and {ENGINE_KEY_VARIABLE} is not set")
    return {name: server.model_copy(update={"env": {setting: value.replace(ENGINE_URL_MARK, url).replace(ENGINE_KEY_MARK, key)
                                                    for setting, value in (server.env or {}).items()}})
            for name, server in parameters.items()}


def form_name(tool_name: str) -> str:
    return f"{tool_name}_form_model"


def with_component_refs(node, renamed: dict[str, str]):
    if isinstance(node, list):
        return [with_component_refs(item, renamed) for item in node]
    if not isinstance(node, dict):
        return node
    moved = {}
    for key, value in node.items():
        if key in LOCAL_DEFINITIONS:
            continue
        if key == "$ref" and isinstance(value, str) and value.split("/")[-1] in renamed and value.startswith("#/"):
            moved[key] = f"#/components/schemas/{renamed[value.split('/')[-1]]}"
        else:
            moved[key] = with_component_refs(value, renamed)
    return moved


def tool_schemas(tool_name: str, input_schema: dict) -> dict[str, dict]:
    definitions = {}
    for key in LOCAL_DEFINITIONS:
        if isinstance(input_schema.get(key), dict):
            definitions.update(input_schema[key])
    renamed = {name: f"{tool_name}__{name}" for name in definitions}
    form = with_component_refs(input_schema, renamed)
    form.setdefault("type", "object")
    form.setdefault("properties", {})
    schemas = {form_name(tool_name): form}
    schemas.update({renamed[name]: with_component_refs(schema, renamed) for name, schema in definitions.items()})
    return schemas


def openapi_document(server: str, tools: list) -> dict:
    paths, schemas = {}, {}
    for tool in tools:
        schemas.update(tool_schemas(tool.name, dict(tool.input_schema or {})))
        paths[f"/{tool.name}"] = {"post": {
            "operationId": f"tool_{tool.name}_post",
            "summary": tool.title or tool.name.replace("_", " ").capitalize(),
            "description": tool.description or "",
            "requestBody": {"required": True, "content": {"application/json": {
                "schema": {"$ref": f"#/components/schemas/{form_name(tool.name)}"}}}},
            "responses": {"200": {"description": "Successful Response"}},
        }}
    return {"openapi": "3.1.0", "info": {"title": server, "version": "1"}, "paths": paths, "components": {"schemas": schemas}}


def content_value(content):
    if isinstance(content, TextContent):
        try:
            return json.loads(content.text)
        except json.JSONDecodeError:
            return content.text
    if isinstance(content, ImageContent):
        return f"data:{content.mime_type};base64,{content.data}"
    return f"Unsupported tool result content: {getattr(content, 'type', 'unknown')}"


def result_response(result) -> tuple[int, object]:
    if result.is_error:
        first = result.content[0] if result.content else None
        message = first.text if isinstance(first, TextContent) else "Unknown tool execution error"
        return 500, {"detail": {"message": message}}
    values = [content_value(content) for content in result.content]
    return 200, values[0] if len(values) == 1 else values


async def every_tool(session: ClientSession) -> list:
    tools, listing = [], await session.list_tools()
    tools.extend(listing.tools)
    while listing.next_cursor:
        listing = await session.list_tools(params=PaginatedRequestParams(cursor=listing.next_cursor))
        tools.extend(listing.tools)
    return tools


def whole_lines(stream: TextIO) -> Iterator[tuple[str, bool]]:
    while line := stream.readline(STDERR_LINE_CHARS):
        if line.endswith("\n") or len(line) < STDERR_LINE_CHARS:
            yield line, False
            continue
        while (rest := stream.readline(STDERR_LINE_CHARS)) and not rest.endswith("\n"):
            pass
        yield line, True


def before_the_last_word(line: str) -> str:
    last_space = max(line.rfind(" "), line.rfind("\t"))
    return line[:last_space + 1]


def opens_a_key(line: str) -> bool:
    start = KEY_START.search(line)
    return start is not None and KEY_END.search(line, start.end()) is None


def is_a_full_block(block: list[str]) -> bool:
    return len(block) >= KEY_BLOCK_LINES or sum(map(len, block)) >= KEY_BLOCK_CHARS


def scrubbed_block(block: list[str]) -> str:
    text = "".join(block)
    shown = secret_scrub.scrubbed(text)
    return shown + "\n" if text.endswith("\n") and not shown.endswith("\n") else shown


def scrubbed_line(line: str) -> str:
    return scrubbed_block([line])


def key_tail_left(line: str) -> str | None:
    if end := KEY_END.search(line):
        return line[end.end():] if line[end.end():].strip() else ""
    return "" if KEY_BODY_LINE.fullmatch(line) else None


def could_be_part_of_a_key(line: str) -> bool:
    return bool(KEY_END.search(line) or HELD_KEY_LINE.fullmatch(line))


def holds_key_material(block: list[str]) -> bool:
    return any(KEY_BODY_LINE.fullmatch(line) for line in block[1:])


class StderrScrubber:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.block: list[str] = []
        self.held_since = 0.0
        self.hiding_a_key_tail = False

    def seconds_left(self) -> float | None:
        if not self.block:
            return None
        return max(0.0, self.held_since + KEY_HOLD_SECONDS - self.clock())

    def took(self, line: str, was_cut: bool) -> list[str]:
        if self.hiding_a_key_tail and not was_cut:
            left = key_tail_left(line)
            self.hiding_a_key_tail = left == "" and not KEY_END.search(line)
            if left is not None:
                return [scrubbed_line(left)]
        if was_cut:
            return self.released() + [secret_scrub.scrubbed(before_the_last_word(line)) + LINE_CUT + "\n"]
        if self.block and not could_be_part_of_a_key(line):
            return self.released() + self.took(line, was_cut)
        if not self.block and not opens_a_key(line):
            return [scrubbed_line(line)]
        if not self.block:
            self.held_since = self.clock()
        self.block.append(line)
        if len(self.block) > 1 and KEY_END.search(line):
            return self.masked()
        if is_a_full_block(self.block):
            return self.masked(hide_the_tail=True)
        return []

    def masked(self, hide_the_tail: bool = False) -> list[str]:
        block, self.block = self.block, []
        self.hiding_a_key_tail = hide_the_tail
        return [scrubbed_block(block)] if block else []

    def released(self) -> list[str]:
        if holds_key_material(self.block):
            return self.masked()
        block, self.block = self.block, []
        return [scrubbed_line(line) for line in block]

    def held_too_long(self) -> list[str]:
        return self.masked(hide_the_tail=True)


def queue_lines(reading_end: int, lines: queue.Queue) -> None:
    try:
        with open(reading_end, encoding="utf-8", errors="replace") as stream:
            for item in whole_lines(stream):
                lines.put(item)
    finally:
        lines.put(None)


def write_or_drop(target: TextIO, text: str) -> None:
    if not text:
        return
    try:
        target.write(text)
        target.flush()
    except (OSError, ValueError):
        return


def write_all(target: TextIO, texts: list[str]) -> None:
    for text in texts:
        write_or_drop(target, text)


def pass_scrubbed_lines(reading_end: int, target: TextIO) -> None:
    lines: queue.Queue = queue.Queue(QUEUED_STDERR_LINES)
    threading.Thread(target=queue_lines, args=(reading_end, lines), name=f"{threading.current_thread().name}-read",
                     daemon=True).start()
    scrubber = StderrScrubber()
    while True:
        try:
            item = lines.get(timeout=scrubber.seconds_left())
        except queue.Empty:
            write_all(target, scrubber.held_too_long())
            continue
        if item is None:
            write_all(target, scrubber.released())
            return
        write_all(target, scrubber.took(*item))


@contextlib.contextmanager
def scrubbed_errlog(name: str, target: TextIO | None = None):
    reading_end, writing_end = os.pipe()
    threading.Thread(target=pass_scrubbed_lines, args=(reading_end, target or sys.stderr), name=f"{name}-stderr",
                     daemon=True).start()
    with open(writing_end, "w", encoding="utf-8") as errlog:
        yield errlog


def what_went_wrong(error: BaseException) -> str:
    if isinstance(error, BaseExceptionGroup):
        return "; ".join(what_went_wrong(inner) for inner in error.exceptions)
    return f"{type(error).__name__}: {error}" if str(error) else type(error).__name__


class ToolServer:
    def __init__(self, name: str, parameters: StdioServerParameters):
        self.name, self.parameters = name, parameters
        self.session: ClientSession | None = None
        self.tools: list = []
        self.settled = asyncio.Event()
        self.broken = asyncio.Event()
        self.calls_running = 0

    async def keep_running(self):
        failures = 0
        while True:
            try:
                await self.run_once()
            except Exception as error:
                log.warning("tool server %s stopped: %s", self.name, what_went_wrong(error))
            failures = 0 if self.session is not None else failures + 1
            self.session, self.tools = None, []
            self.settled.set()
            await asyncio.sleep(RESTART_DELAYS_SECONDS[min(failures, len(RESTART_DELAYS_SECONDS) - 1)])

    async def run_once(self):
        with scrubbed_errlog(self.name) as errlog:
            async with stdio_client(self.parameters, errlog=errlog) as (read, write), ClientSession(read, write) as session:
                await session.initialize()
                self.tools = await every_tool(session)
                self.broken.clear()
                self.session = session
                self.settled.set()
                log.info("tool server %s is up with %d tools", self.name, len(self.tools))
                await self.watch(session)

    async def watch(self, session: ClientSession):
        while True:
            try:
                await asyncio.wait_for(self.broken.wait(), PING_EVERY_SECONDS)
            except TimeoutError:
                await self.ping(session)
                continue
            raise ConnectionError("a tool call lost the connection")

    async def ping(self, session: ClientSession):
        busy_when_sent = self.calls_running > 0
        try:
            await asyncio.wait_for(session.send_ping(), PING_TIMEOUT_SECONDS)
        except TimeoutError:
            if busy_when_sent or self.calls_running > 0:
                log.info("tool server %s did not answer a ping while a call was running, so it is left running",
                         self.name)
                return
            raise ConnectionError(f"the ping got no answer in {PING_TIMEOUT_SECONDS} s and no call was running") from None

    def openapi(self) -> dict:
        if self.session is None:
            raise ServerUnavailable(self.name)
        return openapi_document(self.name, self.tools)

    async def call(self, tool: str, arguments: dict, beside: dict | None = None):
        session = self.session
        if session is None:
            raise ServerUnavailable(self.name)
        if tool not in {known.name for known in self.tools}:
            raise UnknownTool(tool)
        self.calls_running += 1
        try:
            return await session.call_tool(tool, arguments, read_timeout_seconds=CALL_TIMEOUT_SECONDS,
                                           meta=beside or None)
        except MCPError as error:
            if error.code == CONNECTION_CLOSED:
                self.broken.set()
            raise
        except Exception:
            self.broken.set()
            raise
        finally:
            self.calls_running -= 1


class Hub:
    def __init__(self, parameters: dict[str, StdioServerParameters]):
        self.parameters = parameters
        self.servers: dict[str, ToolServer] = {}
        self.loop = asyncio.new_event_loop()
        self.keepers: list[asyncio.Task] = []

    def start(self):
        threading.Thread(target=self.loop.run_forever, name="mcp-clients", daemon=True).start()
        self.run(self.start_servers(), STARTUP_WAIT_SECONDS + CALL_GRACE_SECONDS)

    async def start_servers(self):
        for name, parameters in self.parameters.items():
            self.servers[name] = ToolServer(name, parameters)
            self.keepers.append(asyncio.create_task(self.servers[name].keep_running()))
        waiting = [asyncio.create_task(server.settled.wait()) for server in self.servers.values()]
        await asyncio.wait(waiting, timeout=STARTUP_WAIT_SECONDS)
        for task in waiting:
            task.cancel()

    def run(self, coroutine, timeout: float):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(timeout)

    def openapi(self, server: str) -> dict:
        return self.servers[server].openapi()

    def call(self, server: str, tool: str, arguments: dict, beside: dict | None = None):
        return self.run(self.servers[server].call(tool, arguments, beside), CALL_TIMEOUT_SECONDS + CALL_GRACE_SECONDS)


def host_of(url) -> str:
    try:
        return web_host.host_of(url)
    except web_host.UnclearAddress:
        return ""


def own_app_hosts(path: Path) -> frozenset:
    try:
        listed = json.loads(path.read_text())
    except FileNotFoundError:
        return frozenset()
    except (OSError, ValueError) as error:
        raise ValueError(f"the own app list {path} can't be read: {error}") from None
    values = listed.values() if isinstance(listed, dict) else []
    try:
        return frozenset(host for host in map(web_host.host_of, values) if host)
    except web_host.UnclearAddress as error:
        raise ValueError(f"the own app list {path} holds an address that can't be used: {error}") from None


def is_own_app_address(url, hosts: frozenset) -> bool:
    return web_host.is_own_app_address(url, hosts)


def web_address_to_read(server: str, tool: str, arguments: dict) -> str | None:
    name = WEB_READING_TOOLS.get((server, tool))
    if name is None:
        return None
    value = str(arguments.get(name) or "")
    if server == "fetch" or value.strip().startswith(WEB_SCHEMES):
        return value
    return None


def fetch_refusal(server: str, tool: str, arguments: dict, own_apps: Path | None) -> str:
    url = web_address_to_read(server, tool, arguments)
    if own_apps is None or url is None:
        return ""
    try:
        hosts = own_app_hosts(own_apps)
    except ValueError as error:
        log.warning("%s", error)
        return OWN_APPS_UNREADABLE
    try:
        is_own_app = is_own_app_address(url, hosts)
    except web_host.UnclearAddress as error:
        return str(error)
    return OWN_APP_REFUSAL.format(host=host_of(url)) if is_own_app else ""


def sight_refusal(server: str, tool: str, arguments: dict, key: str) -> str:
    if (server, tool) != CLICK_BY_SIGHT:
        return ""
    approval = arguments.pop(sight_risk.APPROVAL, None)
    return sight_risk.refusal(key, arguments, approval)


def error_body(message: str) -> dict:
    return {"detail": message}


def presented_key(header: str) -> str:
    scheme, _, credentials = (header or "").partition(" ")
    return credentials.strip() if scheme.lower() == "bearer" else ""


def handler_for(hub: Hub, key: str, own_apps: Path | None = None):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_GET(self):
            self.answer("GET")

        def do_POST(self):
            self.answer("POST")

        def log_message(self, format, *args):
            log.debug("%s %s", self.address_string(), format % args)

        def answer(self, method: str):
            try:
                status, payload = self.route(method)
            except Exception as error:
                log.exception("tool hub request failed")
                status, payload = 502, {"detail": {"message": "Unexpected error", "error": str(error)}}
            self.send(status, payload)

        def route(self, method: str) -> tuple[int, object]:
            given = presented_key(self.headers.get("Authorization", ""))
            if not given:
                return 401, error_body("Missing or invalid Authorization header")
            if not hmac.compare_digest(given.encode(), key.encode()):
                return 403, error_body("Invalid API key")
            parts = self.path.split("?", 1)[0].strip("/").split("/")
            if len(parts) != 2 or parts[0] not in hub.servers:
                return 404, error_body("Not Found")
            server, rest = parts
            if method == "GET" and rest == "openapi.json":
                return self.openapi(server)
            if method == "POST":
                return self.call(server, rest)
            return 405, error_body("Method Not Allowed")

        def openapi(self, server: str) -> tuple[int, object]:
            try:
                return 200, hub.openapi(server)
            except ServerUnavailable:
                return 503, error_body(f"tool server {server} is not running")

        def arguments(self) -> dict | None:
            length = int(self.headers.get("Content-Length") or 0)
            if length < 0 or length > MAX_BODY_BYTES:
                raise ValueError("body too large")
            raw = self.rfile.read(length) if length else b""
            if not raw.strip():
                return {}
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else None

        def call(self, server: str, tool: str) -> tuple[int, object]:
            try:
                arguments = self.arguments()
            except (ValueError, json.JSONDecodeError):
                return 400, error_body("The body must be a JSON object of the tool's arguments")
            if arguments is None:
                return 400, error_body("The body must be a JSON object of the tool's arguments")
            if refusal := fetch_refusal(server, tool, arguments, own_apps):
                log.info("refused %s/%s: %s", server, tool, refusal)
                return 403, error_body(refusal)
            if refusal := sight_refusal(server, tool, arguments, key):
                log.info("held %s/%s until the user agrees", server, tool)
                return 200, refusal
            log.info("calling %s/%s", server, tool)
            try:
                beside = {meta: value for header, meta in SENT_BESIDE.items() if (value := self.headers.get(header))}
                return result_response(hub.call(server, tool, arguments, beside))
            except ServerUnavailable:
                return 503, error_body(f"tool server {server} is not running")
            except UnknownTool:
                return 404, error_body("Not Found")
            except MCPError as error:
                return MCP_ERROR_STATUS.get(error.code, 500), {"detail": {"message": error.message}}
            except TimeoutError:
                return 504, error_body(f"{server}/{tool} took longer than {CALL_TIMEOUT_SECONDS} seconds")

        def send(self, status: int, payload):
            if status >= ERROR_STATUS:
                payload = secret_scrub.scrubbed_value(payload)
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            if status == 401:
                self.send_header("WWW-Authenticate", "Bearer")
            self.end_headers()
            self.wfile.write(body)

    return Handler


def arguments_from(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Serves MCP tool servers to the brain over HTTP")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--own-apps", type=Path, default=None)
    return parser.parse_args(argv)


def stop_on_terminate(signal_number, frame):
    raise SystemExit(0)


def main(argv: list[str] | None = None) -> int:
    options = arguments_from(argv)
    key = os.environ.get(KEY_VARIABLE, "")
    if not key:
        print(f"tool_hub: {KEY_VARIABLE} is not set, refusing to run the tool hub without a key", file=sys.stderr)
        return 1
    try:
        parameters = with_the_engine(load_servers(options.config), os.environ)
    except ValueError as error:
        print(f"tool_hub: {error}", file=sys.stderr)
        return 1
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    secret_scrub.guard_logging()
    if uses_the_public_proxy(parameters):
        proxy = public_proxy.started(public_proxy.Destinations(options.own_apps))
        parameters = through_the_public_proxy(parameters, proxy.url)
        log.info("web reads from tool servers go through the public-only proxy at %s", proxy.url)
    hub = Hub(parameters)
    hub.start()
    server = ThreadingHTTPServer((options.host, options.port), handler_for(hub, key, options.own_apps))
    server.daemon_threads = True
    signal.signal(signal.SIGTERM, stop_on_terminate)
    log.info("tool hub listening on %s:%d with %s", options.host, options.port, ", ".join(parameters))
    try:
        server.serve_forever()
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    secret_scrub.guard_output()
    sys.exit(main())
