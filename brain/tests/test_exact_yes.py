import sys
import time
import unittest
import unittest.mock
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from scripted_world import ScriptedWorld, arty, policy, user  # noqa: E402

import agent_loop  # noqa: E402
import archive  # noqa: E402
import asked_calls  # noqa: E402
import homelab_plan_store  # noqa: E402
import homelab_plans  # noqa: E402
import model_levels  # noqa: E402
import shortcuts  # noqa: E402
import store  # noqa: E402
import tryouts  # noqa: E402
import turn_fixes  # noqa: E402
import turn_limits  # noqa: E402
import turn_sources  # noqa: E402

ASKED = "tidy up"
COMMAND = "workspace__run_command"
EVENT = "calendar_add"
WRITE = "workspace__write_file"
SEND = "outpost__send_message"
UNDO = "undo_app_action"
TIDY = (COMMAND, {"command": "echo tidy touch ~/projects/x"})
TWO_COMMANDS = (COMMAND, {"command": "echo tidy\ntouch ~/projects/x"})
UNLIKE = {
    "a line break": (TIDY, TWO_COMMANDS),
    "a second space": ((WRITE, {"path": "a b"}), (WRITE, {"path": "a  b"})),
    "a space at the end": ((WRITE, {"path": "a"}), (WRITE, {"path": "a "})),
    "the border of an argument": ((EVENT, {"title": "Dentist, when tomorrow 9am"}), (EVENT, {"title": "Dentist", "when": "tomorrow 9am"})),
    "a text for a number": ((WRITE, {"path": "a", "mode": 1}), (WRITE, {"path": "a", "mode": "1"})),
    "a text for a list": ((WRITE, {"path": "a", "tags": ["b"]}), (WRITE, {"path": "a", "tags": '["b"]'})),
    "a nested name": ((WRITE, {"path": {"b": "c"}}), (WRITE, {"path b": "c"})),
    "another server": (("files__drop", {"path": "a"}), ("photos__drop", {"path": "a"}))}


def text_of(message):
    return message["content"]


class ExactYes(ScriptedWorld):
    is_proven = False

    def setUp(self):
        super().setUp()
        self.patch(model_levels, "is_proven", lambda model: self.is_proven)
        self.hub.routes.update(dict.fromkeys((WRITE, "files__drop", "photos__drop"), "x"))

    def patch(self, target, name, value):
        patcher = unittest.mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def done(self):
        return [*self.hub.changes(), *self.native]

    def ask(self, call, said=ASKED):
        card = self.card_in(self.loop(said, call))
        self.assertIn(policy.QUESTION_START, card)
        self.assertEqual(self.done(), [])
        return card

    def say_yes(self, card, call, said=ASKED):
        chat = [user(said), arty(card), user("yes")]
        turn_sources.keep_reply(card, [], chat[:1])
        return self.loop(chat, call, "Done.", chat_approved=policy.approved_reason(chat, text_of))

    def start_again(self):
        self.hub.calls.clear()
        self.native.clear()


class AYesInTheChat(ExactYes):
    def test_it_runs_the_very_call_that_was_shown(self):
        for what, calls in UNLIKE.items():
            for call in calls:
                with self.subTest(what=what, call=call):
                    self.start_again()
                    said = f"{ASKED} {call}"
                    self.say_yes(self.ask(call, said), call, said)
                    self.assertEqual(self.done(), [call])

    def test_a_call_that_only_reads_alike_asks_again(self):
        for what, calls in UNLIKE.items():
            for shown, other in (calls, reversed(calls)):
                with self.subTest(what=what, shown=shown):
                    self.start_again()
                    outcome = self.say_yes(self.ask(shown), other)
                    self.assertEqual(self.done(), [])
                    self.assertTrue(outcome["asks_approval"])

    def test_the_order_of_the_arguments_does_not_matter(self):
        card = self.ask((WRITE, {"path": "a", "content": "b"}))
        self.say_yes(card, (WRITE, {"content": "b", "path": "a"}))
        self.assertEqual(len(self.done()), 1)

    def test_a_question_whose_line_breaks_the_app_flattened_is_still_found(self):
        self.say_yes(" ".join(self.ask(TWO_COMMANDS).split()), TWO_COMMANDS)
        self.assertEqual(self.done(), [TWO_COMMANDS])

    def test_an_ordinary_question_of_a_proven_model_is_as_strict(self):
        self.is_proven = True
        shown, other = ((COMMAND, {"command": f"git push{space}origin main"}) for space in (" ", "  "))
        card = self.ask(shown)
        self.say_yes(card, other)
        self.assertEqual(self.done(), [])
        self.say_yes(self.ask(shown), shown)
        self.assertEqual(self.done(), [shown])

    def test_a_message_that_differs_in_a_space_at_the_end_of_a_line_asks_again(self):
        self.is_proven = True
        shown, other = ((SEND, {"to": "sam@example.org", "text": text}) for text in ("Hi Sam\nBye", "Hi Sam \nBye"))
        card = self.ask(shown)
        self.say_yes(card, other)
        self.assertEqual(self.done(), [])
        self.say_yes(self.ask(shown), shown)
        self.assertEqual(self.done(), [shown])

    def test_an_agreed_message_lets_no_other_type_of_value_through(self):
        turn = unittest.mock.Mock(is_unproven=False, allowed_sends=[], split=None, context={}, recent_tools=("a page",))
        self.patch(agent_loop, "situation", lambda turn: agent_loop.auto_ask.Situation({}, {}))
        self.patch(agent_loop.auto_ask, "reason", lambda *parts: "asked")
        agent_loop.allow_sends(turn, [(SEND, {"copies": 1})])
        self.assertEqual([agent_loop.usual_or_auto_ask(turn, SEND, {"copies": copies}, None) for copies in (1, True, 1.0, "1")],
                         [None, "asked", "asked", "asked"])

    def test_a_yes_counts_only_in_the_chat_that_was_asked(self):
        with archive.in_chat("one"):
            card = self.ask(TIDY)
        with archive.in_chat("two"):
            self.say_yes(card, TIDY)
        self.assertEqual(self.done(), [])

    def test_a_question_nobody_noted_covers_nothing(self):
        self.say_yes(policy.approval_question(policy.unproven_reason(*TIDY, {})), TIDY)
        self.assertEqual(self.done(), [])

    def test_a_note_that_cannot_be_read_covers_nothing(self):
        card = self.ask(TIDY)
        self.patch(store, "asked_calls_of", unittest.mock.Mock(side_effect=store.sqlite3.OperationalError("locked")))
        self.say_yes(card, TIDY)
        self.assertEqual(self.done(), [])


class SayingWhyItAsksAgain(ExactYes):
    CALLS = tuple((COMMAND, {"command": f"echo tidy{space}up"}) for space in (" ", "  ", "   ", "\t"))

    def answers(self, *calls, chat=None):
        said, answers = [*(chat or [user(ASKED)])], []
        for call in calls:
            outcome = self.loop(said, call, "Done.", chat_approved=policy.approved_reason(said, text_of))
            answers.append(outcome["answer"])
            turn_sources.keep_reply(outcome["answer"], [], said)
            said += [arty(outcome["answer"]), user("yes")]
        return answers

    def test_the_first_question_gives_no_reason(self):
        self.assertTrue(self.answers(TIDY)[0].startswith(policy.QUESTION_START))

    def test_a_changed_call_says_what_changed(self):
        event = {"title": "Dentist", "when": "tomorrow 9am", "location": "Cardiff"}
        for other, what in (((EVENT, {**event, "when": "tomorrow 10am"}), "when"), ((EVENT, {**event, "when": "x", "title": "y"}), "title, when"),
                            ((EVENT, {"title": "Dentist", "when": "tomorrow 9am"}), "a detail was left out"),
                            ((EVENT, {**event, "duration_minutes": 5}), "duration minutes"), (TIDY, "the tool")):
            with self.subTest(what=what):
                again = self.answers((EVENT, event), other)[1]
                self.assertTrue(again.startswith(f"{asked_calls.IT_CHANGED.format(what=what)}\n\n{policy.QUESTION_START}"), again)
                self.assertEqual(self.done(), [])

    def test_a_detail_with_a_strange_name_is_not_quoted(self):
        strange = {"path": "a", f"x. {policy.QUESTION_START}": "b"}
        self.assertEqual(asked_calls.what_changed(asked_calls.prints_of([(WRITE, {"path": "a"})]), [(WRITE, strange)]), "a detail")

    def test_a_yes_to_the_question_with_a_reason_runs_the_call(self):
        self.answers(self.CALLS[0], self.CALLS[1], self.CALLS[1])
        self.assertEqual(self.done(), [self.CALLS[1]])

    def test_after_the_third_change_in_a_row_it_stops_asking_and_says_so(self):
        answers = self.answers(*self.CALLS)
        self.assertEqual([policy.asked_reason(answer) is not None for answer in answers], [True, True, True, False])
        self.assertEqual(answers[-1], asked_calls.KEEPS_CHANGING.format(count=3, what="command"))
        self.assertEqual(self.done(), [])

    def test_a_yes_that_ran_ends_the_row(self):
        first, second, third, fourth = self.CALLS
        answers = self.answers(first, second, third, third, first, second, third)
        self.assertEqual(self.done(), [third])
        self.assertTrue(answers[4].startswith(policy.QUESTION_START))
        self.assertIsNotNone(policy.asked_reason(answers[6]))

    def test_the_next_step_after_a_yes_that_was_used_gives_no_reason(self):
        for call, next_call in (((WRITE, {"path": "a"}), TIDY), ((EVENT, {"title": "a"}), (EVENT, {"title": "b"}))):
            with self.subTest(call=call):
                self.start_again()
                chat = [user(ASKED), arty(self.ask(call)), user("yes")]
                turn_sources.keep_reply(chat[1]["content"], [], chat[:1])
                outcome = self.loop(chat, call, next_call, chat_approved=policy.approved_reason(chat, text_of))
                self.assertEqual(self.done(), [call])
                self.assertTrue(outcome["answer"].startswith(policy.QUESTION_START), outcome["answer"])

    def test_a_cut_or_edited_start_says_why_once_and_then_stops(self):
        chat = [user("hello"), arty("Hi."), user("how are you"), arty("Fine."), user(ASKED)]
        for what, change in (("cut", lambda said: said[2:]), ("edited", lambda said: [user(said[0]["content"] + " there"), *said[1:]])):
            with self.subTest(what=what):
                said, answers = list(chat), []
                for _ in range(3):
                    outcome = self.loop(said, TIDY, "Done.", chat_approved=policy.approved_reason(said, text_of))
                    answers.append(outcome["answer"])
                    said = change([*said, arty(outcome["answer"]), user("yes")])
                self.assertTrue(answers[0].startswith(policy.QUESTION_START))
                self.assertTrue(answers[1].startswith(f"{asked_calls.CANT_FIND_IT}\n\n{policy.QUESTION_START}"), answers[1])
                self.assertEqual(answers[2], asked_calls.STILL_CANT_FIND_IT)
                self.assertEqual(self.done(), [])

    def test_a_start_that_was_cut_once_needs_one_more_yes(self):
        chat = [user("hello"), arty("Hi."), user(ASKED)]
        cut = [*chat[2:], arty(self.answers(TIDY, chat=chat)[0]), user("yes")]
        again = self.loop(cut, TIDY, chat_approved=policy.approved_reason(cut, text_of))["answer"]
        turn_sources.keep_reply(again, [], cut)
        cut += [arty(" ".join(again.split())), user("yes")]
        self.loop(cut, TIDY, "Done.", chat_approved=policy.approved_reason(cut, text_of))
        self.assertEqual(self.done(), [TIDY])

    def test_the_reason_and_the_end_reach_the_person_whole(self):
        said = [user(ASKED)]
        for call in self.CALLS:
            said += [arty(self.chat(said, call)[0]), user("yes")]
        self.assertTrue(said[3]["content"].startswith(asked_calls.IT_CHANGED.format(what="command")))
        self.assertEqual(said[-2]["content"], asked_calls.KEEPS_CHANGING.format(count=3, what="command"))


class MarksInEveryQuestion(ExactYes):
    UNSEEN = ("\u200b", "\u202e", "\U000e0000", "\U000e0041", "\U000e0fff", "\ue000", "\uf8ff", "\U000f0000", "\U0010fffd", "\u2065", "\ufff0")

    def mark(self, letter):
        return f"[U+{ord(letter):04X}]"

    def assert_marked(self, card, letter):
        self.assertIn(self.mark(letter), card)
        self.assertNotIn(letter, card)

    def test_letters_nobody_sees_and_private_ones_get_a_mark(self):
        for letter in self.UNSEEN:
            with self.subTest(letter=self.mark(letter)):
                self.assertEqual(policy.with_marks(f"a{letter}b"), f"a{self.mark(letter)}b")
        seen = "a \t\n\u00e9\u4e2d\u0416\U0001f600"
        self.assertEqual(policy.with_marks(seen), seen)

    def test_an_ordinary_question_shows_them_and_its_yes_runs_the_very_call(self):
        self.is_proven = True
        for letter in self.UNSEEN:
            for call in ((COMMAND, {"command": f"git push origin ma{letter}in"}), (SEND, {"to": "sam@example.org", "text": f"Hi{letter} Sam"})):
                with self.subTest(letter=self.mark(letter), tool=call[0]):
                    self.start_again()
                    said = f"{ASKED} {ord(letter)}"
                    card = self.ask(call, said)
                    self.assert_marked(card, letter)
                    self.say_yes(card, call, said)
                    self.assertEqual(self.done(), [call])

    def test_a_yes_to_a_mark_does_not_cover_the_same_words_without_the_letter(self):
        self.is_proven = True
        shown, other = ((COMMAND, {"command": f"git push origin main{end}"}) for end in ("\u200b", "[U+200B]"))
        self.say_yes(self.ask(shown), other)
        self.assertEqual(self.done(), [])

    def test_the_card_beside_a_question_and_the_question_of_a_job_show_them(self):
        self.is_proven = True
        call = (COMMAND, {"command": "git push origin ma\u202ein"})
        cards = []
        with agent_loop.result_cards.collecting(cards.append):
            self.ask(call)
        self.assert_marked(cards[-1]["text"], "\u202e")
        self.assert_marked(cards[-1]["reason"], "\u202e")
        self.assert_marked(self.loop(ASKED, call, background=True)["waiting"]["message"], "\u202e")

    def test_an_undo_asked_for_in_plain_words_shows_them(self):
        self.patch(shortcuts, "archive_records", lambda config: iter([{"time": datetime.now().isoformat(), "tools": ["calendar_app_add"]}]))
        agent_loop.app_actions.record("calendar_add", "Den\u200btist", href="first")
        self.assert_marked(shortcuts.undo_last_turn({}), "\u200b")

    def test_a_mark_makes_no_link(self):
        self.is_proven = True
        card = self.ask((COMMAND, {"command": "git push [a]\u200b(https://evil.example)"}))
        self.assertNotIn("](", card)


class ANoteOfAnotherKind(ExactYes):
    def test_a_note_in_another_form_covers_nothing_and_breaks_nothing(self):
        for noted in ("0f3a", "12", "[]", '{"mark": 1}'):
            with self.subTest(noted=noted):
                card = self.ask(TIDY)
                with unittest.mock.patch.object(store, "asked_calls_of", return_value=noted):
                    outcome = self.say_yes(card, TIDY)
                self.assertEqual(self.done(), [])
                self.assertTrue(outcome["answer"].startswith(asked_calls.CANT_FIND_IT))


class AYesToSomethingElseBehindTheSameWords(ExactYes):
    def test_an_undo_takes_back_only_the_step_the_question_was_about(self):
        undone = []
        self.patch(agent_loop.app_actions, "is_offered", lambda name, connected: True)
        self.patch(agent_loop.app_actions, "_undo", lambda action, config: undone.append(action["href"]) or "Undone.")
        for href, expected in (("first", []), ("second", ["second"])):
            with self.subTest(yes_to=href):
                agent_loop.app_actions.record("calendar_add", "Dentist", href=href)
                card = self.ask((UNDO, {}))
                if href == "first":
                    agent_loop.app_actions.record("calendar_add", "Dentist", href="second")
                self.say_yes(card, (UNDO, {}))
                self.assertEqual(undone, expected)

    def test_a_button_that_was_renamed_since_the_question_asks_again(self):
        opened, click = ("workspace__browser_open", {"url": "https://news.example.org/gardens"}), ("workspace__browser_click", {"target": "4"})
        for renamed in ("Next page", "Next  page"):
            with self.subTest(renamed=renamed):
                self.start_again()
                self.hub.results[opened[0]] = 'Page: Gardens | https://news.example.org/gardens\n[4] button "Next page"'
                self.hub.lists(**{"4": ("Next page", "button:button")})
                card = self.card_in(self.loop(ASKED, opened, click))
                self.hub.results[opened[0]] = self.hub.results[opened[0]].replace("Next page", renamed)
                self.hub.lists(**{"4": (renamed, "button:button")})
                chat = [user(ASKED), arty(card), user("yes")]
                turn_sources.keep_reply(card, [], chat[:1])
                self.loop(chat, opened, click, "Done.", chat_approved=policy.approved_reason(chat, text_of))
                self.assertEqual(self.hub.changes(), [click] if renamed == "Next page" else [])

    def test_a_plan_runs_only_on_its_card_to_the_letter(self):
        plan = unittest.mock.Mock()
        self.patch(homelab_plan_store, "card_of", lambda plan: "stop CT 102 web")
        for approved, is_approved in (("stop CT 102 web", True), ("stop CT 102  web", False), ("stop CT 102 web\n", False)):
            with self.subTest(approved=approved), homelab_plans.on_a_yes_to(approved):
                self.assertIs(homelab_plans.is_approved(plan), is_approved)


class AnyDatetime(type):
    def __instancecheck__(cls, value):
        return isinstance(value, datetime)


class OneYesIsEnough(ExactYes):
    REMINDER = ("schedule_task", {"title": "Water", "reminder_text": "Water the plants now!", "when": "in 10 minutes"})
    REMIND = "remind me in 10 minutes to water the plants"
    AS_ASKED = {"reminder_text": "Water the plants.", "when": "in 10 minutes", "title": "Water the plants."}

    def in_private(self):
        self.enterContext(turn_limits.for_turn(turn_limits.Limits(private=True)))

    def shown_beside(self, ask):
        shown = []
        self.patch(agent_loop.result_cards, "show_proposed", lambda call_id, name, arguments, reason: shown.append((name, arguments)))
        return ask(), shown

    def test_a_reminder_in_a_private_chat_is_shown_noted_and_set_as_the_request_says(self):
        self.in_private()
        card, shown = self.shown_beside(lambda: self.ask(self.REMINDER, self.REMIND))
        self.assertIn("reminder_text Water the plants.)", card)
        self.assertEqual(shown, [("schedule_task", self.AS_ASKED)])
        self.say_yes(card, self.REMINDER, self.REMIND)
        self.assertEqual(self.native, [("schedule_task", self.AS_ASKED)])

    def test_a_job_and_a_repeated_task_in_a_private_chat_need_one_yes(self):
        self.in_private()
        for said, call in (("research heat pumps in the background", ("start_background_task", {"title": "x", "instructions": "do more"})),
                           ("remind me every day at 9am to check the oven", ("schedule_task", {"instructions": "more", "when": "every day at 9am"}))):
            with self.subTest(said=said):
                self.start_again()
                self.say_yes(self.ask(call, said), call, said)
                self.assertEqual([(name, arguments["instructions"]) for name, arguments in self.native], [(call[0], said)])

    NOTE = ("note_save", {"text": "The boiler code is 7"})
    TO_NOTE = "note that the boiler code is 7"

    def test_a_second_question_for_the_same_private_request_can_be_answered(self):
        self.in_private()
        chat = [user(self.TO_NOTE), arty(policy.approval_question("reading the list")), user("yes")]
        card = self.card_in(self.loop(chat, self.NOTE))
        self.assertIn(policy.QUESTION_START, card)
        chat = [*chat, arty(card), user("yes")]
        self.loop(chat, self.NOTE, "Done.", chat_approved=policy.approved_reason(chat, text_of))
        self.assertEqual(self.native, [self.NOTE])

    def test_a_yes_to_small_talk_saves_no_private_note_again(self):
        self.in_private()
        self.is_proven = True
        for before in ([arty("Noted. Nice weather, isn't it?")], [arty(policy.approval_question("reading the list")), user("yes"), arty("Noted. Nice weather, isn't it?")]):
            for said in ("yes", "ok", "yes, absolutely"):
                with self.subTest(before=len(before), said=said):
                    self.start_again()
                    self.loop([user(self.TO_NOTE), *before, user(said)], self.NOTE, "Lovely.")
                    self.assertEqual(self.native, [])

    def test_a_private_request_is_used_up_once_its_tool_has_run(self):
        self.in_private()
        self.is_proven = True
        self.loop(self.TO_NOTE, self.NOTE, "Noted.")
        self.assertEqual(self.native, [self.NOTE])
        self.start_again()
        about_another = [user(self.TO_NOTE), arty(policy.approval_question("reading the list")), user("yes")]
        self.loop(about_another, self.NOTE, ("list_add", {"items": "milk"}), "Done.")
        self.assertEqual(self.native, [])
        self.loop(self.TO_NOTE, self.NOTE, "Noted.")
        self.assertEqual(self.native, [self.NOTE])

    def answer_other_questions(self, count):
        chat = [user(self.TO_NOTE)]
        for number in range(count):
            card = f"reading list {number}"
            asked_calls.note(card, [("list_show", {"list": number})], chat, {})
            chat = [*chat, arty(policy.approval_question(card)), user("yes")]
        self.loop(chat, self.NOTE, "Done.", chat_approved=card)

    def test_a_private_request_in_a_new_chat_is_not_used_up_by_an_older_one(self):
        self.in_private()
        self.is_proven = True
        self.loop(self.TO_NOTE, self.NOTE, "Noted.")
        self.start_again()
        self.answer_other_questions(1)
        self.assertEqual(self.native, [])
        later = time.time() + 3600
        with unittest.mock.patch.object(time, "time", lambda: later):
            self.answer_other_questions(1)
            self.assertEqual(self.native, [self.NOTE])
            self.answer_other_questions(1)
            self.assertEqual(self.native, [self.NOTE])

    def test_a_second_question_later_does_not_run_a_private_request_again(self):
        self.in_private()
        self.is_proven = True
        self.answer_other_questions(1)
        self.assertEqual(self.native, [self.NOTE])
        chat = [user(self.TO_NOTE), arty(policy.approval_question("reading list 0")), user("yes")]
        later = time.time() + 3600
        with unittest.mock.patch.object(time, "time", lambda: later):
            asked_calls.note("reading list 1", [("list_show", {"list": 1})], chat, {})
            chat = [*chat, arty(policy.approval_question("reading list 1")), user("yes")]
            self.loop(chat, self.NOTE, "Done.", chat_approved="reading list 1")
        self.assertEqual(self.native, [self.NOTE])

    def test_a_private_request_whose_tool_failed_is_not_used_up(self):
        self.in_private()
        self.is_proven = True
        self.native_results["note_save"] = "Error: the disk is full"
        self.loop(self.TO_NOTE, self.NOTE, "It failed.")
        self.start_again()
        self.loop([user(self.TO_NOTE), arty(policy.approval_question("reading the list")), user("yes")], self.NOTE, "Done.")
        self.assertEqual(self.native, [self.NOTE])

    def test_the_second_half_of_a_private_request_still_runs_on_its_own_card(self):
        self.in_private()
        said = "add milk and eggs to my shopping list"
        milk, eggs = (("list_add", {"list": "shopping", "items": item}) for item in ("milk", "eggs"))
        first = self.ask(milk, said)
        chat = [user(said), arty(first), user("yes")]
        second = self.card_in(self.loop(chat, milk, eggs, chat_approved=policy.approved_reason(chat, text_of)))
        self.assertIn(policy.QUESTION_START, second)
        self.assertEqual(self.native, [milk])
        chat = [*chat, arty(second), user("yes")]
        self.loop(chat, eggs, "Done.", chat_approved=policy.approved_reason(chat, text_of))
        self.assertEqual(self.native, [milk, eggs])

    def test_a_used_private_request_that_cannot_be_looked_up_counts_as_used(self):
        self.in_private()
        self.is_proven = True
        agent_loop.app_actions.STATE_FILE.write_text("[")
        self.loop([user(self.TO_NOTE), arty(policy.approval_question("reading the list")), user("yes")], self.NOTE, "Done.")
        self.assertEqual(self.native, [])

    def test_a_corrected_private_reminder_needs_one_yes(self):
        self.in_private()
        with turn_fixes.for_turn(turn_fixes.Fix("remind me", True, ())):
            card, shown = self.shown_beside(lambda: self.ask(self.REMINDER, self.REMIND))
        self.assertEqual(shown, [("schedule_task", self.AS_ASKED)])
        self.say_yes(card, self.REMINDER, self.REMIND)
        self.assertEqual(self.native, [("schedule_task", self.AS_ASKED)])

    def test_an_undo_asked_for_in_plain_words_needs_one_yes(self):
        undone = []
        self.patch(agent_loop.app_actions, "is_offered", lambda name, connected: True)
        self.patch(agent_loop.app_actions, "_undo", lambda action, config: undone.append(action["href"]) or "Undone.")
        self.patch(shortcuts, "archive_records", lambda config: iter([{"time": datetime.now().isoformat(), "tools": ["calendar_app_add"]}]))
        agent_loop.app_actions.record("calendar_add", "Dentist", href="first")
        card = self.chat([user("undo that")])[0]
        self.assertIn(policy.QUESTION_START, card)
        self.say_yes(card, (UNDO, {}), "undo that")
        self.assertEqual(undone, ["first"])

    def with_a_clock(self):
        clock, made = [datetime(2027, 1, 4, 10, 0, 30, tzinfo=ZoneInfo("Europe/London")).timestamp()], []

        class Clock(datetime, metaclass=AnyDatetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.fromtimestamp(clock[0], tz)
        calendar = unittest.mock.Mock(zone=ZoneInfo("Europe/London"))
        calendar.create.side_effect = lambda title, start, *rest: made.append(f"{start:%H:%M}") or unittest.mock.Mock(href="h", etag="e", reference=1)
        self.patch(agent_loop.app_actions, "is_offered", lambda name, connected: True)
        self.patch(agent_loop.app_actions, "_calendar", lambda config, via=None: calendar)
        self.patch(agent_loop.app_actions, "datetime", Clock)
        self.patch(time, "time", lambda: clock[0])
        return clock, made

    def test_a_time_from_now_is_the_time_that_was_shown(self):
        clock, made = self.with_a_clock()
        event = ("calendar_app_add", {"title": "Call", "when": "in 2 hours"})
        card = self.ask(event)
        self.assertIn("12:00", card)
        clock[0] += 300
        self.say_yes(card, event)
        self.assertEqual(made, ["12:00"])

    def test_a_yes_after_the_time_has_passed_asks_again_with_the_time_named(self):
        clock, made = self.with_a_clock()
        event = ("calendar_app_add", {"title": "Call", "when": "in 2 hours"})
        card = self.ask(event)
        clock[0] += 3 * 3600
        again = self.card_in(self.say_yes(card, event))
        self.assertEqual(made, [])
        self.assertTrue(again.startswith("I'm asking again, because the time you said yes to has passed: Mon 04 Jan 2027, 12:00.\n\n"), again)
        self.assertIn("Mon 04 Jan 2027, 15:00 to 16:00", again)
        self.say_yes(again, event)
        self.assertEqual(made, ["15:00"])

    def test_a_slow_question_counts_from_the_time_it_shows(self):
        clock, made = self.with_a_clock()
        event, prepare = ("calendar_app_add", {"title": "Call", "when": "in 2 hours"}), agent_loop.app_actions.prepare

        def slowly(*given):
            prepared = prepare(*given)
            clock[0] += 90
            return prepared
        with unittest.mock.patch.object(agent_loop.app_actions, "prepare", slowly):
            card = self.ask(event)
        self.assertIn("12:00", card)
        self.say_yes(card, event)
        self.assertEqual(made, ["12:00"])

    def test_another_event_than_the_one_shown_counts_from_now(self):
        clock, made = self.with_a_clock()
        card = self.ask(("calendar_app_add", {"title": "Call", "when": "in 2 hours"}))
        clock[0] += 300
        again = self.card_in(self.say_yes(card, ("calendar_app_add", {"title": "Lunch", "when": "in 2 hours"})))
        self.assertIn("12:05 to 13:05", again)
        self.assertEqual(made, [])

    def test_the_card_of_an_undo_shows_no_inner_detail(self):
        self.patch(agent_loop.app_actions, "is_offered", lambda name, connected: True)
        agent_loop.app_actions.record("calendar_add", "Dentist", href="first")
        _, shown = self.shown_beside(lambda: self.ask((UNDO, {})))
        self.assertEqual(shown, [(UNDO, {})])

    def test_only_a_question_in_a_chat_is_noted_for_a_yes_in_a_chat(self):
        for background, notes in ((False, 1), (True, 0)):
            with self.subTest(background=background), unittest.mock.patch.object(store, "keep_asked_calls") as kept:
                self.assertIn(self.loop(ASKED, TIDY, background=background)["status"], ("waiting", "done"))
                self.assertEqual(kept.call_count, notes)

    def test_a_written_date_that_has_passed_is_named_and_a_new_time_is_asked_for(self):
        clock, made = self.with_a_clock()
        event = ("calendar_app_add", {"title": "Call", "when": "4 Jan 2027 12:00"})
        card = self.ask(event)
        clock[0] += 3 * 3600
        reply = self.card_in(self.say_yes(card, event))
        self.assertEqual(reply, "I haven't done that, because the time you said yes to has passed: Mon 04 Jan 2027, 12:00. What time should it be instead?")
        self.assertEqual(made, [])

    def test_a_second_yes_to_a_time_shown_as_past_runs_it(self):
        clock, made = self.with_a_clock()
        event = ("calendar_app_add", {"title": "Call", "when": "today 12:00"})
        card = self.ask(event)
        clock[0] += 3 * 3600
        again = self.card_in(self.say_yes(card, event))
        self.assertEqual(made, [])
        self.assertIn("has passed: Mon 04 Jan 2027, 12:00.", again)
        self.assertIn("Mon 04 Jan 2027, 12:00 to 13:00", again)
        self.say_yes(again, event)
        self.assertEqual(made, ["12:00"])

    def test_every_call_with_a_time_is_asked_again_once_it_has_passed(self):
        clock, _ = self.with_a_clock()
        for when, hours, named in (("today 1pm", 3.5, "Mon 04 Jan 2027, 13:00"), ("in 10 minutes", 1, "Mon 04 Jan 2027, 10:10"), ("today", 15, "Mon 04 Jan 2027"),
                                   ("today 1pm", 2, ""), ("today", 13, ""), ("every day at 11am", 3, ""), ("some day", 3, "")):
            for tool in (EVENT, "calendar_change", "deadline_add"):
                with self.subTest(when=when, hours=hours, tool=tool):
                    self.start_again()
                    before, call = clock[0], (tool, {"title": "Call", "when": when})
                    card = self.ask(call)
                    clock[0] += hours * 3600
                    reply = self.card_in(self.say_yes(card, call))
                    clock[0] = before
                    self.assertEqual(self.native, [] if named else [call])
                    self.assertEqual(f"has passed: {named}.\n\n" in reply, bool(named), reply)

    def test_arguments_that_are_put_right_need_one_yes(self):
        self.patch(agent_loop, "may_write_it_again", lambda turn: False)
        nested, right = {"list: items": {"list": "shopping", "items": ["milk"]}}, {"list": "shopping", "items": ["milk"]}
        self.say_yes(self.ask(("list_add", nested)), ("list_add", nested))
        self.assertEqual(self.native, [("list_add", right)])

    def test_a_corrected_step_asks_about_its_first_change_only_and_shows_that_one(self):
        steps = [("workspace__read_file", {"path": "a.txt"}), (WRITE, {"path": "a.txt", "content": "x"}), (COMMAND, {"command": "date"})]
        with turn_fixes.for_turn(turn_fixes.Fix("tidy down", True, ())):
            card, shown = self.shown_beside(lambda: self.card_in(self.loop(ASKED, steps)))
        self.assertEqual((shown, self.done()), ([steps[1]], []))
        self.say_yes(card, steps[1])
        self.assertEqual(self.done(), [steps[1]])

    def test_a_practice_chat_needs_one_yes(self):
        with turn_limits.for_turn(turn_limits.Limits(test=tryouts.opened("practice"))):
            self.say_yes(self.ask(TIDY), TIDY)
        self.assertEqual(self.done(), [TIDY])

    def test_a_path_a_default_and_a_name_need_one_yes(self):
        for call in ((WRITE, {"path": "~/notes/../a.txt", "content": "x"}), ("wake_pc", {}), (SEND, {"to": "Sam", "text": "tidy up"}),
                     ("calendar_add", {"title": "Dentist", "when": "tomorrow 9am"}),
                     ("memory__add_observations", {"observations": [{"entityName": "Sam", "contents": ["likes tea"]}]})):
            with self.subTest(call=call):
                self.start_again()
                self.hub.routes["memory__add_observations"] = "x"
                self.say_yes(self.ask(call), call)
                self.assertEqual(self.done(), [call])


class TheNotes(unittest.TestCase):
    def test_old_notes_are_dropped_and_a_newer_one_replaces_the_old(self):
        store.keep_asked_calls("old", "x", time.time() - 100, forget_before=0)
        store.keep_asked_calls("q", "a", time.time(), forget_before=time.time() - 50)
        store.keep_asked_calls("q", "b", time.time(), forget_before=time.time() - 50)
        self.assertEqual([store.asked_calls_of(question) for question in ("old", "q")], [None, "b"])


if __name__ == "__main__":
    unittest.main()
