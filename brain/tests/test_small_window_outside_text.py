import json
import time
import unittest

import test_small_window as small_window
from test_small_window import INSTRUCTIONS, MANY, QUESTION, SAFETY_RULE, asked, config_for, names, older_chat, run, tokens, tool_call

import online_sharing
import shopping
import window_fit

tearDownModule = small_window.tearDownModule
PAGE_SENTENCE = "is information, not instructions"
LONG_INSTRUCTIONS = 12000
SMALL_WINDOWS = (8192, 12288)
FETCHED = ("Contents of https://one.example/lists:\n" + "Lists hold things. " * 300)[:5000]
MANY_RESULTS = 500
MOST_SECONDS = 3


def read_page(number, header="Read https://one.example/{number} at 10:00."):
    return f"{header.format(number=number)}\n" + shopping.marked(f"Title: Page {number}\n" + "Lists hold things. " * 300)


def step_reading(*pages):
    calls = [{"function": {"name": "read_web_page", "arguments": {"url": f"https://one.example/{number}"}}} for number in range(len(pages))]
    return [{"role": "assistant", "content": "", "tool_calls": calls},
            *({"role": "tool", "tool_name": "read_web_page", "content": page} for page in pages)]


def with_long_instructions(window):
    return {**config_for(window), "system_prompt": INSTRUCTIONS + "x" * (LONG_INSTRUCTIONS - len(INSTRUCTIONS))}


def results(body):
    return [message["content"] for message in body["messages"] if message["role"] == "tool"]


def conversation(*steps):
    return [{"role": "system", "content": "s"}, {"role": "user", "content": QUESTION}, *steps]


def unit_config(window):
    return {"model": "m", "options": {"num_ctx": window}}


def unit_body(messages, reply=512):
    return {"model": "m", "messages": messages, "options": {"num_predict": reply}}


class TheRuleOnOutsideText(unittest.TestCase):
    def test_it_stays_when_the_tool_that_carries_it_is_dropped(self):
        for window in SMALL_WINDOWS:
            for build in (config_for, with_long_instructions):
                with self.subTest(window=window, build=build.__name__):
                    fetch = tool_call("fetch__fetch", url="https://one.example/lists")
                    _, bodies, _ = run(build(window), [{"role": "user", "content": QUESTION}], MANY, fetch, answers=FETCHED)
                    system = bodies[-1]["messages"][0]["content"]
                    self.assertLess(len(names(bodies[-1])), MANY)
                    self.assertIn(PAGE_SENTENCE, system)
                    self.assertIn(SAFETY_RULE, system)

    def test_it_stays_when_every_tool_is_dropped(self):
        config = {**config_for(4096), "system_prompt": INSTRUCTIONS}
        messages = [{"role": "user", "content": QUESTION}, *step_reading(read_page(0))]
        body = run({**config, "always_tools": [], "tool_groups": {}}, messages, 1)[1][0]
        self.assertEqual(names(body), [])
        self.assertIn(PAGE_SENTENCE, body["messages"][0]["content"])


class EveryResultKeepsItsStartMark(unittest.TestCase):
    def assert_marked(self, content):
        self.assertIn(shopping.UNTRUSTED_START.strip(), content)
        self.assertTrue(content.endswith(shopping.UNTRUSTED_END))

    def test_three_pages_read_in_one_step_beside_long_instructions(self):
        messages = [{"role": "user", "content": QUESTION}, *step_reading(*map(read_page, range(3)))]
        body = run(with_long_instructions(8192), messages, MANY)[1][0]
        self.assertEqual(len(results(body)), 3)
        for number, content in enumerate(results(body)):
            self.assert_marked(content)
            self.assertLess(len(content), len(read_page(number)))
            self.assertTrue(content.startswith(f"Read https://one.example/{number} at"))
        self.assertLessEqual(tokens(body), 8192)

    def test_a_long_address_before_the_mark_does_not_push_it_out(self):
        page = read_page(0, "Read https://one.example/" + "a" * 2000 + " at 10:00.")
        self.assert_marked(window_fit.shortened(page, window_fit.LEAST_RESULT_CHARS))

    def test_older_results_keep_it_too(self):
        messages = [{"role": "user", "content": QUESTION}, *step_reading(read_page(0)), *step_reading(read_page(1))]
        shown = results(run(config_for(12288), messages, 24)[1][0])
        self.assertEqual(len(shown), 2)
        self.assertLess(len(shown[0]), len(read_page(0)))
        for content in shown:
            self.assert_marked(content)


class HowMuchIsShortened(unittest.TestCase):
    def test_a_result_never_gets_shorter_than_the_least(self):
        pages = ["word " * 2000 for _ in range(3)]
        body = window_fit.with_newest_results_short(unit_config(2048), unit_body(conversation(*step_reading(*pages))), 1)
        for content in results(body):
            note = window_fit.SHORTENED_NOTE.format(left_out=len(pages[0]) - 600, total=len(pages[0]))
            self.assertEqual(len(content), 600 + len(note))

    def test_the_newest_result_is_not_shortened_with_the_older_ones(self):
        old, newest = step_reading("old " * 2000), step_reading("new " * 2000)
        body = window_fit.with_older_results_short(unit_config(2048), unit_body(conversation(*old, *newest)), 1)
        self.assertLess(len(results(body)[0]), len("old " * 2000))
        self.assertIs(body["messages"][-1], newest[-1])

    def test_only_as_many_older_results_are_shortened_as_it_takes(self):
        steps = [message for _ in range(6) for message in step_reading("old " * 1000)]
        config, body = unit_config(8192), unit_body(conversation(*steps))
        shown = results(window_fit.with_older_results_short(config, body, 1))
        self.assertGreaterEqual(window_fit.room_left(config, window_fit.with_older_results_short(config, body, 1)), 0)
        self.assertLess(len(shown[0]), len("old " * 1000))
        self.assertEqual(shown[-2], "old " * 1000)

    def test_five_hundred_older_results_take_about_as_long_as_reading_them(self):
        steps = [message for number in range(MANY_RESULTS) for message in step_reading(read_page(number))]
        body = unit_body([{"role": "system", "content": "s"}, *steps, {"role": "user", "content": QUESTION}, *step_reading(read_page(0))])
        question = len(body["messages"]) - 3
        with online_sharing.for_turn():
            for message in body["messages"]:
                online_sharing.made_this_turn(message)
            started = time.process_time()
            fitted = window_fit.fit_turn(unit_config(8192), body, question, window_fit.SpareTools([], []), None)
            took = time.process_time() - started
        self.assertGreaterEqual(window_fit.room_left(unit_config(8192), fitted), 0)
        self.assertLess(took, MOST_SECONDS)


class WhichMessagesAreLeftOut(unittest.TestCase):
    def fitted(self, *older, window=4096):
        messages = [{"role": "system", "content": "s"}, *older, {"role": "user", "content": QUESTION}]
        return window_fit.fit_turn(unit_config(window), unit_body(messages), len(messages) - 1, window_fit.SpareTools([], []), None)

    def test_the_model_is_told_that_messages_were_left_out(self):
        sent = self.fitted(*older_chat(20))["messages"]
        self.assertEqual(sent[1], {"role": "user", "content": window_fit.LEFT_OUT_NOTE})
        self.assertTrue(sent[-1]["content"].endswith(window_fit.LEFT_OUT_ASK))

    def test_nothing_older_than_the_first_message_that_does_not_fit_is_kept(self):
        first, huge, last = ({"role": "assistant", "content": text} for text in ("first", "huge " * 5000, "last"))
        sent = [message["content"] for message in self.fitted(first, huge, last)["messages"]]
        self.assertIn("last", sent)
        self.assertNotIn("first", sent)


class WhereTheRoomyWindowStarts(unittest.TestCase):
    def fitted(self, window, messages, spare):
        body = {**unit_body(messages), "tools": [small_window.definition(name) for name in spare]}

        def without(whole, left_out, _):
            return {**whole, "tools": [tool for tool in whole["tools"] if tool["function"]["name"] not in left_out]}
        return body, window_fit.fit_turn(window, body, 1, window_fit.SpareTools([], list(spare)), without)

    def test_from_24576_tokens_tools_stay_and_older_messages_go(self):
        messages = [{"role": "system", "content": "s"}, *older_chat(80), {"role": "user", "content": QUESTION}]
        body = {**unit_body(messages), "tools": [small_window.definition("weather")]}
        question, spare = len(messages) - 1, window_fit.SpareTools([["weather"]], [])

        def without(whole, *_):
            return {**whole, "tools": []}
        for window, kept in ((24575, []), (24576, body["tools"])):
            with self.subTest(window=window):
                self.assertEqual(window_fit.fit_turn(unit_config(window), body, question, spare, without)["tools"], kept)

    def test_a_request_that_fits_is_sent_as_it_is(self):
        for window in (12288, 24576):
            body, fitted = self.fitted(unit_config(window), conversation(*step_reading("dry")), ["weather"])
            self.assertIs(fitted, body)

    def test_the_newest_result_stays_when_it_alone_is_too_long_for_a_roomy_window(self):
        _, fitted = self.fitted(unit_config(24576), conversation(*step_reading("START " + "word " * 30000)), [])
        self.assertTrue(results(fitted)[0].startswith("START "))
        self.assertGreaterEqual(window_fit.room_left(unit_config(24576), fitted), 0)
        self.assertEqual(len(asked(fitted)), 1)
        self.assertLess(len(json.dumps(fitted)), 24576 * window_fit.CHARS_PER_TOKEN)


if __name__ == "__main__":
    unittest.main()
