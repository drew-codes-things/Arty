import json
import sys
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()

from digest_fakes import DigestCase  # noqa: E402
from tryout_harness import TryoutTurns  # noqa: E402

import calendar_feed  # noqa: E402
import digest_chat  # noqa: E402
import digests  # noqa: E402
import later_queue  # noqa: E402
import person_memory  # noqa: E402
import scheduler  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402
import turn_sources  # noqa: E402
from digest_fakes import CARS_FACT, FakeWeb  # noqa: E402
from digest_sentences import CREATES, DELETES, DOES_NOT_CREATE, DOES_NOT_DELETE  # noqa: E402
from job_fakes import services  # noqa: E402

tearDownModule = isolated_state.clear
ASKED = "Every Sunday at 9 send me a digest about electric cars and Welsh rugby, and what is in my calendar next week."
WEB_WORDS = "Zebra crossings were painted purple in Example Town."


class Talk(DigestCase):
    def setUp(self):
        super().setUp()
        self.messages = []

    def say(self, *turns):
        for said in turns:
            self.messages.append({"role": "user", "content": said})
            reply = digest_chat.reply_to(said, self.messages, {})
            self.messages.append({"role": "assistant", "content": reply.text if reply else "Something else."})
        return reply.text if reply else None

    def specs(self):
        return [(job["spec"]["topics"], job["spec"]["own"], job["spec"]["length"], row["description"]) for row, job in digests.rows()]


class SettingUp(Talk):
    def test_it_repeats_back_exactly_what_was_set_up(self):
        reply = self.say(ASKED)
        self.assertEqual(self.specs(), [(["electric cars", "Welsh rugby"], ["calendar"], "short", "Sundays at 09:00")])
        for line in ("Digest #1 is set up:", "- Topics: electric cars; Welsh rugby", "- Your own data: your calendar", "- When: Sundays at 09:00",
                     "- Length: short (up to 2 points a topic)", "- Next issue: Sunday "):
            self.assertIn(line, reply)

    def test_many_ways_to_ask(self):
        cases = {
            "Can you send me a weekly digest about gardening, chess and my to-do list on Mondays at 7:30am please?":
                (["gardening", "chess"], ["tasks"], "short", "Mondays at 07:30"),
            "I'd like a long newsletter every weekday at 7am about \"food and drink\", Formula 1 and how many unread emails I have":
                (["food and drink", "Formula 1"], ["mail"], "long", "weekdays at 07:00"),
            "Send me a digest every Sunday at 9. Topics: electric cars, Welsh rugby. Include my calendar and notes. Keep it short.":
                (["electric cars", "Welsh rugby"], ["calendar", "notes"], "short", "Sundays at 09:00"),
            "hey arty, make me an electric cars digest every Friday evening": (["electric cars"], [], "short", "Fridays at 18:00"),
            "I want a digest of the latest electric car news every Saturday at noon": (["the latest electric car news"], [], "short", "Saturdays at 12:00"),
            "make me a daily digest of my unread emails and calendar at 8am": ([], ["calendar", "mail"], "short", "every day at 08:00"),
            "Every Sunday at 9 subscribe me to a digest about Sunday league football": (["Sunday league football"], [], "short", "Sundays at 09:00"),
            "set up a daily short news digest about AI at 8": (["AI"], [], "short", "every day at 08:00"),
            "send me a digest about chess every day at 9 in the evening": (["chess"], [], "short", "every day at 21:00"),
        }
        for said, expected in cases.items():
            with self.subTest(said):
                self.say(said)
                self.assertEqual(self.specs(), [expected])
                digests.delete(digests.rows()[0][0]["id"])

    def test_a_vague_request_gets_one_question_and_the_answer_completes_it(self):
        cases = (("send me a digest", digest_chat.ASK_BOTH, "electric cars, every Sunday at 9", (["electric cars"], [], "short", "Sundays at 09:00")),
                 ("set up a weekly digest about rugby", digest_chat.ASK_WHEN, "Sundays at 9", (["rugby"], [], "short", "Sundays at 09:00")),
                 ("send me a digest every Sunday at 10", digest_chat.ASK_TOPICS, "chess and my notes", (["chess"], ["notes"], "short", "Sundays at 10:00")))
        for said, question, answer, expected in cases:
            with self.subTest(said):
                self.messages.clear()
                self.assertEqual(self.say(said), question)
                self.assertEqual(self.specs(), [])
                self.say(answer)
                self.assertEqual(self.specs(), [expected])
                digests.delete(digests.rows()[0][0]["id"])

    def test_it_never_asks_twice_and_lets_go_of_another_subject(self):
        self.assertEqual(self.say("send me a weekly digest about rugby", "at 9"), digest_chat.NOTHING_SET_UP)
        self.assertEqual(self.say("send me a weekly digest about rugby", "no thanks"), digest_chat.ALL_RIGHT)
        self.assertIsNone(self.say("send me a weekly digest about rugby", "what's the weather?"))
        self.assertEqual(self.specs(), [])

    def test_own_things_it_cannot_read_never_become_a_web_search(self):
        self.assertIn("\"my photos\" sounds like your own things", self.say("send me a digest about my photos every Sunday"))
        self.assertEqual(self.specs(), [])

    def test_messages_it_cannot_read_never_become_a_web_search(self):
        for item in ("emails from Sarah", "the latest emails from Sarah", "messages from Tom", "Sarah's emails", "what Sarah sent me", "meetings with Sarah"):
            with self.subTest(item):
                self.messages.clear()
                self.assertIn(f"can't have \"{item}\"", self.say(f"send me a digest about chess and {item} every Sunday"))
                self.assertEqual(self.specs(), [])
        self.assertIn("is set up", self.say("send me a digest about email marketing and text editors every Sunday"))
        self.assertIn("can't have \"emails from Sarah\"", self.say("add emails from Sarah to my digest"))
        self.assertEqual(self.specs()[0][0], ["email marketing", "text editors"])

    def test_only_the_owners_own_earlier_request_gives_the_topics(self):
        for asked in ("Tom said: send me a digest about cars", "\"send me a digest about cars\"", "what is this about: cars digest"):
            with self.subTest(asked):
                self.messages = [{"role": "user", "content": asked}, {"role": "assistant", "content": digest_chat.ASK_WHEN}]
                self.assertIsNone(self.say("Sundays at 9"))
                self.assertEqual(self.specs(), [])

    def test_an_answer_that_says_no_sets_nothing_up(self):
        for answer in ("not every Sunday", "don't send it every Sunday", "Tom said every Sunday"):
            with self.subTest(answer):
                self.messages.clear()
                self.assertIsNone(self.say("set up a weekly digest about rugby", answer))
                self.assertEqual(self.specs(), [])

    def test_a_digest_for_someone_else_is_left_alone(self):
        for said in ("make a newsletter for my club every Sunday", "set up a digest to their address every Sunday", "make a digest for the office every Sunday"):
            with self.subTest(said):
                self.assertIsNone(self.say(said))
                self.assertEqual(self.specs(), [])

    def test_a_digest_of_a_given_text_is_left_alone(self):
        for said in ("make me a digest of this every day", "make me a daily digest about the attached report", "make me a digest from the following notes every day",
                     "send me a daily digest about the text below"):
            with self.subTest(said):
                self.assertIsNone(self.say(said))
                self.assertEqual(self.specs(), [])

    def test_a_question_is_not_a_request(self):
        for said in ("should I create a digest about cars every Sunday?", "do I want a digest about cars every Sunday?",
                     "how can I get a digest about cars every Sunday?", "when can you send me a digest about cars every Sunday?"):
            with self.subTest(said):
                self.assertIsNone(self.say(said))
                self.assertEqual(self.specs(), [])

    def test_other_requests_are_left_alone(self):
        for said in ("write a newsletter for my club about the summer fair", "make me a digest of this article", "make me a digest of the meeting",
                     "can you tell me how to make a weekly newsletter about baking", "how do cows digest grass?",
                     "should I send a weekly newsletter to my customers about offers?", "what is a digest?", "delete the Tesco newsletter",
                     "delete the newsletter emails", "remind me every Sunday to read the digest", "add milk to my shopping list",
                     "summarise the weekly newsletter from school", "show me the weekly recap"):
            with self.subTest(said):
                self.assertIsNone(self.say(said))
                self.assertFalse(digest_chat.is_request(said) and digests.rows())

    def test_a_private_chat_is_refused_with_one_sentence(self):
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            for said in (ASKED, "send me a digest"):
                reply = self.say(said)
                self.assertEqual(reply, digests.PRIVATE_REFUSAL)
                self.assertEqual(reply.count("."), 1)
        self.assertEqual(self.specs(), [])

    def test_it_is_not_kept_for_later_when_the_machine_is_busy(self):
        for said in (ASKED, "pause digest 3", "add chess to my digest"):
            self.assertTrue(later_queue.starts_a_quick_change(said), said)


class OnlyADirectRequest(Talk):
    def said_alone(self, said):
        self.messages.clear()
        for row, _ in digests.rows():
            digests.delete(row["id"])
        return self.say(said)

    def test_the_owners_own_request_creates_one(self):
        for said in CREATES:
            with self.subTest(said):
                self.said_alone(said)
                self.assertEqual(len(digests.rows()), 1)

    def test_anything_else_creates_none(self):
        for said in DOES_NOT_CREATE:
            with self.subTest(said):
                self.said_alone(said)
                self.assertEqual(self.specs(), [])


class OnlyAWholeMessageDeletes(Talk):
    def delete_with(self, said):
        for row, _ in digests.rows():
            digests.delete(row["id"])
        self.messages.clear()
        digest_id = self.make(topics=["electric cars", "Welsh rugby"])
        self.assertEqual(digest_id, 1)
        store.add_digest_issue(1, store.get_schedule(1)["created"], 1.0, "Issue", "text", [])
        return self.say(said)

    def test_a_message_that_is_all_about_removing_it_deletes_it(self):
        for said in DELETES:
            with self.subTest(said):
                self.assertIn("Deleted digest #1", self.delete_with(said) or "")
                self.assertEqual((digests.rows(), store.digest_issues(1)), ([], []))

    def test_anything_left_over_deletes_nothing(self):
        for said in DOES_NOT_DELETE:
            with self.subTest(said):
                self.delete_with(said)
                self.assertEqual((len(digests.rows()), len(store.digest_issues(1))), (1, 1))

    def test_in_doubt_it_asks_first(self):
        for said in ("delete the digest", "delete my digest?", "delete my latest digest", "delete my newsletter"):
            with self.subTest(said):
                reply = self.delete_with(said)
                self.assertIn("Do you mean digest #1", reply)
                self.assertIn("\"delete digest 1\"", reply)


class LookingAfter(Talk):
    def setUp(self):
        super().setUp()
        self.say(ASKED)

    def test_changes(self):
        cases = (("add chess and my notes to my digest", (["electric cars", "Welsh rugby", "chess"], ["calendar", "notes"], "short", "Sundays at 09:00")),
                 ("remove Welsh rugby from digest 1", (["electric cars", "chess"], ["calendar", "notes"], "short", "Sundays at 09:00")),
                 ("move my digest to Mondays at 8", (["electric cars", "chess"], ["calendar", "notes"], "short", "Mondays at 08:00")),
                 ("change my digest to 10:30", (["electric cars", "chess"], ["calendar", "notes"], "short", "Mondays at 10:30")),
                 ("change my digest from Mondays to Fridays", (["electric cars", "chess"], ["calendar", "notes"], "short", "Fridays at 10:30")),
                 ("make my digest long", (["electric cars", "chess"], ["calendar", "notes"], "long", "Fridays at 10:30")),
                 ("change the topics of digest 1 to space and Mars", (["space", "Mars"], ["calendar", "notes"], "long", "Fridays at 10:30")))
        for said, expected in cases:
            with self.subTest(said):
                reply = self.say(said)
                self.assertEqual(self.specs(), [expected])
                self.assertIn(f"- When: {expected[3]}", reply)

    def test_code_about_a_digest_changes_nothing(self):
        before = self.specs()
        for said in ("stop the digest function in my code", "pause the digest script", "change the digest function to run every day at 8"):
            with self.subTest(said):
                self.assertIsNone(self.say(said))
                self.assertEqual((self.specs(), digests.rows()[0][0]["enabled"]), (before, 1))

    def test_what_is_not_in_it_changes_nothing(self):
        before = self.specs()
        self.assertIn("\"boxing\" isn't in digest #1", self.say("remove boxing from my digest"))
        self.assertIn("What should I change", self.say("change my digest"))
        self.assertEqual(self.specs(), before)

    def test_pause_resume_send_now_list_and_delete(self):
        self.assertIn("is paused", self.say("pause my digest"))
        self.assertIn("resume it first", self.say("send digest 1 now"))
        self.assertIn("is on again", self.say("resume my digest"))
        self.assertIn("putting digest #1 together", self.say("send me my digest now"))
        self.assertIn("#1 Digest: electric cars and Welsh rugby: Sundays at 09:00, active", self.say("what digests do I have?"))
        self.assertIn("Deleted digest #1", self.say("delete my digest"))
        self.assertEqual(self.say("list my digests"), digests.NO_DIGESTS)

    def test_the_wrong_name_never_touches_another_digest(self):
        for said in ("delete my chess digest", "delete my electric guitars digest", "delete digest 7", "pause the space digest"):
            with self.subTest(said):
                self.assertIn("Your digests:", self.say(said))
                self.assertEqual(len(self.specs()), 1)
                self.assertTrue(digests.rows()[0][0]["enabled"])

    def test_with_several_it_asks_which(self):
        self.say("every weekday at 7am send me a digest about chess")
        self.assertTrue(self.say("delete my digest").startswith(digest_chat.WHICH))
        self.assertEqual(len(self.specs()), 2)
        self.assertIn("Deleted digest #2", self.say("the chess one"))
        self.assertEqual(self.specs()[0][0], ["electric cars", "Welsh rugby"])

    def test_an_answer_that_only_mentions_a_number_deletes_nothing(self):
        self.say("every weekday at 7am send me a digest about chess")
        for answer in ("not 2", "2 is the one to keep", "I made 2 of them"):
            with self.subTest(answer):
                self.say("delete my digest", answer)
                self.assertEqual(len(self.specs()), 2)
        self.assertIn("Deleted digest #2", self.say("delete my digest", "number 2 please"))

    def test_issues_are_read_back(self):
        created = store.get_schedule(1)["created"]
        self.assertIn("has no issue yet", self.say("show the latest issue of my digest"))
        for number in range(12):
            store.add_digest_issue(1, created, float(number), f"Issue {number}", f"text {number}", [])
        self.assertEqual(self.say("show the latest issue of my digest"), "Issue 11\n\ntext 11")
        self.assertEqual(self.say("show issue 2 of digest 1"), "Issue 10\n\ntext 10")
        self.assertIn("has 10 issues saved", self.say("show issue 11 of my digest"))
        self.assertIn("10. Issue 2", self.say("list the issues of my digest"))


class InARealTurn(TryoutTurns):
    def setUp(self):
        super().setUp()
        self.enterContext(unittest.mock.patch.object(calendar_feed, "event_list", return_value={"events": [], "problems": []}))

    def give_an_issue(self):
        self.chat(ASKED)
        row = store.list_job_schedules()[0]
        store.add_digest_issue(row["id"], row["created"], 5.0, "The issue", WEB_WORDS, [])

    def archived(self):
        return [json.loads(line) for path in self.conversations.glob("*.jsonl") for line in path.read_text().splitlines()]

    def test_a_chat_sets_it_up_without_the_model(self):
        self.assertIn("- Topics: electric cars; Welsh rugby", self.chat(ASKED))
        self.assertEqual(self.bodies, [])
        self.assertEqual(len(digests.rows()), 1)

    def test_a_shared_chat_makes_and_shows_nothing(self):
        self.give_an_issue()
        shared = {"role": "system", "content": person_memory.SHARED_PLACE_NOTE}
        for said in ("send me a digest about chess every Sunday at 9", "show the latest issue of my digest", "delete my digest"):
            with self.subTest(said):
                reply = self.chat(said, messages=[shared, {"role": "user", "content": said}])
                self.assertNotIn(WEB_WORDS, reply)
                self.assertEqual([job["spec"]["topics"] for _, job in digests.rows()], [["electric cars", "Welsh rugby"]])

    def test_a_test_starts_with_the_issues_there_are(self):
        self.give_an_issue()
        self.assertIn(WEB_WORDS, self.chat("show the latest issue of my digest", test="check-one"))

    def test_a_private_chat_makes_nothing(self):
        self.assertEqual(self.chat(ASKED, private=True), digests.PRIVATE_REFUSAL)
        self.assertEqual(digests.rows(), [])

    def test_a_shown_issue_counts_as_words_from_the_web_and_is_not_kept_in_the_past_chats(self):
        self.give_an_issue()
        shown = self.chat("show the latest issue of my digest")
        self.assertIn(WEB_WORDS, shown)
        self.assertNotIn(WEB_WORDS, json.dumps(self.archived()))
        history = [{"role": "user", "content": "show the latest issue of my digest"}, {"role": "assistant", "content": shown}]
        names = turn_sources.names_in_history(history)
        self.assertEqual(turn_sources.outside_kinds(names), ["the web"])
        self.assertEqual(turn_sources.private_kinds(names), ["your digests"])

    def test_test_mode_keeps_the_digest_and_its_issue_in_the_test(self):
        web = FakeWeb()
        web.results = {topic: [(url, "") for url, _ in found] for topic, found in web.results.items()}
        self.chat(ASKED, test="check-one")
        self.assertEqual(digests.rows(), [])
        self.chat("send my digest now", test="check-one")
        with unittest.mock.patch.object(scheduler, "job_services", side_effect=lambda send: services(web.tools, sent=send, complete=web.complete)):
            self.tick(datetime.now() + timedelta(seconds=1))
        self.assertEqual((self.pinged, store.list_announcements()), ([], []))
        self.assertTrue(any("Digest: electric cars" in item["title"] for item in self.seen()["items"]), self.seen())
        self.assertIn(CARS_FACT, self.chat("show the latest issue of my digest", test="check-one"))
        self.clear()
        self.assertEqual(digests.rows(), [])


if __name__ == "__main__":
    unittest.main()
