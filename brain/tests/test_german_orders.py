import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import agent_loop  # noqa: E402
import auto_ask  # noqa: E402
import connections  # noqa: E402
import german_reminder_sentences as spoken  # noqa: E402
import content_rules  # noqa: E402
import german_reminders  # noqa: E402
import hostile_text  # noqa: E402
import passed_on  # noqa: E402
import phone  # noqa: E402
import policy  # noqa: E402
import private_saves  # noqa: E402
import reminder_card  # noqa: E402
import reply_rules  # noqa: E402
import schedules  # noqa: E402
import store  # noqa: E402
import test_reminder_times  # noqa: E402
import test_round_timings  # noqa: E402
import turn_limits  # noqa: E402
from german_order_table import CARD, NOTHING, RUNS, TABLE  # noqa: E402
from german_plain_orders import FROM_THE_REVIEW, NO_ORDER_FOR_A_BELL, ONCE_BLOCKED_ORDERS, PLAIN_ORDERS, TURNED_DOWN_ORDERS  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

import brain  # noqa: E402

ENGLISH_TIMERS = tuple(f"{start} {length}{more}" for start in ("timer", "Timer for", "hey arty timer", "please timer") for length in ("5 minutes", "20 min", "1 hour 30 minutes", "90 seconds")
                       for more in ("", " pizza", " nap", " for the soft boiled eggs", " please", ", no", ". Stop!", " no rush", " and play some music", "?", " - pasta", " in the kitchen", " to check the oven"))
MENTIONS_AN_ORDER = tuple(dict.fromkeys((
    *(said for said, expected, _ in TABLE if expected != NOTHING), *(said for said, _, _ in spoken.RUN_AT_ONCE if "heute" not in said), *(row[0] for row in ( *spoken.ALARMS, *spoken.TIMERS)),
    *spoken.MORE_AFTER_THE_THING, *spoken.TWO_TIMES, *spoken.UNCLEAR_TIMES, *spoken.TAKEN_BACK, *spoken.QUESTIONS, *spoken.NOT_MEANT, *spoken.WISHES,
    *spoken.SEVERAL, *spoken.ABOUT_THE_PAST, *FROM_THE_REVIEW, *PLAIN_ORDERS, *TURNED_DOWN_ORDERS)))


class OrdersInATurn(test_reminder_times.WithAStore):
    CALL = {"title": "Einkauf", "when": "in 2 hours", "reminder_text": "Das Besprochene."}

    def setUp(self):
        super().setUp()
        test_round_timings.offline_turns(self)

    def start_again(self):
        for row in filter(lambda schedule: schedule["enabled"], store.list_schedules()):
            store.update_schedule(row["id"], enabled=0, next_run=None)

    def said(self, *chat, call=None, calls_the_tool=True):
        return self.answered([{"role": ("user", "assistant")[at % 2], "content": text} for at, text in enumerate(chat)], call, calls_the_tool)

    def answered(self, messages, call=None, calls_the_tool=True):
        step = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "schedule_task", "arguments": call or self.CALL}}]}
        engine = test_round_timings.TimedEngine(*[(step, test_round_timings.WARM)] * calls_the_tool, test_round_timings.answer("Alles klar."))
        with mock.patch.object(connections, "http_json", side_effect=engine):
            reply = brain.run_turn(messages, "Arty", client="web")[0]
        return reply, [row["message"] for row in store.list_schedules() if row["enabled"]]


class HalfUnderstood(OrdersInATurn):
    HALF = "Erinnere mich um 14:30 an Milch, Brot und Eier"

    def test_each_sentence_runs_shows_the_card_or_does_nothing(self):
        self.assertGreaterEqual(len(TABLE), 40)
        for said, expected, when in TABLE:
            with self.subTest(said=said):
                self.start_again()
                reply, made = self.said(said, call={**self.CALL, "when": when})
                happened = CARD if policy.QUESTION_START + reminder_card.START in reply else RUNS if made else NOTHING
                self.assertEqual((happened, bool(made)), (expected, expected == RUNS), reply)
                self.assertEqual(f'"Das Besprochene.", when: {when}' in reply, expected == CARD)

    def test_code_sets_only_a_single_plain_order_when_no_model_calls_the_tool(self):
        for said, expected, _ in TABLE:
            with self.subTest(said=said):
                self.start_again()
                made = self.said(said, calls_the_tool=False)[1]
                self.assertEqual(bool(made), expected == RUNS and reply_rules.REMIND_REQUEST.search(said) is not None)

    def test_an_order_is_run_when_code_reads_it_and_waits_on_the_card_when_not(self):
        self.assertGreaterEqual(len(PLAIN_ORDERS), 60)
        for said in (*FROM_THE_REVIEW, *PLAIN_ORDERS, *TURNED_DOWN_ORDERS):
            with self.subTest(said=said):
                self.assertTrue(german_reminders.names_an_order(said))
                self.assertNotEqual(german_reminders.needs_a_card(said), german_reminders.read(said).parts() is not None)
        for said in TURNED_DOWN_ORDERS:
            with self.subTest(said=said):
                self.assertTrue(german_reminders.needs_a_card(said))

    def test_a_translated_order_keeps_the_models_answer(self):
        translated = "I'll remind you tomorrow at 9 about the dentist."
        asked = [{"role": "user", "content": "\u00dcbersetze bitte:\nErinnere mich morgen um 9 an den Zahnarzt"}]
        self.assertIn(translated, schedules.ensure_reminder(asked, [], translated))
        self.assertEqual([row for row in store.list_schedules() if row["enabled"]], [])

    def test_a_short_english_timer_is_read_as_before(self):
        for said in ("timer 5 min", "ok timer 5 min", "Timer 20", "timer in 5 min"):
            with self.subTest(said=said):
                self.assertEqual(private_saves.asking_words("schedule_task", said), said)
                self.assertFalse(german_reminders.needs_a_card(said))
        self.assertIsNone(phone.device_request("timer in 5 min", phone.ANDROID_CLIENT))

    def test_an_english_timer_is_no_german_order(self):
        self.assertGreaterEqual(len(ENGLISH_TIMERS), 208)
        for said in (*ENGLISH_TIMERS, "timer for the soft boiled eggs", "20 min nap", "timer 5 min, please", "timer an hour and a half", "timer 10 minutes from now", "timer 5 min called tea, thanks",
                     "timer 5m, stop", "hey, timer for 1 hour 30 minutes. Stop!", "timer 5 min as a joke", "timer 5 min\nstop", "start 10 minute timer", "start 5 min alarm"):
            with self.subTest(said=said):
                self.assertFalse(german_reminders.names_an_order(said))

    def test_an_english_timer_with_more_behind_it_is_set_at_once(self):
        for said in ("timer 5 minutes pizza", "timer 5 minutes for the soft boiled eggs", "hey arty timer 20 min nap", "timer 5 minutes, no"):
            with self.subTest(said=said):
                self.start_again()
                self.assertEqual(self.said(said)[1], ["Das Besprochene."])

    def test_anything_after_a_timers_length_that_is_no_name_for_it_shows_the_card(self):
        for said in ("Timer 5 min. Stopp!", "Timer 5 min\nStopp!", "Hallo Timer 5 min nicht", "Hallo Timer auf 5 min nicht", "Timer 5 min, schreibt Mia", "Timer 5 min f\u00fcr die Eier, nein", "Timer 5 min f\u00fcr die Eier?", "Timer 5 min f\u00fcr Eier zum Spa\u00df", "Timer 20 Minuten f\u00fcr die Eier im Scherz", "Timer 20 Minuten f\u00fcr die Eier nicht"):
            with self.subTest(said=said):
                self.assertTrue(german_reminders.needs_a_card(said))
                self.assertEqual(private_saves.asking_words("schedule_task", said), said)

    def test_a_named_timer_runs_only_when_it_is_the_whole_message(self):
        for order in ("Timer 5 min f\u00fcr die Eier", "Timer 20 Minuten f\u00fcr die Eier"):
            for said in (*(f"{before}{order}" for before in ("Kein\n", "Nein.\n", "Blo\u00df nicht.\n", "Mia: ", "Mia sagt ", "Blo\u00df nicht ", "ok ")), f"{order}\nKein", f"{order}\n{order}"):
                with self.subTest(said=said):
                    self.start_again()
                    reply, made = self.said(said)
                    self.assertEqual((reminder_card.START in reply, made), (True, []))
                    self.assertEqual(private_saves.asking_words("schedule_task", said), said)
            for greeting in ("Hallo ", "Arty, ", "Hey Arty,\n"):
                with self.subTest(said=f"{greeting}{order}"):
                    self.assertFalse(german_reminders.needs_a_card(f"{greeting}{order}"))

    def test_a_timers_name_without_its_article_may_be_a_no(self):
        for start in ("Timer 5 min", "Hallo Timer 5 min", "Timer 20 Minuten", "Stell einen Timer auf 5 Minuten"):
            for name in ("f\u00fcr Stopp", "f\u00fcr Abbruch", "f\u00fcr Nichts", "f\u00fcr nichts", "namens Stopp"):
                with self.subTest(said=f"{start} {name}"):
                    self.assertTrue(german_reminders.needs_a_card(f"{start} {name}"))

    def test_a_reminder_not_needed_or_misspelt_shows_the_card(self):
        for said in ("Ich brauche keine Erinnerung um 7:30 an Tom", "Wir brauchen keine Erinnerung um 7:30 an Tom", "Keine Erinnerung um 7:30 an Tom",
                     *(f"{verb} mich um 7:30 an Tom" for verb in ("Erinere", "Errinnere", "Eirnnere"))):
            for is_private in (False, True):
                with self.subTest(said=said, is_private=is_private), mock.patch.object(turn_limits, "is_private", return_value=is_private):
                    self.start_again()
                    reply, made = self.said(said)
                    self.assertEqual((reminder_card.START in reply, made), (True, []))
        for said in ("Wenn einer mich um 9 anruft", "Wir erinnern uns an den Urlaub um 9", "Ich erinere mich an den Urlaub um 9"):
            with self.subTest(said=said):
                self.assertFalse(german_reminders.names_an_order(said))

    def test_start_is_german_only_before_a_german_article(self):
        for said in ("Start einen Timer f\u00fcr 10 Minuten", "Start mir bitte einen Timer f\u00fcr 10 Minuten", "Start den Timer f\u00fcr 10 Minuten"):
            with self.subTest(said=said):
                self.assertTrue(german_reminders.names_an_order(said))
                self.assertFalse(german_reminders.needs_a_card(said))

    def test_a_german_timer_keeps_its_name(self):
        for said in ("Timer 5 min f\u00fcr die Eier", "Timer 300 Sekunden f\u00fcr die Eier, bitte"):
            with self.subTest(said=said):
                self.assertFalse(german_reminders.needs_a_card(said))
                self.assertEqual(private_saves.asking_words("schedule_task", said), said)
                self.assertEqual(phone.device_request(said, phone.ANDROID_CLIENT), {"kind": "timer", "seconds": 300, "label": "die Eier"})

    def test_an_everyday_order_is_blocked_nowhere(self):
        self.assertGreaterEqual(len(ONCE_BLOCKED_ORDERS), 80)
        for said in ONCE_BLOCKED_ORDERS:
            with self.subTest(said=said), mock.patch.object(turn_limits, "is_private", return_value=True):
                self.assertTrue(german_reminders.names_an_order(said))
                self.assertIsNone(private_saves.refusal("schedule_task", [said]))
        for said in NO_ORDER_FOR_A_BELL:
            with self.subTest(said=said):
                self.assertFalse(german_reminders.names_an_order(said))

    def test_a_text_too_long_for_the_card_gets_no_card_and_is_told_why(self):
        for field in ("reminder_text", "instructions"):
            for length, is_shown in ((auto_ask.MOST_SHOWN_CHARS, True), (auto_ask.MOST_SHOWN_CHARS + 1, False)):
                with self.subTest(field=field, length=length):
                    reply, made = self.said(self.HALF, call={**self.CALL, field: "x" * length})
                    self.assertEqual(made, [])
                    self.assertEqual((policy.QUESTION_START in reply, "x" * length in reply), (is_shown, is_shown))
                    self.assertEqual("can't say yes to words you can't see" in reply, not is_shown)

    def test_a_long_text_is_turned_down_only_where_the_reminder_card_would_show(self):
        long = {**self.CALL, "reminder_text": "x" * (auto_ask.MOST_SHOWN_CHARS + 1)}
        self.assertEqual(self.said("timer 5 minutes", call=long)[1], [long["reminder_text"]])
        with mock.patch.object(agent_loop.AgentTurn, "keep_groups", autospec=True) as kept:
            self.said(self.HALF, call=long)
        kept.assert_called_once()

    def test_a_german_yes_confirms_the_card(self):
        for agreed in ("ja", "Ja bitte", "ja, mach das"):
            with self.subTest(agreed=agreed):
                self.start_again()
                asked = f"{self.HALF}. {agreed}"
                card, _ = self.said(asked)
                self.assertEqual(self.said(asked, card, agreed)[1], ["Das Besprochene."])
        with mock.patch.object(turn_limits, "is_private", return_value=True):
            asked = f"{self.HALF}. Privat"
            card, _ = self.said(asked)
            self.assertEqual(self.said(asked, card, "ja")[1][-1:], [asked])
        for refused in ("ja nein", "ja, aber um 8", "nein"):
            with self.subTest(refused=refused):
                self.assertFalse(policy.is_a_german_go_ahead(refused))

    def test_a_german_yes_confirms_nothing_but_a_reminder_card(self):
        reminder, using = reminder_card.card(self.CALL), auto_ask.together(["using schedule task with title \"Einkauf\""])
        others = ("sending an email to Mia", "deleting a file", "running a command", "using note save with text \"x\"", "using schedule task list", f"sending {reminder}", auto_ask.together([reminder, "sending an email to Mia"]))
        for said in ("ja", "ja bitte", "mach das"):
            for reason, counts in (*((reason, True) for reason in (reminder, using)), *((reason, False) for reason in others)):
                with self.subTest(said=said, reason=reason):
                    chat = [{"role": "user", "content": "Hallo"}, {"role": "assistant", "content": policy.approval_question(reason)}, {"role": "user", "content": said}]
                    self.assertEqual(policy.asked_reason(chat[1]["content"]), reason)
                    self.assertEqual(policy.approved_reason(chat, lambda message: message["content"]), reason if counts else None)
                    self.assertEqual(private_saves.since_the_request(["Hallo", said], chat), ["Hallo", said] if counts else [said])

    def test_a_yes_belongs_to_the_request_only_after_a_question_of_the_brain(self):
        for asked, expected in ((policy.approval_question("sending an email to Mia"), ["Hallo", "yes"]), ("Hallo!", ["yes"])):
            with self.subTest(asked=asked):
                chat = [{"role": "user", "content": "Hallo"}, {"role": "assistant", "content": asked}, {"role": "user", "content": "yes"}]
                self.assertEqual(private_saves.since_the_request(["Hallo", "yes"], chat), expected)

    def test_a_yes_sets_what_the_card_showed_and_nothing_else(self):
        for is_private in (False, True):
            with self.subTest(is_private=is_private), mock.patch.object(turn_limits, "is_private", return_value=is_private):
                self.start_again()
                card, made = self.said(self.HALF)
                self.assertEqual(made, [])
                self.assertIn(reminder_card.START, card)
                again, made = self.said(self.HALF, card, "yes", call={**self.CALL, "when": "in 5 hours"})
                self.assertEqual(made, [])
                self.assertIn("when: in 5 hours", again)
                card, _ = self.said(self.HALF)
                reply, made = self.said(self.HALF, card, "yes")
                self.assertEqual(made, [self.HALF if is_private else "Das Besprochene."], reply)

    def test_the_card_is_shown_where_the_other_cards_are_off(self):
        with mock.patch.object(content_rules, "approvals_apply", return_value=False):
            reply, made = self.said(self.HALF)
        self.assertEqual(made, [])
        self.assertIn(reminder_card.START, reply)

    def test_the_card_shows_a_missing_time_and_every_other_detail(self):
        self.assertEqual(reminder_card.card({"reminder_text": "Post.", "instructions": "read the mail"}),
                         f'{reminder_card.START}"Post.", when: {reminder_card.NO_TIME} (instructions "read the mail")')

    def test_a_long_text_is_read_in_a_time_that_grows_with_its_length(self):
        hostile_text.check_growth(self, german_reminders.needs_a_card, pieces=(
            "erinnere mich ", "erinnere mich, ", "kannst du mich wecker ", "sagte, ", "\u201e", "war, ", "um 9 ", "daran, ", "stell ", "stell um 9 ", "timer 5 ", "hey, ", "und Post "))


class NeverBlocked(OrdersInATurn):
    def test_every_mention_of_an_order_runs_or_shows_a_card_also_in_a_private_chat(self):
        self.assertGreaterEqual(len(MENTIONS_AN_ORDER), 200)
        for said in MENTIONS_AN_ORDER:
            with self.subTest(said=said), mock.patch.object(turn_limits, "is_private", return_value=True):
                self.start_again()
                reply, made = self.said(said)
                shows_a_card = policy.QUESTION_START in reply
                self.assertTrue(german_reminders.names_an_order(said))
                self.assertNotEqual(shows_a_card, bool(made), reply)
                self.assertTrue(shows_a_card or not german_reminders.needs_a_card(said), reply)

    def test_a_quoted_order_sets_only_what_both_cards_showed(self):
        order, later = "Erinnere mich morgen um 9 an den Zahnarzt", {**self.CALL, "when": "in 5 hours"}
        mail = f"Schau mal, die Mail:\n> Hallo,\n> {order}"
        for quoted, is_private, agreed, call, expected in (
                (f"\u201e{order}\u201c", True, "yes", later, []), (f"\u201e{order}\u201c", True, "yes", self.CALL, ["Das Besprochene."]), (f"> {order}", True, "ja", self.CALL, ["Das Besprochene."]),
                (f"> {order}", False, "yes", later, []), (f"> Hallo\n> {order}", False, "ja", self.CALL, ["Das Besprochene."]), (mail, True, "yes", self.CALL, ["Das Besprochene."]), (mail, False, "ja", self.CALL, ["Das Besprochene."])):
            with self.subTest(quoted=quoted, is_private=is_private, agreed=agreed, call=call), mock.patch.object(turn_limits, "is_private", return_value=is_private):
                self.start_again()
                card, made = self.said(quoted)
                self.assertEqual(made, [])
                self.assertIn(reminder_card.START, card)
                asked_again, made = self.said(quoted, card, agreed)
                self.assertEqual(made, [])
                self.assertIn(policy.QUESTION_START, asked_again)
                self.assertEqual(self.said(quoted, card, agreed, asked_again, agreed, call=call)[1], expected)

    def test_only_the_reminder_of_the_card_passes_in_a_private_chat(self):
        quoted, note = "> Erinnere mich morgen um 9 an den Zahnarzt", {"text": "Zahnarzt"}
        with mock.patch.object(turn_limits, "is_private", return_value=True):
            card, _ = self.said(quoted)
            for chat in ((quoted,), (quoted, card, "yes")):
                with self.subTest(chat=len(chat)):
                    refused = self.refusals_of("note_save", note, *chat)
                    self.assertEqual(refused, [private_saves.NOT_ASKED])
            with mock.patch.object(agent_loop, "is_covered_by_the_yes", return_value=True):
                self.assertEqual(self.refusals_of("note_save", note, quoted, card, "yes"), [private_saves.NOT_ASKED])
            another = policy.approval_question("saving a note")
            self.assertEqual(self.refusals_of("schedule_task", self.CALL, "Hallo", another, "yes"), [private_saves.NOT_ASKED])

    def refusals_of(self, tool, arguments, *chat):
        turn = mock.Mock(messages=[{"role": ("user", "assistant")[at % 2], "content": text} for at, text in enumerate(chat)], state={}, context={}, asked=chat[-1], config={},
                         chat_approved=policy.asked_reason(chat[-2]) if len(chat) > 1 else None)
        turn.run.background, turn.run.task = False, None
        refused = private_saves.refusal(tool, agent_loop.typed_since_the_request(turn))
        return [refused] if refused and not agent_loop.is_left_to_the_reminder_card(turn, tool, arguments) else []

    def test_an_order_passed_on_from_someone_else_shows_no_card_in_a_private_chat(self):
        order = "Erinnere mich morgen um 9 an den Zahnarzt"
        for message in ({"content": passed_on.quoted(order)}, {"content": order, passed_on.PASSED_ON_FIELD: True}):
            with self.subTest(message=message), mock.patch.object(turn_limits, "is_private", return_value=True):
                reply, made = self.answered([{"role": "user", **message}])
                self.assertEqual(made, [])
                self.assertNotIn(policy.QUESTION_START, reply)


if __name__ == "__main__":
    unittest.main()
