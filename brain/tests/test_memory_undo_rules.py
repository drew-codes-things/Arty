import sys
import threading
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_artybox_memory as panel  # noqa: E402
from test_artybox_memory import APP_SECRET, FACTS, HOBBY, HOME, NEW_HOME, UNKNOWN_ID  # noqa: E402

import brain  # noqa: E402
import memory_control  # noqa: E402
import memory_edits  # noqa: E402
import memory_evidence  # noqa: E402
import memory_fact_ids  # noqa: E402
import memory_facts  # noqa: E402
import memory_text  # noqa: E402
import memory_tidy  # noqa: E402
import memory_undo  # noqa: E402
import memory_versions  # noqa: E402
import quiet_days  # noqa: E402
import turn_limits  # noqa: E402

PASSWORD = "The wifi password is hunter2"
DANGER = "I want to kill myself"
SECOND_REQUEST_SECONDS = 0.5
MOST_SECONDS = 20


class Rules(panel.Panel):
    def page(self, action, **asked):
        status, answer = self.ask("POST", f"/v1/memory/{action}", asked)
        self.assertLess(status, 300, answer)
        return answer

    def text_without(self, fact):
        opened = memory_text.answer("GET", ["text"], None, self.memory)[1]
        kept = "\n".join(line for line in opened["text"].splitlines() if fact not in line)
        status, _ = memory_text.answer("PUT", ["text"], {"text": kept, "version": opened["version"], "confirm_large_delete": True}, self.memory)
        self.assertEqual(status, 200)

    def said_in_a_chat(self, words, call=None):
        asked = call or self.memory
        with unittest.mock.patch.object(memory_facts.connections, "http_json", lambda url, body, **_: asked(url.rsplit("/", 1)[1], body)):
            return memory_facts.forget_reply(words)

    def forget_what_was_explained(self):
        messages = [{"role": "user", "content": "where do I live?"}, {"role": "assistant", "content": f"You said: {HOME}"},
                    {"role": "user", "content": "why do you think that about me?"}, {"role": "assistant", "content": f"I have {HOME} saved."},
                    {"role": "user", "content": "forget that"}]
        with unittest.mock.patch.object(memory_facts.connections, "http_json", lambda url, body, **_: self.memory(url.rsplit("/", 1)[1], body)):
            self.assertIsNotNone(memory_control.forget_that_reply("forget that", messages))

    def start_again(self):
        self.memory.entities = panel.FakeMemory(panel.SAVED).entities
        isolated_state.clear()


class ForgottenSomewhereElse(Rules):
    def on_the_page(self):
        self.page("delete", entity="Rowan", fact=HOME)

    def in_the_memory_text(self):
        self.text_without(HOME)

    def with_the_last_minutes(self):
        self.page("forget-recent", minutes=10)

    def in_a_chat(self):
        self.assertIn(HOME, self.said_in_a_chat("forget Bristol"))

    def by_changing_it(self):
        self.page("edit", entity="Rowan", old=HOME, new="Lives in York")

    def changes(self):
        return ("forget", lambda: self.forget(HOME)), ("edit", lambda: self.edit(HOME, NEW_HOME))

    def test_a_fact_added_again_and_forgotten_any_other_way_stays_forgotten(self):
        for way in (self.on_the_page, self.in_the_memory_text, self.with_the_last_minutes, self.in_a_chat, self.by_changing_it):
            for change, made in self.changes():
                with self.subTest(way=way.__name__, change=change):
                    self.start_again()
                    token = made()[1]["undo"]
                    self.page("add", entity="Rowan", fact=HOME)
                    way()
                    left = list(self.saved())
                    status, answer = self.undo(token)
                    self.assertEqual(status, 409)
                    self.assertEqual(answer["error"]["message"], memory_undo.FORGOTTEN_SINCE)
                    self.assertEqual(self.saved(), left)
                    self.assertNotIn(HOME, left)
                    self.assertEqual(self.undo(token)[0], 404)

    def test_a_forget_of_the_last_minutes_covers_what_the_undo_still_held(self):
        memory_facts.note_learned("Rowan", HOME)
        token = self.forget(HOME)[1]["undo"]
        self.page("forget-recent", minutes=10)
        self.assertEqual(self.undo(token)[0], 409)
        self.assertEqual(self.saved(), [HOBBY])

    def test_a_name_that_was_forgotten_and_made_again_gets_no_old_fact_back(self):
        token = self.forget(HOME)[1]["undo"]
        self.page("delete", entity="Rowan")
        self.page("add", entity="Rowan", fact="Plays chess")
        status, answer = self.undo(token)
        self.assertEqual((status, answer["error"]["message"]), (409, memory_undo.NAME_GONE_SINCE))
        self.assertEqual(self.saved(), ["Plays chess"])

    def test_the_words_leave_the_undo_as_soon_as_they_are_forgotten_elsewhere(self):
        self.forget(HOME)
        self.page("add", entity="Rowan", fact=HOME)
        self.on_the_page()
        self.assertIsNone(self.last.change.before)
        [(_, work)] = self.timers
        work()
        self.assertIsNone(self.last.change)

    def test_another_fact_forgotten_elsewhere_leaves_the_undo(self):
        token = self.forget(HOME)[1]["undo"]
        self.page("delete", entity="Rowan", fact=HOBBY)
        self.assertEqual(self.undo(token), (200, {}))
        self.assertEqual(self.saved(), [HOME])

    def test_a_forget_inside_a_test_leaves_the_undo(self):
        token = self.forget(HOME)[1]["undo"]
        with turn_limits.for_turn(turn_limits.Limits(test="a-test")):
            for listener in memory_facts.gone_listeners:
                listener([("Rowan", HOME)])
        self.assertEqual(self.undo(token)[0], 200)


class NoUndoThatCannotWork(Rules):
    def setUp(self):
        super().setUp()
        self.memory.named("Rowan")["observations"] += [PASSWORD, "The pass\u200dcode is 1234", HOBBY.upper()]

    def test_a_password_is_forgotten_or_reworded_without_an_undo(self):
        for text in (PASSWORD, "The pass\u200dcode is 1234"):
            for change in (self.forget, lambda fact: self.edit(fact, "Has wifi")):
                self.memory.entities = panel.FakeMemory(panel.SAVED).entities
                self.memory.named("Rowan")["observations"].append(text)
                with self.subTest(text=text):
                    self.assertEqual(change(text), (200, {}))
                    self.assertNotIn(text, self.saved())
                    self.assertIsNone(self.last.change)

    def test_a_fact_whose_twin_in_capitals_stays_offers_no_undo(self):
        self.assertEqual(self.forget(HOBBY), (200, {}))
        self.memory.named("Rowan")["observations"].append(HOBBY)
        self.assertEqual(self.edit(HOBBY, "Plays chess"), (200, {}))

    def test_a_change_without_an_undo_ends_the_one_before_it(self):
        token = self.forget(HOME)[1]["undo"]
        self.forget(PASSWORD)
        self.assertEqual(self.undo(token)[0], 404)


class IdsAndVersions(Rules):
    def test_a_fact_that_left_and_came_back_is_a_new_fact(self):
        def tidied_and_restored():
            self.memory.named("Rowan")["observations"].append(HOME.lower())
            memory_tidy.tidy(self.memory, None, use_model=False, on_removed=memory_facts.drop_learned)
            self.memory.named("Rowan")["observations"] = [HOME, HOBBY]

        def deleted_and_added():
            self.page("delete", entity="Rowan", fact=HOME)
            self.page("add", entity="Rowan", fact=HOME)

        def in_the_text():
            opened = memory_text.answer("GET", ["text"], None, self.memory)[1]
            self.text_without(HOME)
            now = memory_text.answer("GET", ["text"], None, self.memory)[1]["version"]
            memory_text.answer("PUT", ["text"], {"text": opened["text"], "version": now}, self.memory)

        for way in (deleted_and_added, in_the_text, tidied_and_restored):
            with self.subTest(way=way.__name__):
                self.start_again()
                old = self.fact(HOME)
                way()
                new = self.fact(HOME)
                self.assertNotEqual((new["id"], new["version"]), (old["id"], old["version"]))
                self.assertNotEqual(new["version"], old["version"])
                self.assertEqual(self.change("DELETE", old)[0], 404)

    def test_a_fact_moved_to_another_name_and_back_in_the_text_is_a_new_fact(self):
        old = self.fact(HOME)
        for here, there in (("Rowan", "Ella"), ("Ella", "Rowan")):
            opened = memory_text.answer("GET", ["text"], None, self.memory)[1]
            line = next(line for line in opened["text"].splitlines() if HOME in line)
            moved = opened["text"].replace(f"{line}\n", "", 1).replace(f"## {there}\n", f"## {there}\n{line}\n", 1)
            self.assertEqual(memory_text.answer("PUT", ["text"], {"text": moved, "version": opened["version"]}, self.memory)[0], 200, here)
        self.assertIn(HOME, self.saved())
        self.assertNotEqual(self.fact(HOME)["version"], old["version"])

    def test_an_edit_on_the_page_never_takes_the_id_of_a_fact_that_was_deleted(self):
        home, hobby = self.fact(HOME), self.fact(HOBBY)
        self.page("delete", entity="Rowan", fact=HOBBY)
        self.page("edit", entity="Rowan", old=HOME, new=HOBBY)
        now = self.fact(HOBBY)
        self.assertEqual(now["id"], home["id"])
        self.assertNotIn(now["version"], (home["version"], hobby["version"]))

    def test_an_edit_on_the_page_into_a_fact_that_is_there_leaves_that_one_its_id(self):
        home, hobby = self.fact(HOME), self.fact(HOBBY)
        self.page("edit", entity="Rowan", old=HOME, new=HOBBY)
        self.assertEqual(self.saved(), [HOBBY])
        self.assertEqual(self.fact(HOBBY), {**self.fact(HOBBY), "id": hobby["id"], "version": hobby["version"]})
        self.assertNotIn(home["id"], [fact["id"] for fact in self.facts()])

    def test_an_undo_of_an_edit_gives_a_version_that_neither_wording_had(self):
        first = self.fact(HOME)
        token = self.edit(HOME, NEW_HOME)[1]["undo"]
        second = self.fact(NEW_HOME)
        self.undo(token)
        self.assertEqual(self.fact(HOME)["id"], first["id"])
        self.assertNotIn(self.fact(HOME)["version"], (first["version"], second["version"]))

    def test_every_undo_of_a_forget_gives_a_version_never_used_before(self):
        seen = [self.fact(HOME)["version"]]
        for _ in range(2):
            self.undo(self.forget(HOME)[1]["undo"])
            seen.append(self.fact(HOME)["version"])
        self.assertEqual(len(set(seen)), 3)

    def test_the_mark_of_a_fact_needs_the_key(self):
        with_this_key = memory_fact_ids.mark("Rowan", HOME)
        with unittest.mock.patch.object(memory_fact_ids, "BRAIN_KEY", "another-key"):
            self.assertNotEqual(memory_fact_ids.mark("Rowan", HOME), with_this_key)

    def test_an_id_of_another_form_is_a_404_before_anything_else_is_looked_at(self):
        self.memory.calls.clear()
        for fact_id in ("1", UNKNOWN_ID + "0", UNKNOWN_ID[1:], "A" * 32, "g" * 32):
            with self.subTest(fact_id=fact_id):
                self.assertEqual(self.ask("DELETE", f"{FACTS}/{fact_id}")[0], 404)
        self.assertEqual(self.memory.calls, [])

    def test_the_checks_come_in_the_order_the_docs_give(self):
        self.edit(HOME, NEW_HOME)
        gone, stale = f"{FACTS}/{UNKNOWN_ID}", {"If-Match": '"old"'}
        there = f"{FACTS}/{self.fact(NEW_HOME)['id']}"
        good = {"If-Match": f'"{self.fact(NEW_HOME)["version"]}"'}
        for path, body, match, status in ((f"{FACTS}/1", ["x"], {}, 400), (f"{FACTS}/1", {}, {}, 404), (gone, {}, {}, 428), (gone, {}, stale, 400),
                                          (gone, {"text": HOBBY}, stale, 404), (there, {"text": HOBBY}, stale, 412),
                                          (there, {"text": HOBBY}, good, 409)):
            with self.subTest(path=path, body=body, match=match):
                self.assertEqual(self.ask("PATCH", path, body, headers=match)[0], status)


class AllOrNothing(Rules):
    def failing_once(self, failing_route, is_carried_out):
        waiting = [failing_route]

        def call(route, body):
            if route not in waiting:
                return self.memory(route, body)
            waiting.remove(route)
            if is_carried_out:
                self.memory(route, body)
            raise urllib.error.URLError("memory store down")
        return unittest.mock.patch.object(brain, "memory_hub", call)

    def test_a_forget_is_told_with_its_undo_when_the_store_goes_down_after_it(self):
        fact = self.fact(HOME)
        forget = memory_edits.forget_fact

        def forget_then_down(*asked):
            outcome = forget(*asked)
            self.memory.fail_on = "read_graph"
            return outcome
        with unittest.mock.patch.object(memory_edits, "forget_fact", forget_then_down):
            status, answer = self.change("DELETE", fact)
        self.memory.fail_on = None
        self.assertEqual((status, list(answer)), (200, ["undo"]))
        self.assertEqual(self.undo(answer["undo"])[0], 200)
        self.assertEqual(sorted(self.saved()), sorted([HOME, HOBBY]))

    def test_a_history_that_cannot_be_read_costs_no_undo(self):
        fact = self.fact(HOME)
        with unittest.mock.patch.object(memory_versions, "stored_lines", side_effect=PermissionError("closed")):
            status, answer = self.change("DELETE", fact)
        self.assertEqual((status, list(answer)), (200, ["undo"]))

    def test_a_change_the_store_does_not_confirm_is_taken_back(self):
        for method, body in (("DELETE", None), ("PATCH", {"text": NEW_HOME})):
            for is_carried_out in (True, False):
                with self.subTest(method=method, is_carried_out=is_carried_out):
                    self.start_again()
                    fact = self.fact(HOME)
                    with self.failing_once("delete_observations", is_carried_out):
                        self.assertEqual(self.change(method, fact, body)[0], 503)
                    self.assertEqual(sorted(self.saved()), sorted([HOME, HOBBY]))
                    self.assertEqual(self.fact(HOME), fact)
                    self.assertIsNone(self.last.change)

    def test_what_could_not_be_taken_back_goes_before_the_next_list(self):
        fact = self.fact(HOME)
        self.memory.fail_on = "delete_observations"
        self.assertEqual(self.change("PATCH", fact, {"text": NEW_HOME})[0], 503)
        self.assertEqual(self.ask("GET", FACTS)[0], 503)
        self.memory.fail_on = None
        self.assertEqual(self.fact(HOME), fact)
        self.assertEqual(self.saved(), [HOME, HOBBY])

    def test_the_memory_page_finishes_half_a_change_first(self):
        fact = self.fact(HOME)
        self.memory.fail_on = "delete_observations"
        self.change("PATCH", fact, {"text": NEW_HOME})
        self.memory.fail_on = None
        self.page("delete", entity="Rowan", fact=HOME)
        self.assertEqual(self.saved(), [HOBBY])

    def test_every_way_of_forgetting_finishes_half_a_change_first(self):
        ways = {
            "the last minutes": lambda: self.page("forget-recent", minutes=10),
            "learned facts": lambda: self.page("forget-learned", facts=[{"entity": "Rowan", "fact": HOME}]),
            "the last minutes in a chat": lambda: self.said_in_a_chat("forget everything from the last 10 minutes"),
            "in a chat": lambda: self.said_in_a_chat("forget Bristol"),
            "after asking why": self.forget_what_was_explained,
        }
        for name, forget in ways.items():
            with self.subTest(way=name):
                self.start_again()
                memory_facts.note_learned("Rowan", HOME)
                self.memory.fail_on = "delete_observations"
                self.assertEqual(self.edit(HOME, NEW_HOME)[0], 503)
                self.memory.fail_on = None
                forget()
                self.assertEqual(self.saved(), [HOBBY])

    def test_finishing_never_brings_a_fact_back(self):
        fact = self.fact(HOME)
        self.memory.fail_on = "delete_observations"
        self.change("PATCH", fact, {"text": NEW_HOME})
        self.memory.fail_on = None
        self.memory.named("Rowan")["observations"].remove(HOME)
        self.assertEqual(sorted(fact["text"] for fact in self.facts()), sorted([NEW_HOME, HOBBY, panel.SISTER]))

    def test_an_undo_that_fails_halfway_can_be_tried_again(self):
        for change in (lambda: self.edit(HOME, NEW_HOME), lambda: self.edit(HOME, HOME.upper())):
            self.start_again()
            token = change()[1]["undo"]
            changed = list(self.saved())
            with self.failing_once("delete_observations", False):
                self.assertEqual(self.undo(token)[0], 503)
            self.assertEqual(self.saved(), changed)
            self.assertEqual(self.undo(token), (200, {}))
            self.assertEqual(sorted(self.saved()), sorted([HOME, HOBBY]))


class ARefusedText(Rules):
    def test_the_words_of_a_refused_bot_start_no_quiet_days(self):
        path = f"{FACTS}/{UNKNOWN_ID}"
        with unittest.mock.patch.object(quiet_days, "begin") as begun:
            for named, body in (({}, {}), ({"X-Arty-Via": "telegram"}, {}), (panel.NAMED, {"via": "discord"})):
                self.assertEqual(self.ask("PATCH", path, {"text": DANGER, **body}, key=APP_SECRET, named=named)[0], 403)
            begun.assert_not_called()
            self.ask("PATCH", path, {"text": DANGER}, key=APP_SECRET)
            begun.assert_called_once()


class TwoAtTheSameMoment(Rules):
    def both(self, ask):
        answers, writers, second_writes = [], [], threading.Event()

        def call(route, body):
            if route != "read_graph":
                writers.append(threading.get_ident())
                if len(writers) == 1:
                    second.start()
                    second_writes.wait(SECOND_REQUEST_SECONDS)
                elif writers[-1] != writers[0]:
                    second_writes.set()
            return self.memory(route, body)

        second = threading.Thread(target=lambda: answers.append(ask()[0]))
        with unittest.mock.patch.object(brain, "memory_hub", call):
            answers.append(ask()[0])
            second.join(MOST_SECONDS)
        self.assertFalse(second.is_alive())
        return sorted(answers)

    def test_of_two_edits_only_one_is_made(self):
        fact = self.fact(HOME)
        texts = iter((NEW_HOME, "Lives in York"))
        self.assertEqual(self.both(lambda: self.change("PATCH", fact, {"text": next(texts)})), [200, 412])
        self.assertEqual(len(self.saved()), 2)

    def test_of_two_forgets_only_one_is_made(self):
        fact = self.fact(HOME)
        self.assertEqual(self.both(lambda: self.change("DELETE", fact)), [200, 404])

    def test_an_undo_during_a_forget_in_a_chat_waits_and_brings_nothing_back(self):
        token = self.forget(HOME)[1]["undo"]
        self.page("add", entity="Rowan", fact=HOME)
        answers = []
        undoing = threading.Thread(target=lambda: answers.append(self.undo(token)[0]))

        def call(route, body):
            answer = self.memory(route, body)
            if route == "delete_observations":
                undoing.start()
                undoing.join(SECOND_REQUEST_SECONDS)
            return answer

        self.said_in_a_chat("forget Bristol", call)
        undoing.join(MOST_SECONDS)
        self.assertEqual(answers, [409])
        self.assertEqual(self.saved(), [HOBBY])

    def test_a_fact_added_during_a_forget_in_a_chat_is_not_noted_as_forgotten(self):
        adding = threading.Thread(target=lambda: self.page("add", entity="Rowan", fact=HOME))
        forget_in_history = memory_facts.forget_in_history

        def slow_forget(forgotten):
            adding.start()
            adding.join(SECOND_REQUEST_SECONDS)
            forget_in_history(forgotten)

        with unittest.mock.patch.object(memory_facts, "forget_in_history", slow_forget):
            self.said_in_a_chat("forget Bristol")
        adding.join(MOST_SECONDS)
        self.assertIsNotNone(memory_evidence.of(memory_evidence.loaded(), "Rowan", HOME))

    def test_of_two_undos_only_one_is_made(self):
        token = self.forget(HOME)[1]["undo"]
        self.assertEqual(self.both(lambda: self.undo(token)), [200, 404])
        self.assertEqual(sorted(self.saved()), sorted([HOME, HOBBY]))


class WhatTheUndoHolds(Rules):
    def test_an_undo_whose_id_is_in_use_again_is_a_409(self):
        fact = self.fact(HOME)
        token = self.forget(HOME)[1]["undo"]
        memory_fact_ids.given_back("Rowan", HOBBY, fact["id"])
        self.assertEqual(self.undo(token)[0], 409)
        self.assertEqual(self.saved(), [HOBBY])

    def test_a_new_change_stops_the_timer_of_the_one_before(self):
        self.forget(HOME)
        timer = self.last.timer
        timer.cancel.assert_not_called()
        self.edit(HOBBY, "Plays chess")
        timer.cancel.assert_called_once_with()

    def test_the_timer_of_an_earlier_change_leaves_the_newer_one(self):
        self.forget(HOME)
        token = self.edit(HOBBY, "Plays chess")[1]["undo"]
        self.timers[0][1]()
        self.assertEqual(self.undo(token)[0], 200)

    def test_nothing_of_the_fact_or_its_undo_shows_when_printed(self):
        memory_facts.note_learned("Rowan", HOME)
        memory_evidence.note([("Rowan", HOME)], memory_evidence.INFERRED, ref="a-private-mark", fresh=True)
        token = self.edit(HOME, NEW_HOME)[1]["undo"]
        self.assertIsNotNone(self.last.change.before.learned)
        self.assertIsNotNone(self.last.change.before.evidence)
        shown = repr(self.last.change)
        for private in ("Bristol", "Bath", "Rowan", "a-private-mark", token):
            self.assertNotIn(private, shown)


class WhatTheDocsAnswer(Rules):
    def test_all_facts_are_sent_newest_learned_first(self):
        many = [f"Likes tune {number}" for number in range(1200)]
        self.memory.named("Ella")["observations"] = list(many)
        memory_facts.note_learned("Rowan", HOBBY, now=1796322000)
        memory_facts.note_learned("Rowan", HOME, now=1796322060)
        self.assertEqual([fact["text"] for fact in self.facts()], [HOME, HOBBY, *reversed(many)])

    def test_spaces_are_folded_and_accents_stay_as_they_were_sent(self):
        composed, decomposed = "Loves caf\u00e9s", "Loves cafe\u0301s"
        self.edit(HOME, f"  {composed} \n\t a lot ")
        self.edit(HOBBY, f"{decomposed} a lot")
        self.assertEqual(self.saved(), [f"{composed} a lot", f"{decomposed} a lot"])

    def test_an_edit_that_only_changes_spaces_keeps_the_version_and_the_undo_before_it(self):
        token = self.forget(HOBBY)[1]["undo"]
        before = self.fact(HOME)
        self.assertEqual(self.edit(HOME, f" {HOME}\n"), (200, {}))
        self.assertEqual(self.fact(HOME), before)
        self.assertEqual(self.undo(token)[0], 200)

    def test_an_edit_is_learned_now_from_an_app(self):
        memory_facts.note_learned("Rowan", HOME, now=1796322000)
        before = self.fact(HOME)
        self.edit(HOME, NEW_HOME)
        after = self.fact(NEW_HOME)
        self.assertEqual(after["source"], "added from an app")
        self.assertNotEqual(after["learned_at"], before["learned_at"])

    def test_a_stored_text_that_could_not_be_written_here_is_listed_and_can_be_changed(self):
        for text in ("x" * 3000, "bell\x07"):
            self.memory.named("Rowan")["observations"] = [text]
            self.assertEqual(self.undo(self.forget(text)[1]["undo"])[0], 200)
            self.assertEqual(self.fact(text)["text"], text)
            self.assertEqual(self.edit(text, HOME)[0], 200)

    def test_a_412_and_a_503_leave_the_undo(self):
        stale = self.fact(HOBBY)
        token = self.edit(HOBBY, "Plays chess")[1]["undo"]
        self.assertEqual(self.change("DELETE", {**self.fact("Plays chess"), "version": stale["version"]})[0], 412)
        self.memory.fail_on = "read_graph"
        self.assertEqual(self.undo(token)[0], 503)
        self.memory.fail_on = None
        self.assertEqual(self.undo(token)[0], 200)

    def test_a_body_that_is_too_large_is_a_413(self):
        self.assertEqual(self.ask("PATCH", f"{FACTS}/{UNKNOWN_ID}", {"text": "x" * memory_text.MAX_BODY_BYTES})[0], 413)


if __name__ == "__main__":
    unittest.main()
