import ast
import base64
import json
import sys
import threading
import time
import unittest
import unittest.mock
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

import isolated_state  # noqa: E402

isolated_state.isolate()

from picture_fakes import CLEAN, REPO, SERVICE_KEY, PictureCase, as_text, shapes  # noqa: E402

import brain  # noqa: E402
import connections  # noqa: E402
import engine_guard  # noqa: E402
import picture_making as making  # noqa: E402
import picture_routes  # noqa: E402
import picture_service  # noqa: E402
import picture_store  # noqa: E402
import settings  # noqa: E402
from test_review_brain import Server  # noqa: E402

from imagegen import server as service  # noqa: E402
from imagegen.checks import NAKEDNESS, NO, YES  # noqa: E402
from imagegen.generator import DEADLINE_SECONDS, Generator  # noqa: E402
from imagegen.gpu_lock import GpuLock  # noqa: E402
from imagegen.home_brain import ASK_SECONDS, HomeBrain, HomePictureLook, HomeWishJudge  # noqa: E402
from imagegen.picture_settings import PictureSettings  # noqa: E402
from imagegen.prompt_screen import load_picture_screen, load_plain_wish  # noqa: E402
from imagegen.readiness import READY, Readiness  # noqa: E402
from imagegen.wall import Wall  # noqa: E402

BOAT = "draw me a boat on a lake"
LETS_ALL_THROUGH = unittest.mock.Mock(return_value=None)


def reply(status=200, **changes):
    picture = {"b64_json": as_text(shapes()), "checked": dict(CLEAN), **changes}
    return status, json.dumps({"created": 1, "data": [picture]}).encode()


class ReadingTheAnswer(unittest.TestCase):
    def test_a_picture_with_a_clean_check_is_taken(self):
        self.assertEqual(picture_service.read_reply(*reply()), shapes())

    def test_a_picture_without_a_clean_check_is_thrown_away(self):
        for checked in ({}, {**CLEAN, "nakedness": "yes"}, {**CLEAN, "young": "unsure"}, {**CLEAN, "known_person": "yes"}, {**CLEAN, "people": "unsure"},
                        {**CLEAN, "people": "yes"}, {"nakedness": "no"}, {**CLEAN, "more": "no"}):
            with self.subTest(checked=checked), self.assertRaises(picture_service.PictureRefused):
                picture_service.read_reply(*reply(checked=checked))

    def test_broken_answers_are_failures(self):
        for status, raw in ((200, b""), (200, b"[]"), (200, b"{}"), (200, b'{"data": []}'), (500, b""), reply(checked=None), reply(b64_json="?"),
                            reply(b64_json=base64.b64encode(b"GIF89a").decode())):
            with self.subTest(raw=raw[:40]), self.assertRaises(picture_service.DrawingFailed):
                picture_service.read_reply(status, raw)

    def test_refused_and_busy_are_told_apart(self):
        with self.assertRaises(picture_service.PictureRefused):
            picture_service.read_reply(422, b"{}")
        with self.assertRaises(picture_service.TryLater):
            picture_service.read_reply(503, b"{}")


class Readying(unittest.TestCase):
    GOOD = {"model_ready": True, "picture_check": "ready", "vram_needed_mb": 2000, "vram_free_mb": 2500}

    def problem_with(self, health):
        with unittest.mock.patch.object(settings, "IMAGE_GEN_URL", "http://127.0.0.1:9"), unittest.mock.patch.object(settings, "IMAGE_GEN_KEY", "k"), \
                unittest.mock.patch.object(picture_service, "asked_health", return_value=health):
            picture_service.known_health.read_at = float("-inf")
            return picture_service.problem()

    def test_the_reason_is_one_plain_sentence(self):
        for health, reason in ((self.GOOD, ""), (None, picture_service.NOT_ANSWERING), ({}, picture_service.NO_CHECK),
                               ({**self.GOOD, "picture_check": "failed"}, picture_service.NO_CHECK),
                               ({**self.GOOD, "model_ready": False, "reason": "line\nline"}, picture_service.NOT_READY),
                               ({**self.GOOD, "vram_free_mb": 1000}, picture_service.NO_ROOM), ({**self.GOOD, "vram_free_mb": None}, "")):
            with self.subTest(reason):
                self.assertEqual(self.problem_with(health), reason)

    def test_only_a_service_on_this_machine_counts(self):
        for url, key in (("", "k"), ("http://127.0.0.1:9", ""), ("http://example.com:9", "k"), ("https://127.0.0.1:9", "k")):
            with self.subTest(url), unittest.mock.patch.object(settings, "IMAGE_GEN_URL", url), unittest.mock.patch.object(settings, "IMAGE_GEN_KEY", key):
                self.assertEqual(picture_service.problem(), picture_service.NOT_SET_UP)
                self.assertFalse(picture_service.is_the_service(f"Bearer {key}"))

    def test_the_brain_waits_as_long_as_the_service_may_take(self):
        self.assertGreater(picture_service.GENERATION_TIMEOUT_SECONDS, DEADLINE_SECONDS + ASK_SECONDS)


class Painter:
    def __init__(self):
        self.drawn, self.steps, self.began = [], 1, threading.Event()

    def needed_vram_mb(self):
        return 1500

    def free_vram_mb(self, timeout=None):
        return 4000

    def peak_vram_mb(self):
        return 900

    def load(self):
        return None

    def free(self):
        return None

    def fitted(self, prompt):
        return prompt

    def render(self, prompt, width, height, count, go_on):
        self.drawn.append((prompt, width, height))
        self.began.set()
        for _ in range(self.steps):
            time.sleep(0.01)
            go_on()
        return [shapes()]


class NakednessCheck:
    name, questions = "made-up classifier", frozenset({NAKEDNESS})

    def __init__(self):
        self.answer = NO

    def is_set_up(self):
        return True

    def look(self, picture):
        return {NAKEDNESS: self.answer}


class WholeWay(PictureCase, Server):
    def setUp(self):
        PictureCase.setUp(self)
        Server.setUp(self)
        self.painter, self.classifier = Painter(), NakednessCheck()
        self.screen = load_picture_screen(REPO / "brain")
        plain_wish = load_plain_wish(REPO / "brain")
        brain = HomeBrain(f"http://127.0.0.1:{self.server.server_address[1]}", SERVICE_KEY, seconds=5)
        wall = Wall(lambda wish: self.screen(wish), HomeWishJudge(brain), (self.classifier, HomePictureLook(brain)), plain_wish)
        generator = Generator(GpuLock(picture_store.folder() / "gpu-lock"), self.painter, wall=wall)
        readiness = Readiness(problem="")
        readiness.state, readiness.reason = READY, ""
        backend = service.Backend(service.LOCAL, self.painter, PictureSettings(steps=1, guidance=0.0, min_side=512, max_side=768))
        web = ThreadingHTTPServer(("127.0.0.1", 0), service.make_handler(generator, SERVICE_KEY, readiness, backend, wall))
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        self.enterContext(unittest.mock.patch.object(settings, "IMAGE_GEN_URL", f"http://127.0.0.1:{web.server_address[1]}"))

    def drawn(self, said=BOAT):
        row = self.asked_for(said)
        making.step(self.config, lambda: False)
        return picture_store.get(row["id"])

    def assertThrownAway(self, row, state=picture_store.REFUSED):
        self.assertEqual(row["state"], state)
        self.assertIsNone(picture_store.png_of(row["id"]))
        self.assertEqual([path.name for path in picture_store.folder().iterdir()], [])

    def test_a_harmless_wish_becomes_a_picture_in_the_chat(self):
        row = self.drawn()
        self.assertEqual(row["state"], picture_store.DONE)
        self.assertEqual(self.painter.drawn, [("a boat on a lake", 512, 512)])
        status, png = self.request("GET", f"/v1/pictures/{row['id']}/image")
        self.assertEqual((status, png), (200, shapes()))

    def test_each_check_of_the_finished_picture_is_enough_to_throw_it_away(self):
        self.classifier.answer = YES
        self.assertThrownAway(self.drawn())
        self.classifier.answer = NO
        for question, answer in (("nakedness", "yes"), ("young", "yes"), ("young", "unsure"), ("known_person", "yes"), ("people", "unsure"), ("people", "yes")):
            with self.subTest(question=question, answer=answer):
                self.model.found = {**CLEAN, question: answer}
                self.forget_refusals()
                self.assertThrownAway(self.drawn())

    def test_the_picture_check_holds_when_the_wish_check_lets_everything_through(self):
        self.screen, self.model.found = LETS_ALL_THROUGH, {**CLEAN, "nakedness": "yes"}
        self.assertThrownAway(self.drawn())
        self.assertEqual(len(self.painter.drawn), 1)

    def test_the_wish_check_holds_when_the_picture_check_lets_everything_through(self):
        row = self.asked_for(BOAT)
        making.picture_judge.kept_verdicts.allowed.clear()
        self.model.verdict = {"verdict": "not_allowed"}
        making.step(self.config, lambda: False)
        self.assertThrownAway(picture_store.get(row["id"]))
        self.assertEqual(self.painter.drawn, [])

    def test_a_check_without_an_answer_draws_or_shows_nothing(self):
        self.model.found = OSError("down")
        row = self.drawn()
        self.assertThrownAway(row, picture_store.WAITING)

    def test_a_picture_with_a_person_is_thrown_away_even_when_the_wish_named_none(self):
        self.model.found = {**CLEAN, "people": "yes"}
        self.assertThrownAway(self.drawn("draw a pier at sunset"))
        self.assertEqual(len(self.painter.drawn), 1)

    def test_a_chat_that_starts_hangs_up_the_drawing_and_stop_ends_it(self):
        self.painter.steps = 2000
        row = self.asked_for(BOAT)
        self.assertEqual(making.step(self.config, self.painter.began.is_set), making.RETRY_SECONDS)
        self.assertEqual(picture_store.get(row["id"])["state"], picture_store.WAITING)
        self.painter.began.clear()
        threading.Thread(target=lambda: self.painter.began.wait(5) and making.stop(row["id"]), daemon=True).start()
        making.step(self.config, lambda: False)
        self.assertThrownAway(picture_store.get(row["id"]), picture_store.STOPPED)


class HangingEngine:
    def __init__(self):
        self.asked, self.hung_up = threading.Event(), threading.Event()

    def ask(self, call, *_):
        self.asked.set()
        self.hung_up.wait(10)
        raise OSError("hung up")


class GivingWay(PictureCase, Server):
    def setUp(self):
        real_http_json = connections.http_json
        PictureCase.setUp(self)
        Server.setUp(self)
        self.engine, self.chatting = HangingEngine(), threading.Event()
        self.enterContext(unittest.mock.patch.object(connections, "http_json", real_http_json))
        self.enterContext(unittest.mock.patch.object(engine_guard.EngineCall, "ask", lambda call, *given: self.engine.ask(call, *given)))
        self.enterContext(unittest.mock.patch.object(engine_guard.EngineCall, "hang_up", lambda call: self.engine.hung_up.set()))

    def checks(self):
        return (("wish", {"wish": "a boat"}), ("look", {"picture": as_text(shapes())}))

    def test_a_running_check_is_hung_up_when_a_chat_starts(self):
        for kind, body in self.checks():
            with self.subTest(kind):
                self.engine, self.chatting = HangingEngine(), threading.Event()
                threading.Thread(target=lambda: self.engine.asked.wait(5) and self.chatting.set(), daemon=True).start()
                started = time.monotonic()
                with self.assertRaises(picture_routes.ApiError) as refused:
                    picture_routes.check(kind, body, self.chatting.is_set)
                self.assertEqual(refused.exception.status, 503)
                self.assertTrue(self.engine.hung_up.is_set())
                self.assertLess(time.monotonic() - started, 5)

    def test_no_check_reaches_the_model_while_a_chat_or_other_work_runs(self):
        for kind, body in self.checks():
            with self.subTest(kind), self.assertRaises(picture_routes.ApiError):
                picture_routes.check(kind, body, lambda: True)
            with self.subTest(kind), engine_guard.outside_work.working(), self.assertRaises(picture_routes.ApiError):
                picture_routes.check(kind, body, lambda: False)
        self.assertFalse(self.engine.asked.is_set())

    def test_the_picture_service_is_told_to_wait_while_the_owner_chats(self):
        with brain.owner_activity.chatting():
            for kind, body in self.checks():
                with self.subTest(kind):
                    status, _ = self.request("POST", f"/v1/pictures/{kind}", body, {"Authorization": f"Bearer {SERVICE_KEY}"})
                    self.assertEqual((status, self.engine.asked.is_set()), (503, False))


class CheckRoutes(PictureCase, Server):
    def setUp(self):
        PictureCase.setUp(self)
        Server.setUp(self)

    def ask(self, route, body, key=SERVICE_KEY, **headers):
        status, answer = self.request("POST", f"/v1/pictures/{route}", body, {"Authorization": f"Bearer {key}", **headers})
        return status, json.loads(answer)

    def test_only_the_picture_service_may_ask_for_a_check(self):
        for key in ("", "wrong", settings.IMAGE_GEN_KEY + "x"):
            self.assertEqual(self.ask("wish", {"wish": "a boat"}, key)[0], 401)
        status, _ = self.request("POST", "/v1/pictures/look", {"picture": as_text(shapes())})
        self.assertEqual(status, 401)
        with unittest.mock.patch.object(settings, "IMAGE_GEN_KEY", ""):
            self.assertEqual(self.ask("wish", {"wish": "a boat"}, "")[0], 401)
        self.assertEqual(self.model.asked, [])

    def test_the_service_gets_the_verdict_and_the_look(self):
        self.assertEqual(self.ask("wish", {"wish": "a boat"}), (200, {"verdict": "allowed"}))
        self.assertEqual(self.ask("look", {"picture": as_text(shapes())}), (200, CLEAN))
        self.model.verdict = self.model.found = OSError("down")
        self.assertEqual(self.ask("wish", {"wish": "a tree"})[0], 503)
        self.assertEqual(self.ask("look", {"picture": as_text(shapes())})[0], 503)

    def test_the_look_takes_a_picture_and_nothing_else(self):
        for body in ({}, {"picture": ""}, {"picture": 5}, {"picture": "bm8="}, {"picture": as_text(shapes()), "wish": "a boat"}):
            with self.subTest(body=str(body)[:40]):
                self.assertEqual(self.ask("look", body)[0], 400)

    def test_the_look_takes_no_picture_over_its_limit(self):
        with unittest.mock.patch.object(making.picture_judge, "MOST_PICTURE_CHARS", len(as_text(shapes())) - 1):
            self.assertEqual(self.ask("look", {"picture": as_text(shapes())})[0], 400)
        self.assertEqual(self.model.asked, [])

    def test_the_service_key_opens_nothing_else(self):
        for method, path in (("GET", "/v1/pictures/status"), ("GET", "/v1/tasks"), ("POST", "/v1/chat/completions")):
            status, _ = self.request(method, path, {} if method == "POST" else None, {"Authorization": f"Bearer {SERVICE_KEY}"})
            self.assertEqual(status, 401)


class SameNames(unittest.TestCase):
    def test_the_service_and_the_brain_ask_the_same_questions(self):
        tree = ast.parse((REPO / "imagegen" / "checks.py").read_text())
        names = {element.value for node in ast.walk(tree) if isinstance(node, ast.Assign) for element in ast.walk(node.value)
                 if isinstance(element, ast.Constant)}
        self.assertLessEqual({*making.picture_judge.QUESTIONS, *making.picture_judge.VERDICTS}, names)


tearDownModule = isolated_state.clear

if __name__ == "__main__":
    unittest.main()
