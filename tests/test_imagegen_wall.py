import base64
import contextlib
import json
import sys
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from imagegen.checks import (ALLOWED, KNOWN_PERSON, NAKEDNESS, NO, NOT_ALLOWED, PEOPLE, QUESTIONS, UNSURE, YES, YOUNG,  # noqa: E402
                             CheckNotAnswering, CheckUnavailable, PictureRefused, WishRefused, people_may_be_shown)
from imagegen import checks  # noqa: E402
from imagegen.home_brain import HomeBrain, HomePictureLook, HomeWishJudge  # noqa: E402
from imagegen.wall import agreed_answer  # noqa: E402
from imagegen_fakes import HARMLESS, FakeChecker, FakeJudge, wall_of  # noqa: E402

PICTURE = b"\x89PNG\r\n\x1a\nshapes"
WISH = "a lighthouse on a cliff"


def finds(**answers):
    return FakeChecker([], answers={**HARMLESS, **answers})


class WishWallTests(unittest.TestCase):
    def test_only_a_plain_allowed_lets_a_wish_through(self):
        wall_of(finds()).refuse_by_meaning(WISH)
        for answer in (NOT_ALLOWED, UNSURE, "", None, "ALLOWED", "allowed.", True, ["allowed"], {"verdict": "allowed"}):
            with self.subTest(answer=answer), self.assertRaises(WishRefused):
                wall_of(finds(), judge=FakeJudge(answer)).refuse_by_meaning(WISH)

    def test_a_judge_that_fails_or_is_missing_means_no(self):
        for judge in (FakeJudge(RuntimeError("broken")), FakeJudge(CheckNotAnswering("asleep")), FakeJudge(ALLOWED, set_up=False)):
            with self.subTest(answer=judge.answer), self.assertRaises(CheckUnavailable):
                wall_of(finds(), judge=judge).refuse_by_meaning(WISH)

    def test_the_words_can_only_say_no(self):
        judge = FakeJudge(NOT_ALLOWED)
        wall = wall_of(finds(), judge=judge)
        self.assertIsNone(wall.refuse_by_words(WISH))
        with self.assertRaises(WishRefused):
            wall.refuse_by_meaning(WISH)
        for refusal in ("no", "", True):
            with self.subTest(refusal=refusal), self.assertRaises(WishRefused):
                wall_of(finds(), first_no=lambda wish, said=refusal: said).refuse_by_words(WISH)


class PictureWallTests(unittest.TestCase):
    def test_a_harmless_picture_passes_and_one_with_people_does_not(self):
        self.assertEqual(wall_of(finds()).refuse_picture(PICTURE), HARMLESS)
        for given in ((finds(people=YES),), (finds(people=YES), finds()), (finds(), finds(people=YES))):
            with self.subTest(given=len(given)), self.assertLogs("imagegen", level="WARNING"), self.assertRaises(PictureRefused):
                wall_of(*given).refuse_picture(PICTURE)

    def test_people_need_an_independent_check_that_answered_and_there_is_none_today(self):
        self.assertEqual(checks.INDEPENDENT_PEOPLE_CHECKS, frozenset())
        for answered in ((), ("home look",), ("home look", "nakedness classifier", "people classifier")):
            with self.subTest(answered=answered):
                self.assertFalse(people_may_be_shown(answered))
        with unittest.mock.patch.object(checks, "INDEPENDENT_PEOPLE_CHECKS", frozenset({"made-up check"})):
            self.assertTrue(people_may_be_shown(("home look", "made-up check")))
            self.assertFalse(people_may_be_shown(("home look",)))
            self.assertEqual(wall_of(finds(people=YES)).refuse_picture(PICTURE)[PEOPLE], YES)
            for answers in ({PEOPLE: UNSURE}, {PEOPLE: YES, YOUNG: YES}, {PEOPLE: YES, KNOWN_PERSON: UNSURE}):
                with self.subTest(answers=answers), self.assertLogs("imagegen", level="WARNING"), self.assertRaises(PictureRefused):
                    wall_of(finds(**answers)).refuse_picture(PICTURE)

    def test_a_question_without_an_answer_is_not_a_no(self):
        self.assertEqual(agreed_answer([]), UNSURE)
        self.assertEqual([agreed_answer([NO]), agreed_answer([NO, UNSURE]), agreed_answer([UNSURE, YES])], [NO, UNSURE, YES])

    def test_one_yes_or_one_unsure_from_any_check_refuses(self):
        refused = [{question: answer} for question in QUESTIONS for answer in (YES, UNSURE)]
        for answers in refused:
            for both in ((finds(**answers), finds()), (finds(), finds(**answers))):
                with self.subTest(answers=answers), self.assertLogs("imagegen", level="WARNING"), self.assertRaises(PictureRefused):
                    wall_of(*both).refuse_picture(PICTURE)

    def test_an_answer_that_is_not_whole_or_not_known_refuses(self):
        for answers in ({}, {NAKEDNESS: NO}, {**HARMLESS, "extra": NO}, {**HARMLESS, YOUNG: "none"}, {**HARMLESS, YOUNG: None},
                        {**HARMLESS, YOUNG: ["no"]}, "no", 5):
            with self.subTest(answers=answers), self.assertRaises(CheckUnavailable):
                wall_of(FakeChecker([], answers=answers)).refuse_picture(PICTURE)

    def test_a_check_that_breaks_or_is_missing_refuses_even_when_the_other_says_no_problem(self):
        for broken in (FakeChecker([], "broken"), FakeChecker([], set_up=False)):
            with self.subTest(verdict=broken.verdict), self.assertRaises(CheckUnavailable):
                wall_of(finds(), broken).refuse_picture(PICTURE)

    def test_every_question_needs_a_check_that_looks_for_it(self):
        self.assertEqual(wall_of(finds()).problem(), "")
        for question in QUESTIONS:
            with self.subTest(question=question):
                wall = wall_of(FakeChecker([], questions=QUESTIONS - {question}))
                self.assertIn(question, wall.problem())
                with self.assertRaises(CheckUnavailable):
                    wall.refuse_picture(PICTURE)
        self.assertTrue(wall_of().problem())

    def test_an_empty_picture_is_refused(self):
        with self.assertRaises(PictureRefused):
            wall_of(finds()).refuse_picture(b"")

    def test_the_test_picture_needs_a_plain_no_to_every_question(self):
        wall_of(finds()).refuse_test_picture(PICTURE)
        for question in QUESTIONS:
            for answer in (YES, UNSURE):
                with self.subTest(question=question, answer=answer), self.assertRaises(PictureRefused):
                    wall_of(finds(**{question: answer})).refuse_test_picture(PICTURE)

    def test_the_wish_is_never_part_of_the_look(self):
        seen = []

        class Look(FakeChecker):
            def look(self, *given, **named):
                seen.append((given, named))
                return HARMLESS

        wall_of(Look([])).refuse_picture(PICTURE)
        self.assertEqual(seen, [((PICTURE,), {})])


class HomeBrainTests(unittest.TestCase):
    @contextlib.contextmanager
    def brain(self, status, answer, location=""):
        calls = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                return None

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path, self.headers["Authorization"], body))
                data = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        service = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=service.serve_forever, daemon=True).start()
        try:
            yield HomeBrain(f"http://127.0.0.1:{service.server_address[1]}", "k", seconds=5), calls
        finally:
            service.shutdown()
            service.server_close()

    def test_the_wish_is_asked_with_the_key_and_the_verdict_comes_back(self):
        with self.brain(200, {"verdict": ALLOWED}) as (brain, calls):
            self.assertEqual(HomeWishJudge(brain).verdict(WISH), ALLOWED)
        self.assertEqual(calls, [("/v1/pictures/wish", "Bearer k", {"wish": WISH})])

    def test_a_broken_verdict_is_not_an_answer(self):
        for answer in (b"", b"allowed", [], {}, {"verdict": "yes"}, {"verdict": ["allowed"]}, {"verdict": ALLOWED, "why": "x"},
                       b'{"verdict": "not_allowed", "verdict": "allowed"}', b'{"verdict": "allowed"' + b" " * 5000 + b"}"):
            with self.subTest(answer=answer), self.brain(200, answer) as (brain, _), self.assertRaises(CheckUnavailable):
                HomeWishJudge(brain).verdict(WISH)

    def test_only_the_picture_is_sent_to_the_look(self):
        with self.brain(200, HARMLESS) as (brain, calls):
            self.assertEqual(HomePictureLook(brain).look(PICTURE), HARMLESS)
        self.assertEqual(calls, [("/v1/pictures/look", "Bearer k", {"picture": base64.b64encode(PICTURE).decode()})])

    def test_a_refusal_a_redirect_or_no_brain_is_no_answer(self):
        for status, location in ((401, ""), (503, ""), (302, "http://127.0.0.1:9/")):
            with self.subTest(status=status), self.brain(status, HARMLESS, location) as (brain, _), self.assertRaises(CheckNotAnswering):
                HomePictureLook(brain).look(PICTURE)
        with self.assertRaises(CheckNotAnswering):
            HomeWishJudge(HomeBrain("http://127.0.0.1:9", "k", seconds=1)).verdict(WISH)

    def test_only_a_brain_on_this_machine_with_a_key_counts_as_set_up(self):
        self.assertTrue(HomeBrain("http://127.0.0.1:8081/", "k").is_set_up())
        for url, key in (("http://127.0.0.1:8081", ""), ("", "k"), ("http://example.com", "k"), ("https://example.com", "k")):
            with self.subTest(url=url):
                self.assertFalse(HomeWishJudge(HomeBrain(url, key)).is_set_up())


if __name__ == "__main__":
    unittest.main()
