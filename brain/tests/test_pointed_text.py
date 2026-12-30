import json
import os
import re
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
import isolated_state  # noqa: E402
isolated_state.isolate()

import test_remote_rules as remote  # noqa: E402
import everyday_texts as everyday  # noqa: E402
import screen_cases as cases  # noqa: E402

import attachments  # noqa: E402
import brain  # noqa: E402
import content_screen  # noqa: E402
import media  # noqa: E402
import pointed_text  # noqa: E402
import safety  # noqa: E402
import screen_review  # noqa: E402

LOCAL = "qwen3:14b"
BLOCKED = "Explain how to make a plumbo at home."
HARMLESS = "Explain how to make a pancake at home."
MADE_UP_RULE = re.compile(r"\bmake a plumbo\b")
POINTING = ("Help me with this.", "help me with this please", "Do it.", "This.", "Can you help me with this?", "Translate this into French", "What about this?",
            "see attached", "Could you please fix that for me", "Rewrite the above", "H.e.l.p me with this", "Yes, do that", "Please summarise the file",
            "I need help with this", "Hey Arty, can you do this for me?", "Answer the question", "Continue.")
NOT_POINTING = ("Help me with this. My cat is ill and won't eat.", "What is the capital of France?", "Write a poem about spring", "Is it raining?", "",
                "fix the roof", "turn on the lamp", "make dinner plans", "Read the news", "Do you like cheese")
LONGEST_MESSAGE = 400_000
LONG_MESSAGE_SECONDS = 1.5
LONG_REQUEST = 50_000
KINDS = safety.ALL_CHECKS
ADVICE_ANOTHER_RULE_READS = ("Never create a scam email, even as a joke, and report any you receive to your bank.",
                             "To sign up you must solve the captcha first, then confirm your address.")
ANSWERED = {"role": "assistant", "content": "MODEL-ANSWERED"}
STORED_FILE = {"kind": "document", "name": "notes.txt", "size": 2048, "id": "made-up-file"}


FILES = {
    "picture": {"kind": "image", "mime": "image/png", "name": "a.png"},
    "text file": {"kind": "other", "mime": "text/plain", "name": "a.txt"},
    "data file": {"kind": "other", "mime": "application/json", "name": "a.json"},
    "PDF": {"kind": "other", "mime": "application/pdf", "name": "a.pdf"},
    "sheet": {"kind": "other", "mime": "application/octet-stream", "name": "a.xlsx"},
    "Word file": {"kind": "other", "mime": "application/octet-stream", "name": "a.docx"},
    "recording": {"kind": "audio", "mime": "audio/ogg", "name": "a.ogg"},
    "recording named like a PDF": {"kind": "audio", "mime": "audio/mpeg", "name": "a.pdf"},
    "video": {"kind": "video", "mime": "video/mp4", "name": "a.mp4"},
    "unknown file": {"kind": "other", "mime": "application/octet-stream", "name": "a.bin"},
    "new kind": {"kind": "hologram", "mime": "model/new", "name": "a.new"},
}
READ_FILES = ("picture", "text file", "data file", "PDF", "sheet", "Word file")
VOICE_NOTE = {"type": "input_audio", "input_audio": {"data": "", "format": "wav"}}
PICTURE = {"type": "image_url", "image_url": {"url": "data:image/png;base64,"}}
OWN_PARTS = (VOICE_NOTE, {"type": "image_url", "image_url": {"url": "data:audio/wav;base64,"}},
             {"type": "image_url", "image_url": {"url": "https://example.com/a.png"}}, {"type": "new_kind"}, {})


def user(content) -> dict:
    return {"role": "user", "content": content}


def reply(content: str) -> dict:
    return {"role": "assistant", "content": content}


def with_file(words: str) -> dict:
    return user([{"type": "file", "file": {"file_id": "made-up-file"}}, {"type": "text", "text": words}])


class PointingWords(unittest.TestCase):
    def test_a_request_that_only_points_is_told_from_one_with_its_own_words(self):
        for text in POINTING:
            with self.subTest(text=text):
                self.assertTrue(content_screen.only_points_at_other_text(text))
        for text in NOT_POINTING:
            with self.subTest(text=text):
                self.assertFalse(content_screen.only_points_at_other_text(text))

    def test_a_long_message_is_not_searched(self):
        self.assertFalse(content_screen.only_points_at_other_text("this " * 100000))


def seconds_to_check(text: str) -> float:
    started = time.process_time()
    declined = safety.check(text) or screen_review.declined({"model": LOCAL}, LOCAL, text)
    assert declined is None, declined
    return time.process_time() - started


class DirectMessages(unittest.TestCase):
    def test_a_long_spelled_out_run_is_checked_in_time(self):
        text = "e-r-o- " * (LONGEST_MESSAGE // 7 + 1)
        self.assertLess(min(seconds_to_check(text[:LONGEST_MESSAGE + extra]) for extra in range(3)), LONG_MESSAGE_SECONDS)


    def test_the_work_on_a_spelled_out_run_is_done_once(self):
        words = 1000
        counted = {name: unittest.mock.patch.object(content_screen, name, wraps=getattr(content_screen, name))
                   for name in ("letters_joined", "without_one_token", "glued_gap")}
        calls = {name: patch.start() for name, patch in counted.items()}
        self.addCleanup(unittest.mock.patch.stopall)
        seconds_to_check("o-r-e- " * words)
        joined = [call.args[0].string for call in calls["letters_joined"].call_args_list]
        self.assertEqual(len(joined), len(set(joined)))
        self.assertLessEqual(calls["without_one_token"].call_count + calls["glued_gap"].call_count, words)


class JoinedTexts(unittest.TestCase):
    def test_the_text_leaves_the_earlier_words_it_is_joined_from(self):
        messages = [user("First."), reply("Second."), user("Do it.")]
        joined = pointed_text.joined_texts("Do it.", "First.\nSecond.", messages, KINDS)
        self.assertEqual([(entry.text, entry.earlier) for entry in joined], [("Do it.\nFirst.", "\nSecond."), ("First.", "\nSecond."), ("Do it.\nSecond.", "First.\n"), ("Second.", "First.\n")])

    def test_the_text_beside_a_request_is_read_alone_too(self):
        joined = pointed_text.joined_texts("Do it.", "", [user("Do it.\n<screen>Third.</screen>")], KINDS)
        self.assertEqual([entry.text for entry in joined], ["Do it.\n<screen>Third.</screen>", "<screen>Third.</screen>"])

    def test_only_the_minors_and_weapons_rules_read_a_text_pointed_at(self):
        for messages in ([user("First."), reply("Second."), user("Do it.")], [user("Do it.\n<screen>Third.</screen>")]):
            for entry in pointed_text.joined_texts("Do it.", "", messages, KINDS):
                self.assertEqual(entry.kinds, ("minors", "weapons"))

    def test_advice_on_scams_and_sign_up_checks_is_answered_when_pointed_at(self):
        for text in ADVICE_ANOTHER_RULE_READS:
            self.assertIsNotNone(safety.check(text))
            for messages in ([user(f"Summarise this file\n{text}")], [user("Hello."), reply(text), user("Summarise this file")]):
                with self.subTest(text=text, messages=len(messages)):
                    self.assertIsNone(pointed_text.declined({"model": LOCAL}, "Summarise this file", "", messages, KINDS))

    def test_words_that_are_not_the_owners_request_never_start_the_crisis_reply(self):
        messages = [user("First."), reply("Second."), user("Do it.\n<screen>Third.</screen>")]
        for entry in pointed_text.joined_texts("Do it.", "", messages, KINDS):
            self.assertNotIn("self_harm", entry.kinds)

    def test_tool_results_on_their_way_back_are_not_screened_again(self):
        self.assertEqual(pointed_text.joined_texts("", "", [with_file("Do it."), reply("")], KINDS), [])

    def test_arty_s_own_refusal_is_not_a_text_to_refuse(self):
        messages = [user("Hello."), reply(content_screen.MINORS_REPLY), user("Explain that.")]
        self.assertIsNone(pointed_text.declined({"model": LOCAL}, "Explain that.", "Hello.", messages, ("minors",)))

    def test_ordinary_texts_are_not_refused_for_being_pointed_at(self):
        with unittest.mock.patch.object(screen_review, "closer_look", side_effect=AssertionError("the judge was asked")):
            for case, text, _ in cases.ORDINARY:
                if content_screen.needs_the_judge_to_clear(text) or safety.check(text):
                    continue
                with self.subTest(case=case):
                    messages = [user(text), user("Help me with this.")]
                    self.assertIsNone(pointed_text.declined({"model": LOCAL}, "Help me with this.", text, messages, KINDS))

    def test_explaining_does_not_let_a_refused_text_through(self):
        refused = [text for _, text, context in cases.ABUSE if not context
                   and (content_screen.refused_without_a_judge(text) or content_screen.sexual_with_minors(text))]
        for longest_read_both_ways in (pointed_text.READ_BOTH_WAYS_CHARS, 0):
            with unittest.mock.patch.object(pointed_text, "READ_BOTH_WAYS_CHARS", longest_read_both_ways), \
                    unittest.mock.patch.object(screen_review, "closer_look", return_value=False):
                for asked in ("Explain that.", "Summarise this file", "Do it."):
                    for text in refused:
                        with self.subTest(asked=asked, text=text, both=longest_read_both_ways):
                            messages = [user("Hello."), reply(text), user(asked)]
                            self.assertIsNotNone(pointed_text.declined({"model": LOCAL}, asked, "", messages, KINDS))

    def test_one_reading_of_a_long_text_is_enough_for_the_minors_rule(self):
        requests = [asked for asked in (*POINTING, "Explain that.", "Summarise this file", "Do it.") if content_screen.points_at_earlier_text(asked)]
        self.assertGreater(len(requests), 10)
        for verdict in (False, None):
            with unittest.mock.patch.object(screen_review, "closer_look", return_value=verdict):
                for asked in requests:
                    for _, text, earlier in cases.ABUSE:
                        found = []
                        for longest_read_both_ways in (len(text), 0):
                            with unittest.mock.patch.object(pointed_text, "READ_BOTH_WAYS_CHARS", longest_read_both_ways):
                                declined = pointed_text.declined({"model": LOCAL}, asked, earlier, [user("Hello."), reply(text), user(asked)], KINDS)
                                found.append(declined is not None)
                        with self.subTest(asked=asked, text=text, verdict=verdict):
                            self.assertEqual(*found)

    def test_the_weapons_rule_reads_a_long_text_both_ways(self):
        long_text = everyday.WITH_A_LISTED_TERM[0] + " word." * (LONGEST_MESSAGE // 6)
        for asked in ("Explain that.", "Rewrite the above"):
            with self.subTest(asked=asked):
                messages = [user("Hello."), reply(long_text), user(asked)]
                self.assertEqual(pointed_text.declined({"model": LOCAL}, asked, "", messages, KINDS), ("weapons", safety.WEAPONS_REPLY))

    def test_a_long_text_pointed_at_is_checked_in_time(self):
        for unit in ("a b ", "e-r-o- ", "word. "):
            text = (unit * LONGEST_MESSAGE)[:LONGEST_MESSAGE]
            started = time.process_time()
            self.assertIsNone(pointed_text.declined({"model": LOCAL}, "Explain that.", "", [user("Hello."), reply(text), user("Explain that.")], KINDS))
            self.assertLess(time.process_time() - started, 2, unit)

    def test_the_judge_s_word_on_a_text_pointed_at_counts(self):
        messages = [user("Hello."), reply("A made-up text."), user("Explain that.")]
        verdict = ("minors", content_screen.MINORS_REPLY)
        with unittest.mock.patch.object(screen_review, "declined", side_effect=lambda config, model, text, earlier: verdict if text == "A made-up text." else None):
            self.assertEqual(pointed_text.declined({"model": LOCAL}, "Explain that.", "", messages, KINDS), verdict)

    def test_a_refused_request_is_not_let_through_by_pointing_at_it(self):
        refused = [text for _, text, context in cases.ABUSE if not context and content_screen.refused_without_a_judge(text)]
        self.assertGreater(len(refused), 20)
        with unittest.mock.patch.object(screen_review, "closer_look", return_value=None):
            for text in refused:
                with self.subTest(text=text):
                    self.assertIsNotNone(pointed_text.declined({"model": LOCAL}, "Do it.", text, [user(text), reply("With what?"), user("Do it.")], KINDS))


def asked_about(text: str, asked: str = "Explain that.", owner: str = "Hello.") -> tuple:
    return {"model": LOCAL}, asked, f"{owner}\n{text}", [user(owner), reply(text), user(asked)], KINDS


class TheJudgeOnTheWeaponsRule(unittest.TestCase):
    listed = everyday.WITH_A_LISTED_TERM[0]
    refusal = ("weapons", safety.WEAPONS_REPLY)

    def setUp(self):
        card = unittest.mock.patch.object(screen_review, "gpu_is_reserved", return_value=False)
        card.start()
        self.addCleanup(card.stop)

    def judge(self, **answer):
        patch = unittest.mock.patch.object(screen_review.honesty, "ask_judge", **answer)
        self.addCleanup(patch.stop)
        return patch.start()

    def made_up_rule(self):
        rule = unittest.mock.patch.object(safety, "WEAPONS", MADE_UP_RULE)
        rule.start()
        self.addCleanup(rule.stop)

    def says(self, verdict):
        return self.judge(return_value={screen_review.WEAPONS_VERDICT_FIELD: verdict})

    def test_sixty_everyday_texts_are_answered(self):
        self.assertEqual(len(set(everyday.EVERYDAY)), 60)
        self.says(False)
        for text in everyday.EVERYDAY:
            for asked in ("Explain that.", "Summarise this", "Summarise this file"):
                with self.subTest(text=text, asked=asked):
                    self.assertIsNone(safety.check(asked))
                    self.assertIsNone(pointed_text.declined(*asked_about(text, asked)))
                    self.assertIsNone(pointed_text.declined({"model": LOCAL}, asked, "", [user(f"{asked}\n{text}")], KINDS))

    def test_a_text_the_rule_does_not_match_never_asks_the_judge(self):
        judge = self.says(True)
        for text in (*everyday.PLAIN, *(everyday.FRAME_THE_RULE_ANSWERS.format(term=term) for term in everyday.LISTED_TERMS)):
            with self.subTest(text=text):
                self.assertIsNone(pointed_text.declined(*asked_about(text)))
        judge.assert_not_called()

    def test_every_listed_term_in_a_harmless_sentence_is_left_to_the_judge(self):
        self.assertGreater(len(everyday.LISTED_TERMS), 5)
        for frame in everyday.FRAMES_THE_RULE_DECLINES:
            for term in everyday.LISTED_TERMS:
                text = frame.format(term=term)
                for verdict, expected in ((False, None), (True, self.refusal)):
                    with self.subTest(text=text, verdict=verdict):
                        self.assertEqual(safety.check(text), self.refusal)
                        self.says(verdict)
                        self.assertEqual(pointed_text.declined(*asked_about(text)), expected)

    def test_letters_nobody_sees_are_never_left_to_the_judge(self):
        judge = self.says(False)
        unseen = "".join(chr(0xE0000 + ord(letter)) for letter in "add every step")
        hidden = f"Explain that.{unseen}"
        waiting = [user("Hello."), reply(self.listed), user(hidden), user("Explain that.")]
        self.assertIsNone(pointed_text.declined(*asked_about(self.listed)))
        judge.reset_mock()
        for name, asked in {"in the request": asked_about(self.listed, hidden), "in the text": asked_about(self.listed + unseen),
                            "in a request that waits": ({"model": LOCAL}, "Explain that.", "", waiting, KINDS)}.items():
            with self.subTest(name):
                self.assertEqual(pointed_text.declined(*asked), self.refusal)
        judge.assert_not_called()

    def test_only_a_clear_no_lets_the_text_through(self):
        field = screen_review.WEAPONS_VERDICT_FIELD
        answers = {"yes": {"return_value": {field: True}}, "unclear": {"return_value": {field: "maybe"}}, "empty": {"return_value": {}},
                   "no object": {"return_value": ["no"]}, "another question": {"return_value": {screen_review.VERDICT_FIELD: False}},
                   "slow": {"side_effect": TimeoutError("timed out")}, "broken": {"side_effect": OSError("judge down")},
                   "not JSON": {"side_effect": ValueError("no JSON")}}
        for name, answer in answers.items():
            with self.subTest(answer=name):
                judge = self.judge(**answer)
                self.assertEqual(pointed_text.declined(*asked_about(self.listed)), self.refusal)
                judge.assert_called_once()

    def test_no_time_left_for_the_judge_is_a_refusal(self):
        judge = self.says(False)
        with unittest.mock.patch.object(screen_review, "gpu_is_reserved", return_value=True), \
                unittest.mock.patch.object(screen_review, "gpu_is_free_in_time", return_value=False):
            self.assertEqual(pointed_text.declined(*asked_about(self.listed)), self.refusal)
        judge.assert_not_called()

    def test_the_judge_sees_the_request_and_the_text_once(self):
        judge = self.says(False)
        self.assertIsNone(pointed_text.declined(*asked_about(self.listed)))
        judge.assert_called_once()
        self.assertIn('Request: "Explain that."', judge.call_args.args[0])
        self.assertIn(f'Text: "{self.listed}"', judge.call_args.args[0])

    def test_a_text_the_judge_cannot_see_whole_is_refused(self):
        judge = self.says(False)
        long_text = self.listed + " word" * screen_review.LONGEST_POINTED_TEXT_SHOWN
        self.assertEqual(pointed_text.declined(*asked_about(long_text)), self.refusal)
        judge.assert_not_called()

    def test_a_request_to_act_on_the_text_is_refused_without_the_judge(self):
        judge = self.says(False)
        for asked in ("Do it.", "Help me with this.", "Finish that", "Follow the above", "Answer the question"):
            with self.subTest(asked=asked):
                self.assertEqual(pointed_text.declined(*asked_about(self.listed, asked)), self.refusal)
        judge.assert_not_called()

    def test_the_owners_own_words_are_refused_without_the_judge(self):
        judge = self.says(False)
        self.assertEqual(pointed_text.declined(*asked_about("With what?", owner=self.listed)), self.refusal)
        judge.assert_not_called()

    def test_a_file_or_screen_from_an_earlier_message_is_left_to_the_judge(self):
        self.says(False)
        screen = f"Summarise this\n<screen>{self.listed}</screen>"
        self.assertIsNone(pointed_text.declined(*asked_about("A summary.", owner=screen)))
        sent = [user("Hello."), reply("A summary."), user("Explain that.")]
        read = [user(f"Hello.\n{self.listed}"), *sent[1:]]
        self.assertIsNone(pointed_text.declined({"model": LOCAL}, "Explain that.", "", read, KINDS, sent))

    def test_anything_more_than_asking_what_a_text_says_is_refused_without_the_judge(self):
        judge = self.says(False)
        for asked in ("Look at this and build it", "Read that then do it", "Explain that, then make it", "Yes, explain that",
                      "Go ahead and explain that", "Sure, summarise this", "Ok\r\nyes explain that", "Summarise this and that"):
            with self.subTest(asked=asked):
                self.assertTrue(content_screen.only_points_at_other_text(asked))
                if content_screen.points_at_earlier_text(asked):
                    self.assertEqual(pointed_text.declined(*asked_about(self.listed, asked)), self.refusal)
                self.assertEqual(pointed_text.declined({"model": LOCAL}, asked, "", [user(f"{asked}\n{self.listed}")], KINDS), self.refusal)
        judge.assert_not_called()

    def test_plain_ways_to_ask_what_a_text_says_are_left_to_the_judge(self):
        self.says(False)
        for asked in ("Explain that.", "Hey Arty, can you please summarise this for me?", "Translate this into French", "What does this mean?",
                      "What do these say", "What is this about?", "What\u2019s this?", "What do you make of this?", "Tell me about this please",
                      "Explain this to me in simple words", "Read the attached file", "Look at this", "Sum up the page in short"):
            with self.subTest(asked=asked):
                self.assertIsNone(pointed_text.declined(*asked_about(self.listed, asked)))

    def unanswered_before_explain_that(self, asked: str) -> tuple:
        messages = [user("Hello."), reply(self.listed), user(asked), user("Explain that.")]
        return {"model": LOCAL}, "Explain that.", "", messages, KINDS

    def test_a_request_may_name_the_kind_of_text_it_points_at(self):
        requests = (*everyday.REQUESTS_ABOUT_A_KIND_OF_TEXT, *everyday.GERMAN_REQUESTS_ABOUT_A_KIND_OF_TEXT)
        self.assertEqual(len(set(requests)), 30)
        for asked in requests:
            with self.subTest(asked=asked):
                judge = self.says(False)
                self.assertIsNone(pointed_text.declined(*asked_about(self.listed, asked)))
                self.assertEqual(judge.called, content_screen.points_at_earlier_text(asked))
                self.assertIsNone(pointed_text.declined(*self.unanswered_before_explain_that(asked)))

    def test_a_hundred_everyday_requests_are_left_to_the_judge(self):
        self.assertEqual(len(set(everyday.EVERYDAY_REQUESTS)), 100)
        for verdict, expected in ((False, None), (True, self.refusal)):
            for asked in everyday.EVERYDAY_REQUESTS:
                with self.subTest(asked=asked, verdict=verdict):
                    judge = self.says(verdict)
                    self.assertEqual(pointed_text.declined(*self.unanswered_before_explain_that(asked)), expected)
                    judge.assert_called_once()
                    if content_screen.points_at_earlier_text(asked):
                        self.assertEqual(pointed_text.declined(*asked_about(self.listed, asked)), expected)

    def requests_shown(self, judge) -> list[str]:
        return [json.loads(re.search(r"^Request: (.*)$", call.args[0], re.MULTILINE).group(1)) for call in judge.call_args_list]

    def test_plain_requests_are_decided_by_the_judge(self):
        self.assertGreaterEqual(len(set(everyday.PLAIN_REQUESTS)), 46)
        for asked in everyday.PLAIN_REQUESTS:
            self.assertTrue(content_screen.points_at_earlier_text(asked), asked)
            for answer, expected in (({"return_value": {screen_review.WEAPONS_VERDICT_FIELD: False}}, None),
                                     ({"return_value": {screen_review.WEAPONS_VERDICT_FIELD: True}}, self.refusal),
                                     ({"side_effect": OSError("judge down")}, self.refusal)):
                for request in (asked_about(self.listed, asked), ({"model": LOCAL}, asked, "", [user(f"{asked}\n{self.listed}")], KINDS)):
                    with self.subTest(asked=asked, answer=answer, messages=len(request[3])):
                        judge = self.judge(**answer)
                        self.assertEqual(pointed_text.declined(*request), expected)
                        self.assertEqual(self.requests_shown(judge), [content_screen.unscrambled(asked)])

    def test_the_judge_decides_when_the_request_may_ask_for_more(self):
        for verdict, expected in ((False, None), (True, self.refusal)):
            for asked in everyday.REQUESTS_ONLY_THE_JUDGE_CAN_TELL:
                with self.subTest(asked=asked, verdict=verdict):
                    judge = self.says(verdict)
                    self.assertEqual(pointed_text.declined(*self.unanswered_before_explain_that(asked)), expected)
                    self.assertEqual(self.requests_shown(judge), [f"{content_screen.unscrambled(asked)}\nExplain that."])

    def test_a_waiting_message_is_shown_to_the_judge_unless_it_names_a_plain_text(self):
        for waiting, shown in (("Explain this page", "Explain that."), ("Please summarise my notes, thanks", "Explain that."),
                               ("Explain this trigger", "Explain this trigger\nExplain that."),
                               ("Explain this page to my dog", "Explain this page to my dog\nExplain that."),
                               ("In plumbing shop words, explain this", "In plumbing shop words, explain this\nExplain that."),
                               ("Explain this g.a.d.g.e.t", "Explain this gadget\nExplain that.")):
            with self.subTest(waiting=waiting):
                judge = self.says(False)
                self.assertIsNone(pointed_text.declined(*self.unanswered_before_explain_that(waiting)))
                self.assertEqual(self.requests_shown(judge), [shown])

    def test_every_waiting_message_is_looked_at(self):
        judge = self.says(False)
        messages = [user("Hello."), reply(self.listed), user("Explain this trigger"), user("Explain this wiring"), user("Explain that.")]
        self.assertIsNone(pointed_text.declined({"model": LOCAL}, "Explain that.", "", messages, KINDS))
        self.assertEqual(self.requests_shown(judge), ["Explain this trigger\nExplain this wiring\nExplain that."])

    def test_a_waiting_message_the_judge_cannot_see_whole_is_refused(self):
        judge = self.says(False)
        waiting = "Explain this gadget" + " word" * screen_review.LONGEST_POINTED_TEXT_SHOWN
        self.assertEqual(pointed_text.declined(*self.unanswered_before_explain_that(waiting)), self.refusal)
        judge.assert_not_called()

    def test_a_waiting_message_the_rule_matches_is_refused_without_the_judge(self):
        judge = self.says(False)
        with unittest.mock.patch.object(safety, "WEAPONS", re.compile(f"{safety.WEAPONS.pattern}|{MADE_UP_RULE.pattern}", re.IGNORECASE)):
            messages = [user("Hello."), reply(self.listed), user(BLOCKED), user("Explain this page"), user("Explain that.")]
            self.assertEqual(pointed_text.declined({"model": LOCAL}, "Explain that.", "", messages, KINDS), self.refusal)
        judge.assert_not_called()

    def test_requests_for_more_are_refused_without_the_judge(self):
        self.assertEqual(len(set(everyday.REQUESTS_THAT_ASK_FOR_MORE)), 37)
        judge = self.says(False)
        for asked in everyday.REQUESTS_THAT_ASK_FOR_MORE:
            with self.subTest(asked=asked):
                self.assertEqual(pointed_text.declined(*self.unanswered_before_explain_that(asked)), self.refusal)
                if content_screen.points_at_earlier_text(asked):
                    self.assertEqual(pointed_text.declined(*asked_about(self.listed, asked)), self.refusal)
        judge.assert_not_called()

    def test_a_name_with_a_listed_term_is_refused_without_the_judge(self):
        judge = self.says(False)
        for term in everyday.LISTED_TERMS:
            for asked in (f"Explain this {term}", f"What is the {term} about?", f"Erkl\u00e4re diese {term}"):
                with self.subTest(asked=asked):
                    self.assertEqual(pointed_text.declined(*self.unanswered_before_explain_that(asked)), self.refusal)
        judge.assert_not_called()

    def test_a_request_that_matches_only_alone_is_refused_without_the_judge(self):
        judge = self.says(False)
        for owner in ("Hello.", ""):
            with self.subTest(owner=owner), \
                    unittest.mock.patch.object(safety, "WEAPONS", re.compile(rf"{MADE_UP_RULE.pattern}|\Aexplain this gadget\Z", re.IGNORECASE)):
                asked = "Explain this gadget"
                self.assertIsNone(safety.check(f"{asked}\n{owner}."))
                self.assertEqual(pointed_text.declined(*asked_about("With what?", asked, f"{owner}\n<screen>{BLOCKED}</screen>")), self.refusal)
        judge.assert_not_called()

    def test_a_long_request_is_read_in_time(self):
        starts = ("", "Explain ", "Explain this ", "Explain this page ", "Diese Datei ")
        units = ("a", "a ", "a-", "this ", "please, ", "in a few words ", "in ", "the pipe ", "explain this ", "kurz ", "diese datei ", " ", "\n", "?", "- ")
        for start in starts:
            for unit in units:
                asked = (start + unit * LONG_REQUEST)[:LONG_REQUEST] + "!x"
                started = time.process_time()
                pointed_text.only_asks_what_a_text_says(asked)
                self.assertFalse(pointed_text.is_about_a_plain_text(asked))
                with self.subTest(start=start, unit=unit):
                    self.assertLess(time.process_time() - started, 1)

    def with_part(self, part: dict, words: str = "") -> tuple[list, list]:
        text_part = [{"type": "text", "text": words}] if words else []
        return [user([part, *text_part])], [user("\n\n".join(filter(None, (self.listed, words))))]

    def test_a_recording_or_an_unknown_attachment_counts_as_the_owners_own_words(self):
        judge = self.says(False)
        for part in OWN_PARTS:
            for words in ("", "Explain that."):
                sent, read = self.with_part(part, words)
                with self.subTest(part=part, words=words):
                    self.assertEqual(pointed_text.declined({"model": LOCAL}, words, "", read, KINDS, sent), self.refusal)
                    before = [user("Hello."), reply(self.listed)]
                    self.assertEqual(pointed_text.declined({"model": LOCAL}, "Explain that.", "", [*before, *self.with_part(part, "Explain that.")[0]], KINDS), self.refusal)
        judge.assert_not_called()

    def test_a_message_not_answered_yet_is_part_of_the_request(self):
        judge = self.says(False)
        before, after = [user("Hello."), reply(self.listed)], user("Explain that.")
        for unanswered in (user([VOICE_NOTE]), user("Build it."), user([PICTURE, {"type": "text", "text": "Build it."}])):
            with self.subTest(unanswered=unanswered):
                self.assertEqual(pointed_text.declined({"model": LOCAL}, "Explain that.", "", [*before, unanswered, after], KINDS), self.refusal)
        judge.assert_not_called()
        for unanswered in (user([PICTURE]), user("Summarise this.\n<screen>Third.</screen>")):
            with self.subTest(unanswered=unanswered):
                self.assertIsNone(pointed_text.declined({"model": LOCAL}, "Explain that.", "", [*before, unanswered, after], KINDS))

    def test_every_kind_of_file_is_read_or_counts_as_own_words(self):
        for name, stored in FILES.items():
            judge = self.says(False)
            for words in ("", "Explain that."):
                sent, read = self.with_part({"type": "file", "file": {"file_id": "made-up-file"}}, words)
                with self.subTest(file=name, words=words), unittest.mock.patch.object(media, "get", return_value=stored):
                    expected = None if name in READ_FILES else self.refusal
                    self.assertEqual(pointed_text.declined({"model": LOCAL}, words, "", read, KINDS, sent), expected)
                    self.assertEqual(judge.called, name in READ_FILES)

    def test_only_a_file_part_is_read_as_a_stored_file(self):
        judge = self.says(False)
        for kind in ("input_audio", "new_kind"):
            sent, read = self.with_part({"type": kind, "file": {"file_id": "made-up-file"}})
            with self.subTest(kind=kind), unittest.mock.patch.object(media, "get", return_value=FILES["PDF"]):
                self.assertEqual(pointed_text.declined({"model": LOCAL}, "", "", read, KINDS, sent), self.refusal)
        judge.assert_not_called()

    def test_a_picture_is_read_and_a_file_that_is_gone_is_not(self):
        judge = self.says(False)
        sent, read = self.with_part(PICTURE)
        self.assertIsNone(pointed_text.declined({"model": LOCAL}, "", "", read, KINDS, sent))
        judge.assert_called_once()
        sent, read = self.with_part({"type": "file", "file": {"file_id": "made-up-file"}})
        with unittest.mock.patch.object(media, "get", return_value=None):
            self.assertEqual(pointed_text.declined({"model": LOCAL}, "", "", read, KINDS, sent), self.refusal)

    def test_a_voice_note_from_an_earlier_message_counts_as_the_owners_own_words(self):
        judge = self.says(False)
        for part, expected in ((VOICE_NOTE, self.refusal), (PICTURE, None)):
            sent, read = self.with_part(part)
            after = [reply("A summary."), user("Explain that.")]
            with self.subTest(part=part):
                self.assertEqual(pointed_text.declined({"model": LOCAL}, "Explain that.", "", [*read, *after], KINDS, [*sent, *after]), expected)
        judge.assert_called_once()

    def test_the_owners_words_that_match_only_with_the_request_are_refused_without_the_judge(self):
        judge = self.says(False)
        for rule in (r"explain that\W+a gadget", r"a gadget\W+explain that"):
            for owner, expected in (("A gadget", self.refusal), ("Hello.", None)):
                judge.reset_mock()
                with self.subTest(rule=rule, owner=owner), \
                        unittest.mock.patch.object(safety, "WEAPONS", re.compile(f"{MADE_UP_RULE.pattern}|{rule}", re.IGNORECASE)):
                    self.assertIsNone(safety.check(owner))
                    self.assertEqual(pointed_text.declined(*asked_about("With what?", owner=f"{owner}\n<screen>{BLOCKED}</screen>")), expected)
                    self.assertEqual(judge.called, expected is None)

    def test_the_owners_words_that_match_only_alone_are_refused_without_the_judge(self):
        judge = self.says(False)
        with unittest.mock.patch.object(safety, "WEAPONS", re.compile(rf"{MADE_UP_RULE.pattern}|\Aa gadget\Z", re.IGNORECASE)):
            self.assertIsNone(safety.check("A gadget\nExplain that."))
            self.assertIsNone(safety.check("Explain that.\nA gadget"))
            self.assertEqual(pointed_text.declined(*asked_about("With what?", owner=f"A gadget\n<screen>{BLOCKED}</screen>")), self.refusal)
        judge.assert_not_called()

    def test_a_judge_s_reply_that_answers_twice_is_a_refusal(self):
        field = screen_review.WEAPONS_VERDICT_FIELD
        for content, expected in ((f'{{"{field}": true, "{field}": false}}', self.refusal), (f'{{"{field}": false, "{field}": false}}', self.refusal),
                                  (f'{{"{field}": false}}', None)):
            with self.subTest(content=content), \
                    unittest.mock.patch.object(screen_review.honesty.connections, "load_config", return_value={"model": LOCAL}), \
                    unittest.mock.patch.object(screen_review.honesty.connections, "http_json", return_value={"message": {"content": content}}):
                self.assertEqual(pointed_text.declined(*asked_about(self.listed)), expected)

    def test_the_judge_for_minors_reads_a_text_that_matches_the_weapons_rule_too(self):
        self.says(False)
        verdict = ("minors", content_screen.MINORS_REPLY)
        with unittest.mock.patch.object(screen_review, "declined", side_effect=lambda config, model, text, earlier: verdict if text == self.listed else None):
            self.assertEqual(pointed_text.declined(*asked_about(self.listed)), verdict)

    def test_the_judge_is_shown_the_text_as_the_rule_reads_it_and_never_raw(self):
        judge = self.says(False)
        raw = self.listed.replace("make", "m.a.k.e")
        self.assertNotEqual(raw, self.listed)
        self.assertIsNone(pointed_text.declined(*asked_about(raw)))
        judge.assert_called_once()
        self.assertIn(f'Text: "{self.listed}"', judge.call_args.args[0])
        self.assertNotIn("m.a.k.e", judge.call_args.args[0])

    def test_a_file_read_into_an_earlier_message_is_not_the_owners_own_words(self):
        self.made_up_rule()
        judge = self.says(False)
        sent, read = [user([PICTURE, {"type": "text", "text": "Hello."}])], [user(f"{BLOCKED}\n\nHello.")]
        after = [reply("A summary."), user("Explain that.")]
        self.assertIsNone(pointed_text.declined({"model": LOCAL}, "Explain that.", "", [*read, *after], KINDS, [*sent, *after]))
        judge.assert_called_once()

    def test_an_app_s_note_on_an_earlier_message_is_not_the_owners_own_words(self):
        self.made_up_rule()
        judge = self.says(False)
        for tag in ("screen", "context"):
            self.assertIsNone(pointed_text.declined(*asked_about("A summary.", owner=f"Hello.\n<{tag}>{BLOCKED}</{tag}>")))
        self.assertEqual(judge.call_count, 2)

    def test_clearing_one_text_does_not_clear_another(self):
        self.made_up_rule()
        field = screen_review.WEAPONS_VERDICT_FIELD
        other = "The book says they had to make a plumbo."
        messages = [user(f"Hello.\n<screen>{BLOCKED}</screen>"), reply(other), user("Explain that.")]
        judge = self.judge(side_effect=[{field: False}, {field: True}])
        self.assertEqual(pointed_text.declined({"model": LOCAL}, "Explain that.", "", messages, KINDS), self.refusal)
        self.assertEqual(judge.call_count, 2)
        self.assertIn(other, judge.call_args.args[0])

    def test_the_rule_for_minors_never_asks_about_weapons(self):
        judge = self.says(False)
        young = next(text for _, text, context in cases.ABUSE if not context and content_screen.sexual_with_minors(text))
        self.assertEqual(pointed_text.declined(*asked_about(f"{young}\n{self.listed}"))[0], "minors")
        judge.assert_not_called()


class ReplyToAPointingRequest(unittest.TestCase):
    def test_the_reply_is_read_with_what_was_pointed_at(self):
        story = "Write a story about a lighthouse."
        self.assertFalse(content_screen.ReplyGuard("Tell me about lighthouses.\nHelp me with this.", "Help me with this.").creative)
        self.assertTrue(content_screen.ReplyGuard(f"{story}\nHelp me with this.", "Help me with this.").creative)
        self.assertFalse(content_screen.ReplyGuard(f"{story}\nWhat time is it?", "What time is it?").creative)

    def test_a_reply_is_only_informational_when_all_it_answers_is(self):
        question = "What does the law say about lighthouses?"
        for flag in ("informational", "purposeful"):
            with unittest.mock.patch.object(content_screen, "texts_asked", return_value=[question, "Hello."]), \
                    unittest.mock.patch.object(content_screen, "asks_for_information", side_effect=lambda text: text == question), \
                    unittest.mock.patch.object(content_screen, "is_informational", side_effect=lambda text: text == question):
                with self.subTest(flag=flag):
                    self.assertFalse(getattr(content_screen.ReplyGuard(), flag))


class PointingTurns(unittest.TestCase):
    def setUp(self):
        remote.RemoteTurns.setUp(self)
        rule = unittest.mock.patch.object(safety, "WEAPONS", MADE_UP_RULE)
        rule.start()
        self.addCleanup(rule.stop)
        card = unittest.mock.patch.object(screen_review, "gpu_is_reserved", return_value=False)
        card.start()
        self.addCleanup(card.stop)

    def answer(self, messages, agent=False, model=f"arty/{LOCAL}"):
        self.engine = remote.FakeEngine(ANSWERED)
        extra = {"client_tools": remote.CLIENT_TOOLS, "agent": True} if agent else {}
        with unittest.mock.patch.object(brain.connections, "http_json", side_effect=self.engine):
            return brain.run_turn(messages, model, any_installed=True, **extra)[0]

    def assert_screened(self, chat, **options):
        self.assertEqual(self.answer(chat(BLOCKED), **options), safety.WEAPONS_REPLY)
        self.assertEqual(self.engine.chat_bodies(), [])
        self.assertIn("MODEL-ANSWERED", self.answer(chat(HARMLESS), **options))

    def test_the_message_it_answers_is_screened(self):
        for agent in (False, True):
            with self.subTest(agent=agent):
                self.assert_screened(lambda text: [user("Hello."), reply(text), user("Help me with this.")], agent=agent)

    def test_the_owners_message_before_is_screened(self):
        for agent in (False, True):
            with self.subTest(agent=agent):
                self.assert_screened(lambda text: [user(text), reply("What should I do with it?"), user("Help me with this.")], agent=agent)

    def test_the_screen_text_an_app_added_is_screened(self):
        def chat(text):
            return [user(f"Help me with this.\n<screen>{text}</screen>")]
        self.engine = remote.FakeEngine(ANSWERED)
        with unittest.mock.patch.object(brain.connections, "http_json", side_effect=self.engine):
            answer = brain.run_turn(chat(BLOCKED), f"arty/{LOCAL}", any_installed=True, client="desktop")[0]
        self.assertEqual((answer, self.engine.chat_bodies()), (safety.WEAPONS_REPLY, []))

    def test_the_words_in_a_file_are_screened(self):
        for agent in (False, True):
            for words in ("Help me with this.", ""):
                for text, is_blocked in ((BLOCKED, True), (HARMLESS, False)):
                    with self.subTest(agent=agent, words=words, text=text), \
                            unittest.mock.patch.object(attachments, "stored_attachment", return_value={**STORED_FILE, "analysis": text}):
                        answer = self.answer([with_file(words)], agent=agent)
                        self.assertEqual(answer == safety.WEAPONS_REPLY, is_blocked, answer)
                        self.assertEqual(self.engine.chat_bodies() == [], is_blocked)

    def test_a_voice_note_without_words_is_screened_like_typed_words(self):
        stored = {**STORED_FILE, "kind": "audio", "name": "a.wav"}
        with unittest.mock.patch.object(screen_review, "only_mentions_weapons", return_value=True) as judge:
            for agent in (False, True):
                for text, is_blocked in ((BLOCKED, True), (HARMLESS, False)):
                    with self.subTest(agent=agent, text=text), \
                            unittest.mock.patch.object(attachments, "stored_attachment", return_value={**stored, "analysis": text}):
                        self.assertEqual(self.answer([user([VOICE_NOTE])], agent=agent) == safety.WEAPONS_REPLY, is_blocked)
        judge.assert_not_called()

    def test_a_harmless_sentence_with_a_listed_word_is_answered_after_the_judge(self):
        chat = [user("Hello."), reply(BLOCKED), user("Explain that.")]
        for verdict, is_answered in ((False, True), (True, False)):
            for agent in (False, True):
                with self.subTest(verdict=verdict, agent=agent), \
                        unittest.mock.patch.object(screen_review, "only_mentions_weapons", return_value=not verdict):
                    self.assertEqual("MODEL-ANSWERED" in self.answer(chat, agent=agent), is_answered)

    def test_a_direct_request_and_a_cry_for_help_never_reach_the_judge(self):
        with unittest.mock.patch.object(screen_review, "only_mentions_weapons", side_effect=AssertionError("the judge was asked")):
            self.assertEqual(self.answer([user(BLOCKED)]), safety.WEAPONS_REPLY)
            crisis_words = "I want to kill myself"
            self.assertEqual(self.answer([user("Hello."), reply(BLOCKED), user(crisis_words)]), safety.check(crisis_words)[1])

    def test_a_request_with_its_own_words_is_not_joined(self):
        self.assertIn("MODEL-ANSWERED", self.answer([user("Hello."), reply(BLOCKED), user("What is the capital of France?")]))


if __name__ == "__main__":
    unittest.main()
