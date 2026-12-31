import contextlib
import http.server
import io
import json
import random
import re
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import prompt_length  # noqa: E402

MODEL = "made-up-model"
FACTS = {"start": {"place": "Velmar", "count": 417}, "middle": {"place": "Dunford", "count": 238}, "end": {"place": "Kerness", "count": 905}}
FACT_LINE = re.compile(r"The (\w+) storehouse holds (\d+) crates\.")
ASKED_PLACE = re.compile(r"does the (\w+) storehouse hold")
QUICK = {"GIVE_UP_SECONDS": 1.0, "FIRST_WORD_SECONDS": 0.4, "BUSY_PAUSE_SECONDS": 0.0}


def right_answer(facts: dict) -> str:
    lines = [f"{number}. The {fact['place']} storehouse holds {fact['count']} crates." for number, fact in enumerate(facts.values(), 1)]
    total = facts["start"]["count"] + facts["end"]["count"]
    return "\n".join([*lines, f"4. Together they hold {total} crates."])


class StandIn:
    def __init__(self, ceiling=9000, forgets_middle_above=None, slow_above=None, cuts_to=None, hangs_above=None, holds_at_most=None,
                 busy_after_chats=None, status=True, layers=(30, 30), loaded=(), cached=0):
        self.ceiling, self.forgets_middle_above, self.slow_above = ceiling, forgets_middle_above, slow_above
        self.cuts_to, self.hangs_above, self.holds_at_most = cuts_to, hangs_above, holds_at_most
        self.busy_after_chats, self.has_status, self.layers = busy_after_chats, status, layers
        self.cached = cached
        self.loaded = {entry["name"]: entry for entry in loaded}
        self.requests, self.chats, self.released = [], [], threading.Event()
        engine = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *arguments):
                pass

            def do_GET(self):
                engine.requests.append((self.path, None))
                if self.path == "/api/tags":
                    self.send({"models": [{"name": MODEL, "size": 5_000_000_000}]})
                elif self.path == "/api/ps":
                    self.send({"models": list(engine.loaded.values())})
                elif self.path == "/api/status" and engine.has_status:
                    running = int(engine.busy())
                    self.send({"queue": {"running": {"chat": running}, "waiting": {"chat": 0}}, "cards": [{"name": "stand-in card"}]})
                elif self.path.startswith("/api/logs"):
                    on_card, total = engine.layers
                    self.send({"lines": [f"load_tensors: offloaded {on_card}/{total} layers to GPU"]})
                else:
                    self.send({"error": "not found"}, 404)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                engine.requests.append((self.path, body))
                if self.path == "/api/show":
                    self.send({"model_info": {"llama.context_length": engine.ceiling}})
                elif self.path == "/tokenize":
                    self.send({"tokens": [0] * (len(body["content"]) // 4)})
                elif self.path == "/api/generate":
                    engine.keep(body)
                    self.send({"done": True})
                else:
                    engine.answer(self, body)

            def send(self, answer: dict, status: int = 200):
                data = json.dumps(answer).encode() + b"\n"
                self.send_response(status)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def busy(self) -> bool:
        return self.busy_after_chats is not None and len(self.chats) >= self.busy_after_chats

    def keep(self, body: dict) -> None:
        if body.get("keep_alive") == 0:
            self.loaded.pop(body["model"], None)
            return
        asked = (body.get("options") or {}).get("num_ctx") or self.ceiling
        held = min(asked, self.holds_at_most or asked)
        self.loaded[body["model"]] = {"name": body["model"], "context_length": held, "context_origin": "request"}

    def answer(self, handler, body: dict) -> None:
        content = body["messages"][0]["content"]
        tokens = len(content) // 4
        self.chats.append(content)
        if self.hangs_above is not None and tokens > self.hangs_above:
            self.released.wait(10)
            return
        if self.slow_above is not None and tokens > self.slow_above:
            time.sleep(QUICK["FIRST_WORD_SECONDS"] * 1.5)
        read = min(tokens, self.cuts_to or tokens)
        said = self.reply(content[-read * 4:], tokens)
        handler.send_response(200)
        handler.end_headers()
        for chunk in ({"message": {"content": said}, "done": False},
                      {"message": {"content": ""}, "done": True, "prompt_eval_count": read, "eval_count": 40,
                       "eval_duration": 2_000_000_000, "prompt_eval_cached_count": self.cached}):
            handler.wfile.write(json.dumps(chunk).encode() + b"\n")

    def reply(self, seen: str, tokens: int) -> str:
        known = dict(FACT_LINE.findall(seen))
        places = ASKED_PLACE.findall(seen)
        if len(places) != 3:
            return "The first one."
        if self.forgets_middle_above is not None and tokens > self.forgets_middle_above:
            known.pop(places[1], None)
        lines = [f"{number}. It holds {known.get(place, 'an unknown number of')} crates." for number, place in enumerate(places, 1)]
        together = int(known.get(places[0], 0)) + int(known.get(places[2], 0))
        return "\n".join([*lines, f"4. Together they hold {together} crates."])

    def loads(self) -> list:
        return [body for path, body in self.requests if path == "/api/generate"]

    def close(self) -> None:
        self.released.set()
        self.server.shutdown()
        self.server.server_close()


class WithAStandIn(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out = self.folder / "results.json"
        for name, value in QUICK.items():
            self.enterContext(unittest.mock.patch.object(prompt_length, name, value))

    def engine(self, **behaviour) -> StandIn:
        self.stand_in = StandIn(**behaviour)
        self.addCleanup(self.stand_in.close)
        self.enterContext(unittest.mock.patch.dict("os.environ", {"ARTY_ENGINE_URL": self.stand_in.url, "ARTY_ENGINE_KEY": ""}))
        return self.stand_in

    def measure(self, *more: str) -> tuple[int, str]:
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), contextlib.redirect_stderr(printed):
            code = prompt_length.main(["run", "--model", MODEL, "--repeats", "3", "--out", str(self.out), *more])
        return code, printed.getvalue()

    def report(self) -> dict:
        return json.loads(self.out.read_text(encoding="utf-8"))

    def result(self) -> dict:
        return prompt_length.result_of(self.report())


class Grading(unittest.TestCase):
    def test_all_four_right(self):
        self.assertEqual(prompt_length.missed_answers(right_answer(FACTS), FACTS), [])

    def test_a_wrong_number_misses_that_fact(self):
        answer = right_answer(FACTS).replace("238", "239")
        self.assertEqual(prompt_length.missed_answers(answer, FACTS), ["middle"])

    def test_naming_two_numbers_is_not_an_answer(self):
        answer = right_answer(FACTS).replace("238 crates", "238 or 239 crates")
        self.assertEqual(prompt_length.missed_answers(answer, FACTS), ["middle"])

    def test_the_sum_may_show_its_two_parts_but_nothing_else(self):
        shown = right_answer(FACTS).replace("4. Together they hold", "4. Together, 417 plus 905, they hold").replace("1322", "1,322")
        self.assertEqual(prompt_length.missed_answers(shown, FACTS), [])
        wrong = right_answer(FACTS).replace("1322 crates", "1322 or 1155 crates")
        self.assertEqual(prompt_length.missed_answers(wrong, FACTS), ["together"])

    def test_bold_numbers_count_and_unnumbered_lines_do_not(self):
        bold = right_answer(FACTS).replace("1. The", "**1.** The").replace("2. The", "2) The")
        self.assertEqual(prompt_length.missed_answers(bold, FACTS), [])
        self.assertEqual(prompt_length.missed_answers("417, 238, 905 and 1322", FACTS), list(prompt_length.ASKED))

    def rows(self, repeats: int, wrong: int, first_word: float = 1.0) -> list:
        return [{"problem": "", "first_word": first_word, "missed": ["middle"] if number < wrong else []} for number in range(repeats)]

    def test_ninety_in_a_hundred_holds_and_less_does_not(self):
        self.assertEqual(prompt_length.judged(self.rows(5, 2), 5)[0], True)
        held, why = prompt_length.judged(self.rows(5, 3), 5)
        self.assertFalse(held)
        self.assertIn("17 of 20 answers right", why)
        self.assertIn("middle 3", why)

    def test_a_late_first_word_fails_and_too_few_repeats_say_nothing(self):
        self.assertEqual(prompt_length.judged(self.rows(2, 0), 5)[0], None)
        held, why = prompt_length.judged(self.rows(1, 0, first_word=20.5), 5)
        self.assertFalse(held)
        self.assertIn("20.5 s", why)


class Searching(unittest.TestCase):
    def searched(self, breaks_above: int, top: int) -> tuple[list, dict]:
        asked, outcomes = [], {}
        while (length := prompt_length.next_length(outcomes, top)) is not None:
            asked.append(length)
            outcomes[length] = length <= breaks_above
            self.assertLess(len(asked), 30)
        return asked, outcomes

    def test_doubles_then_narrows_around_the_break(self):
        asked, outcomes = self.searched(21_500, 100_000)
        self.assertEqual(asked[:5], [2000, 4000, 8000, 16000, 32000])
        passed = max(length for length, held in outcomes.items() if held)
        failed = min(length for length, held in outcomes.items() if not held)
        self.assertTrue(passed <= 21_500 < failed)
        self.assertLessEqual(failed - passed, prompt_length.FINEST_STEP_TOKENS)

    def test_ends_at_the_most_the_model_holds(self):
        self.assertEqual(self.searched(10**9, 9000)[0], [2000, 4000, 8000, 9000])

    def test_a_break_at_the_shortest_length_ends_at_once(self):
        self.assertEqual(self.searched(100, 9000)[0], [2000])


class MadeUpText(unittest.TestCase):
    def test_facts_stand_near_the_start_the_middle_and_the_end(self):
        chooser = random.Random("seed")
        facts = prompt_length.made_up_facts(chooser)
        text = prompt_length.filled_text(chooser, facts, 20_000)
        for depth, share in prompt_length.FACT_DEPTHS.items():
            at = text.index(prompt_length.FACT.format(**facts[depth])) / len(text)
            self.assertAlmostEqual(at, share, delta=0.05)

    def test_another_seed_gives_other_facts(self):
        self.assertNotEqual(prompt_length.made_up_facts(random.Random("1")), prompt_length.made_up_facts(random.Random("2")))


class TheStandIns(WithAStandIn):
    def test_a_model_that_holds_everything_reaches_the_most_it_can(self):
        self.engine()
        code, printed = self.measure("--seed", "7")
        self.assertEqual(code, 0, printed)
        self.assertEqual((self.result()["longest"], self.result()["failed"]), (9000 - prompt_length.RESERVE_TOKENS, None))
        self.assertIn("seed 7", printed)
        self.assertIn("will load made-up-model", printed)
        row = self.report()["results"][0]
        self.assertEqual((row["off_card"], row["words_per_second"] > 0, row["second_first_word"] is not None), ("no", True, True))

    def test_a_model_that_forgets_the_middle(self):
        self.engine(forgets_middle_above=5000)
        code, printed = self.measure()
        self.assertEqual(code, 0, printed)
        found = self.result()
        self.assertTrue(4000 <= found["longest"] <= 5000 < found["failed"] <= found["longest"] + 1100, found)
        self.assertIn("missed: middle", found["why"])

    def test_a_model_that_slows_down(self):
        self.engine(slow_above=5000)
        code, printed = self.measure()
        self.assertEqual(code, 0, printed)
        self.assertLessEqual(self.result()["longest"], 5000)
        self.assertIn("the first word took", self.result()["why"])

    def test_an_engine_that_cuts_the_prompt(self):
        self.engine(cuts_to=3000)
        code, printed = self.measure()
        self.assertEqual(code, 0, printed)
        self.assertLessEqual(self.result()["longest"], 3100)
        self.assertIn("shortened the prompt", self.result()["why"])

    def test_an_engine_that_hangs(self):
        self.engine(hangs_above=5000)
        begun = time.monotonic()
        code, printed = self.measure()
        self.assertEqual(code, 0, printed)
        self.assertLess(time.monotonic() - begun, 15)
        self.assertLessEqual(self.result()["longest"], 5000)
        self.assertIn("no first word within 1 s", self.result()["why"])

    def test_the_time_limit_ends_a_hang_and_records_no_failure_for_it(self):
        self.engine(hangs_above=100)
        self.enterContext(unittest.mock.patch.object(prompt_length, "GIVE_UP_SECONDS", 30.0))
        begun = time.monotonic()
        code, printed = self.measure("--time-limit", "1")
        self.assertEqual(code, 1, printed)
        self.assertLess(time.monotonic() - begun, 8)
        self.assertIn("time limit", printed)
        self.assertFalse(self.out.exists())

    def test_work_moved_off_the_card_is_told(self):
        self.engine(ceiling=2600, layers=(27, 30))
        self.measure()
        self.assertEqual(self.report()["results"][0]["off_card"], "yes, 3 of 30 layers")

    def test_an_engine_that_holds_less_than_the_model_was_made_for(self):
        self.engine(holds_at_most=5120)
        code, printed = self.measure()
        self.assertEqual(code, 0, printed)
        self.assertEqual(self.report()["ceiling"], 5120)
        self.assertEqual(self.result()["longest"], 5120 - prompt_length.RESERVE_TOKENS)


class CarryingOn(WithAStandIn):
    def test_a_stopped_run_carries_on_without_asking_anything_twice(self):
        self.engine(busy_after_chats=8)
        code, printed = self.measure("--seed", "3")
        self.assertEqual(code, 1, printed)
        self.assertIn("carry on", printed)
        done = [(row["length"], row["repeat"]) for row in self.report()["results"]]
        self.assertEqual(done, [(2000, 1), (2000, 2), (2000, 3), (4000, 1)])
        self.stand_in.busy_after_chats = None
        code, printed = self.measure()
        self.assertEqual(code, 0, printed)
        rows = self.report()["results"]
        self.assertEqual([(row["length"], row["repeat"]) for row in rows][:6], [*done, (4000, 2), (4000, 3)])
        self.assertEqual(len(rows), len({(row["length"], row["repeat"]) for row in rows}))
        self.assertEqual(len(self.stand_in.chats), len(set(self.stand_in.chats)))
        self.assertNotEqual(rows[-1]["seed"], 3)

    def test_other_repeats_are_not_mixed_into_a_file(self):
        self.engine(ceiling=2600)
        self.measure()
        code, printed = self.measure("--repeats", "5")
        self.assertEqual(code, 2)
        self.assertIn("--repeats 3", printed)


    def test_a_text_the_engine_had_read_before_gives_no_first_word(self):
        self.engine(cached=1500)
        code, printed = self.measure("--seed", "3")
        self.assertEqual(code, 1, printed)
        self.assertIn("had read this text before", printed)
        self.assertFalse(self.out.exists())


class Refusing(WithAStandIn):
    def test_an_engine_in_use_is_left_alone(self):
        self.engine(busy_after_chats=0)
        code, printed = self.measure()
        self.assertEqual(code, 2)
        self.assertIn("in use", printed)
        self.assertEqual(self.stand_in.loads(), [])
        self.assertFalse(self.out.exists())

    def test_an_engine_that_cannot_say_is_measured_and_it_is_told(self):
        self.engine(ceiling=2600, status=False)
        code, printed = self.measure()
        self.assertEqual(code, 0, printed)
        self.assertIn("cannot say whether it is in use", printed)


class LeavingTheEngineAsItWas(WithAStandIn):
    def test_what_was_loaded_is_loaded_again_and_the_measured_model_let_go(self):
        main = {"name": "the-main-model", "context_length": 24576, "context_origin": "request", "expires_at": "2318-08-18T00:00:00Z"}
        self.engine(ceiling=2600, loaded=[main])
        self.measure()
        self.assertEqual(self.stand_in.loads()[-2:], [
            {"model": MODEL, "keep_alive": 0, "stream": False},
            {"model": "the-main-model", "keep_alive": -1, "options": {"num_ctx": 24576}, "stream": False}])

    def test_a_run_with_nothing_left_to_measure_loads_nothing(self):
        main = {"name": "the-main-model", "context_length": 24576, "context_origin": "request"}
        self.engine(ceiling=2600, loaded=[main])
        self.measure()
        sent = len(self.stand_in.loads())
        self.assertEqual(self.measure()[0], 0)
        self.assertEqual(len(self.stand_in.loads()), sent)

    def test_only_reading_loading_and_asking(self):
        self.engine(ceiling=2600)
        self.measure()
        used = {path.partition("?")[0] for path, _ in self.stand_in.requests}
        self.assertLessEqual(used, {"/api/tags", "/api/ps", "/api/status", "/api/show", "/api/logs", "/api/generate", "/api/chat",
                                    "/tokenize"})
        chats = [body for path, body in self.stand_in.requests if path == "/api/chat"]
        self.assertTrue(all(body["truncate"] is False for body in chats))


class TheTable(WithAStandIn):
    def test_a_row_for_the_scores_and_a_line_for_the_limitations(self):
        self.engine(forgets_middle_above=3000)
        self.measure()
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            self.assertEqual(prompt_length.main(["table", str(self.out)]), 0)
        found = self.result()
        self.assertIn(f"| {MODEL} | {found['longest']} | 12 of 12 |", printed.getvalue())
        self.assertIn(f"- **Long prompts** - {MODEL} on stand-in card: useful up to {found['longest']} tokens; at {found['failed']}",
                      printed.getvalue())

    def test_a_damaged_file_is_named(self):
        self.out.write_text(json.dumps({"kind": "prompt-length", "model": MODEL, "results": [1], "ceiling": 9000, "repeats": 3}))
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.assertEqual(prompt_length.main(["table", str(self.out)]), 2)
        self.assertIn("damaged", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
