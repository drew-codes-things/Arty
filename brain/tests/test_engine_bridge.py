import json
import os
import socket
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

import chat_engine  # noqa: E402
import extras_engine  # noqa: E402
import engine_bridge  # noqa: E402
import engine_wire  # noqa: E402
import home_engine  # noqa: E402

from chat_engine import MODEL, SAID  # noqa: E402
from home_engine import EngineError  # noqa: E402

BRIDGE_KEY = "made-up-bridge-key"
TOOL = {"type": "function", "function": {"name": "opening_hours", "parameters": {"type": "object"}}}
NEEDING = {"type": "function", "function": {"name": "opening_hours", "parameters": {"type": "object", "required": ["library"]}}}
PNG = "iVBORw0KGgo="


def user(text: str, **more) -> dict:
    return {"role": "user", "content": text, **more}


class Request(unittest.TestCase):
    def test_a_turn_with_tools_keeps_every_call_beside_its_result(self):
        written = engine_wire.chat_messages([
            {"role": "system", "content": "Be kind."}, user("two things"),
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "one", "arguments": {"a": 1}}},
                                                                 {"function": {"name": "two", "arguments": {}}}]},
            {"role": "tool", "tool_name": "two", "content": "second"}, {"role": "tool", "tool_name": "one", "content": "first"},
            {"role": "system", "content": "Be short."}, user("thanks")])
        self.assertEqual(written[0], {"role": "system", "content": "Be kind.\n\nBe short."})
        calls = {call["id"]: call["function"]["name"] for call in written[2]["tool_calls"]}
        self.assertEqual({calls[message["tool_call_id"]]: message["content"] for message in written[3:5]}, {"one": "first", "two": "second"})
        self.assertEqual([message["role"] for message in written], ["system", "user", "assistant", "tool", "tool", "user"])

    def test_a_finished_call_without_arguments_goes_on_to_its_tool_with_none(self):
        call = {"index": 0, "function": {"name": "opening_hours", "arguments": ""}}
        whole = {"choices": [{"message": {"tool_calls": [call]}, "finish_reason": "tool_calls"}]}
        events = [json.dumps({"choices": [{"delta": {"tool_calls": [call]}, "finish_reason": "tool_calls"}]}), "[DONE]"]
        for answered in (engine_wire.whole_answer(whole, "m"), [*engine_wire.streamed_answer(events, "m", [NEEDING])][-1]):
            self.assertEqual(answered["message"]["tool_calls"], [{"function": {"name": "opening_hours", "arguments": {}}}])

    def test_a_call_without_a_result_gets_a_placeholder(self):
        written = engine_wire.chat_messages([user("go"), {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "one"}}]}])
        self.assertEqual((written[-1]["role"], written[-1]["tool_call_id"]), ("tool", written[-2]["tool_calls"][0]["id"]))

    def test_a_picture_goes_along_with_its_type(self):
        content = engine_wire.chat_messages([user("what is this", images=[PNG])])[0]["content"]
        self.assertEqual(content[1]["image_url"]["url"], f"data:image/png;base64,{PNG}")

    def test_limits_and_formats_are_translated(self):
        schema = {"type": "object"}
        asked = engine_wire.chat_request({"model": "m", "messages": [], "format": schema, "think": False,
                                          "options": {"num_predict": 50, "temperature": 0.2, "num_ctx": 9000, "top_k": 20}}, False, True)
        self.assertEqual((asked["max_tokens"], asked["temperature"], asked["top_k"]), (50, 0.2, 20))
        self.assertEqual(asked["response_format"]["json_schema"]["schema"], schema)
        self.assertEqual(asked["chat_template_kwargs"], {"enable_thinking": False})
        self.assertNotIn("num_ctx", asked)

    def test_no_limit_is_sent_when_none_was_asked_for(self):
        self.assertNotIn("max_tokens", engine_wire.chat_request({"messages": [], "options": {"num_predict": -1}}, False, False))


class Addresses(unittest.TestCase):
    def test_only_this_machine_and_the_home_network_count_as_home(self):
        self.assertTrue(home_engine.is_at_home("http://127.0.0.1:8080/v1"))
        self.assertFalse(home_engine.is_at_home("https://api.example.com/v1"))
        self.assertFalse(home_engine.is_at_home("http://engine:8080"))
        with mock.patch.dict(os.environ, {home_engine.NAMES_SETTING: "engine, other"}):
            self.assertTrue(home_engine.is_at_home("http://engine:8080"))

    def test_an_unclear_address_is_refused(self):
        for address in ("", "ftp://127.0.0.1", "http://", "http://me:pw@127.0.0.1", "http://127.0.0.1/?a=b", "http://127.0.0.1/ x", None):
            with self.subTest(address), self.assertRaises(home_engine.NotUsable):
                home_engine.cleaned_address(address)

    def test_a_pasted_route_is_cut_back_to_the_address(self):
        self.assertEqual(home_engine.cleaned_address(" http://127.0.0.1:8080/v1/chat/completions/ "), "http://127.0.0.1:8080/v1")

    def test_an_engine_on_the_internet_is_never_saved_as_a_home_engine(self):
        with self.assertRaises(home_engine.NotUsable):
            home_engine.save(home_engine.Engine("https://api.example.com/v1"))


class BridgeCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "secrets" / "home-engine.json"
        settings = mock.patch.dict(os.environ, {home_engine.FILE_SETTING: str(self.file)})
        settings.start()
        self.addCleanup(settings.stop)
        home_engine._refuse_extras.clear()
        self.bridge = engine_bridge.Bridge(0, BRIDGE_KEY)
        threading.Thread(target=self.bridge.serve_forever, daemon=True).start()
        self.addCleanup(self.bridge.server_close)
        self.addCleanup(self.bridge.shutdown)

    def engine(self, made, style=home_engine.CHAT, **noted):
        self.addCleanup(made.close)
        address = made.root if style == home_engine.NATIVE else made.address
        home_engine.save(home_engine.Engine(address, style, getattr(made, "key", ""), {MODEL: noted}))
        return made

    def ask(self, path: str, body: dict | None = None, key: str = BRIDGE_KEY) -> bytes:
        request = urllib.request.Request(f"http://127.0.0.1:{self.bridge.server_address[1]}{path}", data=json.dumps(body).encode() if body else None,
                                         headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=30) as answer:
            return answer.read()

    def lines(self, body: dict) -> list[dict]:
        return [json.loads(line) for line in self.ask("/api/chat", body).splitlines()]

    def refusal(self, path: str, body: dict | None = None, key: str = BRIDGE_KEY) -> tuple[int, str]:
        with self.assertRaises(urllib.error.HTTPError) as refused:
            self.ask(path, body, key)
        with refused.exception as error:
            return error.code, json.loads(error.read())["error"]


class Translated(BridgeCase):
    def test_a_reply_streams_in_the_form_the_brain_reads(self):
        engine = self.engine(chat_engine.ChatEngine(key=chat_engine.KEY))
        lines = self.lines({"model": MODEL, "messages": [user("sky?")], "stream": True})
        self.assertEqual("".join(line["message"]["content"] for line in lines), SAID)
        self.assertEqual([line["message"]["thinking"] for line in lines if line["message"].get("thinking")], ["Skies."])
        self.assertEqual((lines[-1]["done"], lines[-1]["done_reason"], lines[-1]["eval_count"]), (True, "stop", 4))
        self.assertTrue(engine.asked[0]["stream"])

    def test_a_tool_call_comes_back_with_its_arguments_as_an_object(self):
        self.engine(chat_engine.ChatEngine())
        for streams in (True, False):
            with self.subTest(streams=streams):
                last = self.lines({"model": MODEL, "messages": [user("open?")], "tools": [TOOL], "stream": streams})[-1]
                self.assertEqual(last["message"]["tool_calls"], [{"function": {"name": "opening_hours", "arguments": {"library": "Quillmere"}}}])

    def test_a_call_without_what_its_tool_needs_comes_back_with_none_and_does_not_end_the_answer(self):
        self.engine(chat_engine.ChatEngine(key=chat_engine.KEY))
        call = {"index": 0, "id": "a", "function": {"name": "opening_hours", "arguments": ""}}
        whole = {"choices": [{"message": {"tool_calls": [call]}, "finish_reason": "tool_calls"}]}
        events = [json.dumps({"choices": [{"delta": {"tool_calls": [call]}, "finish_reason": "tool_calls"}]}), "[DONE]"]
        with mock.patch.object(home_engine, "read_json", return_value=whole), mock.patch.object(home_engine, "events_in", return_value=events):
            for streams in (False, True):
                last = self.lines({"model": MODEL, "messages": [user("open?")], "tools": [NEEDING], "stream": streams})[-1]
                self.assertEqual(last["message"]["tool_calls"], [{"function": {"name": "opening_hours", "arguments": {}}}])

    def test_the_tools_of_the_request_tell_a_blank_first_piece_from_a_call(self):
        self.engine(chat_engine.ChatEngine(key=chat_engine.KEY))
        pieces = [{"index": 0, "id": id_, "function": {"name": "opening_hours", "arguments": written}}
                  for id_, written in (("a", ""), ("b", '{"library": "Quillmere"}'))]
        events = [*(json.dumps({"choices": [{"delta": {"tool_calls": [piece]}}]}) for piece in pieces), "[DONE]"]
        real, blank = ({"function": {"name": "opening_hours", "arguments": given}} for given in ({"library": "Quillmere"}, {}))
        for tool, came in ((NEEDING, [real]), (TOOL, [blank, real])):
            with self.subTest(tool=tool), mock.patch.object(home_engine, "events_in", return_value=events):
                last = self.lines({"model": MODEL, "messages": [user("open?")], "tools": [tool], "stream": True})[-1]
                self.assertEqual(last["message"]["tool_calls"], came)

    def test_an_engine_that_refuses_the_extras_is_asked_once_more_without_them(self):
        engine = self.engine(chat_engine.ChatEngine(refuses_extras=True))
        body = {"model": MODEL, "messages": [user("sky?")], "think": False, "stream": False}
        self.assertEqual(self.lines(body)[0]["message"]["content"], SAID)
        self.assertEqual(self.lines(body)[0]["message"]["content"], SAID)
        self.assertEqual(["chat_template_kwargs" in asked for asked in engine.asked], [True, False, False])

    def test_the_engines_own_words_reach_the_brain_when_it_fails(self):
        self.engine(chat_engine.ChatEngine()).broken = "status"
        self.assertEqual(self.refusal("/api/chat", {"model": MODEL, "messages": [user("sky?")]}),
                         (500, "the request exceeds the available context size"))

    def test_a_redirect_is_an_error_and_not_followed(self):
        engine = self.engine(chat_engine.ChatEngine())
        engine.broken = "redirect"
        self.assertEqual(self.refusal("/api/chat", {"model": MODEL, "messages": [user("sky?")]})[0], 502)
        self.assertEqual(len(engine.heard), 1)

    def test_a_key_in_the_engines_words_does_not_reach_the_brain(self):
        self.engine(chat_engine.ChatEngine())
        words = EngineError(500, "refused: Authorization: Bearer made-up-key-2468")
        with mock.patch.object(home_engine, "listed", side_effect=words):
            told = self.refusal("/api/tags")[1]
        self.assertIn("refused:", told)
        self.assertNotIn("made-up-key-2468", told)

    def test_an_answer_that_never_ends_is_cut_short(self):
        self.engine(chat_engine.ChatEngine()).said = "blue " * 1000
        body = {"model": MODEL, "messages": [user("sky?")]}
        with mock.patch.object(home_engine, "MOST_ANSWER_BYTES", 2000):
            self.assertEqual(self.refusal("/api/chat", {**body, "stream": False}), (502, "the engine's answer can't be read (BadReply)"))
        with mock.patch.object(home_engine, "MOST_LINE_BYTES", 2000):
            lines = self.lines({**body, "stream": True})
        self.assertEqual(lines[-1], {"error": "the engine's answer broke off (BadReply)"})
        self.assertLess(sum(len(line.get("message", {}).get("content", "")) for line in lines), 100)

    def test_a_stream_that_is_cut_off_is_told_as_an_error(self):
        self.engine(chat_engine.ChatEngine()).broken = "cut"
        lines = self.lines({"model": MODEL, "messages": [user("sky?")], "stream": True})
        self.assertIn("error", lines[-1])
        self.assertFalse(any(line.get("done") for line in lines))

    def test_the_models_are_listed_with_what_the_setup_noted(self):
        self.engine(chat_engine.ChatEngine(window=16384), tools=True, vision=False)
        self.assertEqual([model["name"] for model in json.loads(self.ask("/api/tags"))["models"]], [MODEL])
        shown = json.loads(self.ask("/api/show", {"model": MODEL}))
        self.assertEqual(shown["capabilities"], ["completion", "tools"])
        self.assertEqual((shown["details"]["parameter_size"], shown["model_info"]["general.context_length"]), ("8B", 16384))
        self.assertEqual(self.refusal("/api/show", {"model": "another"})[0], 404)

    def test_meanings_come_back_in_order(self):
        self.engine(chat_engine.ChatEngine())
        self.assertEqual(json.loads(self.ask("/api/embed", {"model": "e", "input": ["a", "b"]}))["embeddings"], [[1.0, 0.0], [0.0, 1.0]])

    def test_what_only_a_native_engine_can_do_is_refused(self):
        engine = self.engine(chat_engine.ChatEngine())
        self.assertEqual(self.refusal("/api/pull", {"model": "x"})[0], 501)
        self.assertEqual(self.refusal("/api/chat", {"model": MODEL, "messages": [], "_debug_render_only": True})[0], 501)
        self.assertEqual(engine.asked, [])


class Door(BridgeCase):
    def test_nobody_gets_in_without_the_key(self):
        engine = self.engine(chat_engine.ChatEngine())
        for key in ("", "another-key", chat_engine.KEY):
            with self.subTest(key):
                self.assertEqual(self.refusal("/api/chat", {"model": MODEL, "messages": [user("hi")]}, key)[0], 401)
        self.assertEqual(engine.heard, [])

    def test_the_bridges_own_key_never_reaches_the_engine(self):
        engine = self.engine(chat_engine.ChatEngine(key=chat_engine.KEY))
        self.ask("/api/chat", {"model": MODEL, "messages": [user("hi")]})
        self.assertEqual({sent for _, _, sent in engine.heard}, {f"Bearer {chat_engine.KEY}"})

    def test_too_much_is_refused_before_it_is_read(self):
        for length in (engine_bridge.MOST_BODY_BYTES + 1, "-1", "many"):
            with self.subTest(length), socket.create_connection(self.bridge.server_address, timeout=10) as line:
                line.sendall(f"POST /api/chat HTTP/1.0\r\nAuthorization: Bearer {BRIDGE_KEY}\r\nContent-Length: {length}\r\n\r\n".encode())
                self.assertIn(b" 413 ", line.makefile("rb").read())

    def test_it_never_starts_without_a_key(self):
        with mock.patch.dict(os.environ, {engine_bridge.PORT_SETTING: "0", engine_bridge.KEY_SETTING: ""}), \
                mock.patch.object(engine_bridge.secret_scrub, "guard_output"), mock.patch.object(engine_bridge, "Bridge") as started, \
                self.assertRaisesRegex(SystemExit, "is not set"):
            engine_bridge.main()
        started.assert_not_called()

    def test_it_only_listens_on_this_machine(self):
        self.assertEqual(self.bridge.server_address[0], "127.0.0.1")

    def test_without_an_engine_there_are_no_models_and_no_replies(self):
        self.assertEqual(json.loads(self.ask("/api/tags")), {"models": []})
        self.assertEqual(self.refusal("/api/chat", {"model": MODEL, "messages": []}), (503, engine_bridge.NOT_SET_UP))

    def test_an_engine_that_is_down_is_named_as_down(self):
        made = self.engine(chat_engine.ChatEngine())
        made.close()
        self.assertEqual(self.refusal("/api/chat", {"model": MODEL, "messages": [user("hi")]})[0], 503)

    def test_a_changed_file_can_not_send_the_chats_to_the_internet(self):
        self.file.parent.mkdir()
        self.file.write_text(json.dumps({"address": "https://api.example.com/v1", "style": "chat"}))
        self.assertEqual(self.refusal("/api/chat", {"model": MODEL, "messages": [user("hi")]}), (503, home_engine.NOT_AT_HOME))


class PassedOn(BridgeCase):
    def test_a_native_engine_is_found_and_answers_as_it_is(self):
        native = chat_engine.NativeEngine()
        self.addCleanup(native.close)
        engine = home_engine.with_its_style(f"{native.root}/v1", "")
        self.assertEqual((engine.style, engine.address), (home_engine.NATIVE, native.root))
        home_engine.save(engine)
        self.assertEqual("".join(line["message"]["content"] for line in self.lines({"model": "quill:8b", "messages": [user("sky?")]})), "It is blue.")
        self.assertEqual(self.refusal("/admin")[0], 404)
        self.assertEqual(self.refusal("/api/../admin")[0], 404)
        self.assertEqual(self.refusal("/api/%2e%2e/admin")[0], 404)
        self.assertEqual([path for path in native.heard if "admin" in path], [])

    def test_a_question_of_the_engine_arrives_whole_and_other_errors_stay_short(self):
        made = self.engine(extras_engine.ExtrasEngine(), home_engine.NATIVE)
        body = {"action": "install", "id": extras_engine.QUICK}
        question_of_the_engine = {"error": extras_engine.SAY_YES, "size_bytes": 1_250_000_000, "licence": "Apache-2.0"}
        made.raw = (428, question_of_the_engine)
        with self.assertRaises(urllib.error.HTTPError) as asked:
            self.ask(extras_engine.PATH, body)
        with asked.exception as question:
            self.assertEqual((question.code, json.loads(question.read())), (428, question_of_the_engine))
        made.raw = None
        self.ask(extras_engine.PATH, {**body, "agreed": True})
        self.assertEqual(made.installs, 1)
        self.assertEqual(self.refusal(extras_engine.PATH, {**body, "id": extras_engine.BIG}), (409, extras_engine.TOO_LITTLE))

    def test_another_engine_is_asked_in_the_common_style(self):
        made = chat_engine.ChatEngine()
        self.addCleanup(made.close)
        for given in (made.root, made.address):
            with self.subTest(given):
                engine = home_engine.with_its_style(given, "")
                self.assertEqual((engine.style, engine.address), (home_engine.CHAT, made.address))


if __name__ == "__main__":
    unittest.main()
