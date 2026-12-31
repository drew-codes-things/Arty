import http.client
import json
import logging
import sys
import threading
import time
import unittest
import unittest.mock
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from online_fakes import (CHAT, KEY, MESSAGES, MODEL, NAME, PROMPT_TOKENS, PROVIDER, STYLES, WRITTEN_TOKENS, OnlineCase,  # noqa: E402
                          Script)

import online_budget  # noqa: E402
import online_calls  # noqa: E402
import online_models  # noqa: E402
import online_sharing  # noqa: E402
import online_wire  # noqa: E402
import outbound_hosts  # noqa: E402
import secret_scrub  # noqa: E402
import turn_trace  # noqa: E402

ZONE = ZoneInfo("Europe/London")
TOOL = {"type": "function", "function": {"name": "weather", "description": "The weather",
                                         "parameters": {"type": "object", "properties": {"place": {"type": "string"}}}}}
WEATHER_CALL = ("weather", {"place": "Oslo", "note": "caf\u00e9"})
HISTORY = [{"role": "system", "content": "Be Arty."}, {"role": "user", "content": "Weather in Oslo?"},
           {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "weather", "arguments": {"place": "Oslo"}}},
                                                                {"function": {"name": "calculate", "arguments": {}}}]},
           {"role": "tool", "content": "4", "tool_name": "calculate"}, {"role": "tool", "content": "Snow", "tool_name": "weather"}]
PRICES = {"input_price": 2.0, "output_price": 10.0}
ACTUAL_COST = (PROMPT_TOKENS * 2 + WRITTEN_TOKENS * 10) / 1_000_000


def body(text="Hello", reply_tokens=50, **more):
    return online_sharing.ClearedBody({"model": NAME, "messages": [{"role": "user", "content": text}],
                                       "options": {"num_predict": reply_tokens}, **more})


def ask(asked=None, on_text=None):
    return online_calls.call(online_models.find(NAME), online_sharing.ClearedBody(asked or body()), ZONE, on_text)


def spent():
    return online_budget.spent_this_month(PROVIDER, ZONE)


def most_cost(asked):
    choice = online_models.find(NAME)
    sent = json.dumps(online_wire.request_for(choice, asked, False), ensure_ascii=False).encode()
    return online_budget.cost(choice, online_budget.most_usage(len(sent), online_wire.reply_tokens(asked))) / online_budget.UNITS_PER_COIN


class Calls(OnlineCase):
    def failure(self, asked=None, on_text=None):
        with self.assertRaises(online_calls.OnlineFailure) as failed:
            ask(asked, on_text)
        return str(failed.exception)

    def test_a_plain_reply_comes_back_in_the_engine_s_shape(self):
        for style in STYLES:
            with self.subTest(style=style):
                self.provider(style, Script("Hi there."))
                raw = ask()
                self.assertEqual(raw["message"], {"role": "assistant", "content": "Hi there.", "tool_calls": []})
                self.assertEqual((raw["prompt_eval_count"], raw["eval_count"], raw["done_reason"]), (PROMPT_TOKENS, WRITTEN_TOKENS, "stop"))

    def test_a_streamed_reply_arrives_in_pieces(self):
        for style in STYLES:
            with self.subTest(style=style):
                self.provider(style, Script("Hello from far away."))
                heard = []
                raw = ask(on_text=heard.append)
                self.assertGreater(len(heard), 1)
                self.assertEqual("".join(heard), "Hello from far away.")
                self.assertEqual(raw["message"]["content"], "Hello from far away.")
                self.assertEqual((raw["prompt_eval_count"], raw["eval_count"]), (PROMPT_TOKENS, WRITTEN_TOKENS))

    def test_tool_calls_are_read_whole_and_streamed(self):
        for style in STYLES:
            for on_text in (None, lambda piece: None):
                with self.subTest(style=style, streamed=on_text is not None):
                    self.provider(style, Script("Looking.", [WEATHER_CALL]))
                    calls = ask(on_text=on_text)["message"]["tool_calls"]
                    self.assertEqual(calls, [{"function": {"name": "weather", "arguments": WEATHER_CALL[1]}}])

    def test_the_chat_style_request(self):
        fake = self.provider(CHAT, headers={"X-Region": "north"})
        ask({**body(), "messages": HISTORY, "tools": [TOOL]})
        seen = fake.seen[0]
        self.assertEqual(seen["path"], "/v1/chat/completions")
        self.assertEqual((seen["headers"]["Authorization"], seen["headers"]["X-Region"]), (f"Bearer {KEY}", "north"))
        self.assertNotIn(turn_trace.REQUEST_ID_HEADER, seen["headers"])
        sent = seen["body"]
        self.assertEqual((sent["model"], sent["max_tokens"], sent["tools"]), (MODEL, 50, [TOOL]))
        self.assertEqual([message["role"] for message in sent["messages"]], ["system", "user", "assistant", "tool", "tool"])
        first, second = (call["id"] for call in sent["messages"][2]["tool_calls"])
        self.assertEqual([(m["tool_call_id"], m["content"]) for m in sent["messages"][3:]], [(second, "4"), (first, "Snow")])

    def test_the_messages_style_request(self):
        fake = self.provider(MESSAGES)
        ask({**body(), "messages": HISTORY, "tools": [TOOL]})
        seen = fake.seen[0]
        self.assertEqual(seen["path"], "/v1/messages")
        self.assertEqual(seen["headers"]["x-api-key"], KEY)
        self.assertNotIn("Authorization", seen["headers"])
        sent = seen["body"]
        self.assertEqual((sent["system"], sent["max_tokens"]), ("Be Arty.", 50))
        self.assertEqual(sent["tools"][0]["input_schema"], TOOL["function"]["parameters"])
        self.assertEqual([message["role"] for message in sent["messages"]], ["user", "assistant", "user"])
        used, results = sent["messages"][1]["content"], sent["messages"][2]["content"]
        self.assertEqual([block["type"] for block in used + results], ["tool_use", "tool_use", "tool_result", "tool_result"])
        self.assertEqual([block["tool_use_id"] for block in results], [used[1]["id"], used[0]["id"]])

    def test_a_call_with_no_result_still_gets_one(self):
        fake = self.provider(MESSAGES)
        ask({**body(), "messages": [*HISTORY[:4], {"role": "user", "content": "Well?"}]})
        last = fake.bodies()[0]["messages"][-1]["content"]
        self.assertEqual([block["type"] for block in last], ["tool_result", "tool_result", "text"])

    def test_the_reply_limit_field_can_be_the_newer_name(self):
        fake = self.provider(CHAT, reply_limit_field="max_completion_tokens")
        ask()
        self.assertEqual(fake.bodies()[0]["max_completion_tokens"], 50)
        self.assertNotIn("max_tokens", fake.bodies()[0])

    def test_error_answers_are_named(self):
        expected = {401: online_calls.KEY_REFUSED, 429: online_calls.RATE_LIMITED, 500: online_calls.FAILED,
                    400: online_calls.REFUSED, 504: online_calls.SLOW}
        for style in STYLES:
            for status, reason in expected.items():
                with self.subTest(style=style, status=status):
                    self.provider(style, Script(status=status, body=b'{"error": {"message": "no"}}'))
                    self.assertEqual(self.failure(), reason)

    def test_the_key_is_stripped_from_what_the_other_side_says(self):
        for said in (f'{{"error": "bad key {KEY}"}}'.encode(), b"\xff" + KEY.encode()):
            self.provider(CHAT, Script(status=401, body=said))
            with self.assertLogs("brain.online_calls", logging.WARNING) as logged:
                reason = self.failure()
            self.assertNotIn(KEY, reason + "".join(logged.output))
            self.assertIn(secret_scrub.MASK, "".join(logged.output))

    def test_a_slow_answer_and_a_dead_address(self):
        self.provider(CHAT, Script("late", wait=1.6))
        self.assertEqual(self.failure(), online_calls.SLOW)
        self.provider(CHAT).close()
        self.assertEqual(self.failure(), online_calls.DOWN)

    def test_a_reply_that_drips_is_ended(self):
        self.provider(CHAT, Script("late", wait=0.8))
        with unittest.mock.patch.object(online_calls, "LONGEST_REPLY_SECONDS", 0.2):
            self.assertEqual(self.failure(), online_calls.SLOW)

    def test_a_stream_cut_half_way(self):
        for style, kept in ((CHAT, 1), (MESSAGES, 4)):
            with self.subTest(style=style):
                self.provider(style, Script("Half of this.", cut_after=kept))
                heard = []
                self.assertEqual(self.failure(on_text=heard.append), online_calls.CUT)
                self.assertEqual("".join(heard), "Half o")

    def test_a_stream_that_hangs_after_its_end_is_a_finished_answer(self):
        for style, kept in ((CHAT, 3), (MESSAGES, 7)):
            with self.subTest(style=style):
                self.provider(style, Script("All of this.", cut_after=kept, hang=1.6))
                heard = []
                raw = ask(on_text=heard.append)
                self.assertEqual((raw["message"]["content"], "".join(heard)), ("All of this.", "All of this."))

    def test_the_wait_after_the_end_is_short(self):
        self.provider(CHAT, Script("All of this.", cut_after=3, hang=1.6), timeout_seconds=30)
        started = time.monotonic()
        with unittest.mock.patch.object(online_calls, "LONGEST_WAIT_AFTER_THE_END_SECONDS", 0.2):
            ask(on_text=lambda piece: None)
        self.assertLess(time.monotonic() - started, 1.4)

    def test_unreadable_replies(self):
        for said in (b"{nope", b"[]", b"{}", b'{"choices": []}', b'{"content": 5}', b'{"choices": [{"message": 3}]}'):
            for style in STYLES:
                with self.subTest(said=said, style=style):
                    self.provider(style, Script(body=said))
                    self.assertEqual(self.failure(), online_calls.UNREADABLE)

    def test_unreadable_events_and_reported_errors_in_a_stream(self):
        for said, reason in ((b"data: {nope\n\n", online_calls.UNREADABLE),
                             (b'data: {"type": "error", "error": {"type": "overloaded"}}\n\n', online_calls.FAILED)):
            for style in STYLES:
                with self.subTest(said=said, style=style):
                    self.provider(style, Script(body=said))
                    self.assertEqual(self.failure(on_text=lambda piece: None), reason)

    def streamed_calls(self, *pieces, finish="tool_calls"):
        events = [{"choices": [{"delta": {"tool_calls": [piece]}}]} for piece in pieces] + [{"choices": [{"delta": {}, "finish_reason": finish}]}]
        lines = [json.dumps(event) for event in events] + [online_wire.STREAM_END]
        self.provider(CHAT, Script(body="".join(f"data: {line}\n\n" for line in lines).encode()))
        return [call["function"]["arguments"]["place"] for call in ask(on_text=lambda text: None)["message"]["tool_calls"]]

    def test_streamed_calls_are_told_apart_the_way_each_server_sends_them(self):
        def piece(arguments, name="weather", **more):
            return {**more, "function": {"name": name, "arguments": arguments}}
        oslo, rome = '{"place": "Oslo"}', '{"place": "Rome"}'
        for way, pieces, places in (
                ("no index", (piece(oslo[:9], id="a"), piece(oslo[9:], ""), piece(rome[:9], id="b"), piece(rome[9:], "")), ["Oslo", "Rome"]),
                ("null index", (piece(oslo, id="a", index=None), piece(rome, id="b", index=None)), ["Oslo", "Rome"]),
                ("one index", (piece(oslo, id="a", index=0), piece(rome, id="b", index=0)), ["Oslo", "Rome"]),
                ("mixed", (piece(oslo[:9], id="a", index=0), piece(rome[:9], id="b", index=1), piece(oslo[9:], "", index=0),
                           piece(rome[9:], "", index=1)), ["Oslo", "Rome"]),
                ("an empty object first", (piece("{}", id="a", index=0), piece(oslo[:9], "", index=0), piece(oslo[9:], "", index=0)), ["Oslo"]),
                ("a new id on every piece", (piece("", id="a", index=0), piece(oslo[:9], "", id="b", index=0), piece(oslo[9:], "", id="c", index=0)),
                 ["Oslo"]),
                ("sent twice", (piece(oslo, id="a", index=0), piece(oslo, id="a", index=0)), ["Oslo"])):
            with self.subTest(way=way):
                self.assertEqual(self.streamed_calls(*pieces), places)

    def without_arguments(self, style, streams, written, reason, needed=()):
        parameters = {"type": "object", "properties": {"place": {"type": "string"}}, "required": list(needed)}
        asked = {**body(), "tools": [{"type": "function", "function": {"name": "weather", "description": "", "parameters": parameters}}]}
        call = {"index": 0, "id": "a", "function": {"name": "weather", "arguments": written}}
        block = {"type": "tool_use", "id": "a", "name": "weather", "input": {}}
        if style == CHAT:
            whole = {"choices": [{"message": {"tool_calls": [call]}, "finish_reason": reason}]}
            events = [{"choices": [{"delta": {"tool_calls": [call]}}]}, {"choices": [{"delta": {}, "finish_reason": reason}]}]
        else:
            whole = {"content": [block], "stop_reason": reason}
            events = [{"type": "content_block_start", "index": 0, "content_block": block}, {"type": "message_delta", "delta": {"stop_reason": reason}},
                      {"type": "message_stop"}]
        lines = [json.dumps(event) for event in events] + ([online_wire.STREAM_END] if style == CHAT else [])
        said = "".join(f"data: {line}\n\n" for line in lines) if streams else json.dumps(whole)
        self.provider(style, Script(body=said.encode()))
        return ask(asked, (lambda text: None) if streams else None)["message"]["tool_calls"]

    def test_a_finished_call_without_arguments_goes_on_to_its_tool_with_none(self):
        for style, streams, written, reason in (*((CHAT, streams, written, reason) for streams in (True, False) for written in ("", None, "  \n", "null", [])
                                                  for reason in ("tool_calls", "stop", None)), (MESSAGES, True, "", "tool_use"), (MESSAGES, False, "", "tool_use")):
            for needed in ([], ["place"]):
                with self.subTest(style=style, streams=streams, written=written, reason=reason, needed=needed):
                    self.assertEqual(self.without_arguments(style, streams, written, reason, needed),
                                     [{"function": {"name": "weather", "arguments": {}}}])

    def test_a_call_whose_arguments_may_be_lost_is_unreadable(self):
        for style, streams, written, reason, needed in (
                *((CHAT, streams, "", reason, ["place"]) for streams in (True, False) for reason in ("length", "content_filter")),
                *((CHAT, streams, written, reason, []) for streams in (True, False) for written in ("", "  ", "null") for reason in ("length", "content_filter")),
                *((MESSAGES, streams, "", reason, needed) for streams in (True, False) for reason in ("max_tokens", "refusal") for needed in ([], ["place"]))):
            with self.subTest(style=style, streams=streams, written=written, reason=reason, needed=needed):
                with self.assertRaises(online_calls.OnlineFailure) as failed:
                    self.without_arguments(style, streams, written, reason, needed)
                self.assertEqual(str(failed.exception), online_calls.UNREADABLE)

    def test_an_object_written_out_empty_is_taken_as_it_is(self):
        for streams, written in ((True, "{}"), (False, "{}"), (True, {}), (False, {})):
            with self.subTest(streams=streams, written=written):
                self.assertEqual(self.without_arguments(CHAT, streams, written, "tool_calls", ["place"]),
                                 [{"function": {"name": "weather", "arguments": {}}}])

    def test_a_call_cut_before_its_arguments_is_unreadable_and_not_one_without_any(self):
        started = {"index": 0, "id": "a", "function": {"name": "weather", "arguments": ""}}
        whole = {"choices": [{"message": {"tool_calls": [started]}, "finish_reason": "length"}]}
        self.provider(CHAT, Script(body=json.dumps(whole).encode()))
        self.assertEqual(self.failure(), online_calls.UNREADABLE)
        with self.assertRaises(online_calls.OnlineFailure):
            self.streamed_calls(started, finish="length")
        block = {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "a", "name": "weather", "input": {}}}
        events = [block, {"type": "message_delta", "delta": {"stop_reason": "max_tokens"}}, {"type": "message_stop"}]
        self.provider(MESSAGES, Script(body="".join(f"data: {json.dumps(event)}\n\n" for event in events).encode()))
        self.assertEqual(self.failure(on_text=lambda text: None), online_calls.UNREADABLE)

    def test_broken_tool_arguments_are_unreadable(self):
        broken = {"choices": [{"message": {"tool_calls": [{"function": {"name": "weather", "arguments": '{"place": "Os'}}]},
                               "finish_reason": "length"}]}
        self.provider(CHAT, Script(body=json.dumps(broken).encode()))
        self.assertEqual(self.failure(), online_calls.UNREADABLE)

    def test_a_redirect_never_carries_the_key_on(self):
        elsewhere = self.provider(CHAT)
        self.provider(CHAT, Script(status=307, body=b"", headers={"Location": f"{elsewhere.address}/chat/completions"}))
        self.assertEqual(self.failure(), online_calls.REDIRECTED)
        self.assertEqual(elsewhere.seen, [])

    def test_stopping_the_turn_hangs_up(self):
        self.provider(CHAT, Script("late", wait=0.9))
        trace = turn_trace.TurnTrace()
        threading.Timer(0.2, trace.cancel).start()
        with turn_trace.tracing(trace), self.assertRaises(turn_trace.StoppedByTheUser):
            ask()

    def test_an_https_address_is_called_over_tls(self):
        choice = online_models.Choice("n", "m", "l", "p", "https://api.example.com/v1", CHAT, KEY)
        line = online_calls.Line(choice)
        self.assertIsInstance(line.connection, http.client.HTTPSConnection)
        self.assertTrue(line.connection._context.check_hostname)

    def test_the_outbound_watch_knows_the_address(self):
        fake = self.provider(CHAT)
        self.assertIn(fake.address, outbound_hosts.service_addresses({}))


class Budget(OnlineCase):
    def test_a_turn_stopped_before_anything_was_sent_costs_nothing(self):
        fake, trace, before = self.provider(CHAT, monthly_cap=5, **PRICES), turn_trace.TurnTrace(), spent()
        trace.cancel()
        with turn_trace.tracing(trace), self.assertRaises(turn_trace.StoppedByTheUser):
            ask()
        self.assertEqual((fake.seen, spent()), ([], before))

    def test_spending_is_corrected_from_the_reported_usage(self):
        for style in STYLES:
            for on_text in (None, lambda piece: None):
                with self.subTest(style=style, streamed=on_text is not None):
                    before = spent()
                    self.provider(style, Script("Hi."), monthly_cap=5, **PRICES)
                    ask(on_text=on_text)
                    self.assertAlmostEqual(spent() - before, ACTUAL_COST, places=6)

    def ask_with_usage(self, prompt, written, text="Hi there, this is a longer answer than one token."):
        reply = {"choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                 "usage": {"prompt_tokens": prompt, "completion_tokens": written}}
        self.provider(CHAT, Script(body=json.dumps(reply).encode()), monthly_cap=5, **PRICES)
        before = spent()
        self.assertEqual(ask()["message"]["content"], text)
        return spent() - before

    def test_an_impossible_usage_keeps_the_estimate_and_the_reply(self):
        for prompt, written in ((10 ** 18, 10 ** 18), (10 ** 14, 5), (5, 10 ** 14), (10 ** 400, 1)):
            with self.subTest(prompt=len(str(prompt)), written=len(str(written))):
                self.assertAlmostEqual(self.ask_with_usage(prompt, written), most_cost(body()), places=6)

    def test_too_small_a_usage_is_raised_to_what_the_texts_come_to(self):
        for prompt, written in ((0, 1), (1, 0), (1, 1)):
            with self.subTest(prompt=prompt, written=written):
                cost = self.ask_with_usage(prompt, written)
                self.assertGreater(cost, (20 * 2 + 10 * 10) / 1_000_000)
                self.assertLess(cost, most_cost(body()))

    def test_the_estimate_is_reserved_while_the_call_runs(self):
        fake = self.provider(CHAT, Script("Hi."), monthly_cap=5, **PRICES)
        seen, reply = [], fake.reply
        fake.reply = lambda *arguments: (seen.append(spent()), reply(*arguments))
        ask()
        self.assertAlmostEqual(seen[0], most_cost(body()), places=6)
        self.assertGreater(seen[0], ACTUAL_COST)

    def test_a_call_that_could_pass_the_cap_is_never_sent(self):
        fake = self.provider(CHAT, monthly_cap=0.001, **PRICES)
        with self.assertRaises(online_calls.OnlineFailure) as failed:
            ask()
        self.assertEqual(str(failed.exception), online_calls.OVER_BUDGET)
        self.assertEqual((fake.seen, spent()), ([], 0.0))

    def test_a_cap_without_prices_refuses_the_call(self):
        for prices in ({}, {"input_price": 1.0}):
            fake = self.provider(CHAT, monthly_cap=5, **prices)
            with self.assertRaises(online_calls.OnlineFailure) as failed:
                ask()
            self.assertEqual(str(failed.exception), online_calls.NO_PRICES)
            self.assertEqual(fake.seen, [])

    def test_two_calls_racing_for_the_last_of_the_budget(self):
        self.provider(CHAT, monthly_cap=5, **PRICES)
        fake = self.provider(CHAT, Script("a", wait=0.4), Script("b", wait=0.4), monthly_cap=most_cost(body()) * 1.5, **PRICES)
        outcomes, together = [], threading.Barrier(2)

        def run():
            together.wait()
            try:
                ask()
                outcomes.append("answered")
            except online_calls.OnlineFailure as failure:
                outcomes.append(str(failure))
        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(outcomes), ["answered", online_calls.OVER_BUDGET])
        self.assertEqual(len(fake.seen), 1)

    def test_a_refused_call_costs_nothing_and_an_unclear_one_keeps_its_estimate(self):
        self.provider(CHAT, Script(status=429, body=b"{}"), Script("late", wait=1.4), monthly_cap=5, **PRICES)
        with self.assertRaises(online_calls.OnlineFailure):
            ask()
        self.assertEqual(spent(), 0.0)
        with self.assertRaises(online_calls.OnlineFailure):
            ask()
        self.assertAlmostEqual(spent(), most_cost(body()), places=6)

    def test_a_gateway_error_keeps_its_estimate_as_the_call_may_be_billed(self):
        for status, keeps in ((500, False), (502, True), (504, True), (408, True)):
            with self.subTest(status=status):
                self.provider(CHAT, Script(status=status, body=b"{}"), monthly_cap=5, **PRICES)
                before = spent()
                with self.assertRaises(online_calls.OnlineFailure):
                    ask()
                self.assertEqual(spent() > before, keeps)

    def test_the_month_turns_over_in_the_owner_s_time_zone(self):
        self.provider(CHAT, monthly_cap=5, **PRICES)
        summer_end = datetime(2027, 6, 30, 23, 30, tzinfo=timezone.utc)
        with unittest.mock.patch.object(online_budget, "utc_now", return_value=summer_end):
            self.assertEqual(online_budget.month_of(ZONE), "2027-07")
            self.assertEqual(online_budget.month_of(timezone.utc), "2027-06")
            online_calls.call(online_models.find(NAME), body(), timezone.utc)
            self.assertGreater(online_budget.spent_this_month(PROVIDER, timezone.utc), 0)
            self.assertEqual(online_budget.spent_this_month(PROVIDER, ZONE), 0.0)

    def test_a_call_over_the_month_s_end_is_corrected_in_its_own_month(self):
        self.provider(CHAT, monthly_cap=5, **PRICES)
        choice = online_models.find(NAME)
        june, july = datetime(2027, 6, 15, tzinfo=timezone.utc), datetime(2027, 7, 15, tzinfo=timezone.utc)
        with unittest.mock.patch.object(online_budget, "utc_now", return_value=june):
            held = online_budget.reserve(choice, online_budget.Usage(1000, 1000), ZONE)
        with unittest.mock.patch.object(online_budget, "utc_now", return_value=july):
            online_budget.settle(held, 0)
            self.assertEqual(spent(), 0.0)
        with unittest.mock.patch.object(online_budget, "utc_now", return_value=june):
            self.assertEqual(spent(), 0.0)

    def test_spending_survives_a_restart_and_a_provider_added_again(self):
        self.provider(CHAT, monthly_cap=5, **PRICES)
        ask()
        before = spent()
        online_models.delete_provider(PROVIDER)
        self.provider(CHAT, monthly_cap=before, **PRICES)
        script = ("import online_budget, zoneinfo; "
                  f"print(online_budget.spent_this_month({PROVIDER!r}, zoneinfo.ZoneInfo('Europe/London')))")
        self.assertEqual(float(self.in_a_new_process(script)), before)
        with self.assertRaises(online_calls.OnlineFailure):
            ask()

    def in_a_new_process(self, script):
        import os
        import subprocess

        import store
        return subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1], check=True,
                              capture_output=True, text=True, env={**os.environ, "BRAIN_DB": store.DB_FILE}).stdout

    def test_a_cap_that_can_t_be_checked_refuses_the_call(self):
        fake = self.provider(CHAT, monthly_cap=5, **PRICES)
        with unittest.mock.patch.object(online_budget.store, "connect", side_effect=OSError("disk")), \
                self.assertRaises(online_calls.OnlineFailure) as failed:
            ask()
        self.assertEqual((str(failed.exception), fake.seen), (online_calls.SPENDING_UNKNOWN, []))


if __name__ == "__main__":
    unittest.main()
