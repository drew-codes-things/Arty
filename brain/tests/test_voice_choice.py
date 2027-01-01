import concurrent.futures
import http.client
import json
import os
import socket
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()

from test_review_brain import Server  # noqa: E402
from test_speaking_voice import FakeVoice, fresh_limits, started  # noqa: E402

import answer_voice  # noqa: E402
import brain  # noqa: E402
import help_lines  # noqa: E402
import speaking_voice  # noqa: E402
import voice_choice  # noqa: E402

BOTH = ("british", "american")
FIRST, SECOND, THIRD = "The bank opens at nine.", "It closes at five.", "Bring your card with you."
HELP = "You matter to me. Please talk to somebody you trust tonight."
OWN_KEY = f"Bearer {os.environ['BRAIN_API_KEY']}"
tearDownModule = isolated_state.clear


def speaking_voice_caller():
    return brain.held_actions.key_caller(OWN_KEY)


class Choosing(Server):
    def setUp(self):
        super().setUp()
        fresh_limits(self)
        voice_choice.init()
        with voice_choice.store.connect() as connection:
            connection.execute("DELETE FROM speaking_voices")

    def choice(self, method="GET", body=None):
        status, data = self.request(method, "/v1/speaking-voice", body=body)
        return status, json.loads(data)

    def test_british_is_the_default_and_both_are_offered(self):
        started(FakeVoice(choices=BOTH), self)
        self.assertEqual(self.choice(), (200, {"voice": "british", "default": "british", "choices": ["british", "american"]}))

    def test_a_choice_is_kept(self):
        started(FakeVoice(choices=BOTH), self)
        self.assertEqual(self.choice("PUT", {"voice": "american"})[1]["voice"], "american")
        self.assertEqual(self.choice()[1]["voice"], "american")

    def test_an_unknown_value_is_the_default_and_no_error(self):
        started(FakeVoice(choices=BOTH), self)
        for odd in ({"voice": "pirate"}, {"voice": None}, {"voice": ["american"]}, {}):
            self.choice("PUT", {"voice": "american"})
            status, body = self.choice("PUT", odd)
            self.assertEqual((status, body["voice"]), (200, "british"), odd)

    def test_nothing_is_offered_where_the_voice_has_no_choice_or_is_not_there(self):
        started(FakeVoice(), self)
        self.assertEqual(self.choice()[1]["choices"], [])
        fresh_limits(self)
        for address in ("", "127.0.0.1:1"):
            with unittest.mock.patch.dict(os.environ, {speaking_voice.ADDRESS_ENV: address}):
                status, body = self.choice()
            self.assertEqual((status, body["choices"]), (200, []), address)

    def test_without_a_key_it_is_refused(self):
        self.assertEqual(self.request("GET", "/v1/speaking-voice", authorised=False)[0], 401)

    def test_each_person_has_a_choice_of_their_own(self):
        voice_choice.choose("somebody else", "american")
        self.assertEqual((voice_choice.of(voice_choice.OWNER), voice_choice.of("somebody else")), ("british", "american"))


class Speaking(Server):
    def setUp(self):
        super().setUp()
        fresh_limits(self)
        voice_choice.init()
        voice_choice.choose(voice_choice.OWNER, "american")
        self.now = 1000.0
        for module, name, value in ((answer_voice, "answers", answer_voice.Answers(lambda: self.now)), (help_lines, "lines", help_lines.HelpLines())):
            patcher = unittest.mock.patch.object(module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def say(self, text, **more):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        connection.request("POST", "/v1/speech", body=json.dumps({"text": text, **more}), headers={"Authorization": OWN_KEY, "Content-Type": "application/json"})
        response = connection.getresponse()
        response.read()
        self.assertEqual(response.status, 200)
        self.assertIsNone(response.getheader("X-Arty-Start-Over"))
        return response.getheader("X-Arty-Voice")

    def names(self, voice):
        return [asked["voice"]["name"] for asked in voice.asked]

    def test_an_answer_is_said_in_the_voice_of_the_person(self):
        voice = started(FakeVoice(choices=BOTH), self)
        self.assertEqual([self.say(FIRST, answer="a"), self.say(SECOND, answer="a")], ["american"] * 2)
        self.assertEqual(self.names(voice), ["arty-american"] * 2)
        self.assertEqual([asked["goes_on"] for asked in voice.asked], [False, True])

    def test_a_voice_without_a_choice_is_asked_as_before(self):
        voice = started(FakeVoice(), self)
        self.assertEqual(self.say(FIRST), None)
        self.assertEqual(voice.asked, [{"text": FIRST}])

    def test_an_engine_that_breaks_in_the_middle_leaves_the_rest_to_piper(self):
        voice = started(FakeVoice(choices=BOTH, breaks_at=1), self)
        heard = [self.say(FIRST, answer="a"), self.say(SECOND, answer="a"), self.say(THIRD, answer="a")]
        self.assertEqual(heard, ["american", "piper", "piper"])
        self.assertEqual(self.names(voice)[2:], ["arty-piper"])
        voice.breaks_at = None
        self.assertEqual(self.say(FIRST, answer="b"), "american")

    def test_an_engine_that_breaks_at_the_first_sentence_leaves_all_of_it_to_piper(self):
        started(FakeVoice(choices=BOTH, breaks_at=0), self)
        self.assertEqual(self.say(FIRST, answer="a"), "piper")

    def test_an_app_that_names_no_answer_keeps_to_piper_for_a_while(self):
        voice = started(FakeVoice(choices=BOTH, breaks_at=1), self)
        self.assertEqual([self.say(FIRST), self.say(SECOND)], ["american", "piper"])
        voice.breaks_at = None
        self.now += answer_voice.UNNAMED_SECONDS - 1
        self.assertEqual(self.say(THIRD), "piper")
        self.now += answer_voice.UNNAMED_SECONDS
        self.assertEqual(self.say(FIRST), "american")

    def test_fixed_help_is_said_by_piper_and_so_is_the_rest(self):
        voice = started(FakeVoice(choices=BOTH), self)
        help_lines.lines.remember(HELP)
        heard = [self.say(FIRST, answer="a"), self.say("Please talk to **somebody** you trust tonight.", answer="a"), self.say(SECOND, answer="a")]
        self.assertEqual(heard, ["american", "piper", "piper"])
        self.assertEqual(self.names(voice), ["arty-american", "arty-piper", "arty-piper"])

    def test_help_that_only_the_voice_knows_is_known_by_piper_speaking(self):
        started(FakeVoice(choices=BOTH, breaks_at=1, knows_help=True), self)
        self.assertEqual([self.say(FIRST, answer="a"), self.say("Talk to them today.", answer="a")], ["american", "piper"])

    def test_a_number_of_help_is_known_by_the_brain_before_it_becomes_words(self):
        voice = started(FakeVoice(choices=BOTH), self)
        for text in ("Please ring 999 now.", "Samaritans are on 116 123.", "Childline is on 0800 1111."):
            self.assertEqual(self.say(text, answer=text), "piper")
        self.assertEqual(self.names(voice), ["arty-piper"] * 3)
        for text in ("The flat has 1999 books.", "Bus 112 leaves at nine.", "It costs 999 euros."):
            self.assertEqual(self.say(text, answer=text), "american")

    def test_an_odd_name_of_an_answer_is_no_error(self):
        started(FakeVoice(choices=BOTH), self)
        for odd in (5, None, ["a"], "a" * 65):
            self.assertEqual(self.say(FIRST, answer=odd), "american", odd)

    def links(self, given):
        class Link(speaking_voice.VoiceLink):
            def __init__(self, address, seconds=None):
                given.append(seconds)
                super().__init__(address, seconds)

        return Link

    def test_a_first_sentence_has_five_seconds_and_a_long_text_the_time_piper_needs(self):
        given = []
        started(FakeVoice(choices=BOTH), self)
        text = ("This is a long sentence, and it goes on. " * 12).strip()
        for words in (FIRST, SECOND, text):
            speaking_voice.speak({"text": words, "answer": "a" if words != text else "b"}, self.links(given))
        look = speaking_voice.LOOK_SECONDS
        self.assertEqual(given[:5], [look, 5.0, look, 7.0, look])
        self.assertAlmostEqual(given[5], 5 + (len(text) - 80) / 50)

    def hung(self):
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        host, port = listener.getsockname()
        patcher = unittest.mock.patch.dict(os.environ, {speaking_voice.ADDRESS_ENV: f"{host}:{port}"})
        patcher.start()
        self.addCleanup(patcher.stop)
        return host, port

    def test_a_server_that_hangs_is_given_up_after_a_short_look(self):
        now = [0.0]
        voices = speaking_voice.KnownVoices(clock=lambda: now[0])
        address = self.hung()
        voices.cached = (address, 0.0, speaking_voice.Described(["en"], list(BOTH)))
        now[0] = 11.0
        began = time.monotonic()
        with unittest.mock.patch.object(speaking_voice, "known_voices", voices), unittest.mock.patch.object(speaking_voice, "LOOK_SECONDS", 0.3), \
                self.assertRaises(speaking_voice.ApiError) as refused:
            speaking_voice.speak({"text": FIRST, "answer": "a"})
        self.assertEqual(refused.exception.status, 502)
        self.assertLess(time.monotonic() - began, 2)

    def test_a_phone_that_hangs_up_ends_the_work_of_the_voice(self):
        listener = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(listener.close)
        self.cache_the_voices(listener.getsockname())
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        connection.request("POST", "/v1/speech", body=json.dumps({"text": FIRST, "answer": "a"}), headers={"Authorization": OWN_KEY, "Content-Type": "application/json"})
        listener.settimeout(5)
        asked, _ = listener.accept()
        with asked:
            asked.settimeout(3)
            self.assertIn(b"synthesize", asked.recv(4096))
            connection.close()
            while asked.recv(4096):
                continue

    def cache_the_voices(self, address):
        voices = speaking_voice.KnownVoices()
        voices.cached = (address, time.monotonic(), speaking_voice.Described(["en"], list(BOTH)))
        for patcher in (unittest.mock.patch.object(speaking_voice, "known_voices", voices),
                        unittest.mock.patch.dict(os.environ, {speaking_voice.ADDRESS_ENV: "%s:%d" % address})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_help_waits_for_no_sentence_no_lock_and_no_limit(self):
        voice = started(FakeVoice(choices=BOTH), self)
        help_lines.lines.remember(HELP)
        for name in ("a", None):
            self.say(FIRST, answer=name)
            busy = answer_voice.answers.of(speaking_voice_caller(), name)
            with busy.one_at_a_time, unittest.mock.patch.object(speaking_voice, "pacing", speaking_voice.SentencePacing(0)):
                with concurrent.futures.ThreadPoolExecutor(1) as pool:
                    self.assertEqual(pool.submit(self.say, HELP, answer=name).result(5), "piper")
            self.assertEqual(self.say(SECOND, answer=name), "piper")
        self.assertEqual(voice.asked[1]["voice"]["name"], "arty-piper")

    def test_help_asks_nothing_before_it_speaks(self):
        voice = started(FakeVoice(choices=BOTH), self)
        help_lines.lines.remember(HELP)
        self.assertEqual(self.say(HELP, answer="a"), "piper")
        self.assertEqual(voice.kinds, ["synthesize"])
        self.assertIs(voice.asked[0]["is_help"], True)

    def test_help_in_a_language_the_voice_does_not_speak_is_left_to_the_phone(self):
        started(FakeVoice(choices=BOTH), self)
        self.say(FIRST)
        french = "Je suis tr\u00e8s content de vous voir, et vous \u00eates avec nous."
        help_lines.lines.remember(french)
        with self.assertRaises(speaking_voice.ApiError) as refused:
            speaking_voice.speak({"text": french})
        self.assertEqual(refused.exception.status, 422)

    def test_two_sentences_of_one_answer_are_made_one_after_the_other(self):
        voice = started(FakeVoice(choices=BOTH, breaks_at=0), self)
        answer = answer_voice.answers.of(speaking_voice_caller(), "a")
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            with answer.one_at_a_time:
                waiting = pool.submit(self.say, SECOND, answer="a")
                time.sleep(0.3)
                self.assertFalse(voice.asked)
                answer.settle(is_plain=True)
            self.assertEqual(waiting.result(5), "piper")
        self.assertEqual((self.names(voice), voice.asked[0]["goes_on"]), (["arty-piper"], True))

    def test_only_the_newest_answers_are_kept(self):
        answers = answer_voice.Answers(lambda: self.now)
        first = answers.of("k", "0")
        for number in range(1, answer_voice.MOST_ANSWERS):
            answers.of("k", str(number))
        self.assertIs(answers.of("k", "0"), first)
        answers.of("k", "one more")
        self.assertEqual(len(answers.items), answer_voice.MOST_ANSWERS)
        self.assertIs(answers.of("k", "0"), first)
        self.assertNotIn(("k", "1"), answers.items)


class HelpOfTheBrain(unittest.TestCase):
    def setUp(self):
        patcher = unittest.mock.patch.object(help_lines, "lines", help_lines.HelpLines())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_help_the_brain_writes_is_known_as_help(self):
        messages = [{"role": "user", "content": "I want to kill myself"}]
        helped = brain.help_if_it_fails(messages, "phone")
        self.assertTrue(helped)
        self.assertTrue(help_lines.lines.has(helped[:60]))
        self.assertFalse(help_lines.lines.has(FIRST))

    def test_the_words_of_the_answer_before_the_help_are_not_help(self):
        messages = [{"role": "user", "content": "I feel hopeless and want to give up on everything"}]
        level = brain.crisis.heard(messages, "phone")
        helped = brain.with_crisis_help(FIRST, level or brain.crisis_words.DESPAIR, messages, [])
        self.assertNotEqual(helped, FIRST)
        self.assertFalse(help_lines.lines.has(FIRST))

    def test_a_mark_comes_once_before_the_first_words_after_help_is_known(self):
        sent, needs = [], [False, True, True]

        def send_chunk(delta, finish=None, **extra):
            sent.append(extra or delta)
            return True

        send = help_lines.marked(send_chunk, lambda: needs.pop(0))
        for text in ("one", "two", "three"):
            self.assertTrue(send({"content": text}))
        self.assertEqual(sent, [{"content": "one"}, {"arty": {"plain_voice": True}}, {"content": "two"}, {"content": "three"}])

    def test_short_words_are_never_taken_for_help(self):
        help_lines.lines.remember(HELP)
        self.assertFalse(help_lines.lines.has("You."))

    def test_help_is_forgotten_after_a_while(self):
        now = [0.0]
        lines = help_lines.HelpLines(lambda: now[0])
        lines.remember(HELP)
        self.assertTrue(lines.has(HELP))
        now[0] = help_lines.KEPT_SECONDS
        self.assertFalse(lines.has(HELP))


class GettingReady(unittest.TestCase):
    def test_the_engine_is_woken_only_where_there_is_a_choice(self):
        for choices, woken in ((BOTH, True), ((), False)):
            fresh_limits(self)
            voice = started(FakeVoice(choices=choices), self)
            speaking_voice.get_the_engine_ready(speaking_voice.configured_address())
            until = time.monotonic() + 2
            while woken and "get-ready" not in voice.kinds and time.monotonic() < until:
                time.sleep(0.01)
            self.assertEqual("get-ready" in voice.kinds, woken)


if __name__ == "__main__":
    unittest.main()
