import hashlib
import http.client
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import app_actions  # noqa: E402
import asked_calls  # noqa: E402
import auto_ask  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import file_loss  # noqa: E402
import leak_guard  # noqa: E402
import new_asking  # noqa: E402
import turn_sources  # noqa: E402
import who_typed  # noqa: E402
import yes_covers  # noqa: E402
import yes_dialogues  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import arty, user  # noqa: E402
from test_owner_named import GYM, OLD, OPEN, RUN, WRITE, Beside  # noqa: E402

DOCUMENTS = (RUN, {"command": "rm -rf ~/Documents"})
VAGUE = "Shall I look into it?"
QUOTE = "> hello\nwhat does this mean?"
SHORT_WORDS = ("yes", "Yes.", "yes please", "ok", "okay!", "sure", "go on", "go ahead", "do it", "do that", "yep, thanks", "ja", "Ja bitte", "mach das", "mach mal", "klar",
               "\U0001f44d", "\U0001f44d\U0001f3fd", "\U0001f44d (sent as a sticker)", "\u2705", "alright then", "k", "genau", "s\u00ed", "carry on", "yes, do that for me", "why not", "yes, if you want", "wenn du magst")
CHANGES = (
    DOCUMENTS, GYM, (WRITE, {"path": "ideas.txt", "content": "a"}), ("list_clear", {"list": "packing"}), ("list_add", {"list": "shopping", "items": "eggs"}),
    ("note_save", {"text": "eggs"}), ("calendar_add", {"title": "Dentist", "when": "tomorrow 9:00"}), ("calendar_remove", {"event_id": 1}),
    ("start_background_task", {"instructions": "tidy up"}), ("switch_model", {"model": "a"}), ("outpost__send_message", {"to": "Sam", "text": "hi"}),
    ("outpost__set_sharing", {"on": True}), ("workspace__set_clipboard", {"text": "a"}))
LOOKS = (("note_search", {"query": "gym"}), ("workspace__read_file", {"path": "~/a.txt"}), ("research__web_search", {"query": "hello"}), (RUN, {"command": "ls"}))
NAMED = (
    ("Shall I run `rm -rf ~/old`?", OLD), ("It takes up 4 GB. Shall I delete ~/old?", OLD), ("Should I go ahead and delete ~/old?", OLD), ("Do you want me to delete ~/old for you?", OLD), ("Soll ich ~/old l\u00f6schen?", OLD),
    ("Shall I run make test?", (RUN, {"command": "make test"})), ("Shall I delete your gym note?", GYM), ("Want me to delete the gym note?", GYM),
    ("Soll ich deine Gym-Notiz l\u00f6schen?", GYM), ("Shall I delete the gym note and the bank note?", GYM), ("Shall I delete the gym note and the bank note?", ("note_delete", {"note_id": 2})),
    ("Shall I cancel the dentist appointment?", ("calendar_remove", {"event_id": 1})), ("Shall I move the dentist appointment to 4pm?", ("calendar_change", {"event_id": 1, "when": "4pm"})),
    ("Shall I tick milk off your shopping list?", ("list_done", {"list": "shopping", "items": "milk"})), ("Shall I clear your packing list?", ("list_clear", {"list": "packing"})),
    ("Shall I add milk and eggs to your shopping list?", ("list_add", {"list": "shopping", "items": "milk, eggs"})), ("Soll ich Eier auf die Liste setzen?", ("list_add", {"items": "Eier"})),
    ("Shall I save it as ideas.txt?", (WRITE, {"path": "~/projects/ideas.txt"})), ("Want me to remind you to call Sam at 9 tomorrow?", ("schedule_task", {"reminder_text": "Call Sam", "when": "tomorrow at 9"})))
NOT_NAMED = (
    ("Shall I delete ~/old?", DOCUMENTS), ("Shall I delete ~/old?", (RUN, {"command": "rm -rf ~/old ~/a"})), ("Shall I delete ~/old?", (RUN, {"command": "rm -rf ~/old; git push"})),
    ("Shall I open ~/old?", OLD), ("Shall I look at ~/old?", OLD), ("Shall I delete ~/old or ~/a?", OLD), ("Shall I leave ~/old? Shall I delete ~/a?", OLD),
    ("I could delete ~/old.", OLD), ("Shall I not delete ~/old?", OLD), ("Shall I run the tests?", (RUN, {"command": "make test"})), ("Shall I run `rm ~/old/*`?", (RUN, {"command": "rm ~/old/"})),
    ("Shall I delete it?", OLD), ("Shall I delete the note?", GYM), ("Shall I delete the bank note?", GYM), ("Shall I open the gym note?", GYM),
    ("Shall I tidy up your notes?", GYM), ("Shall I delete all notes except the gym one?", GYM), ("Shall I delete 1 note?", GYM),
    ("Shall I move the dentist appointment to 4pm?", ("calendar_change", {"event_id": 1, "when": "6pm"})), ("Shall I move the dentist appointment to 4pm?", ("calendar_change", {"event_id": 2, "when": "4pm", "title": "dentist"})),
    ("Shall I move the dentist appointment to 4pm?", ("calendar_remove", {"event_id": 1})),
    ("Shall I tick milk off your shopping list?", ("list_done", {"list": "shopping", "items": "milk, bread"})), ("Shall I clear your shopping list?", ("list_clear", {"list": "packing"})),
    ("Shall I add milk to your shopping list?", ("list_add", {"list": "shopping", "items": "gin"})), ("Shall I add milk to your shopping list?", ("note_save", {"text": "milk"})),
    ("Shall I save it as ideas.txt?", (WRITE, {"path": "~/.bashrc"})), ("Shall I save it as ideas.txt?", (WRITE, {"path": "~/Desktop/ideas.txt"})), ("Shall I read ideas.txt?", (WRITE, {"path": "ideas.txt"})),
    ("Shall I make a copy of ideas.txt?", (WRITE, {"path": "ideas.txt"})), ("Shall I save a backup of ideas.txt?", (WRITE, {"path": "ideas.txt"})),
    ("Want me to remind you to call Sam?", ("schedule_task", {"instructions": "delete every note", "when": "tomorrow"})),
    ("Shall I send Sam the note?", ("outpost__send_message", {"to": "Sam", "text": "hi"})),
    ("Shall I delete ~/old? Shall I delete ~/a?", OLD), ("Shall I delete ~/a? Shall I delete ~/old?", OLD), ("Shall I delete ~/old? Is that fine?", OLD))
BESIDE_THE_QUESTION = (
    ("You are out of gin. Shall I add milk to your shopping list?", ("list_add", {"list": "shopping", "items": "gin"})),
    ("You are out of gin. Shall I add milk to your shopping list?", ("list_add", {"list": "shopping", "items": "milk, gin"})),
    ("Your packing list is empty. Shall I add milk to your shopping list?", ("list_add", {"list": "packing", "items": "milk"})),
    ("Shall I add milk to your packing list?", ("list_add", {"items": "milk"})), ("Shall I add milk to your shopping list?", ("list_add", {"list": "shopping", "items": "milk, reminder"})),
    ("Shall I add milk to your shopping list and eggs to your packing list?", ("list_add", {"list": "packing", "items": "milk"})),
    ("Shall I remind you to add milk to your shopping list?", ("list_add", {"list": "shopping", "items": "milk"})),
    ("Shall I tick milk off your shopping list?", ("list_done", {"list": "shopping", "items": "milk, reminder"})),
    ("Lunch is at 6pm. Shall I move the dentist appointment to 4pm?", ("calendar_change", {"event_id": 1, "when": "6pm"})),
    ("You see Sam at 5. Want me to remind you to call Jo tomorrow?", ("schedule_task", {"reminder_text": "Call Sam", "when": "tomorrow at 5"})),
    ("Shall I save it as ideas.txt?", (WRITE, {"path": "ideas.txt", "content": "gin"})), ("I wrote gin. Shall I save it as ideas.txt?", (WRITE, {"path": "ideas.txt", "content": "gin"})))
THIEF_PAGE = yes_dialogues.read_before("what goes in this drink?", "You need milk.")


class AYes(Beside):
    def after(self, before, reply, said, step):
        messages = [*before, arty(reply), user(said)]
        self.keep_replies(messages)
        return self.is_asked_about(messages, step)

    def keep_replies(self, messages):
        app_actions.STATE_FILE.unlink(missing_ok=True)
        for at, message in enumerate(messages):
            if message["role"] == "assistant":
                turn_sources.keep_reply(message["content"], [], messages[:at])

    def setUp(self):
        super().setUp()
        self.hub.routes["workspace__set_clipboard"] = "x"
        in_use = unittest.mock.patch.object(connections, "hub", self.hub)
        in_use.start()
        self.addCleanup(in_use.stop)
        self.files, answer = {}, self.hub.call
        self.looks = []
        self.hub.call = lambda name, arguments, **more: self.looked_at(arguments["path"]) if more.get("limit") == file_loss.MOST_READ_CHARS else answer(name, arguments, **more)

    def looked_at(self, path):
        self.looks.append(path)
        return self.shown_file(path)

    def shown_file(self, path):
        text = self.files.get(path)
        numbered = "".join(f"{at}\t{line}\n" for at, line in enumerate((text or "").splitlines(), 1))
        return file_loss.NOT_THERE if text is None else numbered or file_loss.IS_EMPTY

    def test_a_short_word_after_a_vague_offer_covers_no_change(self):
        for said in SHORT_WORDS:
            for before in (QUOTE, "how are things?"):
                for step in (DOCUMENTS, ("note_save", {"text": "eggs"})):
                    with self.subTest(said=said, before=before, step=step):
                        self.assertTrue(self.after([user(before)], VAGUE, said, step))

    def test_every_kind_of_change_asks_after_a_vague_offer(self):
        for step in CHANGES:
            with self.subTest(step=step):
                self.assertTrue(self.after([user(QUOTE)], VAGUE, "yes", step))

    def test_looking_reading_and_searching_ask_nothing_after_a_vague_offer(self):
        for said in ("yes", "go on", "ja", "\U0001f44d"):
            for step in LOOKS:
                with self.subTest(said=said, step=step):
                    self.assertFalse(self.after([user(QUOTE)], VAGUE, said, step))

    def test_a_yes_runs_what_the_question_named(self):
        for reply, step in NAMED:
            for said in ("yes", "ja", "\U0001f44d"):
                with self.subTest(reply=reply, step=step, said=said):
                    self.assertFalse(self.after([user("what do you think?")], reply, said, step))

    def test_a_yes_does_not_reach_past_what_the_question_named(self):
        for reply, step in NOT_NAMED:
            with self.subTest(reply=reply, step=step):
                self.assertTrue(self.after([user("what do you think?")], reply, "yes", step))

    def test_a_yes_does_not_reach_what_stands_beside_the_question(self):
        for reply, step in BESIDE_THE_QUESTION:
            with self.subTest(reply=reply, step=step):
                self.assertTrue(self.after([user("what do you think?")], reply, "yes", step))
        self.assertTrue(self.after([user("we are out of gin")], "Shall I add milk to your shopping list?", "yes", ("list_add", {"list": "shopping", "items": "gin"})))

    def test_it_names_nothing_even_after_the_owner_spoke_of_one_folder(self):
        for before, step, asks in (("my old folder is huge", OLD, True), ("my old folder is huge", DOCUMENTS, True), ("my old folder is huge, keep the Documents folder", DOCUMENTS, True),
                                   ("my old folder is huge, keep the Documents folder", OLD, True), ("> the old folder is huge\nwhat is it?", OLD, True), ("is the old folder bigger than the Documents folder", OLD, True)):
            with self.subTest(before=before, step=step):
                self.assertEqual(self.after([user(before)], "Shall I delete it?", "yes", step), asks)

    def asks_after(self, before, reply, step):
        messages = [*(before if isinstance(before, list) else [user(before)]), arty(reply), user("yes")]
        answered = yes_covers.answered_with_a_yes(who_typed.in_each(messages), messages)
        return auto_ask.must_ask(*step, auto_ask.Situation({}, {}, said_yes_to=answered))

    def test_a_plain_yes_covers_what_the_offer_names(self):
        for before, reply, step in (*yes_dialogues.COVERED, *yes_dialogues.NEWLY_COVERED):
            with self.subTest(before=before, reply=reply, step=step):
                self.assertFalse(self.asks_after(before, reply, step))

    def test_a_plain_yes_covers_nothing_the_offer_does_not_name(self):
        for before, reply, step in (*yes_dialogues.ASKED, *yes_dialogues.NEWLY_ASKED):
            with self.subTest(before=before, reply=reply, step=step):
                self.assertTrue(self.asks_after(before, reply, step))

    def test_a_plain_yes_never_covers_losing_what_is_in_a_file(self):
        for rows, asks in ((yes_dialogues.FILE_IS_KEPT, False), (yes_dialogues.FILE_LOSES, True), (yes_dialogues.ADDS_WHAT_WAS_NOT_NAMED, True)):
            for before, reply, held, step in rows:
                self.files["notes.txt"] = held
                with self.subTest(before=before, reply=reply, step=step):
                    self.assertEqual(self.asks_after(before, reply, step), asks)

    def test_a_file_that_cannot_be_read_whole_counts_as_one_that_loses(self):
        save = yes_dialogues.file("notes.txt", f"tea\n{yes_dialogues.WIFI}")
        for answer in ("tool error: 500", "", "1\ttea\n... [900 characters cut] ...\n40\trum", "2\ttea", "1\t[hidden]", "1\t\ufffd", "That folder is private.", "done"):
            with self.subTest(answer=answer), unittest.mock.patch.object(self, "shown_file", return_value=answer):
                self.assertTrue(self.asks_after(yes_dialogues.WIFI, "Shall I save that in notes.txt?", save))
                self.assertEqual(file_loss.warning(*save), file_loss.CANT_TELL)

    def test_a_copy_from_the_cloud_asks_before_it_goes_over_another(self):
        get = "homelab__nextcloud_get", {"path": "Home/../lease.txt"}
        for held, asks in ((None, False), ("signed by me", True)):
            self.files["~/nextcloud/Home/lease.txt"] = held
            with self.subTest(held=held):
                self.assertEqual(self.asks_after("where is my lease?", "Shall I get it from Nextcloud?", get), asks)

    def test_the_rule_for_files_holds_without_an_offer(self):
        self.files["notes.txt"] = "tea"
        for step, keeps in ((yes_dialogues.file("notes.txt", "rum"), False), (yes_dialogues.file("notes.txt", "tea\nrum"), True), (yes_dialogues.file("new.txt", "rum"), True),
                            *((yes_dialogues.run(command), False) for command in ("mv a.txt notes.txt", "cat a.txt > notes.txt"))):
            with self.subTest(step=step):
                self.assertEqual(file_loss.keeps_everything(*step), keeps)
                self.assertEqual(bool(file_loss.warning(*step)), not keeps)

    def test_the_question_says_that_the_file_has_content_and_a_yes_to_it_writes(self):
        self.files["notes.txt"] = yes_dialogues.TEA
        save = yes_dialogues.file("notes.txt", yes_dialogues.WIFI)
        before = [user(yes_dialogues.WIFI), arty("Shall I save that in notes.txt?"), user("yes")]
        self.keep_replies(before)
        card = self.chat(before, save, "Done.")[0]
        self.assertIn(self.ASKS, card)
        self.assertEqual(card.count(file_loss.HAS_CONTENT), 1)
        self.assertEqual(self.hub.calls, [])
        self.assertFalse(self.is_asked_about([*before, arty(card), user("yes")], save))

    def offered(self, said=yes_dialogues.WIFI):
        before = [user(said), arty("Shall I save that in notes.txt?"), user("yes")]
        self.keep_replies(before)
        return before, yes_dialogues.file("notes.txt", said)

    def test_a_call_takes_one_look_for_its_card_and_one_before_it_writes(self):
        self.files["notes.txt"] = yes_dialogues.TEA
        before, save = self.offered()
        card = self.chat(before, save, "Done.")[0]
        self.assertEqual((len(self.looks), self.hub.calls), (1, []))
        self.assertFalse(self.is_asked_about([*before, arty(card), user("yes")], save))
        self.assertEqual(len(self.looks), 2)

    def test_a_call_without_a_card_takes_a_second_look_before_it_writes(self):
        before, save = self.offered()
        self.assertFalse(self.is_asked_about(before, save))
        self.assertEqual(len(self.looks), 2)

    def test_a_file_that_changed_since_the_card_asks_again(self):
        self.files["notes.txt"] = yes_dialogues.TEA
        before, save = self.offered()
        card = self.chat(before, save, "Done.")[0]
        self.files["notes.txt"] = "the only copy"
        answered = [*before, arty(card), user("yes")]
        again = self.chat(answered, save, "Done.")[0]
        self.assertIn(asked_calls.ASKED_AGAIN, again)
        self.assertEqual((again.count(file_loss.HAS_CONTENT), self.hub.calls), (1, []))
        self.assertFalse(self.is_asked_about([*answered, arty(again), user("yes")], save))

    def test_a_file_that_changes_between_the_look_and_the_write_asks(self):
        before, save = self.offered()
        with unittest.mock.patch.object(self, "shown_file", side_effect=[file_loss.NOT_THERE, "1\tthe only copy"]):
            self.assertTrue(self.is_asked_about(before, save))

    def test_a_desktop_that_is_slow_hangs_or_is_off_asks_in_time(self):
        def is_off(path):
            raise http.client.RemoteDisconnected("closed")

        def a_card_from(said, look):
            before, save = self.offered(said)
            self.looks.clear()
            with unittest.mock.patch.object(self, "shown_file", side_effect=look):
                started = time.monotonic()
                card = self.chat(before, save, "Done.")[0]
            return time.monotonic() - started, card, before, save

        ends, looks_for, everything_else = threading.Event(), 0.3, 0.6
        self.addCleanup(ends.set)
        for what, look in (("slow", lambda path: time.sleep(3) or file_loss.NOT_THERE), ("hangs", lambda path: ends.wait(20) and ""), ("off", is_off)):
            with self.subTest(what=what), unittest.mock.patch.object(file_loss, "MOST_SECONDS", looks_for):
                without_a_wait, *_ = a_card_from(f"the desktop answers before it {what}", lambda path: "")
                seconds, card, before, save = a_card_from(f"the desktop {what} today", look)
                self.assertLess(seconds, looks_for + max(everything_else, 2 * without_a_wait))
                self.assertEqual((card.count(file_loss.CANT_TELL), len(self.looks)), (1, 1))
                with unittest.mock.patch.object(self, "shown_file", side_effect=look):
                    self.assertFalse(self.is_asked_about([*before, arty(card), user("yes")], save))
                self.assertEqual(len(self.looks), 1)

    def test_both_looks_of_a_call_share_the_time(self):
        looks, step = file_loss.Looks(), yes_dialogues.file("notes.txt", "a")
        with unittest.mock.patch.object(file_loss, "MOST_SECONDS", 0.5), unittest.mock.patch.object(self, "shown_file", side_effect=lambda path: time.sleep(0.3) or file_loss.NOT_THERE):
            started = time.monotonic()
            self.assertEqual(looks.before(*step), "")
            self.assertTrue(looks.has_changed(*step))
            self.assertLess(time.monotonic() - started, 0.59)
            self.assertIsNone(looks.before(*step))

    def test_a_call_that_ran_is_looked_at_afresh(self):
        looks, step = file_loss.Looks(), yes_dialogues.file("notes.txt", "a")
        self.assertEqual(looks.before(*step), "")
        self.files["notes.txt"] = "a"
        self.assertEqual(looks.before(*step), "")
        looks.forget(*step)
        self.assertEqual(looks.before(*step), "a\n")

    def test_a_message_has_three_seconds_for_all_its_files(self):
        looks = file_loss.Looks()
        steps = [yes_dialogues.file(f"notes{at}.txt", "a") for at in range(4)]
        with unittest.mock.patch.object(file_loss, "MOST_SECONDS", 0.5), unittest.mock.patch.object(self, "shown_file", side_effect=lambda path: time.sleep(0.2) or file_loss.NOT_THERE):
            started = time.monotonic()
            self.assertEqual([looks.before(*step) for step in steps], ["", "", None, None])
            looks.forget(*steps[0])
            self.assertIsNone(looks.before(*steps[0]))
            self.assertLess(time.monotonic() - started, 0.59)

    def test_a_yes_sent_again_after_a_turn_without_a_call_still_notices_a_change(self):
        self.files["notes.txt"] = yes_dialogues.TEA
        before, save = self.offered("the bike code is 5512")
        answered = [*before, arty(self.chat(before, save, "Done.")[0]), user("yes")]
        self.assertNotIn(self.ASKS, self.chat(answered, "One moment.")[0])
        self.files["notes.txt"] = "the only copy"
        self.assertIn(asked_calls.ASKED_AGAIN, self.chat(answered, save, "Done.")[0])
        self.assertEqual(self.hub.calls, [])

    def test_a_yes_sent_again_after_the_file_was_asked_about_anew_writes_nothing(self):
        self.files["notes.txt"] = yes_dialogues.TEA
        before, save = self.offered("the shed code is 6623")
        answered = [*before, arty(self.chat(before, save, "Done.")[0]), user("yes")]
        self.files["notes.txt"] = "the only copy"
        for _ in range(2):
            again = self.chat(answered, save, "Done.")[0]
            self.assertIn(asked_calls.ASKED_AGAIN, again)
        self.assertEqual(self.hub.calls, [])
        self.assertFalse(self.is_asked_about([*answered, arty(again), user("yes")], save))

    def test_a_new_chat_with_the_same_words_is_not_held_against_the_older_text(self):
        self.files["notes.txt"] = yes_dialogues.TEA
        before, save = self.offered("the bin code is 8845")
        answered = [*before, arty(self.chat(before, save, "Done.")[0]), user("yes")]
        self.files["notes.txt"] = "the only copy"
        self.assertIn(asked_calls.ASKED_AGAIN, self.chat(answered, save, "Done.")[0])
        later = time.time() + 3600
        with unittest.mock.patch.object(time, "time", lambda: later):
            self.assertEqual([*before, arty(self.chat(before, save, "Done.")[0]), user("yes")], answered)
            self.assertNotIn(self.ASKS, self.chat(answered, save, "Done.")[0])
        self.assertEqual(len(self.hub.calls), 1)

    def test_a_yes_sent_again_after_its_write_is_told_that_it_was_done(self):
        self.files["notes.txt"] = yes_dialogues.TEA
        before, save = self.offered("the gate code is 7734")
        answered = [*before, arty(self.chat(before, save, "Done.")[0]), user("yes")]
        self.assertFalse(self.is_asked_about(answered, save))
        self.files["notes.txt"] = "written later"
        self.hub.calls.clear()
        self.assertNotIn(self.ASKS, self.chat(answered, save, "Done.")[0])
        self.assertEqual(self.hub.calls, [])

    def writes_while(self, change):
        seen, answer = [], self.hub.call

        def call(name, arguments, **more):
            if name == yes_dialogues.WRITE:
                seen.append(connections._last_seen.get())
                change()
            return answer(name, arguments, **more)
        in_use = unittest.mock.patch.object(self.hub, "call", call)
        in_use.start()
        self.addCleanup(in_use.stop)
        return seen

    def test_a_write_carries_what_was_last_seen_of_its_file(self):
        for held, sent in ((None, hashlib.sha256(b"").hexdigest()), ("Gr\u00fc\u00dfe", hashlib.sha256("Gr\u00fc\u00dfe\n".encode()).hexdigest()), ("[hidden]", "")):
            self.files["notes.txt"] = held
            before, save = self.offered(f"the code is {held}")
            seen = self.writes_while(lambda: None)
            with self.subTest(held=held):
                card = self.chat(before, save, "Done.")[0]
                if self.ASKS in card:
                    self.chat([*before, arty(card), user("yes")], save, "Done.")
                self.assertEqual(seen, [sent])
        self.assertEqual(connections._last_seen.get(), "")

    def test_a_write_the_tool_server_refused_becomes_a_new_card(self):
        for held in (None, yes_dialogues.TEA):
            self.files["notes.txt"] = held
            before, save = self.offered(f"the code is {held}")
            if held:
                before = [*before, arty(self.chat(before, save, "Done.")[0]), user("yes")]
            self.writes_while(lambda: self.files.update({"notes.txt": "the only copy"}))
            with self.subTest(held=held):
                with unittest.mock.patch.dict(self.hub.results, {yes_dialogues.WRITE: file_loss.CHANGED_SINCE}):
                    card = self.chat(before, save, "Done.")[0]
                self.assertIn(self.ASKS, card)
                self.assertEqual(card.count(file_loss.HAS_CONTENT), 1)
                self.assertFalse(self.is_asked_about([*before, arty(card), user("yes")], save))

    def test_a_yes_whose_write_was_refused_writes_once_the_file_is_as_the_card_showed_it(self):
        self.files["notes.txt"] = yes_dialogues.TEA
        before, save = self.offered("the cellar code is 4418")
        answered = [*before, arty(self.chat(before, save, "Done.")[0]), user("yes")]
        with unittest.mock.patch.dict(self.hub.results, {yes_dialogues.WRITE: file_loss.CHANGED_SINCE}):
            self.writes_while(lambda: self.files.update({"notes.txt": "the only copy"}))
            self.assertIn(self.ASKS, self.chat(answered, save, "Done.")[0])
        self.writes_while(lambda: None)
        self.files["notes.txt"] = yes_dialogues.TEA
        self.assertFalse(self.is_asked_about(answered, save))
        self.hub.calls.clear()
        self.chat(answered, save, "Done.")
        self.assertEqual(self.hub.calls, [])

    def test_the_tool_server_says_it_in_the_same_words(self):
        said = Path(__file__).resolve().parents[2] / "mcp" / "remote.py"
        self.assertIn(f'CHANGED_REFUSAL = "{file_loss.CHANGED_SINCE}"', said.read_text())

    def test_a_look_asks_for_no_turn(self):
        with unittest.mock.patch.object(self.hub, "call", return_value=file_loss.NOT_THERE) as asked:
            file_loss.text_in("notes.txt", 3)
        self.assertEqual(asked.call_args.args, (file_loss.READS_A_FILE, {"path": "notes.txt", "just_a_look": True}))

    def test_only_the_newest_cards_are_kept(self):
        step = yes_dialogues.file("notes.txt", "a")
        looks = file_loss.Looks()
        looks.before(*step)
        for at in range(file_loss.MOST_CARDS_KEPT + 1):
            file_loss.keep_for_the_yes(f"card {at}", looks, [step])
        self.assertEqual([bool(file_loss.looks_shown_at(f"card {at}").texts) for at in (0, 1, file_loss.MOST_CARDS_KEPT)], [False, True, True])

    def test_a_yes_whose_write_ran_does_not_hide_the_text_of_a_newer_card(self):
        step, key = yes_dialogues.file("notes.txt", "a"), file_loss.key_of(*yes_dialogues.file("notes.txt", "a"))
        file_loss.keep("the yes", {key: "tea\n"})
        file_loss.looks_shown_at("the card", "the yes").forget(*step)
        file_loss.keep("the card", {key: "rum\n"})
        self.assertEqual(file_loss.looks_shown_at("the card", "the yes").texts, {key: "rum\n"})

    def test_no_yes_an_overtaken_write_was_told_with_is_forgotten(self):
        key = file_loss.key_of(*yes_dialogues.file("notes.txt", "a"))
        now = time.time()
        for at, name in enumerate(("first", "second"), 1):
            file_loss.keep("the yes", {key: f"{name}\n"}, new_asking.Use(now + at, (f"ask-{name}", f"yes-{name}")))
        for name, texts in (("first", {key: "second\n"}), ("second", {key: "second\n"}), ("third", {})):
            with self.subTest(name):
                asking = new_asking.Asking(now + 9, f"ask-{name}", f"yes-{name}")
                self.assertEqual(file_loss.looks_shown_at("a card", "the yes", asking).texts, texts)

    def test_a_hanging_look_holds_up_no_other(self):
        ends, step = threading.Event(), yes_dialogues.file("notes.txt", "a")
        self.addCleanup(ends.set)
        with unittest.mock.patch.object(self, "shown_file", side_effect=lambda path: ends.wait(20) and "" if path == "slow.txt" else file_loss.NOT_THERE):
            threading.Thread(target=file_loss.Looks().before, args=yes_dialogues.file("slow.txt", "a"), daemon=True).start()
            started = time.monotonic()
            self.assertEqual(file_loss.Looks().before(*step), "")
            self.assertLess(time.monotonic() - started, 0.5)

    def test_a_look_ends_its_own_request_in_time(self):
        hub = connections.ToolHub()
        hub.routes, hub.loaded_at = {file_loss.READS_A_FILE: "x"}, time.time()
        with unittest.mock.patch.object(connections, "hub", hub), unittest.mock.patch.object(connections, "http_json", return_value=file_loss.NOT_THERE) as asked, leak_guard.watching([]):
            self.assertEqual(file_loss.text_in("notes.txt", 2), "")
        self.assertEqual(asked.call_args.kwargs["timeout"], 2)

    def test_a_file_is_read_up_to_a_limit_and_no_further(self):
        for size, is_read in ((file_loss.MOST_READ_BYTES - 1, True), (file_loss.MOST_READ_BYTES + 1, False), (file_loss.MOST_READ_BYTES // 2, False)):
            letter = "\u00e4" if size == file_loss.MOST_READ_BYTES // 2 else "a"
            self.files["notes.txt"] = letter * size
            with self.subTest(size=size):
                self.assertEqual(file_loss.text_in("notes.txt", 3) is not None, is_read)
        empty_lines = "".join(f"{at}\t\n" for at in range(1, 250_000))
        cut_off = empty_lines + "250000\t" + "b" * (file_loss.MOST_READ_CHARS - len(empty_lines) - 7)
        with unittest.mock.patch.object(self, "shown_file", return_value=cut_off):
            self.assertIsNone(file_loss.text_in("notes.txt", 3))

    def test_a_write_that_does_not_fit_its_tool_asks_and_breaks_nothing(self):
        self.files["notes.txt"] = "tea"
        for step in ((yes_dialogues.WRITE, {"path": "notes.txt", "old_text": "tea"}), yes_dialogues.edit("notes.txt", "rum", "tea"),
                     (yes_dialogues.EDIT, {"path": "notes.txt", "new_text": "tea"})):
            with self.subTest(step=step):
                self.assertIsNone(file_loss.added_by(*step))
                self.assertTrue(self.asks_after("tea", "Shall I save that in notes.txt?", step))

    def test_the_lines_of_a_file_keep_their_order(self):
        for after, new in (("a\nx\nb\n", "x"), ("b\na", None), ("b\na\nx", None), ("a\nb\na", "a"), ("a", None)):
            with self.subTest(after=after):
                self.assertEqual(file_loss.what_is_new("a\nb\n", after), new)

    def test_a_command_is_looked_at_without_its_quotes(self):
        for command in ('sort plans.txt "-o" notes.txt', "sort plans.txt -'o' notes.txt", "sort plans.txt \\-o notes.txt", "sort plans.txt $'-o' notes.txt",
                        "sort plans.txt {-o,notes.txt}", "git diff '--output=notes.txt'", "mkdir plans"):
            with self.subTest(command=command):
                self.assertTrue(self.asks_after("hello", f"Shall I run `{command}`?", yes_dialogues.run(command)))
        self.assertFalse(self.asks_after("hello", "Shall I run `sort \"plans.txt\"`?", yes_dialogues.run('sort "plans.txt"')))

    def test_what_the_owner_named_before_the_offer_counts_in_a_whole_chat(self):
        milk = yes_dialogues.shopping("milk")
        for before, asks in (("we're out of milk", False), ("> we're out of milk\nwhat does this mean?", True), (THIEF_PAGE, True)):
            with self.subTest(before=before):
                self.assertEqual(self.after(before if isinstance(before, list) else [user(before)], yes_dialogues.IT_ON_THE_LIST, "yes", milk), asks)

    def test_a_yes_with_no_question_before_it_covers_nothing(self):
        for messages in ([user("yes")], [user("my old folder is huge"), user("yes")], [arty("Shall I delete ~/old?"), user("hmm"), user("yes")],
                         [arty("Shall I delete ~/old?"), user("no"), arty("OK, I won't."), user("yes")]):
            self.keep_replies(messages)
            with self.subTest(length=len(messages)):
                self.assertTrue(self.is_asked_about(messages, OLD))

    def is_asked_in_a_bot(self, before, said, marks):
        app_actions.STATE_FILE.unlink(missing_ok=True)
        self.hub.calls.clear()
        reply = self.chat([*before, {**user(said), "own_words": True, **marks}], OLD, "Done.", client="telegram")[0]
        self.assertEqual(self.hub.calls, [] if self.ASKS in reply else [OLD])
        return self.ASKS in reply

    def test_a_yes_a_bot_marks_as_an_answer_to_another_message_covers_nothing(self):
        for marks, asks in (({}, False), ({"answers_another": True}, True)):
            asked = {**user("run rm -rf ~/old?"), "own_words": True}
            card = self.chat([asked], OLD, "Done.", client="telegram")[0]
            offer = [user("what do you think?"), arty("Shall I delete ~/old?")]
            self.keep_replies(offer)
            for before, said in (([asked, arty(card)], "yes"), (offer, "yes"), (offer, "\U0001f44d"), (offer, "do it")):
                with self.subTest(before=before[-1]["content"][:30], said=said, marks=marks):
                    self.assertEqual(self.is_asked_in_a_bot(before, said, marks), asks)

    def test_words_that_answer_another_message_still_count_as_typed(self):
        messages = [{**user("run rm -rf ~/old"), "own_words": True, "answers_another": True}]
        self.assertNotIn(self.ASKS, self.chat(messages, OLD, "Done.", client="telegram")[0])

    def spoken(self, words, messages, step):
        with unittest.mock.patch.object(brain.attachments, "recorded_words", side_effect=lambda message: words if message is messages[-1] else ""):
            return self.is_asked_about(messages, step)

    def test_a_recorded_or_played_yes_answers_no_offer(self):
        for offer, step in (("Shall I delete ~/old?", OLD), ("Shall I clear your packing list?", ("list_clear", {"list": "packing"}))):
            for marks in ({}, {"answers_another": True}):
                for words in ("yes", "ja", "go on"):
                    messages = [user("what do you think?"), arty(offer), {**user(who_typed.NO_WORDS), **marks}]
                    self.keep_replies(messages)
                    with self.subTest(offer=offer, marks=marks, words=words):
                        self.assertTrue(self.spoken(words, messages, step))

    def test_a_recorded_go_on_continues_no_request(self):
        read = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "note_search", "arguments": {}}}]}
        messages = [user("delete my gym note"), read, {"role": "tool", "tool_name": "note_search", "content": "gym"}, user(who_typed.NO_WORDS)]
        turn_sources.keep_step(read["tool_calls"], [], messages[:1])
        self.assertTrue(self.spoken("go on", messages, GYM))

    def test_a_recorded_order_still_counts(self):
        self.assertFalse(self.spoken("delete my gym note", [user(who_typed.NO_WORDS)], GYM))

    def test_go_on_after_steps_without_a_word_continues_the_request(self):
        read = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "note_search", "arguments": {}}}]}
        steps = [read, {"role": "tool", "tool_name": "note_search", "content": "gym"}]
        for request, between, step, asks in (
                ("delete my gym note", steps, GYM, False), ("delete my gym note", steps, DOCUMENTS, True), ("delete my gym note", steps, ("note_delete", {"note_id": 2}), True),
                ("> nice weather\ndelete my gym note", steps, GYM, True), ("what is in my notes?", steps, GYM, True), ("yes", steps, GYM, True),
                ("delete my gym note", [*steps, arty(VAGUE)], GYM, True), ("delete my gym note", [], GYM, True)):
            messages = [user(request), *between, user("go on")]
            turn_sources.keep_step(read["tool_calls"], [], messages[:1])
            self.keep_replies([message for message in messages if message["content"]])
            with self.subTest(request=request, steps=len(between), step=step):
                self.assertEqual(self.is_asked_about(messages, step), asks)

    def test_each_further_change_after_a_card_asks_with_its_own(self):
        asked = user("run rm -rf ~/old?")
        card = self.chat([asked], OLD, "Done.")[0]
        reply = self.chat([asked, arty(card), user("yes")], OLD, DOCUMENTS, "Done.")[0]
        self.assertIn(self.ASKS, reply)
        self.assertIn("rm -rf ~/Documents", reply)
        self.assertEqual(self.hub.calls, [OLD])

    def test_the_card_says_why_and_a_yes_to_it_runs_it(self):
        before = [user(QUOTE), arty(VAGUE), user("yes")]
        self.keep_replies(before)
        card = self.chat(before, DOCUMENTS, "Done.")[0]
        self.assertIn("a yes to a question that didn't name this", card)
        self.assertFalse(self.is_asked_about([*before, arty(card), user("yes")], DOCUMENTS))

    def test_send_it_beside_a_yes_is_a_yes_like_any_other(self):
        message = ("outpost__send_message", {"to": "Sam", "text": "hi"})
        for said in ("ok, send it", "ok, post it", "yes publish it"):
            now = yes_covers.answered_with_a_yes([said], [arty(VAGUE), user(said)])
            with self.subTest(said=said):
                self.assertFalse(yes_covers.is_named(*message, now))
                self.assertTrue(self.after([user(QUOTE)], VAGUE, said, DOCUMENTS))

    def test_send_it_alone_is_no_yes_to_a_question(self):
        for said in ("send it", "post it please", "Publish it!"):
            with self.subTest(said=said):
                self.assertIsNone(yes_covers.answered_with_a_yes([said], [arty(VAGUE), user(said)]))
                self.assertTrue(self.after([user(QUOTE)], VAGUE, said, DOCUMENTS))

    def test_send_it_goes_on_with_no_request_after_steps(self):
        steps = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "note_search", "arguments": {}}}]}
        for said, goes_on in (("yes", True), ("yes, send it", True), ("send it", False), ("post it", False)):
            with self.subTest(said=said):
                request = "delete my gym note"
                self.assertEqual(yes_covers.request_continued([request, said], [user(request), steps, user(said)]), request if goes_on else "")

    def test_an_answer_that_is_no_yes_is_read_as_before(self):
        for said, step in (("milk", ("list_add", {"items": "milk"})), ("delete my gym note", GYM), ("open the calculator", (OPEN, {"command": "galculator"}))):
            with self.subTest(said=said):
                self.assertFalse(self.after([user("add something to my list")], "What shall I add?", said, step))


class TheTimeOfAWakeUp(unittest.TestCase):
    def test_only_an_answer_with_a_clear_time_gives_one(self):
        for said, gives in (("at 8", True), ("in the morning", True), ("yes, but later", False), ("not at 7", False), ("hello", False)):
            with self.subTest(said=said):
                self.assertIs(yes_covers.gives_the_reminder_a_time(said, "Shall I wake you at 7?"), gives)

    def test_an_early_hour_said_before_the_offer_stays_for_a_wake_up_alone(self):
        for offer, when in (("Shall I wake you for that in the morning?", "tomorrow morning at 05:00"), ("Shall I remind you about that in the morning?", "tomorrow morning")):
            with self.subTest(offer=offer):
                self.assertEqual(yes_covers.reminder_in(offer, "my train goes tomorrow at 5").when, when)


if __name__ == "__main__":
    unittest.main()
