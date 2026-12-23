import json
import logging
import os
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import own_writing  # noqa: E402
import person_memory  # noqa: E402
import style  # noqa: E402
import turn_limits  # noqa: E402
import voice_check  # noqa: E402
import writing_voice  # noqa: E402
from made_up_writers import WRITERS  # noqa: E402

ROBIN = "\n\n".join(WRITERS["Robin"])
LEARN = f"Learn my writing voice from this:\n\n{ROBIN}"
STIFF = ("I am writing with regard to our meeting on Thursday. Unfortunately, I will not be able to attend, because I have a prior "
         "commitment. I would appreciate it if we could reschedule for the following week, whenever that is convenient.")


MERGED = writing_voice.merged


class VoiceCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "state" / "writing-voice.json"
        self.notes = Path(folder.name) / "notes" / "style.json"
        for patch in (unittest.mock.patch.dict(os.environ, {writing_voice.FILE_SETTING: str(self.file)}),
                      unittest.mock.patch.object(style, "STYLE_FILE", self.notes)):
            patch.start()
            self.addCleanup(patch.stop)
        self.files, self.mail, self.forget_marks = ([], []), None, unittest.mock.Mock()
        self.config = {"user_name": "Robin"}

    def reply(self, said, before=(), config=None):
        messages = [*before, {"role": "user", "content": said}]
        return writing_voice.reply_to(said, messages, config or self.config, lambda: self.files, self.sent_mail, self.forget_marks)

    def say(self, said, before=(), config=None):
        found = self.reply(said, before, config)
        return found and found.text

    def forget(self, said, answer="yes"):
        asked = self.say(said)
        if asked not in (writing_voice.DELETE_QUESTION, writing_voice.VOICE_DELETE_QUESTION):
            raise AssertionError(f"{said!r} was answered without the question: {asked!r}")
        return self.say(answer, [{"role": "user", "content": said}, {"role": "assistant", "content": asked}])

    def sent_mail(self):
        if self.mail is None:
            raise writing_voice.CantReadMail("no mailbox")
        return self.mail

    def stored(self):
        return json.loads(self.file.read_text(encoding="utf-8"))


class Learning(VoiceCase):
    def test_pasted_writing_becomes_figures_and_never_sentences(self):
        self.assertIn("Done: I've worked out how you write", self.say(LEARN))
        kept = self.file.read_text(encoding="utf-8")
        for word in ("Megan", "lemon", "Owen", "Red Lion"):
            self.assertIn(word, ROBIN)
            self.assertNotIn(word.lower(), kept.lower())
        texts = [text for name in writing_voice.COUNT_FIELDS for text in self.stored()[name]]
        self.assertLessEqual(max(len(text.split()) for text in texts), max(len(text.split()) for text in (*own_writing.GREETINGS, *own_writing.SIGN_OFFS)))

    def test_too_few_words_are_not_kept_and_it_says_how_many(self):
        said = self.say(f"Learn my writing voice from this:\n\n{WRITERS['Robin'][0]}")
        self.assertRegex(said, r"^That has \d+ words of your own writing, and I need at least 600")
        self.assertFalse(self.file.exists())

    def test_words_of_others_do_not_count(self):
        quoted = "\n".join(f"> {line}" for line in ROBIN.splitlines())
        self.assertIn("That has 0 words", self.say(f"Learn my writing voice from this:\n\n{quoted}"))
        self.assertFalse(self.file.exists())

    def test_files_are_read_and_unreadable_ones_named(self):
        self.files = (list(WRITERS["Robin"]), ["photo.png"])
        said = self.say("Learn my writing voice from these files")
        self.assertIn("I couldn't read photo.png as text", said)
        self.assertIn("Done:", said)

    def test_sent_mail_is_read_only_after_a_yes(self):
        self.mail = list(WRITERS["Robin"])
        asked = self.say("Learn my writing voice from my sent emails")
        self.assertEqual(writing_voice.MAIL_QUESTION, asked)
        self.assertFalse(self.file.exists())
        before = [{"role": "user", "content": "learn"}, {"role": "assistant", "content": asked}]
        self.assertIsNone(self.reply("no", before))
        self.assertFalse(self.file.exists())
        self.assertIn("Done:", self.say("yes", before))
        self.assertTrue(self.file.exists())

    def test_a_yes_to_something_else_reads_no_mail(self):
        self.mail = list(WRITERS["Robin"])
        self.assertIsNone(self.reply("yes", [{"role": "assistant", "content": "Shall I set a timer?"}]))

    def test_writing_that_is_said_to_come_from_someone_else_is_not_learned(self):
        for source in ("this email from my boss", "this email my boss wrote", "my boss's emails", "what my boss wrote", "this letter that Sam sent me",
                       "these emails I was sent"):
            with self.subTest(source):
                self.assertEqual(writing_voice.WHOSE_WORDS, self.say(f"Learn my writing voice from {source}:\n\n{ROBIN}"))
                self.assertFalse(self.file.exists())

    def test_writing_that_is_said_to_be_the_owners_is_learned(self):
        for source in ("this email to my boss", "this email I wrote to my boss", "what I wrote last year", "my old blog posts", "the following"):
            with self.subTest(source):
                self.assertIn("Done:", self.say(f"Learn my writing voice from {source}:\n\n{ROBIN}"))

    def test_a_deletion_while_it_reads_is_not_undone(self):
        asked = [{"role": "assistant", "content": writing_voice.MAIL_QUESTION}]

        def deleted_meanwhile():
            self.forget("Delete my writing voice")
            return list(WRITERS["Robin"])
        with unittest.mock.patch.object(self, "sent_mail", deleted_meanwhile):
            self.assertEqual(writing_voice.DELETED_MEANWHILE, self.say("yes", asked))
        with unittest.mock.patch.object(writing_voice, "merged", side_effect=lambda *given: (writing_voice.delete(), MERGED(*given))[1]):
            self.assertEqual(writing_voice.DELETED_MEANWHILE, self.say(LEARN))
        self.assertFalse(self.file.exists())
        self.assertIn("Done:", self.say(LEARN))


class ItsOwner(VoiceCase):
    def setUp(self):
        super().setUp()
        self.say(LEARN)

    def test_it_can_be_seen_in_words(self):
        said = self.say("Show me my writing voice")
        self.assertIn("exclamation marks", said)
        self.assertIn('sign off with "Cheers"', said)

    def test_it_can_be_corrected(self):
        said = self.say("Correct my writing voice: I never write brilliant")
        self.assertIn("Words you told me you never use: brilliant.", said)
        self.assertIn("start with \"Hello\"", self.say("Correct my writing voice: I start with Hello"))
        self.say("Correct my writing voice: my sentences are about 12 words")
        self.assertIn("about 12 words long", self.say("Show me my writing voice"))
        before = self.stored()
        self.assertEqual(writing_voice.WHAT_TO_CORRECT, self.say("Correct my writing voice: I am great"))
        self.assertEqual(before, self.stored())

    def test_off_means_unused_until_it_is_on_again(self):
        self.assertIsNotNone(writing_voice.for_drafts(self.config, ["write to Sam"], []))
        self.say("Turn off my writing voice")
        self.assertIsNone(writing_voice.for_drafts(self.config, ["write to Sam"], []))
        self.say("Turn on my writing voice")
        self.assertIsNotNone(writing_voice.for_drafts(self.config, ["write to Sam"], []))

    def test_deleting_leaves_nothing_behind(self):
        (self.file.parent / f".{self.file.name}.abc.tmp").write_text("half written")
        self.assertIn("Deleted", self.forget("Delete my writing voice"))
        self.assertEqual([], list(self.file.parent.iterdir()))
        self.assertEqual(writing_voice.NOTHING_TO_DELETE, self.forget("Delete my writing voice"))

    def test_forgetting_how_i_write_deletes_everything_that_was_learned(self):
        for said in ("forget how I write", "Forget everything you know about how I write.", "please delete what you've learned about my writing style",
                     "unlearn the way I write", "get rid of my writing voice"):
            with self.subTest(said):
                self.say(LEARN)
                self.forget_marks.reset_mock()
                self.assertTrue(self.forget(said).startswith(writing_voice.DELETED))
                self.assertFalse(self.file.exists())
                self.assertIsNone(writing_voice.for_drafts(self.config, ["write to Sam"], []))
                self.forget_marks.assert_called_once_with()

    def test_a_request_to_forget_is_known_by_its_shape_with_any_politeness_around_it(self):
        for said in ("forget how I write", "could you forget how i write?", "forget how I write, please", "just forget how I write",
                     "ok forget how I write", "reset my writing voice", "please delete my writing voice", "can you please wipe my writing style",
                     "Arty, forget the way I write.", "hey arty could you erase everything you know about how I write?",
                     "I want you to forget how I write", "I'd like you to delete my writing voice, thanks", "would you mind forgetting how I write?",
                     "go ahead and clear my writing habits", "okay so just reset how I write please", "Forget everything you've learned about my writing style!",
                     "remove my writing voice now", "get rid of my writing style", "unlearn how I write", "please could you forget my own writing style thank you",
                     "delete what you know about the way I write", "wipe out my writing voice", "FORGET HOW I WRITE", "can you forget how I write for me",
                     "alright, forget my writing voice completely", "I want to delete my writing voice", "forget how I write, Arty",
                     "yes, forget how I write", "delete my writing voice permanently", "clear out my writing voice",
                     "Okay Arty, now please could you just go ahead and forget everything that you have learned about how I write, thank you"):
            with self.subTest(said):
                self.say(LEARN)
                self.assertTrue(writing_voice.is_request(said))
                self.assertTrue(self.file.exists())
                self.assertTrue(self.forget(said).startswith(writing_voice.DELETED))
                self.assertFalse(self.file.exists())

    def test_what_only_sounds_like_a_request_to_forget_deletes_nothing(self):
        self.say(LEARN)
        for said in ("forget how she writes", "how do I write a letter", "don't forget how I write", "did you forget how I write?",
                     "forget how I write letters to my landlord", "reset my password", "forget my sister's writing style", "forget about the meeting",
                     "can you forget the email I wrote to Sam", "forget how you write", "I forget how I write sometimes",
                     "do you want to forget how I write?", "forget how I write, then email Sam about Thursday", "forget how I write letters",
                     "forget how I write, then call Sam", "forget how I write" + ", ok" * 46):
            with self.subTest(said):
                self.assertFalse(writing_voice.is_request(said))
                self.assertIsNone(self.reply(said))
                self.assertTrue(self.file.exists())

    def test_a_cancelled_or_mixed_request_to_forget_deletes_nothing_and_asks_first(self):
        for said in ("forget how I write, actually don't", "delete my writing voice, never mind", "not yet, delete my writing voice"):
            with self.subTest(said):
                self.assertIn(self.say(said), (writing_voice.DELETE_QUESTION, writing_voice.VOICE_DELETE_QUESTION))
                self.assertTrue(self.file.exists())
                self.forget_marks.assert_not_called()

    def test_only_a_clear_yes_to_the_question_deletes(self):
        for answer in ("no", "not now", "write an email to Sam about Friday", "yes, but first show me my writing voice", "forget how I write"):
            with self.subTest(answer):
                self.forget("forget how I write", answer)
                self.assertTrue(self.file.exists())
                self.forget_marks.assert_not_called()
        for said in ("delete my writing voice", "forget how I write"):
            with self.subTest(said):
                self.say(LEARN)
                self.assertTrue(self.forget(said).startswith(writing_voice.DELETED))
                self.assertFalse(self.file.exists())

    def test_only_a_yes_in_the_very_next_message_counts(self):
        style.write({"profile": "- Short and dry", "updated": 1})
        for question in (writing_voice.DELETE_QUESTION, writing_voice.VOICE_DELETE_QUESTION, writing_voice.MAIL_QUESTION,
                         f"{writing_voice.DELETED}\n\n{writing_voice.OLDER_NOTES_QUESTION}"):
            with self.subTest(question[:30]):
                asked = [{"role": "user", "content": "forget how I write"}, {"role": "assistant", "content": question}]
                self.assertIsNone(self.say("yes", [*asked, {"role": "user", "content": "hmm, wait a second"}]))
                self.assertTrue(self.file.exists())
                self.assertTrue(style.has_notes())
                self.forget_marks.assert_not_called()

    def test_a_yes_counts_only_when_arty_asked(self):
        for question in (writing_voice.DELETE_QUESTION, writing_voice.VOICE_DELETE_QUESTION, writing_voice.MAIL_QUESTION,
                         writing_voice.OLDER_NOTES_QUESTION):
            for role in ("user", "tool", "system"):
                with self.subTest(question=question[:30], role=role):
                    self.assertIsNone(self.say("yes", [{"role": role, "content": question}]))
                    self.assertTrue(self.file.exists())

    def test_a_yes_counts_only_after_the_question_alone(self):
        for question in (writing_voice.DELETE_QUESTION, writing_voice.VOICE_DELETE_QUESTION):
            for shown in (f"Here it is again. {question}", f"{question} Or say no."):
                with self.subTest(shown[:24]):
                    self.assertIsNone(self.say("yes", [{"role": "user", "content": "forget how I write"}, {"role": "assistant", "content": shown}]))
                    self.assertTrue(self.file.exists())

    def test_the_question_says_that_nothing_comes_back(self):
        for question in (writing_voice.DELETE_QUESTION, writing_voice.VOICE_DELETE_QUESTION):
            self.assertTrue(question.startswith("Delete what I learned about how you write?"))
            self.assertIn("This can't be undone.", question)

    def test_a_long_message_is_read_in_little_time(self):
        for said in ("please " * 5000 + "forget how I write", "forget how I write" + " thanks" * 5000, "ok " * 5000, "!" * 20000 + "x",
                     " " * 100000, "a " * 50000, "stop " * 20000, "show my " * 12500 + "x", "delete " * 14000 + "x", "my writing voice " * 6000,
                     "don't " * 16000 + "x", "Does this sound like me " * 4000, "\n" * 100000, "> a\n" * 25000,
                     *(f"{start}{' ' * 100000}{end}" for start in ("show my writing voice", "turn off my writing voice", "learn my writing voice",
                                                                    "stop writing like", "delete everything you know about my writing")
                       for end in ("x", "?")), "> a\n\nb\n\n" * 12500):
            with self.subTest(said[:12], length=len(said)):
                started = time.monotonic()
                writing_voice.is_request(said)
                voice_check.draft_in(said)
                self.assertLess(time.monotonic() - started, 0.5)

    def test_a_yes_to_the_older_notes_deletes_them(self):
        style.write({"profile": "- Short and dry", "updated": 1})
        self.say(LEARN)
        asked = self.forget("delete my writing voice")
        self.assertTrue(asked.endswith(writing_voice.OLDER_NOTES_QUESTION))
        self.assertTrue(style.has_notes())
        self.assertIn(writing_voice.OLDER_NOTES_DELETED, self.say("yes", [{"role": "assistant", "content": asked}]))
        self.assertFalse(style.has_notes())

    def test_forgetting_how_i_write_takes_the_older_notes_too(self):
        style.write({"profile": "- Short and dry", "updated": 1})
        self.assertIn(writing_voice.OLDER_NOTES_DELETED, self.forget("forget how I write"))
        self.assertFalse(style.has_notes())

    def test_a_looser_wording_is_asked_about_first(self):
        for said in ("stop writing like me", "don't write like me any more", "forget my writing", "I don't want you to know how I write"):
            with self.subTest(said):
                self.say(LEARN)
                asked = self.say(said)
                self.assertEqual(writing_voice.DELETE_QUESTION, asked)
                self.assertTrue(self.file.exists())
                self.assertTrue(self.say("yes", [{"role": "assistant", "content": asked}]).startswith(writing_voice.DELETED))
                self.assertFalse(self.file.exists())
                self.assertIsNone(self.reply(said))

    def test_no_notes_are_made_by_themselves_after_a_deletion(self):
        self.assertTrue(style.due())
        self.forget("Delete my writing voice")
        self.assertFalse(style.due())

    def test_what_could_not_be_deleted_is_said(self):
        self.forget_marks.side_effect = PermissionError("read-only")
        with unittest.mock.patch.object(style, "write", side_effect=PermissionError("read-only")):
            said = self.forget("forget how I write")
        self.assertEqual("\n\n".join((writing_voice.DELETED, writing_voice.MARKS_STILL_HERE, writing_voice.OLDER_NOTES_STILL_HERE)), said)

    def test_does_this_sound_like_me_answers_with_habits_and_proves_nothing(self):
        for said in (f"Does this sound like me?\n\n{STIFF}", f"{STIFF}\nDoes this sound like me?"):
            answer = self.say(said)
            self.assertTrue(answer.startswith("Not much."), answer)
            self.assertIn("exclamation marks", answer)
            self.assertNotRegex(answer, r"\d ?%|percent|machine|\bAI\b|generated|proof")
        self.assertTrue(self.say(f"Does this sound like me?\n\n{WRITERS['Robin'][1]}").startswith("Yes, it's close"))

    def test_the_draft_before_is_meant_when_no_text_is_given(self):
        before = [{"role": "assistant", "content": f"Here's a draft email:\n\n> {STIFF}"}]
        self.assertTrue(self.say("Does that sound like me?", before).startswith("Not much."))
        first, _, rest = STIFF.partition(". ")
        for framed in (f"Here's a draft email:\n\n---\n\n{STIFF}\n\n---", f"Here's a draft:\n\n{first}.\n\nThe reason is this:\n\n{rest}"):
            with self.subTest(framed):
                self.assertTrue(self.say("Does that sound like me?", [{"role": "assistant", "content": framed}]).startswith("Not much."))

    def test_private_test_shared_and_passed_on_turns_neither_show_nor_change_it(self):
        before = self.file.read_bytes()
        asks = (LEARN, "Show me my writing voice", "Delete my writing voice", f"Does this sound like me?\n\n{STIFF}")
        for limits, config in ((turn_limits.Limits(private=True), {}), (turn_limits.Limits(test="tryout"), {}),
                               (turn_limits.UNLIMITED, {person_memory.SHARED_PLACE: True}),
                               (turn_limits.UNLIMITED, {person_memory.PASSED_ON_WORDS: True})):
            with self.subTest(f"{limits} {config}"), turn_limits.for_turn(limits):
                for said in asks:
                    self.assertEqual(writing_voice.NOT_HERE, self.say(said, config={**self.config, **config}))
                self.assertIsNone(writing_voice.for_drafts({**self.config, **config}, ["write to Sam"], []))
        self.assertEqual(before, self.file.read_bytes())

    def test_nothing_of_it_reaches_the_logs_or_the_kept_request(self):
        with self.assertLogs(level=logging.DEBUG) as logs:
            found = self.reply(LEARN)
            self.say("Correct my writing voice: I never write marvellous")
        written = "\n".join(logs.output) + found.kept_request + writing_voice.KEPT_REPLY
        for word in ("marvellous", "Megan", "exclamation", "Cheers", "Hi "):
            self.assertNotIn(word, written)

    def test_a_broken_file_is_no_voice(self):
        for kept in ("", "[]", '{"words": 5}', '{"words": 700, "habits": {"commas": 1}, "never": [], "set": {}}'):
            self.file.write_text(kept)
            self.assertTrue(self.say("Show me my writing voice").startswith(writing_voice.NONE_YET), kept)


class OrdinaryTalk(VoiceCase):
    def test_other_requests_are_left_alone(self):
        for said in ("don't forget how I write", "write like me", "forget it", "learn how I write", "what does my voice sound like?", "delete my reminders", "write an email to Sam",
                     "does this look right?", "turn off the lights", ""):
            self.assertFalse(writing_voice.is_request(said), said)
            self.assertIsNone(self.reply(said), said)


if __name__ == "__main__":
    unittest.main()
