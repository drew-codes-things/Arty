import sys
import types
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import picture_programs  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import arty, user  # noqa: E402
from test_owner_named import Beside  # noqa: E402
from test_words_that_send import CALENDAR, COMMAND, DELETION, LIST, OFFERS, REMINDER, STEPS  # noqa: E402

import agent_loop  # noqa: E402
import archive  # noqa: E402
import app_actions  # noqa: E402
import date_gap  # noqa: E402
import held_actions  # noqa: E402
import short_yes  # noqa: E402
import tool_outcome  # noqa: E402
import turn_sources  # noqa: E402
import yes_covers  # noqa: E402

EGGS, CHEESE = (("list_add", {"list": "shopping", "items": item}) for item in ("eggs", "cheese"))
RUNS, CLOSES, ASKS_AGAIN = "runs", "closes", "asks again"
ANSWERS = {
    RUNS: (
        "yes", "Yes!", "yes please", "ok", "sure", "go ahead", "do it", "please do", "yes, do it", "yes yes", "ja", "Ja, bitte!", "klar", "gerne", "mach das", "ja, mach mal", "in Ordnung",
        "oui", "Oui !", "d'accord", "s\u00ed", "\u00a1S\u00ed!", "si", "vale", "\U0001f44d"),
    CLOSES: (
        "no", "No!", "nope", "never", "Never!", "no way", "No way.", "do not do it", "don't do it", "don\u2019t do that", "please don't", "no, never", "no thanks", "not now", "absolutely not", "rather not",
        "never mind", "forget it", "leave it", "stop", "nein", "Nein, danke", "nie", "niemals", "auf keinen Fall", "lieber nicht", "mach das nicht", "nein, mach es nicht", "lass es", "jetzt nicht",
        "non", "non merci", "jamais", "surtout pas", "ne le fais pas", "ne fais pas \u00e7a", "pas question", "laisse tomber", "pas maintenant",
        "nunca", "jam\u00e1s", "jamas", "no, gracias", "no lo hagas", "ni hablar", "de ninguna manera", "mejor no", "d\u00e9jalo", "ahora no", "\U0001f44e", "\u274c", ":-1:"),
    ASKS_AGAIN: (
        "yes - if it is safe", "yes, if it's safe", "ok, but only if it is cheap", "only if you are sure", "yes no", "no yes", "no... yes", "yes but wait", "yes, unless Sam did it", "maybe", "maybe later",
        "I don't know", "what do you think?", "why?", "yes?", "is it safe?", "yes to the other thing", "let me think", "hm", "I already bought some", "again", "thanks",
        "ja, wenn es sicher ist", "ja, aber erst sp\u00e4ter", "ja, falls das geht", "vielleicht", "ich wei\u00df nicht", "ist das sicher?", "ja nein",
        "oui, si c'est s\u00fbr", "oui mais pas tout", "peut-\u00eatre", "je ne sais pas", "oui, seulement demain", "oui non",
        "s\u00ed, si es seguro", "s\u00ed, pero luego", "quiz\u00e1s", "no s\u00e9", "s\u00ed, solo si es barato", "tal vez", "s\u00ed no"),
}
ORDINARY_YESES = (
    "yes pls", "ok plz", "let's do it", "yes, let's do it", "Let\u2019s do it!", "yes you can", "yes, you can", "that works", "yes, that works", "oh sure", "yes, you can add milk",
    "sure thing", "yeah", "yesss", "yes thanks", "yes, thank you so much", "yes please arty", "yes Arty", "hey arty, yes please", "oh yes", "yes indeed", "certainly", "by all means", "sounds great", "good idea",
    "yes, good idea", "that would be great", "yes that would be great", "cheers, yes", "yes cheers", "thanks, yes", "perfect, thanks", "yes \U0001f642",
    "yes, add milk", "yes add it", "yes, add milk please", "yes please add it", "yes, put it on my list", "yes, go ahead and add it", "yes, add milk to my shopping list",
    "ja, danke", "ja, vielen Dank", "sehr gerne", "auf jeden Fall", "ja, gute Idee", "selbstverst\u00e4ndlich", "ja, setz Milch auf die Liste", "ja, f\u00fcg Milch hinzu",
    "oui merci", "oui, s'il te pla\u00eet", "oui s\u2019il vous pla\u00eet", "oui, vas-y", "bien s\u00fbr", "d'accord, merci", "\u00e7a marche", "avec plaisir", "volontiers", "oui, bonne id\u00e9e", "merci, oui",
    "oui, ajoute-le", "oui, ajoute du lait",
    "s\u00ed, por favor", "si por favor", "s\u00ed, gracias", "vale, gracias", "claro", "claro que s\u00ed", "por supuesto", "adelante", "s\u00ed, hazlo", "de acuerdo", "perfecto, gracias", "s\u00ed, buena idea",
    "s\u00ed, a\u00f1ade leche", "s\u00ed, a\u00f1\u00e1dela")
LOOKS_LIKE_A_YES = (
    "yeah right", "Yeah, right!", "oh yeah right", "sure, right", "could you add milk later", "add milk later", "yes, add milk later", "yes, add it tomorrow", "yes, add bread", "yes, but not milk",
    "yes, delete the list", "yes, add it to the packing list", "yes, the other one", "yes, that was funny", "Sam said yes", "you could add milk", "thanks", "thanks, great", "danke, passt",
    "ja, setz Milch sp\u00e4ter auf die Liste", "ja, aber nicht Milch", "oui, ajoute-le plus tard", "oui, mais pas de lait", "s\u00ed, a\u00f1\u00e1dela luego", "s\u00ed, pero no leche", "gracias", "merci")
BY_A_PROMISE = (
    "Say yes and I'll add them.", "Just say yes and I'll add them.", "Give me a yes and I'll add them.", "If you say ok, I'll add them.", "I can add the eggs. Just say the word.",
    "Eggs are missing too. I'll add them on your yes.", "Let me know if I should add the eggs.")
NEVER_STARTED = (
    "Tool unavailable: <urlopen error [Errno 111] Connection refused>", "Tool unavailable: <urlopen error [Errno -2] Name or service not known>", "Tool unavailable: <urlopen error [Errno 113] No route to host>",
    "unknown tool workspace__run_command", "Refused: that folder is private.", "Blocked: not allowed here.", "Not run: the machine is paused.", "Tool error 403: not allowed",
    "exit code 127\nbash: line 1: rm: command not found", "exit code 126\nbash: line 1: rm: Permission denied")
MAY_HAVE_RUN = (
    "exit code 124\ntimed out", "exit code 1\nrm: cannot remove", "exit code 137", "exit code 255\ncannot reach the desktop machine", "Tool error 500: broken", "Tool error 502: Bad Gateway",
    "Tool error 503: Service Unavailable", "Tool error 504: 504 Gateway Time-out", "Tool error: no such machine", "Tool error: timed out", "Tool unavailable: timed out",
    "Tool unavailable: Remote end closed connection without response", "Tool unavailable: <urlopen error [Errno 104] Connection reset by peer>")
TABLE = [(said, outcome) for outcome, answers in ANSWERS.items() for said in answers]
SHORT_ASK = "Shall I add milk to your shopping list? Please just say yes or no."
LONGEST_SHORT_ASK = 120
AGAIN = ("again", "do it again", "yes, again", "once more please", "nochmal", "mach das noch einmal", "encore une fois", "otra vez", "hazlo otra vez")


class AnOffer(Beside):
    def setUp(self):
        super().setUp()
        self.hub.routes.update({STEPS[COMMAND][0]: "x"})
        self.enterContext(picture_programs.only())

    def did(self):
        return (*self.native, *self.hub.changes())

    def say(self, messages, step):
        self.native.clear()
        self.hub.calls.clear()
        reply = self.chat(messages, step, "Done.")[0]
        turn_sources.keep_reply(reply, [], messages)
        return reply

    def offered(self, offer):
        app_actions.STATE_FILE.unlink(missing_ok=True)
        before = [user("what do you think?")]
        turn_sources.keep_reply(offer, [], before)
        return [*before, arty(offer)]

    def outcome(self, reply, step):
        if did := self.did():
            self.assertEqual(did, (step,))
            return RUNS
        return ASKS_AGAIN if "?" in reply else CLOSES


class TheTable(AnOffer):
    def test_there_are_enough_answers(self):
        said = [answer for answer, _ in TABLE]
        self.assertEqual(len(set(said)), len(said))
        self.assertGreaterEqual(len(said), 80)

    def assert_answers(self, kind):
        offer = self.offered(OFFERS[kind])
        for said, outcome in TABLE:
            with self.subTest(kind=kind, said=said):
                app_actions.STATE_FILE.unlink(missing_ok=True)
                reply = self.say([*offer, user(said)], STEPS[kind])
                self.assertEqual(self.outcome(reply, STEPS[kind]), outcome, reply)

    def test_an_offered_list_step(self):
        self.assert_answers(LIST)

    def test_an_ordinary_yes_runs_an_offered_list_step_at_once(self):
        self.assert_each(ORDINARY_YESES, RUNS)

    def test_what_only_looks_like_a_yes_does_not(self):
        self.assert_each(LOOKS_LIKE_A_YES, ASKS_AGAIN)

    def assert_each(self, answers, outcome):
        offer = self.offered(OFFERS[LIST])
        for said in answers:
            with self.subTest(said=said):
                app_actions.STATE_FILE.unlink(missing_ok=True)
                reply = self.say([*offer, user(said)], STEPS[LIST])
                self.assertEqual(self.outcome(reply, STEPS[LIST]), outcome, reply)

    def test_an_offered_command(self):
        self.assert_answers(COMMAND)

    def test_an_offered_event(self):
        self.assert_answers(CALENDAR)


class AnUnclearAnswer(AnOffer):
    def test_it_asks_again_in_one_short_line_and_a_yes_to_that_runs_it_once(self):
        messages = [*self.offered(OFFERS[LIST]), user("I don't know")]
        asked = self.say(messages, STEPS[LIST])
        self.assertEqual(asked, SHORT_ASK)
        self.assertLess(len(asked), LONGEST_SHORT_ASK)
        self.say([*messages, arty(asked), user("yes")], STEPS[LIST])
        self.assertEqual(self.did(), (STEPS[LIST],))

    def test_another_step_than_the_offered_one_asks_with_its_own_card(self):
        reply = self.say([*self.offered(OFFERS[LIST]), user("thanks, eggs too")], ("list_add", {"list": "shopping", "items": "eggs"}))
        self.assertEqual(self.did(), ())
        self.assertIn(self.ASKS, reply)
        self.assertIn("eggs", reply)

    def test_an_order_of_its_own_is_no_answer(self):
        eggs = ("list_add", {"list": "shopping", "items": "eggs"})
        for said in ("add eggs instead", "please put eggs on my shopping list and thanks", "Setz Eier und eggs auf die Einkaufsliste"):
            with self.subTest(said=said), unittest.mock.patch.object(agent_loop.auto_ask, "is_no_yes_to_the_offer", wraps=agent_loop.auto_ask.is_no_yes_to_the_offer) as judged:
                self.assertFalse(judged(*eggs, agent_loop.auto_ask.Situation({}, {}, asked_alone=said, question_before=OFFERS[LIST])))

    def test_a_new_wish_beside_a_no_runs_as_an_order(self):
        for said, step, outcome in (
                ("no, add cheese", CHEESE, RUNS), ("No thanks, add cheese to my shopping list", CHEESE, RUNS), ("nein, setz cheese auf die Liste", CHEESE, RUNS), ("no, add milk", STEPS[LIST], ASKS_AGAIN),
                ("no, add cheese", ("list_add", {"list": "shopping", "items": "milk, cheese"}), ASKS_AGAIN), ("no, don't add cheese", CHEESE, ASKS_AGAIN), ("no, never add cheese", CHEESE, ASKS_AGAIN)):
            with self.subTest(said=said, step=step):
                self.assertEqual(self.outcome(self.say([*self.offered(OFFERS[LIST]), user(said)], step), step), outcome)

    def test_naming_one_of_two_offered_things_is_no_yes_to_both(self):
        offer = "Shall I delete ~/a.txt and ~/b.txt?"
        for said, is_a_yes in (("yes, delete them", True), ("yes, delete a.txt", False), ("yes, delete b.txt", False), ("yes, delete a.txt and b.txt", True), ("yes, delete it later", False)):
            with self.subTest(said=said):
                self.assertEqual(yes_covers.answered_with_a_yes([said], [arty(offer), user(said)]) is not None, is_a_yes)

    def test_words_that_only_say_to_send_never_open_a_repeat_of_the_offer(self):
        for said, is_a_yes in (("send it tomorrow", False), ("please send it tomorrow at 8pm", False), ("send it to mum", False), ("post it tomorrow", False), ("yes, tomorrow at 8pm", True), ("yes, remind me", True)):
            with self.subTest(said=said):
                self.assertEqual(yes_covers.answered_with_a_yes([said], [arty(OFFERS[REMINDER]), user(said)]) is not None, is_a_yes)

    def test_a_wish_against_the_step_is_no_order_for_it(self):
        for said in ("drop milk", "remove milk", "add milk if it is safe", "never add milk to my shopping list"):
            with self.subTest(said=said):
                now = agent_loop.auto_ask.Situation({}, {}, asked_alone=said, question_before=OFFERS[LIST])
                self.assertTrue(agent_loop.auto_ask.is_no_yes_to_the_offer(*STEPS[LIST], now))

    def test_a_step_the_offer_was_not_about_is_left_alone(self):
        fact = ("memory__add_observations", {"observations": [{"entityName": "sister", "contents": ["moved to Leeds"]}]})
        now = agent_loop.auto_ask.Situation({}, {}, asked_alone="my sister moved to Leeds", question_before=OFFERS[LIST])
        self.assertFalse(agent_loop.auto_ask.is_no_yes_to_the_offer(*fact, now))


class HalfAYes(AnOffer):
    def test_a_sigh_runs_only_what_can_be_undone(self):
        for kind in (LIST, CALENDAR, REMINDER, COMMAND, DELETION):
            offer = self.offered(OFFERS[kind])
            for said, runs in (("oh sure", kind not in (COMMAND, DELETION)), ("Oh, sure.", kind not in (COMMAND, DELETION)), ("oh great", kind not in (COMMAND, DELETION)),
                               ("oh yes", True), ("yes you can", True), ("that works", True), ("let's do it", True), ("yes pls", True)):
                app_actions.STATE_FILE.unlink(missing_ok=True)
                with self.subTest(kind=kind, said=said):
                    reply = self.say([*offer, user(said)], STEPS[kind])
                    self.assertEqual(self.did(), (STEPS[kind],) if runs else ())
                    self.assertTrue(runs or self.ASKS in reply)


class ARefusal(AnOffer):
    def test_it_closes_the_offer_so_a_later_yes_needs_a_new_question(self):
        for kind in (LIST, COMMAND, DELETION):
            messages = [*self.offered(OFFERS[kind]), user("never")]
            closed = self.say(messages, STEPS[kind])
            with self.subTest(kind=kind):
                self.assertEqual((self.did(), closed), ((), "Done."))
                self.assertIn(self.ASKS, self.say([*messages, arty(closed), user("yes")], STEPS[kind]))
                self.assertEqual(self.did(), ())

    def test_a_no_to_a_card_is_no_answer_to_an_offer(self):
        step, asked = ("workspace__run_command", {"command": "go build ./app"}), [user("what do you think?")]
        app_actions.STATE_FILE.unlink(missing_ok=True)
        card = self.say(asked, step)
        self.assertIn(self.ASKS, card)
        self.assertIn(self.ASKS, self.say([*asked, arty(card), user("no")], step))
        self.assertEqual(self.did(), ())

    def test_it_is_a_no_and_nothing_else(self):
        for said in ANSWERS[CLOSES]:
            with self.subTest(said=said):
                self.assertTrue(short_yes.refuses(said))
        for said in (*ANSWERS[RUNS], *ANSWERS[ASKS_AGAIN], "", "no?"):
            with self.subTest(said=said):
                self.assertFalse(short_yes.refuses(said))


class OneYesOneRun(AnOffer):
    def test_the_same_yes_sent_again_runs_nothing(self):
        for kind in (LIST, COMMAND, DELETION, REMINDER, CALENDAR):
            offer = self.offered(OFFERS[kind])
            self.say([*offer, user("yes")], STEPS[kind])
            self.assertEqual(self.did(), (STEPS[kind],), kind)
            for said in ("yes", "ok", "yes please"):
                with self.subTest(kind=kind, said=said):
                    self.assertIn("I already did that", self.say([*offer, user(said)], STEPS[kind]))
                    self.assertEqual(self.did(), ())

    def test_a_later_yes_with_nothing_open_does_nothing_and_says_so(self):
        for kind in (LIST, COMMAND, DELETION, REMINDER, CALENDAR):
            messages = [*self.offered(OFFERS[kind]), user("yes")]
            messages = [*messages, arty(self.say(messages, STEPS[kind]))]
            for later in (messages, [*messages, user("thanks"), arty("You're welcome.")], messages[:-1]):
                for said in ("yes", "ja", "yes, do it", "\U0001f44d"):
                    with self.subTest(kind=kind, said=said, messages=len(later)):
                        self.assertEqual(self.say([*later, user(said)], STEPS[kind]), agent_loop.NOTHING_OPEN)
                        self.assertEqual(self.did(), ())

    def test_again_is_a_new_order_with_its_own_question(self):
        for kind in (LIST, COMMAND):
            messages = [*self.offered(OFFERS[kind]), user("yes")]
            messages = [*messages, arty(self.say(messages, STEPS[kind]))]
            for said in AGAIN:
                with self.subTest(kind=kind, said=said):
                    card = self.say([*messages, user(said)], STEPS[kind])
                    self.assertEqual(self.did(), ())
                    self.assertIn(self.ASKS, card)
            self.say([*messages, user(said), arty(card), user("yes")], STEPS[kind])
            self.assertEqual(self.did(), (STEPS[kind],))

    def test_a_new_offer_takes_a_new_yes(self):
        messages = [*self.offered(OFFERS[COMMAND]), user("yes")]
        messages = [*messages, arty(self.say(messages, STEPS[COMMAND])), user("and now?")]
        turn_sources.keep_reply(OFFERS[COMMAND], [], messages)
        self.say([*messages, arty(OFFERS[COMMAND]), user("yes")], STEPS[COMMAND])
        self.assertEqual(self.did(), (STEPS[COMMAND],))

    def test_the_same_words_offered_another_day_take_a_new_yes(self):
        messages, step = [*self.offered(OFFERS[LIST]), user("yes")], STEPS[LIST]
        now = date_gap.datetime.now().timestamp()
        for sent, runs in ((now, True), (now, False), (now + 3600, True)):
            timed = [date_gap.TimedMessage(role, "", sent) for role in ("user", "assistant", "user")]
            with self.subTest(sent=sent - now), unittest.mock.patch.object(date_gap, "turn_messages", return_value=timed):
                self.say(messages, step)
                self.assertEqual(self.did(), (step,) if runs else ())

    def after_a_yes(self, kind, *more):
        messages = [*self.offered(OFFERS[kind]), user("yes")]
        return [*messages, arty(self.say(messages, STEPS[kind])), *more]

    def test_a_used_yes_does_not_stand_in_the_way_of_another_offer(self):
        for promise in BY_A_PROMISE:
            for said in ("yes please", "go ahead"):
                with self.subTest(promise=promise, said=said):
                    card = self.say([*self.after_a_yes(LIST, user("anything else?")), arty(promise), user(said)], EGGS)
                    self.assertEqual(self.did(), ())
                    self.assertIn(self.ASKS, card)

    def test_the_same_step_offered_again_in_any_words_is_open_again(self):
        for promise in ("Say yes and I'll add it once more.", "I'd be happy to add milk once more."):
            with self.subTest(promise=promise):
                self.assertIn(self.ASKS, self.say([*self.after_a_yes(LIST, user("it is gone")), arty(promise), user("yes")], STEPS[LIST]))

    def test_a_yes_that_answers_another_message_is_asked_about(self):
        messages = [*self.after_a_yes(LIST), {**user("yes"), short_yes.ANSWERS_ANOTHER: True}]
        self.assertIn(self.ASKS, self.say(messages, STEPS[LIST]))
        self.assertEqual(self.did(), ())

    def test_a_yes_after_a_failed_step_may_try_once_more(self):
        offer, step = [*self.offered(OFFERS[COMMAND]), user("yes")], STEPS[COMMAND]
        for result, tries in (*((failure, 1) for failure in NEVER_STARTED), *((failure, 0) for failure in MAY_HAVE_RUN), ("done", 0),
                              (held_actions.HELD_RESULT.format(summary="rm", seconds=10, verb="goes"), 0)):
            app_actions.STATE_FILE.unlink(missing_ok=True)
            with self.subTest(result=result), unittest.mock.patch.object(self.hub, "call", side_effect=lambda name, arguments, *_, **__: self.hub.calls.append((name, arguments)) or result):
                self.say(offer, step)
                self.assertEqual(self.hub.calls, [step])
                self.say(offer, step)
                self.assertEqual(self.hub.calls, [step] * tries)

    def test_after_an_unknown_end_it_says_so_and_asks_and_a_new_yes_runs_it_once(self):
        offer, step = [*self.offered(OFFERS[COMMAND]), user("yes")], STEPS[COMMAND]
        for result in MAY_HAVE_RUN:
            app_actions.STATE_FILE.unlink(missing_ok=True)
            self.hub.results[step[0]] = result
            reported = [*offer, arty(self.say(offer, step))]
            for messages in (offer, [*reported, user("yes")]):
                with self.subTest(result=result, messages=len(messages)):
                    asked = self.say(messages, step)
                    self.assertEqual(self.hub.calls, [])
                    self.assertIn("I don't know how it ended", asked)
                    self.assertTrue(asked.endswith(f"{OFFERS[COMMAND]} Please just say yes or no."), asked)
            again = [*reported, user("yes"), arty(asked), user("yes")]
            self.say(again, step)
            self.assertEqual(self.hub.calls, [step])
            self.assertIn("I don't know how it ended", self.say(again, step))
            self.assertEqual(self.hub.calls, [])

    def test_one_yes_runs_a_command_once_even_when_the_model_calls_it_again(self):
        for result, runs in (("exit code 124", 1), ("done", 1), (NEVER_STARTED[0], 2)):
            self.hub.results[STEPS[COMMAND][0]] = result
            messages = [*self.offered(OFFERS[COMMAND]), user("yes")]
            self.hub.calls.clear()
            self.chat(messages, STEPS[COMMAND], STEPS[COMMAND], "Done.")
            with self.subTest(result=result):
                self.assertEqual(self.hub.calls, [STEPS[COMMAND]] * runs)

    def test_the_same_command_with_other_settings_is_the_same_command(self):
        name, arguments = STEPS[COMMAND]
        self.hub.results[name] = "exit code 124\ntimed out"
        for other in ({"timeout_seconds": 600}, {"cwd": "~/projects"}, {"cwd": "~/projects/", "timeout_seconds": 5}, {"command": "rm  -rf ~/old"}, {"command": "rm -rf ~/old/"}, {"command": "rm -r -f ~/old"}):
            for first, second in ((arguments, {**arguments, **other}), ({**arguments, **other}, arguments)):
                messages = [*self.offered(OFFERS[COMMAND]), user("yes")]
                self.hub.calls.clear()
                self.chat(messages, (name, first), (name, second), "Done.")
                with self.subTest(first=first, second=second):
                    self.assertLessEqual(len(self.hub.calls), 1)

    def test_a_line_with_another_option_is_the_same_command(self):
        name = STEPS[COMMAND][0]
        self.hub.results[name] = "exit code 124\ntimed out"
        self.chat([*self.offered("Shall I delete ~/old?"), user("yes")], (name, {"command": "rm -r ~/old"}), (name, {"command": "rm -rf ~/old"}), "Done.")
        self.assertEqual(len(self.hub.calls), 1)

    def test_a_step_in_other_capitals_is_the_same_step(self):
        name, arguments = STEPS[LIST]
        self.native_results[name] = "Tool error: timed out"
        self.chat([*self.offered(OFFERS[LIST]), user("yes")], (name, arguments), (name, {**arguments, "items": arguments["items"].title()}), "Done.")
        self.assertEqual(len(self.did()), 1)

    def test_a_time_written_another_way_is_the_same_step(self):
        name = STEPS[CALENDAR][0]
        self.native_results[name] = "Tool error: timed out"
        for offered, first, second in (("at 7pm", "7pm", "19:00"), ("at 7pm", "19:00", "at 7 pm"), ("in 10 minutes", "in 10 minutes", "in 10 minutes"), ("every day at 7pm", "every day at 7pm", "every day at 19:00")):
            self.native.clear()
            with self.subTest(offered=offered, first=first, second=second):
                self.chat([*self.offered(f"Shall I add dinner {offered} to your calendar?"), user("yes")], *((name, {"title": "dinner", "when": when}) for when in (first, second)), "Done.")
                self.assertEqual(self.did(), ((name, {"title": "dinner", "when": first}),))

    def test_a_german_time_and_one_nobody_can_read_are_told_apart(self):
        turn = types.SimpleNamespace(offer_used_at=datetime(2026, 12, 11, 14, 0))
        for when, same, is_same in (("um 19 Uhr", "19:00", True), ("morgen um 9 Uhr", "tomorrow at 9am", True), ("um 19 Uhr", "20:00", False), ("at some point", "at some time", False)):
            with self.subTest(when=when, same=same):
                self.assertEqual(agent_loop.when_it_is(turn, when) == agent_loop.when_it_is(turn, same), is_same)
        self.assertEqual(agent_loop.when_it_is(turn, "at some point"), "at some point")

    def test_a_time_is_read_on_the_owners_clock(self):
        read, as_read = [], agent_loop.when_it_is
        for zone in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):
            read.clear()
            self.config["time_zone"] = zone
            with self.subTest(zone=zone), unittest.mock.patch.object(agent_loop, "when_it_is", side_effect=lambda turn, when: read.append(turn.offer_used_at) or as_read(turn, when)):
                self.say([*self.offered("Shall I add dinner at 7pm to your calendar?"), user("yes")], (STEPS[CALENDAR][0], {"title": "dinner", "when": "7pm"}))
                there = datetime.now(ZoneInfo(zone)).replace(tzinfo=None)
                self.assertTrue(read)
                self.assertTrue(all(timedelta() <= there - at < timedelta(minutes=5) for at in filter(None, read)) and any(read), read)

    def test_the_same_event_at_two_offered_times_is_two_steps(self):
        name, (first, second) = STEPS[CALENDAR][0], [{"title": "dinner", "when": when} for when in ("7pm", "20:00")]
        self.chat([*self.offered("Shall I add dinner at 7pm and dinner at 8pm to your calendar?"), user("yes")], (name, first), (name, second), "Done.")
        self.assertEqual(self.did(), ((name, first), (name, second)))

    def test_two_offered_lines_that_differ_in_an_option_both_run_once(self):
        name, (first, second) = STEPS[COMMAND][0], [{"command": f"pytest {option}"} for option in ("-x", "-v")]
        self.chat([*self.offered("Shall I run pytest -x and run pytest -v?"), user("yes")], (name, first), (name, second), (name, {**first, "timeout_seconds": 600}), "Done.")
        self.assertEqual(self.hub.calls, [(name, first), (name, second)])

    def test_a_missing_program_is_sure_only_for_one_plain_command(self):
        for command, result, is_sure in (
                ("foo ~/old", "bash: line 1: foo: command not found", True), ("foo ~/old", "bash: foo: Permission denied", True), ("rm ~/old; foo", "bash: line 1: foo: command not found", False),
                ("foo $(rm ~/old)", "bash: line 1: foo: command not found", False), ("foo > ~/old", "bash: line 1: foo: command not found", False),
                ("./deploy.sh", "./deploy.sh: line 3: foo: command not found", False), ("foo ~/old", "deleted ~/old\nbash: line 1: foo: command not found", False)):
            with self.subTest(command=command, result=result):
                self.assertEqual(tool_outcome.never_started("workspace__run_command", {"command": command}, f"exit code 127\n{result}"), is_sure)

    def test_a_reported_failure_and_a_go_ahead_ask_with_a_card(self):
        self.hub.results[STEPS[COMMAND][0]] = NEVER_STARTED[0]
        messages = [*self.offered(OFFERS[COMMAND]), user("yes")]
        reply = self.say(messages, STEPS[COMMAND])
        self.assertIn(self.ASKS, self.say([*messages, arty(reply), user("go ahead")], STEPS[COMMAND]))

    def test_when_one_of_two_steps_worked_the_yes_stays_used(self):
        offer = self.offered("Shall I delete ~/a.txt and ~/b.txt?")
        steps = [("workspace__run_command", {"command": f"rm ~/{name}.txt"}) for name in "ab"]
        results = iter((NEVER_STARTED[0], "done"))
        with unittest.mock.patch.object(self.hub, "call", side_effect=lambda name, arguments, *_, **__: self.hub.calls.append((name, arguments)) or next(results)):
            self.chat([*offer, user("yes")], steps, "Done.")
            self.assertEqual(self.hub.calls, steps)
            self.assertIn("I already did that", self.say([*offer, user("yes")], steps))
            self.assertEqual(self.hub.calls, [])

    def test_the_same_words_in_another_chat_take_their_own_yes(self):
        messages = [*self.offered(OFFERS[LIST]), user("yes")]
        for chat, did in (("one", (STEPS[LIST],)), ("two", (STEPS[LIST],)), ("one", ())):
            token = archive.current_chat.set(chat)
            self.addCleanup(archive.current_chat.set, "")
            with self.subTest(chat=chat):
                self.say(messages, STEPS[LIST])
                self.assertEqual(self.did(), did)
            archive.current_chat.reset(token)

    def test_one_yes_covers_every_step_of_its_offer(self):
        offer = self.offered("Shall I delete ~/a.txt and ~/b.txt?")
        steps = [("workspace__run_command", {"command": f"rm ~/{name}.txt"}) for name in "ab"]
        self.native.clear()
        self.hub.calls.clear()
        self.chat([*offer, user("yes")], *steps, "Done.")
        self.assertEqual(self.did(), tuple(steps))


if __name__ == "__main__":
    unittest.main()
