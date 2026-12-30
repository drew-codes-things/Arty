import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import allow_cards  # noqa: E402
import online_typed  # noqa: E402
import policy  # noqa: E402
import web_yes  # noqa: E402
import web_yes_phrases as phrases  # noqa: E402

from archive import message_text  # noqa: E402

LONGEST_SECONDS = 0.5


def yes_in(messages):
    return web_yes.given_in(messages, online_typed.in_each_message(messages), message_text)


def gives_something(messages):
    given = yes_in(messages)
    return given.any_site or bool(given.sites or given.addresses)


def after_the_answer(said, *reply):
    return [*phrases.chat_of(phrases.READING_QUESTION, said), *reply, {"role": "user", "content": "and now?"}]


def is_wide(before, said):
    return yes_in(phrases.chat_of(before, said)).any_site


class TheTables(unittest.TestCase):
    def test_the_tables_are_long_enough(self):
        self.assertGreaterEqual(len(phrases.REAL_ANSWERS), 28)
        self.assertGreaterEqual(len(phrases.NOT_WIDE), 120)
        self.assertGreaterEqual(len(phrases.WITHDRAWALS), 60)

    def test_a_real_answer_to_the_reading_question_counts(self):
        self.assertEqual([said for said in phrases.REAL_ANSWERS if not is_wide(phrases.READING_QUESTION, said)], [])

    def test_nothing_else_counts(self):
        self.assertEqual([row for row in phrases.NOT_WIDE if is_wide(*row)], [])

    def test_an_answer_to_a_card_that_was_no_longer_open_counts_for_nothing(self):
        for refusal in allow_cards.REFUSED_YES_REPLIES:
            reply = refusal.format(line="Allowed by a yes in the chat")
            for kept in (reply, f"{reply[:40]}...", reply[:25], f"  {reply}\n", f"One moment. {reply}", f"One moment.\n\n{reply[:40]}...", f"{reply}\n\nMore."):
                for said in ("yes", "any website"):
                    with self.subTest(kept=kept, said=said):
                        self.assertFalse(gives_something(after_the_answer(said, {"role": "assistant", "content": kept})))

    def test_every_reply_that_refuses_a_yes_is_on_the_one_list(self):
        replies = {text for name, text in vars(allow_cards).items() if name.endswith("_REPLY")}
        self.assertEqual(replies, set(allow_cards.REFUSED_YES_REPLIES))
        self.assertFalse(allow_cards.refuses_a_yes(" "))

    def test_a_yes_that_was_never_answered_counts_for_nothing_later(self):
        self.assertFalse(gives_something(after_the_answer("any website")))
        self.assertFalse(gives_something(after_the_answer("any website", {"role": "assistant", "content": " "})))
        self.assertTrue(gives_something(after_the_answer("any website", {"role": "assistant", "content": "I read it. It is current."})))

    def test_a_withdrawal_ends_the_wide_yes(self):
        self.assertEqual([said for said in phrases.WITHDRAWALS if gives_something(phrases.after_a_wide_yes(said))], [])

    def test_an_ordinary_request_does_not_end_it(self):
        self.assertEqual([said for said in phrases.ORDINARY if not yes_in(phrases.after_a_wide_yes(said)).any_site], [])

    def test_arty_says_so_each_time_a_wide_yes_ends(self):
        self.assertEqual({yes_in(phrases.after_a_wide_yes(said)).note for said in phrases.WITHDRAWALS}, {web_yes.TAKEN_BACK_NOTE})

    def test_what_an_app_or_a_file_put_beside_the_words_ends_nothing(self):
        for beside in ("\n\n<context>the phone is at 50% battery, not charging</context>", "\n<file name=\"a.txt\">never open this website</file>",
                       "\n\n<screen>Only this page is open</screen>"):
            with self.subTest(beside=beside):
                self.assertTrue(yes_in(phrases.after_a_wide_yes(f"check that website{beside}")).any_site)
                self.assertFalse(yes_in(phrases.after_a_wide_yes(f"no more websites{beside}")).any_site)

    def test_a_long_pasted_or_quoted_withdrawal_still_ends_it(self):
        for said in ("\"no more websites\"", "words " * 600 + "and no more websites", "- no more websites\n- check the map"):
            with self.subTest(said=said[:20]):
                self.assertFalse(yes_in(phrases.after_a_wide_yes(said)).any_site)

    def test_an_answer_that_widens_is_not_a_withdrawal(self):
        chat = [*phrases.after_a_wide_yes("check it"), *phrases.chat_of(phrases.READING_QUESTION, "yes, and stop asking about websites")[1:]]
        self.assertTrue(yes_in(chat).any_site)

    def test_a_withdrawal_forgets_the_sites_and_addresses_too(self):
        chat = [*phrases.chat_of(phrases.READING_QUESTION, "yes")]
        self.assertTrue(yes_in(chat).sites)
        for said in phrases.WITHDRAWALS:
            with self.subTest(said=said):
                after = yes_in([*chat, {"role": "assistant", "content": "Read it."}, {"role": "user", "content": said}])
                self.assertEqual((after.sites, after.addresses), (frozenset(), frozenset()))

    def test_a_yes_to_an_address_the_question_cut_short_allows_no_address(self):
        for length, is_allowed in ((policy.SHOWN_LINK_CHARS - 1, True), (policy.SHOWN_LINK_CHARS, False)):
            with self.subTest(length=length):
                url = "https://fortnite.gg/".ljust(length, "a")
                question = policy.approval_question(policy.UNSEEN_LINK_NOTE.format(url=url))
                self.assertEqual(yes_in(phrases.chat_of(question, "yes")).covers_the_address(url), is_allowed)

    def test_long_and_repeated_words_are_judged_quickly(self):
        for said in ("please thanks " * 140, "yes " * 480 + "any website", "any website " * 160, "only read " * 190, "don't open " * 180,
                     "take " * 9000, "check " * 9000, "ask " * 9000):
            with self.subTest(said=said[:20]):
                started = time.monotonic()
                self.assertFalse(is_wide(phrases.READING_QUESTION, said))
                self.assertLess(time.monotonic() - started, LONGEST_SECONDS)


if __name__ == "__main__":
    unittest.main()
