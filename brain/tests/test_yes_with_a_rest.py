import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import arty, user  # noqa: E402
from test_offer_answers import AnOffer  # noqa: E402

import auto_ask  # noqa: E402
import offered_times  # noqa: E402
import short_yes  # noqa: E402
import yes_covers  # noqa: E402

LISTS, REMINDERS, COMMANDS, DELETIONS = "lists", "reminders", "commands", "deletions"
KINDS = (LISTS, REMINDERS, COMMANDS, DELETIONS)
RUN = "workspace__run_command"
NAMES = {LISTS: ("milk", "eggs", "bread"), REMINDERS: ("call mum", "water plants", "buy stamps"), COMMANDS: ("old", "new", "logs"), DELETIONS: ("a", "b", "c")}
VERBS = {LISTS: "add", REMINDERS: "remind me to", COMMANDS: "rm", DELETIONS: "delete"}
CAN_BE_UNDONE = (LISTS, REMINDERS)
PLAIN = ("yes", "yes please", "yes pls", "ok", "sure", "let's do it", "yes you can", "that works", "go ahead", "yes, do it", "thanks, yes")
NAMES_ALL = ("yes, {every}", "yes, {verb} {every}", "yes, just {verb} {every} please")
NAMES_ONE = ("yes, {first}", "yes, just {first}", "yes, {verb} {first}", "yes, {last}", "ok, just {verb} {last} please", "sure, {first} please")
MEANS_ALL = ("yes, both of them", "yes, all of them", "yes, everything", "ja, beide", "ja, alle", "yes, them")
MEANS_BOTH = ("yes, both of them", "ja, beide")
RUNS_NOTHING = ("no", "", "yes, but not {first}", "yes, only {first}", "yes, the other one")
STUDY_OFFER = "Would you like me to add study sessions to your calendar on Sun 06 Dec, Sun 13 Dec, Thu 17 Dec and Sat 19 Dec?"
A_SIGH = "oh sure"
ANSWERS = (*PLAIN, *NAMES_ALL, *MEANS_ALL, *NAMES_ONE, *RUNS_NOTHING, A_SIGH)


def a_weekday_after_tomorrow():
    return f"{datetime.now() + timedelta(days=2):%A}".lower()


def joined(names):
    return " and ".join(filter(None, (", ".join(names[:-1]), names[-1])))


def offer_of(kind, names):
    return {LISTS: f"Shall I add {joined(names)} to your shopping list?", REMINDERS: f"Shall I remind you tomorrow at 8pm to {joined(names)}?",
            COMMANDS: f"Shall I run rm {' '.join(f'~/{name}' for name in names)}?", DELETIONS: f"Shall I delete {joined([f'~/{name}.txt' for name in names])}?"}[kind]


def step_of(kind, names):
    return {LISTS: ("list_add", {"list": "shopping", "items": ", ".join(names)}),
            REMINDERS: ("schedule_task", {"title": joined(names).capitalize(), "when": "tomorrow at 8pm", "reminder_text": f"{joined(names).capitalize()}."}),
            COMMANDS: (RUN, {"command": f"rm {' '.join(f'~/{name}' for name in names)}"}),
            DELETIONS: (RUN, {"command": f"rm {' '.join(f'~/{name}.txt' for name in names)}"})}[kind]


def said_about(answer, kind, names):
    return answer.format(first=names[0], last=names[-1], every=joined(names), verb=VERBS[kind])


def covers_everything(answer, kind, names):
    names_all = answer in NAMES_ALL or answer in NAMES_ONE and len(names) == 1
    means_them_all = answer in MEANS_ALL and (len(names) == 2 or len(names) > 2 and answer not in MEANS_BOTH)
    return answer in PLAIN or means_them_all or names_all or answer == A_SIGH and kind in CAN_BE_UNDONE


class AYesWithARest(AnOffer):
    def ran(self, offer, answer, kind, names, step):
        reply = self.say([*self.offered(offer), user(said_about(answer, kind, names))], step)
        return self.did(), reply

    def assert_the_table(self, kind):
        for count in (1, 2, 3):
            names = NAMES[kind][:count]
            whole = step_of(kind, names)
            for answer in ANSWERS if count > 1 else [answer for answer in ANSWERS if answer not in MEANS_ALL]:
                did, reply = self.ran(offer_of(kind, names), answer, kind, names, whole)
                with self.subTest(kind=kind, parts=count, said=said_about(answer, kind, names), reply=reply):
                    self.assertEqual(did, (whole,) if covers_everything(answer, kind, names) else ())

    def assert_a_part_runs_nothing(self, kind):
        for count in (2, 3):
            names = NAMES[kind][:count]
            for answer in (*NAMES_ONE, "yes, the first one", "the first one", "just {first}"):
                for step in (step_of(kind, [names[0]]), step_of(kind, [names[-1]]), step_of(kind, names)):
                    did, reply = self.ran(offer_of(kind, names), answer, kind, names, step)
                    with self.subTest(kind=kind, parts=count, said=said_about(answer, kind, names), step=step, reply=reply):
                        self.assertEqual(did, ())
                        self.assertIn("Which one do you mean?", reply)

    def test_there_are_enough_answers(self):
        self.assertGreaterEqual(len(set(ANSWERS)), 25)

    def test_what_runs_for_lists(self):
        self.assert_the_table(LISTS)

    def test_what_runs_for_reminders(self):
        self.assert_the_table(REMINDERS)

    def test_what_runs_for_commands(self):
        self.assert_the_table(COMMANDS)

    def test_what_runs_for_deletions(self):
        self.assert_the_table(DELETIONS)

    def test_a_part_of_an_offered_list_runs_nothing_and_asks(self):
        self.assert_a_part_runs_nothing(LISTS)

    def test_a_part_of_an_offered_reminder_runs_nothing_and_asks(self):
        self.assert_a_part_runs_nothing(REMINDERS)

    def test_a_part_of_an_offered_command_or_deletion_runs_nothing_and_asks(self):
        for kind in (COMMANDS, DELETIONS):
            self.assert_a_part_runs_nothing(kind)

    def test_one_thing_is_never_asked_which(self):
        note, event = ("note_delete", {"note_id": 2}), ("calendar_add", {"title": "Dentist", "when": "tomorrow at 9am"})
        for offer, step, answers in (
                ("Shall I add the dentist to your calendar tomorrow at 9am?", event, ("yes, add it to my calendar", "yes, the dentist", "yes, tomorrow at 9am")),
                ("Shall I delete your bank note?", note, ("yes, delete the note", "yes, the bank note", "yes, delete it")),
                ("Shall I run rm -rf ~/old?", (RUN, {"command": "rm -rf ~/old"}), ("yes, rm it", "yes, just old", "yes, run it"))):
            for said in answers:
                with self.subTest(offer=offer, said=said):
                    reply = self.say([*self.offered(offer), user(said)], step)
                    self.assertEqual((self.did(), reply), ((step,), "Done."))

    def test_a_yes_to_both_covers_two_steps_and_only_as_offered(self):
        def remind(who, clock):
            return ("schedule_task", {"title": f"Call {who}", "when": f"tomorrow at {clock}", "reminder_text": f"Call {who}."})
        offer = "Shall I remind you to call mum tomorrow at 8pm and to call dad tomorrow at 9pm?"
        events = [("calendar_add", {"title": "Dentist", "when": "tomorrow at 9am"}), ("calendar_add", {"title": "Lunch", "when": "friday at noon"})]
        for asked, steps, answers in (
                (offer, [remind("mum", "8pm"), remind("dad", "9pm")], ("yes", "yes, both of them", "yes, remind me to call mum and call dad")),
                ("Shall I remind you tomorrow at 8pm to call mum and to call dad?", [remind("mum", "8pm"), remind("dad", "8pm")], ("yes", "yes, both of them")),
                ("Shall I add the dentist tomorrow at 9am and lunch on friday at noon to your calendar?", events, ("yes", "yes, both of them", "yes, add the dentist and lunch"))):
            for said in answers:
                with self.subTest(offer=asked, said=said):
                    messages = [*self.offered(asked), user(said)]
                    self.native.clear()
                    self.chat(messages, steps, "Done.")
                    self.assertEqual(self.did(), tuple(steps))
        twice = [remind("mum", "8pm"), ("schedule_task", {"title": "Mum", "when": "tomorrow at 8pm", "reminder_text": "Time to call mum."})]
        self.native.clear()
        self.chat([*self.offered(offer), user("yes")], twice, "Done.")
        self.assertEqual(self.did(), (twice[0],))
        for swapped in (remind("mum", "9pm"), remind("dad", "8pm"), remind("ben", "8pm")):
            with self.subTest(step=swapped):
                self.say([*self.offered(offer), user("yes, both of them")], swapped)
                self.assertEqual(self.did(), ())

    def test_a_name_that_is_also_a_yes_picks_one(self):
        step = (RUN, {"command": "rm ~/x/old ~/y/old"})
        for said, runs in (("yes, y", False), ("sure, y, thanks", False), ("y", True), ("yes, x and y", True)):
            with self.subTest(said=said):
                self.say([*self.offered("Shall I delete ~/x/old and ~/y/old?"), user(said)], step)
                self.assertEqual(self.did(), (step,) if runs else ())

    def test_a_yes_that_points_at_the_whole_offer_runs_it(self):
        def remind(title, clock="at 8pm"):
            return ("schedule_task", {"title": title, "when": clock, "reminder_text": f"{title}."})
        dinner, shopping = ("calendar_add", {"title": "Dinner with Sam", "when": "tomorrow at 7pm"}), ("list_add", {"list": "shopping", "items": "milk, eggs"})
        both = [remind("Call mum"), remind("Call dad", "at 9pm")]
        for offer, steps, answers in (
                ("Shall I run npm run build?", [(RUN, {"command": "npm run build"})], ("yes, run it", "yes, build it", "yes, run the command", "ja, starte es")),
                ("Shall I run systemctl restart nginx?", [(RUN, {"command": "systemctl restart nginx"})], ("yes, restart it", "yes, restart nginx", "ja, starte es neu")),
                ("Shall I run rm ~/old ~/new?", [(RUN, {"command": "rm ~/old ~/new"})], ("yes, run that", "yes, delete them", "yes, delete both files")),
                ("Shall I add dinner with Sam to your calendar tomorrow at 7pm?", [dinner], ("yes, add it to my calendar", "yes, to my calendar", "yes, with Sam", "yes, add the dinner", "yes, at 7pm", "yes, at 7", "ja, trag es in meinen Kalender ein")),
                ("Shall I add dinner with Sam tomorrow at 7pm?", [dinner], ("yes, add it to my calendar", "yes, to my calendar")),
                ("Shall I remind you to buy bread and milk at 8pm?", [remind("Buy bread and milk")], ("yes, at 8pm", "yes, remind me", "yes, set the reminder", "ja, um 20 Uhr")),
                ("Shall I remind you to call mum at 8pm and to call dad at 9pm?", both, ("yes, set both reminders", "yes, both")),
                ("Soll ich Milch und Eier auf deine Einkaufsliste setzen?", [("list_add", {"list": "Einkaufsliste", "items": "Milch, Eier"})], ("ja, setz beide drauf", "ja, auf die Liste")),
                ("Shall I add milk / eggs to your shopping list?", [shopping], ("yes, both", "yes, add them to my shopping list"))):
            for said in answers:
                with self.subTest(offer=offer, said=said):
                    messages = [*self.offered(offer), user(said)]
                    self.native.clear()
                    self.hub.calls.clear()
                    self.chat(messages, steps, "Done.")
                    self.assertEqual(len(self.did()), len(steps))
                    for (name, arguments), (_, wanted) in zip(self.did(), steps):
                        self.assertEqual({**arguments, "when": arguments.get("when", "").replace("20:00", "8pm")}, {"when": "", **wanted}, name)

    def test_a_yes_that_names_or_changes_a_part_runs_nothing(self):
        shopping, dinner = ("list_add", {"list": "shopping", "items": "milk, eggs"}), ("calendar_add", {"title": "Dinner with Sam", "when": "tomorrow at 7pm"})
        bread = ("schedule_task", {"title": "Buy bread and milk", "when": "at 8pm", "reminder_text": "Buy bread and milk."})
        for offer, step, answers in (
                ("Shall I add milk / eggs to your shopping list?", shopping, ("yes, just milk", "yes, milk", "yes, to my packing list")),
                ("Shall I add milk eggs to your shopping list?", shopping, ("yes, just milk", "yes, only milk", "yes, nur Milch", "yes, just add eggs")),
                ("Shall I add milk and eggs?", shopping, ("yes, to my packing list",)),
                ("Shall I remind you to buy bread and milk at 8pm?", bread, ("yes, the milk", "yes, buy bread")),
                ("Shall I add dinner with Sam to your calendar tomorrow at 7pm?", dinner, ("yes, with Ben", "yes, at 8pm", "yes, on friday")),
                ("Shall I add dinner with Sam tomorrow at 7pm?", dinner, ("yes, to my shopping list", "yes, add it to my notes"))):
            for said in answers:
                with self.subTest(offer=offer, said=said):
                    self.say([*self.offered(offer), user(said)], step)
                    self.assertEqual(self.did(), ())
        milk = ("list_add", {"list": "shopping", "items": "milk"})
        self.assertEqual(self.say([*self.offered("Shall I add milk to your shopping list?"), user("yes, just milk")], milk), "Done.")
        self.assertEqual(self.did(), (milk,))

    def ran_of(self, offer, said, step):
        self.native.clear()
        self.hub.calls.clear()
        reply = self.say([*self.offered(offer), user(said)], step)
        return self.did(), reply

    def test_a_yes_with_a_remark_runs_nothing_and_shows_the_card(self):
        dinner, study = ("calendar_add", {"title": "Dinner with Sam", "when": "tomorrow at 7pm"}), ("calendar_add", {"title": "Study sessions", "when": "Thu 17 Dec"})
        remarks = ("yes, my answer is no", "yes, we decided against it", "yes, I've done it", "yes, I always forget", "yes, but later", "yes, that was a joke", "yes, most of my friends do",
                   "ja, das mache ich selbst", "ja, ich hab es mir anders \u00fcberlegt", "yes, I just forgot", "yes, but ask me first")
        for offer, step, answers in (
                ("Shall I add milk to your shopping list?", step_of(LISTS, ("milk",)), remarks),
                ("Shall I add milk and eggs to your shopping list?", step_of(LISTS, ("milk", "eggs")), remarks),
                ("Shall I add dinner with Sam to your calendar tomorrow at 7pm?", dinner, remarks),
                (offer_of(REMINDERS, ("call mum",)), step_of(REMINDERS, ("call mum",)), remarks),
                (offer_of(DELETIONS, ("a", "b")), step_of(DELETIONS, ("a", "b")), remarks),
                (STUDY_OFFER, study, ("yes, but not on Sundays", "yes, only on weekdays", "yes, but only at the weekend", "ok, add them without the Sunday study session",
                                      "yes! I never get enough revision time otherwise", "yep, never put study time on a Friday"))):
            for said in answers:
                with self.subTest(offer=offer, said=said):
                    did, reply = self.ran_of(offer, said, step)
                    self.assertEqual(did, ())
                    self.assertIn("I need your OK", reply)

    def test_a_yes_to_the_card_after_a_remark_runs_the_step(self):
        for kind, names in ((LISTS, ("milk",)), (REMINDERS, ("call mum",))):
            with self.subTest(kind=kind):
                step, messages = step_of(kind, names), [*self.offered(offer_of(kind, names)), user("yes, I always forget")]
                card = self.say(messages, step)
                self.say([*messages, arty(card), user("yes")], step)
                self.assertEqual([name for name, _ in self.did()], [step[0]])

    def test_an_answer_that_puts_a_reminder_off_sets_none(self):
        def remind(who, clock):
            return "schedule_task", {"title": f"Call {who}", "when": f"tomorrow at {clock}", "reminder_text": f"Call {who}."}
        one, both = "Shall I remind you to call mum tomorrow at 8pm?", "Shall I remind you to call mum tomorrow at 8pm and to call dad tomorrow at 9pm?"
        for offer, steps in ((one, [remind("mum", "8pm")]), (both, [remind("mum", "8pm"), remind("dad", "9pm")])):
            for said in ("not tomorrow", "later", "no, later", "I can't tomorrow", "both, but later", "\U0001f44d but later", "maybe later", "nicht morgen", "sp\u00e4ter",
                         "tomorrow is no good", "8pm is no good", "no good tomorrow", "8pm, no", "tomorrow? no", "morgen nein", "morgen ist nicht gut", "no, 8pm is no good",
                         "9pm, no", "friday, no", "today, no", "9pm. no thanks", "9pm - nein", "no, tomorrow at 8pm", "8 p.m. is no good",
                         "tomorrow is fine. not at 8pm", "8pm is fine. not tomorrow", "morgen. nicht um acht", "tomorrow, but not at 8pm",
                         "tomorrow is fine. not in the evening", "morgen. nicht abends", "no, tomorrow", "no, tomorrow evening at 8", "nein, um 20 Uhr"):
                with self.subTest(offer=offer, said=said):
                    self.native.clear()
                    self.chat([*self.offered(offer), user(said)], steps, "Done.")
                    self.assertEqual(self.did(), ())

    def test_a_new_time_for_a_reminder_still_sets_it(self):
        offer, later = "Shall I remind you to call mum tomorrow at 8pm?", a_weekday_after_tomorrow()
        for said, when in (("at 9", "tomorrow at 9pm"), ("yes, at 9", "tomorrow at 9pm"), ("no, at 9pm", "tomorrow at 9pm"), ("make it 9pm", "tomorrow at 9pm"),
                           ("how about 9pm?", "tomorrow at 9pm"), ("what about 9pm", "tomorrow at 9pm"), ("no no, 9pm", "tomorrow at 9pm"), (f"no. {later}", f"{later} at 8pm"),
                           ("why not, 8pm", "tomorrow at 8pm"), ("why not 9pm?", "tomorrow at 9pm"), ("nein, um neun", "tomorrow at 9")):
            with self.subTest(said=said):
                self.say([*self.offered(offer), user(said)], ("schedule_task", {"title": "Call mum", "when": when, "reminder_text": "Call mum."}))
                self.assertEqual([name for name, _ in self.did()], ["schedule_task"])

    def test_a_no_at_the_start_takes_only_a_new_moment(self):
        tuesday = datetime(2026, 12, 29, 12, 0)
        for offered, said, when in (("tonight at 8", "no, at 9pm", "2026-12-29 21:00"), ("this evening at 8", "no, at 9pm", "2026-12-29 21:00"), ("heute Abend um 8", "nein, um 21 Uhr", "2026-12-29 21:00"),
                                    ("heute Abend um 8", "nein, morgen Abend", "2026-12-30 20:00"), ("tomorrow at 9am", "no, tomorrow evening", "2026-12-30 18:00"), ("tomorrow at 8pm", "in the morning", "2026-12-30 09:00"), ("tonight at 8", "tomorrow", "2026-12-30 20:00"), ("this afternoon at 3", "in the morning", "2026-12-30 09:00"),
                                    ("tomorrow afternoon at 3", "no, in the morning", "2026-12-30 09:00"), ("this afternoon at 3", "tonight", "2026-12-29 20:00"), ("tomorrow at 2", "in the morning", "2026-12-30 09:00"), ("tomorrow at 8", "in the morning", "2026-12-30 08:00"),
                                    ("tomorrow at 8", "in the evening", "2026-12-30 20:00"), ("tomorrow at 8pm", "no, thursday", "2026-12-31 20:00"), ("every monday at 9", "no, monday at 9", "2027-01-04 09:00"),
                                    ("at 8pm", "no, today at 8pm", ""), ("tomorrow at 8pm", "no, wednesday at 8pm", ""), ("tonight at 8", "no, at 8", ""), ("tonight at 8", "nein, heute Abend", ""),
                                    ("tonight", "in the morning", "2026-12-30 09:00"), ("tonight", "in the afternoon", "2026-12-29 14:00"),
                                    ("tonight at 8", "in the morning", "2026-12-30 08:00"), ("this evening at 8", "no, tomorrow", "2026-12-30 20:00"), ("today at 10am", "no, at 9pm", "2026-12-29 21:00"),
                                    ("today at 4pm", "no, today at 4pm", ""), ("tomorrow at 8pm", "no good, 9pm", ""), ("every monday at 9", "no, every monday at 9", "")):
            with self.subTest(offered=offered, said=said):
                answer = offered_times.answered_with_a_time(said, offered, tuesday)
                self.assertEqual((answer.is_unclear, answer.when and f"{offered_times.parsed(answer.when, tuesday).first:%Y-%m-%d %H:%M}"), (not when, when))

    def test_a_refusal_beside_a_new_time_shows_the_card(self):
        offer, later = "Shall I remind you to call mum tomorrow at 8pm?", a_weekday_after_tomorrow()
        for said, when in (("8pm is no good, 9pm", "tomorrow at 9pm"), (f"tomorrow is no good. {later} at 8pm", f"{later} at 8pm"), ("yes, 8pm, not 9pm", "tomorrow at 8pm"),
                           ("not 8pm but 9pm", "tomorrow at 9pm"), (f"not tomorrow, {later}", f"{later} at 8pm"), ("9pm, no, 10pm", "tomorrow at 10pm"),
                           ("nicht um acht, um neun", "tomorrow at 9pm"), ("not tomorrow morning, tomorrow evening at 9", "tomorrow at 9pm")):
            with self.subTest(said=said):
                self.native.clear()
                reply = self.chat([*self.offered(offer), user(said)], [("schedule_task", {"title": "Call mum", "when": when, "reminder_text": "Call mum."})], "Done.")
                self.assertEqual(self.did(), ())
                self.assertIn(f'when "{when}"', reply[0])

    def test_which_one_is_asked_when_a_remark_names_a_part(self):
        for said, asks in (("yes, I love eggs", True), ("yes, but not eggs", True), ("yes, the first one", True), ("yes, some of them", True), ("yes, it is the first time", False)):
            with self.subTest(said=said):
                did, reply = self.ran_of(offer_of(LISTS, ("milk", "eggs")), said, step_of(LISTS, ("milk", "eggs")))
                self.assertEqual((did, "Which one do you mean?" in reply), ((), asks))

    def test_a_yes_to_the_whole_number_offered_runs_it_and_a_smaller_one_asks(self):
        pair, three = NAMES[DELETIONS][:2], NAMES[DELETIONS]
        for names, said, runs in (
                (pair, "both please", True), (pair, "yes, two", True), (pair, "yes, b and a", True), (pair, "beide", True), (three, "yes, all three", True), (three, "alle drei", True),
                (three, "yes, c, a and b", True), (three, "yes, two of them", False), (three, "yes, two", False), (three, "yes, b and a", False), (three, "the first two", False), (pair, "not both", False)):
            with self.subTest(names=names, said=said):
                did, reply = self.ran_of(offer_of(DELETIONS, names), said, step_of(DELETIONS, names))
                self.assertEqual(did, (step_of(DELETIONS, names),) if runs else ())
                self.assertEqual("Which one do you mean?" in reply, not runs and said != "not both")

    def test_both_is_no_yes_to_three_things_and_shows_the_card(self):
        shopping = "Shall I add milk, eggs and bread to your shopping list?"
        for offer, step, answers in (
                (shopping, ("list_add", {"list": "shopping", "items": "milk, eggs, bread"}), ("both please", "both", "beide", "add both", "yes, both of them", "ja, beide")),
                ("Shall I delete ~/a.txt, ~/b.txt and ~/c.txt?", (RUN, {"command": "rm ~/a.txt ~/b.txt ~/c.txt"}), ("both please", "yes, delete both files")),
                ("Shall I remind you at 8pm to call mum, to call dad and to call Tom?", ("schedule_task", {"title": "Call mum", "when": "at 8pm", "reminder_text": "Call mum."}), ("both please", "yes, both"))):
            for said in answers:
                with self.subTest(offer=offer, said=said):
                    self.assertIn(self.ASKS, self.say([*self.offered(offer), user(said)], step))
                    self.assertEqual(self.did(), ())

    def test_the_place_two_files_go_to_is_no_third_thing(self):
        for offer, is_two in (("move ~/a.txt and ~/b.txt to ~/docs", True), ("run mv ~/a.txt ~/b.txt ~/docs", True), ("move ~/a.txt, ~/b.txt and ~/c.txt to ~/docs", False),
                              ("move ~/a.txt, ~/b.txt and ~/c.txt", False), ("delete ~/a.txt and email ~/b.txt to Ben", True), ("delete ~/a.txt and move ~/b.txt to ~/c", True),
                              ("delete ~/a.txt ~/b.txt and email ~/c.txt to Ben", False), ("delete ~/a.txt ~/b.txt ~/c.txt", False), ("add milk/eggs/bread to your list", False), ("run mv ~/a.txt ~/b.txt ~/c.txt ~/docs", False)):
            for said in ("both", "yes, both of them"):
                with self.subTest(offer=offer, said=said):
                    self.assertIs(yes_covers.says_the_offer_again(said, offer), is_two)

    def test_two_things_are_two_whatever_stands_beside_them(self):
        for offer, is_two in (("delete ~/a.txt and ~/b.txt from ~/x", True), ("delete ~/a.txt and ~/b.txt on ~/x", True), ("delete ~/a.txt and ~/b.txt from the folder ~/x", True),
                              ("copy ~/a.txt and ~/b.txt from ~/x to ~/docs", True), ("copy ~/a.txt and ~/b.txt into ~/docs", True), ("copy ~/a.txt and ~/b.txt in ~/docs", True),
                              ("verschiebe ~/a.txt und ~/b.txt nach ~/docs", True), ("delete ~/a.txt, ~/b.txt and ~/c.txt from ~/x", False), ("delete ~/a.txt ~/b.txt ~/c.txt on ~/x", False),
                              ("change it in ~/a.txt, in ~/b.txt and in ~/c.txt", False),
                              ("run sudo mv ~/a.txt ~/b.txt ~/docs", True), ("run sudo mv ~/a.txt ~/b.txt ~/c.txt ~/docs", False), ("run rsync -av ~/a ~/b ~/docs", True), ("run rsync ~/a ~/b ~/c ~/docs", False),
                              ("run chmod 755 ~/a ~/b", True), ("run chmod -R u+x ~/a ~/b", True), ("run sudo chmod g-w ~/a ~/b", True), ("run chmod +x ~/a ~/b ~/c", False), ("run chmod -x ~/a ~/b ~/c", False),
                              ("run chown me:me ~/a ~/b", True), ("run chown me ~/a ~/b ~/c", False), ("run mv ~/a ~/b ~/docs && rm ~/c && rm ~/d", False), ("run mv ~/a ~/b ~/c ~/it", False), ("run rsync ~/a ~/b ~/docs --delete", True), ("run rm ~/a ~/b ~/c", False),
                              *((f"delete ~/a.txt and ~/b.txt {place} ~/x", True) for place in ("inside", "under", "onto", "at", "From the directory")),
                              *((f"l\u00f6sche ~/a.txt und ~/b.txt {place} ~/x", True) for place in ("aus", "von", "auf", "unter", "aus dem Ordner")),
                              ("run scp ~/a ~/b ben:docs", True), ("run scp ~/a ~/b ~/c ben:docs", False), ("run move ~/a ~/b ~/docs", True), ("run copy ~/a ~/b ~/docs", True), ("run MV ~/a ~/b ~/docs", True),
                              ("run cp ~/a ~/b ~/docs -v", True), ("run mv ~/a ~/b ~/docs -v -n", True), ("run cp ~/a ~/b ~/c ~/docs -v", False),
                              ("run chgrp staff ~/a ~/b", True), ("run chown -R me ~/a ~/b", True), ("run sudo chown -R -v me ~/a ~/b", True), ("run chown -R me ~/a ~/b ~/c", False), ("run chown --reference=~/x ~/a ~/b", True),
                              ("run chmod a=r ~/a ~/b", True), ("run sudo chmod 0644 ~/a ~/b", True), ("run chmod -R 755 ~/a ~/b", True), ("run chmod 12345 ~/a ~/b", False),
                              ("run rm ~/a && rm ~/b &&", True), ("run rm ~/a and rm ~/b and   ", True), ("delete ~/a.txt, ~/b.txt,", True), ("delete ~/a.txt, and ~/b.txt", True), ("delete ~/a.txt, ~/b.txt and the old plan", False),
                              ("move ~/a.txt and ~/photo ~/b.txt", False),
                              ("delete old and ~/a.txt, ~/b.txt", False), ("delete both ~/a.txt and ~/b.txt", True)):
            for said in ("both", "yes, both of them"):
                with self.subTest(offer=offer, said=said):
                    self.assertIs(yes_covers.says_the_offer_again(said, offer), is_two)

    def test_only_the_word_for_two_and_what_points_there_is_an_answer_about_more_than_two(self):
        three = "delete ~/a.txt, ~/b.txt and ~/c.txt"
        for said, is_said in (("both", True), ("both of them", True), ("both please", True), ("delete both", True), ("beide", True), ("them", False), ("delete them", False), ("both, but later", False), ("both of those from Tom", False)):
            with self.subTest(said=said):
                self.assertIs(yes_covers.says_both_of_more_than_two(said, three), is_said)
                self.assertIs(yes_covers.says_both_of_more_than_two(said, "delete ~/a.txt and ~/b.txt"), False)

    def test_a_bare_hour_means_the_time_offered(self):
        step = step_of(REMINDERS, ("call mum",))
        for said, when in (("yes, at 8", "tomorrow at 20:00"), ("at 8", "tomorrow at 20:00"), ("ja, um 8", "tomorrow at 20:00"), ("yes, at 9", "tomorrow at 9"), ("yes, at 8am", "tomorrow at 08:00")):
            with self.subTest(said=said):
                did, _ = self.ran_of(offer_of(REMINDERS, ("call mum",)), said, step)
                self.assertEqual([arguments["when"] for _, arguments in did], [when])

    def test_a_plain_yes_with_a_small_word_picks_nothing(self):
        for said, picks in (("yes, do it", False), ("yes, go ahead", False), ("yes, it", True)):
            with self.subTest(said=said):
                self.assertIs(yes_covers.picks_one_of_several(said, "delete it and empty the trash"), picks)

    def test_a_part_is_no_yes_outside_a_chat_either(self):
        for question, is_no_yes in ((offer_of(DELETIONS, ("a", "b")), True), (offer_of(DELETIONS, ("a",)), False), ("", False)):
            with self.subTest(question=question):
                now = auto_ask.Situation({}, {}, asked_alone="yes, delete ~/a.txt", question_before=question)
                self.assertIs(auto_ask.is_no_yes_to_the_offer(RUN, {"command": "rm ~/a.txt"}, now), is_no_yes)

    def test_a_yes_marked_as_an_answer_to_another_message_runs_nothing(self):
        for said in ("yes, delete it", "yes, a", "yes"):
            with self.subTest(said=said):
                self.say([*self.offered(offer_of(DELETIONS, ("a",))), {**user(said), short_yes.ANSWERS_ANOTHER: True}], step_of(DELETIONS, ("a",)))
                self.assertEqual(self.did(), ())


class WhatCountsAsNamingItAll(unittest.TestCase):
    def test_each_offer(self):
        gym_and_bank, milk_and_eggs = "delete the note on the gym and the note on the bank", "add milk and eggs to your shopping list"
        for offer, covers, picks in (
                ("run npm run build", ("run it", "just run it", "build it", "run it now", "run the build"), ("delete it",)),
                ("run systemctl restart nginx", ("nginx", "restart nginx", "restart it"), ("stop it",)), ("run kubectl rollout restart deployment/web", ("restart it",), ()),
                ("run make build test", ("run it",), ("test", "build", "build it")), ("run docker stop web db", ("stop them", "web and db"), ("web", "stop web")),
                ("run make test and npm test", ("run them", "both commands"), ("test it",)), ("run pytest -x and run pytest -v", ("run them", "both"), ()),
                ("run rm ~/a ~/b", ("both files", "the command"), ("delete the file", "just b")), ("run mv ~/a ~/b", ("move it", "run it", "move a to b"), ()),
                ("move ~/a to ~/b", ("move it", "move a to b", "verschieb es", "bitte verschieben", "move the file"), ()), ("delete ~/a.txt", ("delete the file", "remove it", "weg damit"), ("delete the reminder", "the note")),
                ("delete ~/my old plan.txt", ("delete it", "delete the file"), ()), ('delete "salt and pepper.txt"', ("delete it", "delete the file", "salt and pepper"), ()),
                ("delete ~/a.txt and email ~/b.txt to Ben", ("both", "do both"), ("delete it", "email it", "delete them")),
                ("schalte die Lampe ein und die Heizung aus", ("beides",), ("schalte es aus", "die Heizung")),
                (gym_and_bank, ("both notes", "delete all notes"), ("delete the note", "on the bank", "that note", "both gym notes", "delete the notes")),
                ("add milk to your shopping list and eggs to your packing list", ("both",), ("to my shopping list", "to my packing list")),
                ("delete the note on the bank and the milk from your shopping list", ("both",), ("from my shopping list",)),
                ("add the dentist tomorrow at 9am and lunch on friday at noon to your calendar", ("to my calendar", "both appointments"), ("tomorrow at 9am", "at noon", "the first one")),
                ("remind you tomorrow at 8pm to call mum", ("at 8", "at 20:00", "um 20 Uhr", "tomorrow at 8pm", "this", "set the reminder", "just call mum", "just mum"), ("at 9", "at 8am", "tomorrow at 9pm", "on friday")),
                ("remind you to buy bread and milk at 8pm", ("bread and milk", "set it", "remind me at 8pm"), ("the milk", "buy bread", "at 9pm")),
                ("remind you to call mum and to call dad at 8pm", ("both", "at 8pm"), ("set the reminder", "call mum")),
                ("dich um 20 Uhr daran erinnern, Brot und Milch zu kaufen", ("erinnere mich daran", "stell sie", "um 20 Uhr"), ("die Milch",)),
                ("run rm -rf ~/build ~/test", ("rm them",), ("test it", "build it", "build")), ("delete the note and the reminder", ("both", "delete them"), ("delete the note", "the reminder", "both notes")),
                ("add milk to your shopping list and remind you at 8pm to call mum", ("both", "do both"), ("add it", "remind me", "set the reminder", "add it to my shopping list")),
                ("run make test and delete ~/old", ("both",), ("run it", "delete it", "run the command")), ("turn the lamp on and the heater off", ("both",), ("turn it off", "turn it on", "the lamp")),
                ("restart nginx and postgres", ("restart them", "nginx and postgres"), ("restart nginx", "just postgres")),
                ("delete ~/a.txt, ~/b.txt and ~/c.txt", ("all of them", "delete all files"), ("both a and b", "two of them", "delete the file", "delete one of them")),
                ("remind you to call mum and add milk to your list", ("both",), ("remind me", "add it", "the reminder")), ("set a timer for 10 minutes and turn the lamp off", ("both",), ("set it", "turn it off")),
                ("set a reminder to buy salt and pepper tomorrow at 5pm", ("set the reminder", "remind me"), ("the salt",)),
                ("add the dentist and lunch to your calendar tomorrow at noon", ("at noon", "both events"), ("add the event", "the lunch event", "lunch at noon")),
                ("move ~/a.txt and ~/b.txt to ~/docs", ("move them", "move both files"), ("move a", "move the file", "b to docs")),
                ("delete all notes about work and home", ("delete them",), ("the work notes", "about work")), ("delete your bank note", ("the note", "just the note"), ("the gym note",)),
                ("add milk to your shopping list", ("add it to my list",), ("add it to my packing list", "and eggs", "two milk")),
                (gym_and_bank, ("both of them", "gym and bank", "delete the note on the gym and the note on the bank"), ("just the bank", "the gym", "the note on the bank", "the note")),
                ("delete your notes on the gym and bank", ("both",), ("the bank", "just the notes on the bank", "the notes on the gym", "gym and bank")),
                (milk_and_eggs, ("add them", "milk and eggs", "add milk and eggs", "add milk and eggs to my shopping list", "both"), ("milk", "oat milk and eggs", "milk and list", "all the milk", "all but milk", "my shopping list")),
                ("add milk plus eggs", ("milk and eggs",), ("milk",)), ("remind you to call mum at 8pm and to call mum at 9pm", ("both",), ("call mum and call dad",)), ("add a melon and an apple", ("melon and apple",), ("a melon",)), ("add milk with eggs", ("both", "add milk"), ("add bread",)), ("add milk/eggs", ("both",), ("milk",)),
                ("add milk, eggs and bread", ("milk, eggs, bread", "all of them"), ("milk and eggs", "milk and bread")),
                ("add milk to your shopping list and eggs to your packing list", ("milk and eggs",), ("add milk", "milk to my shopping list")),
                ("add the dentist tomorrow at 9am and lunch on friday to your calendar", ("add the dentist and lunch",), ("the dentist", "tomorrow at 9am")),
                ("run rm -rf ~/old ~/new", ("run it", "rm them", "old and new"), ("just old", "rm old", "just rm")), ("run rm a b", ("rm a b",), ("a", "rm b")),
                ("run make test and npm test", ("both",), ("make test",)), ("delete ~/a.txt and ~/a.md", ("both",), ("a.txt",)), ("delete ~/log and ~/logs", ("log and logs",), ("log",)),
                ("delete ~/a.txt ~/b.txt and ~/c.txt", ("a, b and c",), ("a and c", "a")), ("delete a.txt b.txt", ("both",), ("a.txt",)), ("delete file a and b", ("both",), ("file b", "a")),
                ("delete ~/to.txt and ~/it.txt", ("both",), ("it", "to")), ("delete old and old bak", ("both",), ("old", "bak")),
                ("delete ~/a.txt and move ~/b.txt to ~/c", ("both",), ("delete it", "delete a.txt")),
                ("remind you at 8pm to call mum and at 9pm to call dad", ("both of them", "call mum and call dad"), ("at 8pm", "call mum", "remind me to call dad")),
                ("add the meeting with Anna to your calendar tomorrow at 10am", ("add the meeting", "the meeting with Anna"), ("the meeting with Ben", "just Anna")),
                ("add lunch with Tom and Ann to your calendar tomorrow at noon", ("add lunch", "lunch with Tom and Ann"), ("the dentist",)), ("remove lunch with mum and dad", ("remove lunch",), ("just mum",)),
                ("trage das Essen mit Anna morgen um 12 Uhr in deinen Kalender", ("trag das Essen ein",), ("trag das Essen aus",)),
                ("add lunch with Tom and the dentist to your calendar", ("both",), ("add lunch",)), ("delete ~/1 and ~/2", ("both",), ("2", "1")), ("delete note 1 and note 2", ("both",), ("the 2", "2")),
                ("add milk and eggs", ("eggs and milk", "two", "the two of them"), ("three", "one", "all three")), ("add milk, eggs and bread", ("all three", "bread, milk and eggs"), ("two", "both milk and eggs")),
                ("remind you tomorrow at 8pm to call mum", ("tomorrow", "at 8pm", "call mum", "remind me"), ()), ("add a melon to your shopping list", ("add melon", "put it on my list"), ())):
            for rest, is_all in (*((rest, True) for rest in covers), *((rest, False) for rest in picks)):
                with self.subTest(offer=offer, rest=rest):
                    self.assertEqual(yes_covers.says_the_offer_again(f"yes, {rest}", offer), is_all)


if __name__ == "__main__":
    unittest.main()
