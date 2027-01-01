import ast
import inspect
import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()

from test_caller_origin import LOOPBACK_PROXY_HEADERS  # noqa: E402
from test_review_brain import Server  # noqa: E402

import app_api  # noqa: E402
import artybox_addons  # noqa: E402
import artybox_app  # noqa: E402
import authorise_page  # noqa: E402
import brain  # noqa: E402
import devices  # noqa: E402
import media  # noqa: E402
import moved_page  # noqa: E402
import share_links  # noqa: E402
import start_page  # noqa: E402

SEGMENTS = "segments"
WHOLE, PREFIX, SUFFIX = "whole", "prefix", "suffix"
PLACEHOLDER = "1"
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
NO_CREDENTIAL = 401
tearDownModule = isolated_state.clear
REMOTE_CLAIMS = (
    {},
    {"X-Forwarded-For": "203.0.113.9"},
    {"Cf-Connecting-Ip": "203.0.113.9"},
    {"Cf-Connecting-Ip": "::1"},
    {"X-Real-Ip": "203.0.113.9", "Forwarded": "for=203.0.113.9"},
)
CLAIMED_ORIGINS = REMOTE_CLAIMS + LOOPBACK_PROXY_HEADERS
PROXY_SETTINGS = (frozenset(), frozenset({"127.0.0.1", "::1"}))
OPEN_ROUTES = frozenset({
    ("GET", "/health"),
    ("GET", "/v1/device/approver"),
    ("GET", "/v1/identity"),
    ("POST", "/v1/device/start"),
    ("POST", "/v1/device/token"),
    ("POST", "/link/phone/begin"),
    ("POST", "/link/phone/finish"),
})
OPEN_FIRST_SEGMENTS = frozenset({
    ("GET", "hooks"),
    ("POST", "hooks"),
    ("GET", media.DOWNLOAD_PREFIX),
    ("GET", moved_page.PREFIX),
    ("GET", start_page.PREFIX),
    ("GET", artybox_app.PREFIX),
    ("GET", authorise_page.PREFIX),
    ("GET", share_links.PREFIX),
})
OWNER_ROUTES_THE_WALK_MUST_FIND = ("/v1/chat/completions", "/v1/devices", "/v1/memory", "/v1/tasks", "/v1/held",
                                   "/v1/ratings/export", "/v1/device/approve", "/v1/device/in-use", "/v1/remote/1", "/v1/devices/1",
                                   "/v1/artybox/character", "/v1/artybox/addons", "/v1/artybox/addons/1", "/v1/artybox/jobs", "/v1/artybox/memory", "/v1/artybox/memory/1", "/v1/devices/1/remote-control", "/v1/chat/turns/1/stop", "/v1/chat/turns/1/trace", "/v1/chat/turns", "/v1/chat/turns/1/follow",
                                   "/v1/pc-jobs", "/v1/pc-jobs/1",
                                   "/v1/wake-words", "/v1/speaking-voice", "/v1/memory/text", "/v1/memory/versions",
                                   "/v1/memory/versions/1/rollback", "/v1/watchers", "/v1/watchers/1", "/v1/digests", "/v1/digests/1", "/v1/check-ins",
                                   "/v1/check-ins/1", "/v1/coach", "/v1/coach/1", "/v1/quiet-hours", "/v1/shares", "/v1/shares/1",
                                   "/v1/fail-cases", "/v1/fail-cases/1", "/v1/chat/compare", "/v1/chat/compare/1",
                                   "/v1/speech", "/v1/persona", "/v1/persona/1", "/v1/skills", "/v1/skills/1", "/v1/plugins", "/v1/plugins/1",
                                   "/v1/pictures", "/v1/pictures/1", "/v1/pictures/look", "/v1/pictures/wish",
                                   "/v1/meetings", "/v1/meetings/1", "/v1/meetings/1/audio", "/v1/settings", "/v1/settings/1",
                                   "/v1/engine/extra-runtimes", "/v1/engine/models", "/v1/engine/models/1", "/v1/voice/speaker-model")
REFUSED_BODY = {"name": 5, "device_code": 5, "offer": 5, "session": 5, "proof": 5}
FORBIDDEN = 403
HANDLER = "Handler"
REQUEST_METHODS = ("do_DELETE", "do_GET", "do_PATCH", "do_POST", "do_PUT")
KEY_CHECK = "if not self.authorised():\n    return"
OPEN_BEFORE_THE_KEY_CHECK = {
    "do_GET": ("segments, query = self.route()", "self.refused_another_account()", "segments[:1] == ['hooks']",
               "segments == ['health']", "segments == ['v1', 'device', 'approver']", "segments == ['v1', 'identity']",
               "segments[:1] == [media.DOWNLOAD_PREFIX]", "segments[:1] == [moved_page.PREFIX]",
               "segments[:1] == [artybox_app.PREFIX]", "segments[:1] == [authorise_page.PREFIX]",
               "segments[:1] == [start_page.PREFIX]",
               "segments[:1] == [share_links.PREFIX]",
               "is_room_key(self.headers.get('Authorization', ''))",
               "self.is_answered_as_a_home_voice('GET', segments)"),
    "do_POST": ("segments, query = self.route()", "self.refused_another_account()", "segments == ['hooks', 'alert']",
                "segments == ['hooks', 'notify']", "segments[:1] == ['hooks']",
                "segments[:2] == ['v1', 'device'] and segments[2:] in (['start'], ['token'])",
                "segments[:2] == ['link', 'phone'] and segments[2:] in (['begin'], ['finish'])",
                "segments in (['v1', 'pictures', 'wish'], ['v1', 'pictures', 'look'])",
                "is_room_key(self.headers.get('Authorization', ''))",
                "self.is_answered_as_a_home_voice('POST', segments)"),
    "do_PUT": ("segments, _ = self.route()", "self.refused_another_account()",
               "is_room_key(self.headers.get('Authorization', ''))"),
    "do_PATCH": ("segments, _ = self.route()", "self.refused_another_account()",
                 "is_room_key(self.headers.get('Authorization', ''))"),
    "do_DELETE": ("segments, _ = self.route()", "self.refused_another_account()"),
}
MAIN_KEY_ONLY_ROUTES = (("GET", "/v1/ratings/export"), ("GET", "/v1/phone-link/offers/1"), ("POST", "/v1/rules"),
                        ("POST", "/v1/phone-link/offers"), ("POST", "/v1/devices"), ("POST", "/v1/device/approve"),
                        ("POST", "/v1/devices/1/remote-control"), ("DELETE", "/v1/devices/1"), ("GET", "/v1/outbound"),
                        ("GET", "/v1/fail-cases"), ("POST", "/v1/fail-cases"), ("DELETE", "/v1/fail-cases/1"),
                        ("GET", "/v1/groups"), ("POST", "/v1/groups"), ("GET", "/v1/guests"), ("POST", "/v1/guests"),
                        ("GET", "/v1/persona"), ("POST", "/v1/persona"),
                        ("GET", "/v1/plugins"), ("PUT", "/v1/plugins"), ("POST", "/v1/plugins"), ("DELETE", "/v1/plugins/1"),
                        ("GET", "/v1/tests/1"), ("POST", "/v1/tests/1"), ("DELETE", "/v1/tests/1"),
                        ("POST", "/v1/models/check-up"), ("GET", "/v1/settings"),
                        ("GET", "/v1/engine/extra-runtimes"), ("POST", "/v1/engine/extra-runtimes"),
                        ("GET", "/v1/engine/models"), ("POST", "/v1/engine/models"))
MAIN_KEY_CHECK = "require_main_key"


def named_value(node, module):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return getattr(module, node.id, None)
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return getattr(getattr(module, node.value.id, None), node.attr, None)
    return None


def segment_list(node, module) -> list[str] | None:
    if isinstance(node, ast.List):
        values = [named_value(element, module) for element in node.elts]
    elif isinstance(node, ast.Name):
        values = getattr(module, node.id, None)
    else:
        return None
    if isinstance(values, list) and all(isinstance(value, str) for value in values):
        return values
    return None


def compared_lists(node, module) -> list[list[str]]:
    if (single := segment_list(node, module)) is not None:
        return [single]
    if isinstance(node, ast.Tuple):
        return [found for element in node.elts if (found := segment_list(element, module)) is not None]
    return []


def segments_kind(node) -> str | None:
    if isinstance(node, ast.Name) and node.id == SEGMENTS:
        return WHOLE
    if not (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == SEGMENTS):
        return None
    if not isinstance(node.slice, ast.Slice):
        return None
    return PREFIX if node.slice.lower is None else SUFFIX


def comparisons(node, module) -> list[tuple[str, list[str]]]:
    if not isinstance(node, ast.Compare) or len(node.comparators) != 1:
        return []
    kind = segments_kind(node.left)
    if kind is None:
        return []
    return [(kind, values) for values in compared_lists(node.comparators[0], module)]


def word_choices(node, module) -> list[str]:
    value = named_value(node, module)
    if isinstance(value, str):
        return [value]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        value = [named_value(element, module) for element in node.elts]
    if isinstance(value, (tuple, list, set, frozenset, dict)):
        return sorted(word for word in value if isinstance(word, str))
    return []


def indexed_words(node, module) -> list[tuple[int, list[str]]]:
    if not isinstance(node, ast.Compare) or len(node.comparators) != 1:
        return []
    target = node.left
    if not (isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and target.value.id == SEGMENTS):
        return []
    if not (isinstance(target.slice, ast.Constant) and isinstance(target.slice.value, int)):
        return []
    words = word_choices(node.comparators[0], module)
    return [(target.slice.value, words)] if words else []


def as_path(segments: list[str]) -> str:
    return "/" + "/".join(segments)


def deeper_routes(prefix: list[str], index: int, words: list[str]) -> set[str]:
    if index < len(prefix):
        return set()
    return {as_path(prefix + [PLACEHOLDER] * (index - len(prefix)) + [word]) for word in words}


def joined_routes(node: ast.BoolOp, module) -> set[str]:
    found = [pair for value in node.values for pair in comparisons(value, module)]
    prefixes = [values for kind, values in found if kind == PREFIX]
    suffixes = [values for kind, values in found if kind == SUFFIX]
    indexed = [pair for value in node.values for pair in indexed_words(value, module)]
    routes = {as_path(prefix + suffix) for prefix in prefixes for suffix in suffixes}
    for prefix in prefixes:
        for index, words in indexed:
            routes |= deeper_routes(prefix, index, words)
    return routes


def single_routes(node: ast.Compare, module) -> set[str]:
    found = set()
    for kind, values in comparisons(node, module):
        if kind == WHOLE:
            found.add(as_path(values))
        if kind == PREFIX:
            found |= {as_path(values), as_path(values + [PLACEHOLDER])}
    return found


def routes_in(module) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(Path(inspect.getfile(module)).read_text(encoding="utf-8"))):
        if isinstance(node, ast.BoolOp):
            found |= joined_routes(node, module)
        if isinstance(node, ast.Compare):
            found |= single_routes(node, module)
    return found


def route_modules() -> list:
    modules = [brain, app_api, artybox_app, artybox_addons]
    addon_answer = getattr(brain.local_addon, brain.ADDON_ROUTE, None)
    if addon_answer is not None:
        modules.append(inspect.getmodule(addon_answer))
    return modules


def table_routes() -> set[str]:
    return {path for name in app_api.ROUTES for path in (as_path(["v1", name]), as_path(["v1", name, PLACEHOLDER]))}


def every_route() -> set[str]:
    found = table_routes()
    for module in route_modules():
        found |= routes_in(module)
    return found


def handler_class(source: str) -> ast.ClassDef:
    return next(node for node in ast.parse(source).body if isinstance(node, ast.ClassDef) and node.name == HANDLER)


def brain_handler() -> ast.ClassDef:
    return handler_class(Path(inspect.getfile(brain)).read_text(encoding="utf-8"))


def request_methods(handler: ast.ClassDef) -> dict[str, ast.FunctionDef]:
    return {node.name: node for node in handler.body
            if isinstance(node, ast.FunctionDef) and node.name.startswith("do_")}


def statement_head(statement) -> str:
    if isinstance(statement, ast.If) and not statement.orelse:
        return ast.unparse(statement.test)
    return ast.unparse(statement)


def before_the_key_check(method: ast.FunctionDef) -> tuple[str, ...] | None:
    heads = []
    for statement in method.body:
        if ast.unparse(statement) == KEY_CHECK:
            return tuple(heads)
        heads.append(statement_head(statement))
    return None


def open_steps(handler: ast.ClassDef) -> dict[str, tuple[str, ...] | None]:
    return {name: before_the_key_check(method) for name, method in request_methods(handler).items()}


def is_main_key_refusal(node) -> bool:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == MAIN_KEY_CHECK:
        return True
    return (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not) and isinstance(node.operand, ast.Call)
            and isinstance(node.operand.func, ast.Name) and node.operand.func.id == "is_main_key")


def main_key_refusals(handler: ast.ClassDef) -> int:
    methods = [node for node in handler.body if isinstance(node, ast.FunctionDef) and node.name != MAIN_KEY_CHECK]
    return sum(is_main_key_refusal(node) for method in methods for node in ast.walk(method))


def is_open(method: str, path: str) -> bool:
    first = path.strip("/").split("/")[0]
    return (method, path) in OPEN_ROUTES or (method, first) in OPEN_FIRST_SEGMENTS


class RouteWalk(unittest.TestCase):
    def test_the_walk_finds_every_open_route_and_the_owner_routes(self):
        found = every_route()
        for method, path in OPEN_ROUTES:
            self.assertIn(path, found, method)
        for method, first in OPEN_FIRST_SEGMENTS:
            self.assertTrue(any(path.strip("/").split("/")[0] == first for path in found), (method, first))
        for path in OWNER_ROUTES_THE_WALK_MUST_FIND:
            self.assertIn(path, found)

    def test_an_added_route_is_found_without_listing_it(self):
        planted = ast.parse('if segments == ["v1", "planted"] or segments[:2] == ["v1", "grown"]:\n    pass\n'
                            'if segments[:2] == ["v1", "deep"] and segments[3] == "stop":\n    pass')
        with unittest.mock.patch.object(ast, "parse", return_value=planted):
            self.assertEqual(routes_in(brain), {"/v1/planted", "/v1/grown", "/v1/grown/1", "/v1/deep", "/v1/deep/1",
                                                "/v1/deep/1/stop"})


class KeyCheckComesFirst(unittest.TestCase):
    def test_the_handler_answers_only_get_post_put_patch_and_delete(self):
        self.assertEqual(sorted(request_methods(brain_handler())), list(REQUEST_METHODS))
        self.assertEqual(sorted(name for name in dir(brain.Handler) if name.startswith("do_")), list(REQUEST_METHODS))

    def test_only_the_known_open_routes_are_answered_before_the_key_check(self):
        self.assertEqual(open_steps(brain_handler()), OPEN_BEFORE_THE_KEY_CHECK)

    def test_a_grant_planted_before_the_key_check_is_caught(self):
        source = Path(inspect.getfile(brain)).read_text(encoding="utf-8")
        planted = source.replace("        if is_room_key(self.headers.get(\"Authorization\", \"\")):\n"
                                 "            return self.room_request(\"GET\", segments)\n",
                                 "        if self.path.startswith(\"/v1/sneak\"):\n"
                                 "            return self.dispatch_get(segments, query)\n", 1)
        self.assertNotEqual(planted, source)
        self.assertNotEqual(open_steps(handler_class(planted)), OPEN_BEFORE_THE_KEY_CHECK)

    def test_every_main_key_refusal_is_in_the_device_key_pass(self):
        self.assertEqual(main_key_refusals(brain_handler()), len(MAIN_KEY_ONLY_ROUTES))
        found = every_route()
        for _, path in MAIN_KEY_ONLY_ROUTES:
            self.assertIn(path, found)


class NoOwnerByAddress(Server):
    def refusals(self, method: str, path: str, body=None) -> set[int]:
        statuses = set()
        for trusted in PROXY_SETTINGS:
            with unittest.mock.patch.object(brain, "TRUSTED_PROXIES", trusted):
                for headers in CLAIMED_ORIGINS:
                    statuses.add(self.request(method, path, body=body, headers=headers, authorised=False)[0])
        return statuses

    def test_no_route_takes_a_caller_on_this_machine_as_the_owner_without_a_key(self):
        wrong = {}
        for path in sorted(every_route()):
            for method in METHODS:
                if is_open(method, path):
                    continue
                statuses = self.refusals(method, path)
                if statuses != {NO_CREDENTIAL}:
                    wrong[f"{method} {path}"] = sorted(statuses)
        self.assertEqual(wrong, {})

    def test_open_routes_answer_the_same_whatever_address_is_claimed(self):
        uneven = {}
        for path in sorted(every_route()):
            for method in METHODS:
                if not is_open(method, path):
                    continue
                body = REFUSED_BODY if method == "POST" else None
                statuses = self.refusals(method, path, body)
                if len(statuses) != 1:
                    uneven[f"{method} {path}"] = sorted(statuses)
        self.assertEqual(uneven, {})

    def test_a_device_key_from_any_claimed_address_is_refused_the_main_key_routes(self):
        device_key = brain.make_device_key("Spare phone", "203.0.113.9")["api_key"]
        wrong = {}
        for method, path in MAIN_KEY_ONLY_ROUTES:
            statuses = set()
            for trusted in PROXY_SETTINGS:
                with unittest.mock.patch.object(brain, "TRUSTED_PROXIES", trusted):
                    for headers in CLAIMED_ORIGINS:
                        sent = {**headers, "Authorization": f"Bearer {device_key}"}
                        body = {} if method == "POST" else None
                        statuses.add(self.request(method, path, body=body, headers=sent, authorised=False)[0])
            if statuses != {FORBIDDEN}:
                wrong[f"{method} {path}"] = sorted(statuses)
        self.assertEqual(wrong, {})

    def test_a_device_on_this_machine_is_never_approved_by_its_address(self):
        for trusted in PROXY_SETTINGS:
            for headers in CLAIMED_ORIGINS:
                with unittest.mock.patch.object(brain, "TRUSTED_PROXIES", trusted), \
                        unittest.mock.patch.object(brain, "device_requests", devices.Requests()):
                    status, body = self.request("POST", "/v1/device/start", body={"name": "made up"}, headers=headers,
                                                authorised=False)
                    self.assertEqual(status, 200, headers)
                    code = json.loads(body)["device_code"]
                    status, body = self.request("POST", "/v1/device/token", body={"device_code": code}, headers=headers,
                                                authorised=False)
                self.assertEqual((status, json.loads(body)), (202, {"status": "pending"}), (trusted, headers))


if __name__ == "__main__":
    unittest.main()
