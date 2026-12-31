import contextlib
import json
import os
import signal
import sqlite3
import sys
import threading
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import click_rules  # noqa: E402
import server_copy  # noqa: E402
from test_restart_once import LONGEST_SECONDS, Restartable  # noqa: E402

RUN, OPEN, CLICK = "workspace__run_command", "workspace__browser_open", "workspace__browser_click"
LOOK = "workspace__browser_read"
DESKTOP = tuple(name.partition("__")[2] for name in (RUN, OPEN, CLICK, LOOK, "workspace__browser_listed"))
PUSH = "push my garden project with git"
COMMAND = "git push origin main"
QUESTION, ALREADY = "Before I do that, I need your OK", "I already did that"
PAGE, FIRST_LINK = "https://example.com", "the first link"
SHOWN = f"Page: Example | {PAGE}/\n[1] link Learn more"
LISTING = json.dumps({"url": f"{PAGE}/", "names": {"1": "Learn more"}, "kinds": {"1": "link"}, "ties": click_rules.TIES})
MINUTE, DAY = 60, 24 * 3600


class Script(server_copy.Surroundings):
    def __init__(self):
        super().__init__()
        self.ran, self.opens = [], PAGE

    def steps_for(self, words: str) -> list[tuple[str, dict]]:
        if "press the first link" in words:
            opens = (OPEN, {"url": self.opens})
            return [opens, *([(LOOK, {}), opens] if "look twice" in words else []), (CLICK, {"target": FIRST_LINK})]
        return [(RUN, {"command": COMMAND})] if PUSH in words else []

    def answer_of_the_model(self, asked: dict) -> dict:
        messages = asked.get("messages") or []
        said = [place for place, message in enumerate(messages) if message.get("role") == "user"]
        steps = self.steps_for(" ".join(str(messages[place].get("content")) for place in said))
        if asked.get("format") is not None or not asked.get("tools") or not steps:
            return server_copy.spoken("{}")
        done = sum(message.get("role") == "tool" for message in messages[said[-1]:])
        return server_copy.called(*steps[done]) if done < len(steps) else server_copy.spoken("That is finished.")

    def answer_of_a_tool(self, path: str):
        if not path.startswith("/workspace/"):
            return super().answer_of_a_tool(path)
        self.ran.append(path.rpartition("/")[2])
        if path.endswith("browser_listed"):
            return LISTING
        return SHOWN if "browser" in path else "Everything up-to-date"


class Copy(Restartable):
    def prepared(self) -> Path:
        self.surroundings.shutdown()
        self.surroundings.server_close()
        self.surroundings = Script()
        threading.Thread(target=self.surroundings.serve_forever, daemon=True).start()
        return super().prepared()

    def answers(self) -> list[Path]:
        return list((self.folder / "ai" / "memory" / "conversations").rglob("*.jsonl"))

    def used_yeses(self) -> Path:
        return self.brain / "state" / "app-actions.json"

    def let_time_pass(self, seconds: float) -> None:
        kept = json.loads(self.used_yeses().read_text())
        for use in kept["spent"]:
            use["at"] -= seconds
        self.used_yeses().write_text(json.dumps(kept))
        with contextlib.closing(sqlite3.connect(self.brain / "state" / "arty.db")) as connection, connection:
            for question, calls in connection.execute("SELECT question, calls FROM asked_calls").fetchall():
                noted = json.loads(calls)
                aged = {**noted, **{name: noted[name] - seconds for name in ("asked_at", "noted_at")}}
                connection.execute("UPDATE asked_calls SET calls = ? WHERE question = ?", (json.dumps(aged), question))

    def forget_the_used_yeses(self) -> None:
        self.used_yeses().unlink(missing_ok=True)


def user(words: str) -> dict:
    return {"role": "user", "content": words}


def arty(words: str) -> dict:
    return {"role": "assistant", "content": words}


class OnARealServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(unittest.mock.patch.dict(server_copy.TOOLS, workspace=DESKTOP))
        cls.server = Copy()
        cls.enterClassContext(cls.server)

    def setUp(self):
        self.script = self.server.surroundings
        self.script.ran.clear()
        self.script.opens = PAGE
        self.server.forget_the_used_yeses()

    def say(self, chat: list[dict], **more) -> str:
        status, reply = self.server.request("POST", "/v1/chat/completions", {"messages": chat, "client": "phone", **more})
        self.assertEqual(status, 200, reply)
        return reply["choices"][0]["message"]["content"]

    def ask(self, words: str = PUSH, before: tuple = (), **more) -> list[dict]:
        chat = [*before, user(words)]
        question = self.say(chat, **more)
        self.assertIn(QUESTION, question)
        return [*chat, arty(question), user("yes")]

    def pushes(self) -> int:
        return self.script.ran.count("run_command")

    def questions_asked(self) -> int:
        return self.server.rows("SELECT COUNT(*) FROM allow_cards")[0][0]

    def restart_without_the_answers(self) -> None:
        for kept in self.server.answers():
            kept.unlink()
        self.restart()

    def restart(self) -> None:
        os.killpg(self.server.process.pid, signal.SIGKILL)
        self.server.process.wait(LONGEST_SECONDS)
        self.server.run()


class AYesCountsForItsOwnAsking(OnARealServer):
    def test_a_new_chat_with_the_same_words_a_day_later_counts_once(self):
        self.say(self.ask())
        self.assertEqual(self.pushes(), 1)
        self.server.let_time_pass(DAY)
        asked_anew = self.ask()
        said = self.say(asked_anew)
        self.assertEqual(self.pushes(), 2, said)
        self.assertNotIn(ALREADY, said)
        self.assertIn(ALREADY, self.say(asked_anew))
        self.assertEqual(self.pushes(), 2)

    def test_an_app_with_turn_ids_need_not_wait(self):
        for count in (1, 2, 3):
            self.say(self.ask(turn_id=f"ask-{count}"), turn_id=f"yes-{count}")
            self.assertEqual(self.pushes(), count)

    def test_the_day_is_named_when_it_was_not_today(self):
        answered = self.ask()
        self.say(answered)
        self.assertRegex(self.say(answered), r"\(or started it\) at \d\d:\d\d, when")
        self.server.let_time_pass(2 * DAY)
        self.assertRegex(self.say(answered), r"\(or started it\) on \w{3} \d\d \w{3} \d{4} at \d\d:\d\d, when")


class ARepeatNeverRunsTwice(OnARealServer):
    def test_the_same_yes_again_also_after_a_day_and_a_restart(self):
        answered = self.ask()
        self.say(answered)
        self.assertIn(ALREADY, self.say(answered))
        self.server.let_time_pass(DAY)
        self.assertIn(ALREADY, self.say(answered))
        self.restart()
        self.assertIn(ALREADY, self.say(answered))
        self.assertEqual(self.pushes(), 1)

    def test_a_press_in_the_browser_is_done_once_also_after_a_restart_and_again_when_asked_anew(self):
        words = f"open {PAGE} in your browser and press the first link there"
        for count in (1, 2):
            answered = self.ask(words)
            self.say(answered)
            self.assertEqual(self.script.ran.count("browser_click"), count)
            self.assertIn(ALREADY, self.say(answered))
            self.restart()
            self.assertIn(ALREADY, self.say(answered))
            self.assertEqual(self.script.ran.count("browser_click"), count)
            self.server.let_time_pass(DAY)

    def test_the_same_yes_twice_at_the_same_moment(self):
        for count in (1, 2):
            answered = self.ask()
            both = [threading.Thread(target=self.say, args=(answered,)) for _ in range(2)]
            for one in both:
                one.start()
            for one in both:
                one.join(LONGEST_SECONDS)
            self.assertEqual(self.pushes(), count)
            self.server.let_time_pass(DAY)

    def test_the_whole_chat_again_without_turn_ids(self):
        self.say(self.ask())
        for minutes in (0, 20):
            self.server.let_time_pass(minutes * MINUTE)
            self.assertIn(ALREADY, self.say(self.ask()))
        self.restart()
        self.assertIn(ALREADY, self.say(self.ask()))
        self.assertEqual(self.pushes(), 1)

    def test_the_whole_chat_again_with_its_turn_ids(self):
        self.say(self.ask(turn_id="first"), turn_id="second")
        self.server.let_time_pass(DAY)
        self.restart_without_the_answers()
        before = self.questions_asked()
        answered = self.ask(turn_id="first")
        self.assertEqual(self.questions_asked(), before + 1)
        self.say(answered, turn_id="second")
        self.assertIn(ALREADY, self.say(answered, turn_id="by-hand"))
        self.assertEqual(self.pushes(), 1)

    def test_an_older_chat_again_after_newer_ones_with_turn_ids(self):
        for name in ("a", "b"):
            self.say(self.ask(turn_id=f"ask-{name}"), turn_id=f"yes-{name}")
        self.restart_without_the_answers()
        self.assertIn(ALREADY, self.say(self.ask(turn_id="ask-a"), turn_id="hand"))
        self.assertEqual(self.pushes(), 2)

    def test_an_old_yes_after_the_same_step_was_asked_later_in_its_chat(self):
        answered = self.ask()
        done = self.say(answered)
        self.server.let_time_pass(DAY)
        self.ask(before=(*answered, arty(done)))
        self.assertIn(ALREADY, self.say(answered))
        self.assertEqual(self.pushes(), 1)


class AnAddressTheOwnerTyped(OnARealServer):
    def order(self, typed: str) -> str:
        return f"open {typed} in your browser and press the first link there"

    def yeses_needed(self, words: str, opens: str) -> int:
        self.server.forget_the_used_yeses()
        self.script.ran.clear()
        self.script.opens = opens
        chat, self.questions = [user(words)], []
        for yeses in range(4):
            said = self.say(chat)
            if QUESTION not in said:
                self.assertEqual(self.script.ran.count("browser_click"), 1, said)
                return yeses
            chat += [arty(said), user("yes")]
            self.questions.append(said)
        return yeses

    def test_one_yes_is_enough_however_it_was_typed(self):
        for typed, opens in (("https://example.com", PAGE), ("example.com", PAGE), ("www.example.com", PAGE), ("example.com/", PAGE),
                             ("Example.com", f"{PAGE}/"), ("example.com", "https://www.example.com/"), ("example.com/a/b?c=d", f"{PAGE}/a/b?c=d")):
            with self.subTest(typed=typed, opens=opens):
                self.assertEqual(self.yeses_needed(self.order(typed), opens), 1)

    def test_a_page_nobody_typed_takes_at_most_one_yes_for_itself_and_one_for_the_press(self):
        words = self.order("the page of my club")
        for order, asked_about in ((words, ["clicking"]), (f"{words}, and look twice", ["reading", "clicking"])):
            with self.subTest(order=order):
                self.assertEqual(self.yeses_needed(order, f"{PAGE}/club"), len(asked_about), self.questions)
                self.assertEqual([question.partition("OK: ")[2].split()[0] for question in self.questions], asked_about)

    def test_an_address_the_owner_did_not_type_asks(self):
        for words, opens in ((self.order("example.com"), "https://example.com.evil.test"), (self.order("example.com"), "https://exarnple.com"),
                             (self.order("example.com"), "https://ex\u0430mple.com"), (self.order("example.com"), "https://example.com@evil.test"),
                             (self.order("example.com"), f"{PAGE}/other"), (self.order("sam@example.com"), PAGE),
                             (f"> look at example.com\n{self.order('the page')}", PAGE)):
            with self.subTest(words=words, opens=opens):
                self.assertGreater(self.yeses_needed(words, opens), 1)


if __name__ == "__main__":
    unittest.main()
