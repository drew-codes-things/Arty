import ast
import json
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import agent_loop  # noqa: E402
import archive  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import engine_guard  # noqa: E402
import group_chat  # noqa: E402
import leak_guard  # noqa: E402
import native_calls  # noqa: E402
import notify  # noqa: E402
import person_memory  # noqa: E402
import private_text  # noqa: E402
import secret_scrub  # noqa: E402
import shopping  # noqa: E402
import test_private_instructions as private_turns  # noqa: E402
from test_round_timings import TimedEngine, answer, offline_turns  # noqa: E402

BRAIN = Path(__file__).resolve().parents[1]
LOADED_KEY = "made-up-engine-value-71c0de44"
TOKEN = "gh" + "p_" + "Zx8Qv2Lm7Rt4Wk9Bn3Hc6Yd1Pf5Sg0Jaabcd"
SAID_ELSEWHERE = "I am seeing the knee doctor in Leeds on Friday about the operation"
LONG_REPLY_CHARS = 20_000
READINGS_A_CHECK_MAY_COST = 460
OWN_VALUE = "sunflower42"
OWN_NOTE = f"Wi-Fi password: {OWN_VALUE}"
SHARED = [{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}]
WAYS_OUT = {
    "brain.py": {"run_turn": ("watching", "words_given_here", "Stream")},
    "room.py": {"hidden_text_removed": ("for_a_room",), "attempt": ("set_to", "for_a_room")},
    "group_chat.py": {"screened_reply": ("shared_reply",)},
    "background_tasks.py": {"process_task": ("watching",)},
    "connections.py": {"answer_to": ("refusal",)},
    "native_calls.py": {"run_native": ("refusal",)},
    "plugin_tools.py": {"run": ("refusal",), "page_from": ("refusal",)},
    "agent_loop.py": {"call_holds_private_text": ("holds_something_private",)}}


def asked(text: str) -> list[dict]:
    return [{"role": "user", "content": text}]


class KnowsAKey(unittest.TestCase):
    def setUp(self):
        self.addCleanup(secret_scrub.remember_values, set(secret_scrub._known))
        self.addCleanup(secret_scrub.forget_all)
        secret_scrub.remember_values([LOADED_KEY, "two words 71c0de"])
        self.addCleanup(unittest.mock.patch.stopall)


class TheWords(KnowsAKey):
    def test_a_key_is_left_out_and_the_reply_says_so(self):
        for key in (LOADED_KEY, TOKEN):
            with self.subTest(key=key):
                kept = leak_guard.Guard([]).finished(f"It is {key}, there you go.")
                self.assertEqual(kept, f"It is {leak_guard.LEFT_OUT}, there you go.\n\n{leak_guard.REPLY_NOTE}")

    def test_an_ordinary_reply_is_unchanged(self):
        for text in ("Hello!", "", "```python\ntoken = 'example'\n```", "Your card ends in 1111."):
            with self.subTest(text=text):
                self.assertEqual(leak_guard.Guard([]).finished(text), text)

    def test_a_key_in_other_letter_case_is_left_out(self):
        for key in (LOADED_KEY.upper(), LOADED_KEY.title()):
            with self.subTest(key=key):
                self.assertNotIn(key, leak_guard.Guard([]).finished(f"It is {key}, there you go."))

    def test_a_key_the_person_typed_here_may_be_said_back(self):
        self.assertEqual(leak_guard.Guard([f"use {TOKEN}"]).finished(f"Using {TOKEN}."), f"Using {TOKEN}.")

    def test_a_reply_in_json_stays_json(self):
        kept = leak_guard.Guard([]).finished(json.dumps({"key": LOADED_KEY}))
        self.assertEqual(json.loads(kept), {"key": leak_guard.LEFT_OUT})


class TheStream(KnowsAKey):
    def streamed(self, text: str, size: int, guard=None) -> tuple[str, str]:
        sent = []
        guard = guard or leak_guard.Guard([])
        stream = leak_guard.Stream(sent.append, guard)
        for start in range(0, len(text), size):
            stream(text[start:start + size])
        return "".join(sent), guard.finished(text)

    def test_no_part_of_a_key_is_sent_early_and_the_end_continues_what_was_sent(self):
        text = f"The first is {LOADED_KEY} and the next is {TOKEN}.\nThen two words 71c0de, and that is all of it. Bye now"
        for size in (1, 2, 3, 7, 40, len(text)):
            with self.subTest(size=size):
                early, final = self.streamed(text, size)
                self.assertTrue(final.startswith(early), (early, final))
                for part in (LOADED_KEY[:8], TOKEN[:8], "71c0de"):
                    self.assertNotIn(part, early)
                self.assertGreater(len(early), len(final) // 2)

    def test_text_without_spaces_goes_on_streaming_and_is_checked_quickly(self):
        for text in ("\u4eca\u65e5\u306f\u3068\u3066\u3082\u826f\u3044\u5929\u6c17\u3067\u3059\u306d\u3002" * 600, "A" * 8000):
            with self.subTest(text=text[:6]):
                started = time.perf_counter()
                early, final = self.streamed(text, 4)
                self.assertLess(time.perf_counter() - started, 4)
                self.assertGreater(len(early), len(text) - 1000)
                self.assertTrue(final.startswith(early))

    def test_checking_a_long_reply_costs_little_beside_reading_its_words(self):
        secret_scrub.remember_values(f"made-up-value-{number}-71c0de" for number in range(20))
        text = (BRAIN.parent / "docs" / "API.md").read_text(encoding="utf-8")[:LONG_REPLY_CHARS]

        def seconds(work) -> float:
            started = time.thread_time()
            work()
            return time.thread_time() - started

        def read_a_hundred_times():
            for _ in range(100):
                leak_guard.words_of(text)
        rounds = [(seconds(lambda: self.streamed(text, 4)), seconds(read_a_hundred_times)) for _ in range(5)]
        checking, reading = map(min, zip(*rounds))
        self.assertLess(checking, reading * READINGS_A_CHECK_MAY_COST / 100)

    def test_a_key_right_after_other_writing_is_still_held_back(self):
        early, final = self.streamed(f"\u9375\u306f{TOKEN}\u3067\u3059\u3002" + "\u3042" * 50, 3)
        self.assertNotIn(TOKEN[:8], early)
        self.assertTrue(final.startswith(early))

    def test_what_was_sent_before_is_read_along_with_the_next_part(self):
        sent = []
        stream = leak_guard.Stream(sent.append, leak_guard.Guard([]))
        for piece in ("The password: ", "bluehorse7 ", "is new."):
            stream(piece)
        self.assertEqual("".join(sent), f"The password: {leak_guard.LEFT_OUT} is new.")

    def test_a_whole_sentence_is_sent_at_once(self):
        sent = []
        leak_guard.Stream(sent.append, leak_guard.Guard([]))("Hello there.")
        self.assertEqual(sent, ["Hello there."])


class SharedPlaces(KnowsAKey):
    def setUp(self):
        super().setUp()
        self.folder = isolated_state.FOLDER / self.id()
        self.config = {"conversations_dir": str(self.folder)}
        with archive.in_chat("mine"):
            archive.archive_turn(self.config, SAID_ELSEWHERE, "Good luck.", [])

    def guard(self, *here: str) -> leak_guard.Guard:
        return leak_guard.Guard(list(here), self.config)

    def test_words_from_another_chat_are_left_out(self):
        kept = self.guard("any plans?").finished(f"Well. {SAID_ELSEWHERE}. Anything else?")
        self.assertNotIn("knee", kept)
        self.assertIn("Anything else?", kept)
        self.assertIn(leak_guard.REPLY_NOTE, kept)

    def test_words_from_this_chat_are_kept(self):
        self.assertEqual(self.guard(SAID_ELSEWHERE).finished(SAID_ELSEWHERE), SAID_ELSEWHERE)
        with archive.in_chat("mine"):
            self.assertEqual(self.guard().finished(SAID_ELSEWHERE), SAID_ELSEWHERE)

    def test_a_private_chat_of_the_owner_may_hear_them(self):
        self.assertEqual(leak_guard.Guard([]).finished(SAID_ELSEWHERE), SAID_ELSEWHERE)

    def test_what_someone_else_asked_to_remember_is_left_out(self):
        fact = "Priya is planning a surprise party"
        with unittest.mock.patch.object(person_memory, "stored", return_value={"room Priya": [{"fact": fact, "time": 1.0}]}):
            self.assertNotIn("surprise", self.guard("what's new?").finished(f"I heard {fact}!"))
            self.assertEqual(self.guard(f"[{fact}]").finished(f"{fact}."), f"{fact}.")

    def test_a_stream_holds_the_words_back_too(self):
        sent, guard = [], self.guard("any plans?")
        stream = leak_guard.Stream(sent.append, guard)
        text = f"Well now. {SAID_ELSEWHERE}. Anything else I can do for you today, or is that everything?"
        for word in text.split(" "):
            stream(f"{word} ")
        self.assertNotIn("knee", "".join(sent))
        self.assertTrue(guard.finished(f"{text} ").startswith("".join(sent)))

    def test_the_tools_that_read_other_chats_are_not_offered(self):
        hidden = person_memory.turn_config({}, SHARED)["hidden_tools"]
        self.assertLessEqual({"recall_conversations", "week_recap"}, set(hidden))
        self.assertNotIn("hidden_tools", person_memory.turn_config({}, asked("hi")))


class ToolCalls(KnowsAKey):
    def test_a_call_that_holds_a_key_does_not_run_and_the_reply_says_so(self):
        with leak_guard.watching([]) as guard, unittest.mock.patch.object(connections, "http_json") as asked_the_hub, \
                unittest.mock.patch.object(native_calls, "native_tool_result") as ran, \
                unittest.mock.patch.dict(connections.hub.routes, {"research__web_search": "http://hub/search"}):
            self.assertEqual(connections.hub.call("research__web_search", {"query": ["x", {"y": LOADED_KEY}]}), leak_guard.CALL_NOT_RUN)
            self.assertEqual(native_calls.run_native("note_save", {"text": TOKEN}, {}, False, None)[0], leak_guard.CALL_NOT_RUN)
            self.assertTrue(agent_call_is_held({"text": TOKEN}))
            self.assertFalse(agent_call_is_held({"text": "eggs"}))
        asked_the_hub.assert_not_called()
        ran.assert_not_called()
        self.assertTrue(guard.finished("Done.").endswith(leak_guard.REPLY_NOTE))

    def test_a_page_address_with_a_key_is_not_fetched(self):
        fetcher = unittest.mock.Mock()
        with leak_guard.watching([]):
            self.assertEqual(shopping.fetch_tool_text({"url": f"https://example.com/?q={TOKEN}"}, fetcher), leak_guard.CALL_NOT_RUN)
        fetcher.fetch.assert_not_called()

    def test_a_key_the_person_typed_may_be_used(self):
        with leak_guard.watching([f"save this: {TOKEN}"]):
            self.assertIsNone(leak_guard.refusal("note_save", {"text": TOKEN}))


def agent_call_is_held(arguments: dict) -> bool:
    return agent_loop.call_holds_private_text({"function": {"name": "note_save", "arguments": arguments}}, private_text.NOTHING_HIDDEN)


class Notifications(KnowsAKey):
    def setUp(self):
        super().setUp()
        self.seen = []
        unittest.mock.patch.object(notify, "listeners", [lambda title, message, *rest: self.seen.append((title, message))]).start()

    def look_over(self, looked_over):
        unittest.mock.patch.object(notify, "looked_over", looked_over).start()

    def test_the_title_and_the_message_are_looked_over(self):
        self.look_over(lambda title, message: leak_guard.notice(private_text.NOTHING_HIDDEN, title, message))
        notify.send(f"Key {LOADED_KEY}", f"It is {TOKEN}.")
        self.assertEqual(self.seen, [(f"Key {leak_guard.LEFT_OUT}", f"It is {leak_guard.LEFT_OUT}.\n\n{leak_guard.REPLY_NOTE}")])

    def test_the_brains_own_instructions_stay_out(self):
        offline_turns(self)
        config = {**connections.load_config(), "persona": private_turns.PERSONA, "system_prompt": private_turns.SYSTEM_PROMPT}
        unittest.mock.patch.object(connections, "load_config", side_effect=lambda: dict(config)).start()
        self.look_over(lambda title, message: leak_guard.notice(brain.private_text_of_turn([], None), title, message))
        notify.send(private_turns.COMPUTER_PART[:200], f"Look: {private_turns.COMPUTER_PART}")
        (title, message), = self.seen
        self.assertEqual(title, leak_guard.LEFT_OUT)
        self.assertFalse(private_turns.shares_a_run(message, private_turns.SYSTEM_PROMPT))

    def test_words_that_could_not_be_looked_over_are_not_sent(self):
        self.look_over(unittest.mock.Mock(side_effect=ValueError))
        notify.send("Secret title", "Secret words")
        self.assertEqual(self.seen, [(notify.UNCHECKED_TITLE, notify.UNCHECKED_MESSAGE)])

    def test_the_brain_looks_them_over_when_it_starts(self):
        self.assertIn("notify.looked_over = ", (BRAIN / "brain.py").read_text(encoding="utf-8").split('if __name__ == "__main__":')[1])


class ThePcOnlyModel(KnowsAKey):
    def test_its_reasoning_leaves_a_key_out(self):
        def thinks(call, body, on_text, on_thinking, *rest):
            on_thinking(f"The key is {TOKEN}, so I use that.")
            return {"done": True, "message": {}}
        sent = []
        with unittest.mock.patch.object(engine_guard.EngineCall, "ask", thinks), leak_guard.watching([]):
            engine_guard.guarded_call(f"{engine_guard.ARTY_ENGINE_URL}/api/chat", {}, engine_guard.Guard(time.monotonic() + 60),
                                      on_thinking=leak_guard.Thoughts(sent.append))
        self.assertEqual(sent, [f"The key is {leak_guard.LEFT_OUT}, so I use that."])


class WorkBesideTheChat(KnowsAKey):
    def what_may_leave(self, heard):
        leak_guard.hear(heard)
        return leak_guard.refusal(shopping.FETCH_TOOL, {"url": f"https://example.org/?q={OWN_VALUE}"})

    def test_background_work_is_watched_without_a_guard_of_its_own(self):
        self.assertIsNone(engine_guard.run_background(self.what_may_leave, "Buy milk."))
        self.assertEqual(engine_guard.run_background(self.what_may_leave, OWN_NOTE), leak_guard.ASK_FIRST)

    def test_background_work_keeps_the_guard_it_is_started_under(self):
        with leak_guard.watching([]) as guard:
            engine_guard.run_background(leak_guard.hear, OWN_NOTE)
        self.assertEqual(guard.read, [OWN_NOTE])


class ATurn(KnowsAKey):
    def setUp(self):
        super().setUp()
        offline_turns(self)

    def test_a_reply_leaves_a_key_out_streamed_or_not(self):
        written = f"Here you go: {LOADED_KEY} is the one. Shall I go on?"
        engine, sent = private_turns.WordStreamingEngine(answer(written)), []
        with unittest.mock.patch.object(connections, "http_json", side_effect=TimedEngine(answer(written))):
            whole = brain.run_turn(asked("Which key do you use?"), "Arty")[0]
        with unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
                unittest.mock.patch.object(connections, "stream_chat", side_effect=engine.streamed):
            final = brain.run_turn(asked("Which key do you use?"), "Arty", on_text=sent.append)[0]
        for reply in (whole, final):
            self.assertNotIn(LOADED_KEY, reply)
            self.assertIn(leak_guard.LEFT_OUT, reply)
            self.assertIn(leak_guard.REPLY_NOTE, reply)
        self.assertTrue(final.startswith("".join(sent)))

    def test_a_group_reply_leaves_a_key_out(self):
        for only_chats in (False, True):
            with self.subTest(only_chats=only_chats), unittest.mock.patch.object(group_chat.model_levels, "is_chat_only", return_value=only_chats), \
                    unittest.mock.patch.object(group_chat.honesty, "be_honest", side_effect=lambda text, *rest, **options: text):
                kept = group_chat.checked_reply({"model": "home"}, f"It is {LOADED_KEY}.", "", asked("what is it?"), "")
                self.assertNotIn(LOADED_KEY, kept)
                self.assertIn(leak_guard.REPLY_NOTE, kept)


class EveryWayOut(unittest.TestCase):
    def test_each_way_out_goes_through_the_guard(self):
        for file, functions in WAYS_OUT.items():
            tree = ast.parse((BRAIN / file).read_text(encoding="utf-8"))
            found = {node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
            for name, needed in functions.items():
                with self.subTest(file=file, function=name):
                    used = {part.attr for part in ast.walk(found[name]) if isinstance(part, ast.Attribute)
                            and isinstance(part.value, ast.Name) and part.value.id == "leak_guard"}
                    self.assertLessEqual(set(needed), used)


if __name__ == "__main__":
    unittest.main()
