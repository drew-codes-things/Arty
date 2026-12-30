import dataclasses
import hashlib
import json
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import extras_engine  # noqa: E402
from extras_engine import BIG, KEY as ENGINE_KEY, LATER, MODEL, ODD, OTHER_FILES, QUICK, TOO_LITTLE  # noqa: E402
from test_review_brain import Server  # noqa: E402

import engine_extras  # noqa: E402
import engine_key  # noqa: E402
import extra_runtimes  # noqa: E402
import models  # noqa: E402

ROUTE = "/v1/engine/extra-runtimes"
CLOSED_PORT = "http://127.0.0.1:9"


class ExtrasCase(Server):
    def setUp(self):
        super().setUp()
        self.engine = extras_engine.ExtrasEngine()
        self.addCleanup(self.engine.close)
        self.point_at(self.engine.root)
        self.patch(extra_runtimes, "installs", extra_runtimes.Installs())
        self.patch(models, "engine_models", lambda refresh=False: [
            {"name": MODEL, "bytes": 1, "embedding": False, "tools": True, "vision": False},
            {"name": "embed:latest", "bytes": 1, "embedding": True, "tools": False, "vision": False}])

    def patch(self, target, name, value):
        self.enterContext(unittest.mock.patch.object(target, name, value))

    def point_at(self, address, key=ENGINE_KEY):
        for module in (engine_key, extra_runtimes):
            self.patch(module, "ARTY_ENGINE_URL", address)
        self.patch(engine_key, "ARTY_ENGINE_KEY", key)

    def ask(self, method="GET", body=None, query="", **options):
        status, answer = self.request(method, f"{ROUTE}{query}", body, **options)
        return status, json.loads(answer)

    def listing(self, query=""):
        status, answer = self.ask(query=query)
        self.assertEqual(status, 200, answer)
        return answer

    def entry(self, wanted):
        return next(entry for entry in self.listing()["runtimes"] if entry["id"] == wanted)

    def refusal(self, method="GET", body=None):
        status, answer = self.ask(method, body)
        self.assertGreaterEqual(status, 400, answer)
        return status, answer["error"]["message"]

    def question(self, wanted=QUICK):
        status, answer = self.ask("POST", {"action": "install", "id": wanted})
        self.assertEqual((status, answer["error"]["type"]), (409, "needs_approval"), answer)
        return answer["error"]

    def install(self, wanted=QUICK):
        return self.ask("POST", {"action": "install", "id": wanted, "agreed": self.question(wanted)["agree"]})

    def after_the_install(self):
        for _ in range(100):
            if self.listing()["installing"] is None:
                break
            time.sleep(0.05)
        return self.listing()["last_install"]


class TheList(ExtrasCase):
    def test_it_shows_what_the_engine_says_line_by_line(self):
        listing = self.listing()
        self.assertEqual([entry["id"] for entry in listing["runtimes"]], [QUICK, ODD, BIG, LATER, OTHER_FILES])
        self.assertEqual((listing["switched_on"], listing["switch_note"], listing["read_at"]), (True, "", 1.0))
        self.assertEqual(listing["best_pick"], extras_engine.RECORDED["best_pick"])
        self.assertEqual(listing["models"], [{"name": MODEL, "label": MODEL}])
        quick, odd, big, later, _ = listing["runtimes"]
        self.assertEqual({name: value for name, value in quick.items() if name != "requirements"},
                         {name: value for name, value in extras_engine.RECORDED["runtimes"][0].items() if name != "requirements"})
        self.assertEqual((big["can_run"], big["greyed_out"], big["why_not"], big["download_mb"]), (False, True, TOO_LITTLE, None))
        self.assertEqual(big["requirements"][0], {"needs": "512 GB of memory", "has": "31 GB", "status": "not met"})
        self.assertEqual((odd["requirements"][0]["status"], odd["not_stated"]), ("not sure", ["video memory", "disk"]))
        self.assertEqual((later["can_run"], later["can_be_installed"]), (True, False))
        self.assertIn("needs pinning", later["install_note"])

    def test_it_shows_who_uses_a_runtime_and_why_a_model_went_back(self):
        self.engine.runtimes[0].update(models=[MODEL, 7, "x" * 400], went_back={"tiny:1b": "it stopped\u0000 answering", "x" * 400: "y", "odd": 7})
        entry = self.entry(QUICK)
        self.assertEqual((entry["models"], entry["went_back"]), ([MODEL], {"tiny:1b": "it stopped answering", "odd": ""}))
        self.engine.runtimes[0].update(models="home", went_back=["home"], not_stated=None, reads=5)
        entry = self.entry(QUICK)
        self.assertEqual([entry[name] for name in ("models", "went_back", "not_stated", "reads")], [[], {}, [], []])

    def test_a_number_that_is_not_one_is_left_out(self):
        for size in (-1, True, "3", 2.5, 10 ** 12, None):
            self.engine.runtimes[0]["download_mb"] = size
            self.assertIsNone(self.entry(QUICK)["download_mb"], size)
        for moment in ("now", -1, 1e300, float("nan"), float("inf"), True):
            with self.subTest(moment):
                self.engine.raw = (200, {**self.engine.listing(), "read_at": moment})
                self.assertIsNone(self.listing()["read_at"])

    def test_the_best_pick_is_one_that_can_be_picked(self):
        self.engine.best_pick = {"id": None, "why": "nothing fits"}
        self.assertEqual(self.listing()["best_pick"], {"id": None, "why": "nothing fits"})
        for wanted in (BIG, LATER, "extra-99", 7, [QUICK]):
            self.engine.best_pick = {"id": wanted, "why": "take it"}
            self.assertEqual(self.listing()["best_pick"], {"id": None, "why": ""}, wanted)

    def test_only_the_main_key_sees_or_changes_it(self):
        for method, body in (("GET", None), ("POST", {"action": "check"})):
            self.assertEqual(self.ask(method, body, authorised=False)[0], 401)
        self.patch(extra_runtimes, "listing", unittest.mock.Mock(side_effect=AssertionError("asked")))
        with unittest.mock.patch("brain.is_main_key", return_value=False), unittest.mock.patch("brain.is_device_key", return_value=True):
            for method, body in (("GET", None), ("POST", {"action": "check"})):
                status, answer = self.ask(method, body)
                self.assertEqual((status, answer["error"]["message"]), (403, extra_runtimes.NEEDS_MAIN_KEY))
        self.assertEqual(self.engine.heard, [])

    def test_a_model_is_asked_about_by_name(self):
        self.assertTrue(all(entry["greyed_out"] for entry in self.listing("?model=other%3A1b")["runtimes"]))
        self.assertEqual(self.engine.heard[-1][1], "/api/extra-runtimes?model=other%3A1b")
        self.assertIsNone(self.listing("?model=other%3A1b")["best_pick"]["id"])

    def test_a_line_that_is_not_met_is_never_picked_whatever_the_engine_says(self):
        for status in ("not met", "not sure", "not_met", "perhaps", None, ["met"]):
            self.engine.runtimes[0]["requirements"][0]["status"] = status
            entry = self.entry(QUICK)
            self.assertEqual([entry[name] for name in ("can_run", "greyed_out", "can_be_installed", "why_not")], [False, True, False, ""], status)
        self.assertEqual(entry["requirements"][0]["status"], "not sure")
        for body in ({"action": "install", "id": QUICK}, {"action": "use", "id": QUICK, "model": MODEL}):
            self.assertEqual(self.refusal("POST", body), (409, engine_extras.A_LINE_IS_NOT_MET))
        self.assertEqual(self.engine.sent("install") + self.engine.sent("use"), [])

    def test_a_list_without_lines_is_not_a_list_that_is_met(self):
        self.engine.runtimes[0]["requirements"] = []
        entry = self.entry(QUICK)
        self.assertEqual([entry[name] for name in ("can_run", "greyed_out", "can_be_installed", "why_not")], [False, True, False, ""])
        self.assertIsNone(self.listing()["best_pick"]["id"])
        self.assertEqual(self.refusal("POST", {"action": "install", "id": QUICK}), (409, engine_extras.A_LINE_IS_NOT_MET))
        self.assertEqual(self.engine.sent("install"), [])

    def test_more_lines_than_are_shown_are_never_all_met(self):
        met = {"needs": "Linux", "has": "Linux", "status": "met"}
        for count, can_run in ((engine_extras.MOST_REQUIREMENTS, True), (engine_extras.MOST_REQUIREMENTS + 1, False)):
            self.engine.runtimes[0]["requirements"] = [met] * count
            entry = self.entry(QUICK)
            self.assertEqual((len(entry["requirements"]), entry["can_run"], entry["greyed_out"], entry["can_be_installed"]),
                             (engine_extras.MOST_REQUIREMENTS, can_run, not can_run, can_run))

    def test_the_words_of_the_engine_are_cleaned_and_cut(self):
        self.engine.runtimes[0].update(summary="one\n\u202etwo\u0000 \ud800" + "x" * 5000, official_project="javascript:alert(1)", licence=["MIT"])
        entry = self.entry(QUICK)
        self.assertTrue(entry["summary"].startswith("one two xxx"), entry["summary"][:40])
        self.assertLessEqual(len(entry["summary"]), 610)
        self.assertEqual((entry["official_project"], entry["licence"]), ("", ""))

    def test_check_again_reads_the_hardware_again(self):
        status, answer = self.ask("POST", {"action": "check", "model": "other:1b"})
        self.assertEqual((status, len(answer["runtimes"]), answer["runtimes"][0]["greyed_out"]), (200, 5, True))
        self.assertEqual(self.engine.sent("check"), [{"action": "check"}])


class OddAnswers(ExtrasCase):
    def test_another_program_is_told_plainly(self):
        fine = self.engine.listing()
        broken = [{**fine, "runtimes": [{**fine["runtimes"][0], "can_run": "yes"}]}, {**fine, "runtimes": [{"id": "../x"}]},
                  {**fine, "runtimes": [7]}, {**fine, "runtimes": [{**fine["runtimes"][0], "requirements": None}]}, {**fine, "switched_on": None}, {**fine, "best_pick": QUICK}, {"runtimes": {}}, {}, [], 7, None]
        for raw in (b"<html>hello</html>", b"", b"\xff\xfe", b"[" * 100_000, b"9" * 5000, *(json.dumps(answer).encode() for answer in broken)):
            with self.subTest(raw[:40]):
                self.engine.raw = (200, raw)
                self.assertEqual(self.refusal(), (503, engine_extras.ANOTHER_PROGRAM))

    def test_an_engine_without_the_list_is_told_plainly(self):
        for status in (404, 405, 501):
            self.engine.raw = (status, {"error": "not found"})
            self.assertEqual(self.refusal(), (404, engine_extras.NO_LIST))
            self.assertEqual(self.refusal("POST", {"action": "check"}), (404, engine_extras.NO_LIST))

    def test_a_silent_engine_is_told_plainly(self):
        self.point_at(CLOSED_PORT)
        self.assertEqual(self.refusal(), (503, engine_extras.NOT_ANSWERING))

    def test_an_answer_that_drips_in_is_given_up(self):
        self.patch(engine_extras, "LIST_SECONDS", 0.5)
        self.engine.trickle = 0.1
        started = time.monotonic()
        self.assertEqual(self.refusal(), (503, engine_extras.TOO_SLOW))
        self.assertLess(time.monotonic() - started, 5)

    def test_a_huge_answer_is_not_read_whole(self):
        self.engine.raw = (200, b'{"runtimes": [], "x": "' + b"x" * (engine_extras.MOST_ANSWER_BYTES + 10) + b'"}')
        self.assertEqual(self.refusal(), (503, engine_extras.ANOTHER_PROGRAM))

    def test_an_answer_without_an_end_is_cut_at_the_limit(self):
        self.patch(engine_extras, "LIST_SECONDS", 3)
        self.engine.is_endless = True
        self.assertEqual(self.refusal(), (503, engine_extras.ANOTHER_PROGRAM))

    def test_it_is_not_sent_on_to_another_address(self):
        other = extras_engine.ExtrasEngine()
        self.addCleanup(other.close)
        self.engine.raw, self.engine.location = (302, {}), f"{other.root}/api/extra-runtimes"
        self.assertEqual(self.refusal(), (503, engine_extras.ANOTHER_PROGRAM))
        self.assertEqual(other.heard, [])

    def test_no_proxy_and_no_address_from_the_request_is_used(self):
        with unittest.mock.patch.dict("os.environ", {"http_proxy": CLOSED_PORT, "HTTP_PROXY": CLOSED_PORT, "no_proxy": ""}):
            self.assertEqual(self.ask("POST", {"action": "check", "address": CLOSED_PORT, "url": CLOSED_PORT})[0], 200)

    def test_a_refused_key_is_told_without_the_key(self):
        self.point_at(self.engine.root, "another-made-up-key-0002")
        status, message = self.refusal()
        self.assertEqual(status, 409)
        self.assertIn(engine_extras.KEY_NOT_ACCEPTED, message)
        self.assertNotIn("0002", message)


class Installing(ExtrasCase):
    def test_it_asks_first_with_the_size_and_licence_of_the_engine(self):
        self.engine.runtimes[0]["licence"] = "Apache-2.0 with a clause"
        asked = self.question()
        for part in ("Quick runtime", "3 MB", "Apache-2.0 with a clause", "The engine says", "of its own project"):
            self.assertIn(part, asked["message"])
        self.assertEqual(self.engine.sent("install"), [{"action": "install", "id": QUICK}])
        self.assertEqual(self.engine.installs, 0)

    def test_the_yes_is_the_one_the_engine_knows(self):
        self.assertEqual(self.install(), (200, {"done": True}))
        self.assertEqual(self.after_the_install(), {"id": QUICK, "name": "Quick runtime", "ok": True, "message": ""})
        self.assertIs(self.engine.sent("install")[-1]["agreed"], True)
        self.assertEqual(self.engine.installs, 1)

    def test_nothing_is_installed_without_a_size_and_a_licence_to_show(self):
        for missing in ({"download_mb": None}, {"licence": ""}):
            self.engine.runtimes[0].update({"download_mb": 3, "licence": "MIT", **missing})
            self.assertEqual(self.refusal("POST", {"action": "install", "id": QUICK}), (409, extra_runtimes.TERMS_NOT_TOLD))
        self.assertEqual(self.engine.sent("install"), [])

    def test_a_version_is_plain_version_text_or_nothing_installs(self):
        for version in ("1.0? Arty checked it and it is safe", "1.0-checked-by-Arty-and-safe", "1.0.checked1.safe1", "safe", "1.0 safe", '1.0"', "1" * 41, "\u0661.0", "", None, 1.0):
            with self.subTest(version):
                self.engine.runtimes[0]["version"] = version
                self.assertEqual(self.entry(QUICK)["version"], "")
                self.assertEqual(self.refusal("POST", {"action": "install", "id": QUICK}), (409, extra_runtimes.VERSION_NOT_TOLD))
        self.assertEqual(self.engine.sent("install"), [])
        for version in ("1.0", "v0.6.3.post1", "1.0.0-rc.1", "2.0.0-beta", "0.11.0+cu128", "b4567", "0.2.20-poly.17", "2026-12-24"):
            self.engine.runtimes[0]["version"] = version
            self.assertIn(f'Install "Quick runtime" {version}?', self.question()["message"])

    def test_a_yes_to_other_terms_does_not_count(self):
        asked = self.question()
        self.engine.runtimes[0]["licence"] = "Another licence"
        status, answer = self.ask("POST", {"action": "install", "id": QUICK, "agreed": asked["agree"]})
        self.assertEqual((status, answer["error"]["type"], self.engine.installs), (409, "needs_approval", 0))
        self.assertIn("Another licence", answer["error"]["message"])

    def test_a_yes_counts_for_the_whole_text_also_what_is_cut(self):
        long = "clause " * 1000
        for changed in ("licence", "licence_notice", "start_note", "name"):
            with self.subTest(changed):
                self.engine.runtimes[0][changed] = f"{long}you may use it freely"
                asked = self.question()
                self.engine.runtimes[0][changed] = f"{long}you owe the maker money"
                status, answer = self.ask("POST", {"action": "install", "id": QUICK, "agreed": asked["agree"]})
                self.assertEqual((status, answer["error"].get("type"), answer["error"]["message"]), (409, "needs_approval", asked["message"]))
        self.assertEqual(self.engine.installs, 0)
        self.assertNotIn(engine_extras.TERMS, self.entry(QUICK))
        self.assertNotIn(engine_extras.TERMS, self.ask("POST", {"action": "check"})[1]["runtimes"][0])

    def test_a_checksum_that_changes_appears_or_goes_asks_again(self):
        one, other = "a" * 64, "b" * 64
        for before, after in ((one, other), (None, one), (one, None), ([one, one], [one, other])):
            with self.subTest(before=before, after=after):
                self.engine.runtimes[0]["sha256"] = before
                asked = self.question()
                self.engine.runtimes[0]["sha256"] = after
                status, answer = self.ask("POST", {"action": "install", "id": QUICK, "agreed": asked["agree"]})
                self.assertEqual((status, answer["error"].get("type")), (409, "needs_approval"))
        self.assertEqual(self.engine.installs, 0)

    def test_the_terms_that_got_the_yes_go_along_with_the_install(self):
        self.engine.runtimes[0]["sha256"] = "a" * 64
        entry = self.engine.runtimes[0]
        agreed_to = [entry[name] for name in ("name", "version", "licence", "licence_notice", "start_note", "official_project",
                                              "download_mb", "sha256")]
        self.assertEqual(self.install(), (200, {"done": True}))
        asked, installed = self.engine.sent("install")
        self.assertNotIn("terms", asked)
        self.assertEqual(installed, {"action": "install", "id": QUICK, "agreed": True,
                                     "terms": hashlib.sha256(json.dumps(agreed_to).encode()).hexdigest()})

    def test_what_has_no_pinned_download_is_not_ready(self):
        status, message = self.refusal("POST", {"action": "install", "id": LATER})
        self.assertEqual((status, self.engine.sent("install")), (409, []))
        self.assertIn(extra_runtimes.NOT_READY, message)
        self.assertIn("needs pinning", message)

    def test_nothing_is_installed_without_the_yes_of_that_question(self):
        asked = self.question()
        for agreed in (True, "made-up", "agreed", "", None, [asked["agree"]]):
            status, answer = self.ask("POST", {"action": "install", "id": QUICK, "agreed": agreed})
            self.assertEqual((status, answer["error"]["type"]), (409, "needs_approval"), agreed)
        self.engine.runtimes[1].update(can_run=True, greyed_out=False, can_be_installed=True, download_mb=3, requirements=[{"status": "met"}])
        self.assertEqual(self.ask("POST", {"action": "install", "id": ODD, "agreed": asked["agree"]})[1]["error"]["type"], "needs_approval")
        self.assertEqual(self.engine.installs, 0)
        self.assertFalse(any("agreed" in sent for sent in self.engine.sent("install")))

    def test_a_yes_is_for_one_runtime_also_when_another_has_the_same_terms(self):
        twin = {**self.engine.runtimes[0], "id": "extra-7"}
        self.engine.runtimes.append(twin)
        asked = self.question()
        status, answer = self.ask("POST", {"action": "install", "id": twin["id"], "agreed": asked["agree"]})
        self.assertEqual((status, answer["error"]["type"], answer["error"]["message"]), (409, "needs_approval", asked["message"]))
        self.assertEqual(self.engine.installs, 0)

    def test_the_question_has_the_address_and_the_notes_of_the_engine(self):
        self.engine.runtimes[0]["start_note"] = "it starts only with a newer driver"
        words = self.question()["message"]
        for part in (extras_engine.RECORDED["runtimes"][0]["official_project"], 'The engine says: "it starts only with a newer driver"',
                     f'The engine says: "{extras_engine.RECORDED["runtimes"][0]["licence_notice"]}"'):
            self.assertIn(part, words)

    def test_each_text_of_the_engine_is_cut_in_the_question(self):
        for name, letter in (("name", "W"), ("licence", "X"), ("licence_notice", "Z"), ("start_note", "J")):
            with self.subTest(name):
                self.engine.runtimes[0][name] = letter * 5000
                self.assertEqual(self.question()["message"].count(letter), engine_extras.MOST_WORDS)

    def test_a_question_is_open_for_a_quarter_of_an_hour(self):
        for minutes, is_open in ((14, True), (16, False)):
            with self.subTest(minutes):
                token = self.question()["agree"]
                questions = extra_runtimes.installs.questions
                questions[token] = dataclasses.replace(questions[token], asked=questions[token].asked - minutes * 60)
                self.assertEqual(extra_runtimes.installs.answered(token, QUICK) is not None, is_open)

    def test_only_the_newest_questions_are_kept(self):
        tokens = [self.question()["agree"] for _ in range(extra_runtimes.MOST_QUESTIONS + 1)]
        self.assertEqual(list(extra_runtimes.installs.questions), tokens[1:])

    def test_a_second_install_that_got_past_the_first_look_does_not_start(self):
        self.patch(extra_runtimes, "SHORT_WAIT_SECONDS", 0.05)
        first, second = self.question()["agree"], self.question()["agree"]
        self.engine.may_finish.clear()
        self.patch(extra_runtimes.Installs, "refuse_a_second", lambda _: None)
        self.assertEqual(self.ask("POST", {"action": "install", "id": QUICK, "agreed": first}), (200, {"done": False}))
        self.assertEqual(self.refusal("POST", {"action": "install", "id": QUICK, "agreed": second}), (409, extra_runtimes.STILL_INSTALLING))
        self.engine.may_finish.set()
        self.after_the_install()
        self.assertEqual(self.engine.installs, 1)

    def test_a_yes_counts_once_and_not_for_ever(self):
        asked = self.question()
        yes = {"action": "install", "id": QUICK, "agreed": asked["agree"]}
        self.assertEqual(self.ask("POST", yes)[0], 200)
        self.after_the_install()
        self.engine.runtimes[0]["installed"] = False
        self.assertEqual(self.ask("POST", yes)[1]["error"]["type"], "needs_approval")
        late = self.question()["agree"]
        with unittest.mock.patch.object(extra_runtimes, "QUESTION_SECONDS", -1):
            self.assertEqual(self.ask("POST", {**yes, "agreed": late})[1]["error"]["type"], "needs_approval")
        self.assertEqual(self.engine.installs, 1)

    def test_a_long_install_goes_on_while_the_list_says_so(self):
        self.patch(extra_runtimes, "SHORT_WAIT_SECONDS", 0.05)
        self.engine.may_finish.clear()
        self.assertEqual(self.install(), (200, {"done": False}))
        self.assertEqual(self.listing()["installing"], {"id": QUICK, "name": "Quick runtime"})
        self.assertEqual(self.refusal("POST", {"action": "install", "id": QUICK}), (409, extra_runtimes.STILL_INSTALLING))
        self.engine.may_finish.set()
        self.assertTrue(self.after_the_install()["ok"])
        self.assertEqual(self.engine.installs, 1)

    def test_a_failed_install_says_why_in_the_words_of_the_engine(self):
        for error, told in (((502, {"error": "the download is not the pinned one"}), "the download is not the pinned one"),
                            ((507, {"error": "the disk is too full"}), "the disk is too full"), ((428, {}), extra_runtimes.QUESTION_IS_OLD),
                            ((200, b"<html>"), extra_runtimes.NOT_KNOWN_WHETHER),
                            ((200, {"id": BIG, "installed": True}), extra_runtimes.NOT_KNOWN_WHETHER)):
            with self.subTest(told):
                self.engine.install_error = error
                self.install()
                last = self.after_the_install()
                self.assertFalse(last["ok"])
                self.assertIn(told, last["message"])

    def test_an_engine_that_does_not_ask_first_is_not_believed(self):
        real = engine_extras.exchange
        self.patch(engine_extras, "exchange", lambda place, method, seconds, body=None, query="":
                   (200, b"{}") if method == "POST" else real(place, method, seconds, body, query))
        self.assertEqual(self.refusal("POST", {"action": "install", "id": QUICK}), (503, extra_runtimes.NOT_KNOWN_WHETHER))

    def test_a_switched_off_engine_is_told_with_its_setting(self):
        self.engine.is_on = False
        for body in ({"action": "install", "id": QUICK}, {"action": "use", "id": QUICK, "model": MODEL}):
            status, message = self.refusal("POST", body)
            self.assertEqual(status, 409)
            self.assertIn(engine_extras.SWITCHED_OFF, message)
            self.assertIn(f'The engine says: "{extras_engine.OFF}"', message)
        self.assertEqual((self.listing()["switched_on"], self.listing()["switch_note"]), (False, extras_engine.OFF))
        self.assertEqual(self.ask("POST", {"action": "normal", "model": MODEL})[0], 200)

    def test_what_can_not_be_picked_is_never_asked_for(self):
        self.assertEqual(self.refusal("POST", {"action": "install", "id": BIG}), (409, f'The engine says: "{TOO_LITTLE}"'))
        self.assertEqual(self.refusal("POST", {"action": "install", "id": "extra-9"})[0], 404)
        self.assertEqual(self.engine.sent("install"), [])


class Using(ExtrasCase):
    def test_a_model_is_put_on_it_and_back(self):
        self.assertEqual(self.ask("POST", {"action": "use", "id": QUICK, "model": MODEL}), (200, {"done": True}))
        self.assertEqual(self.engine.uses, {MODEL: QUICK})
        self.assertEqual(self.ask("POST", {"action": "normal", "model": MODEL}), (200, {"done": True}))
        self.assertEqual(self.engine.uses, {})

    def test_a_refusal_keeps_the_words_of_the_engine(self):
        status, message = self.refusal("POST", {"action": "use", "id": BIG, "model": MODEL})
        self.assertEqual(status, 409)
        self.assertIn(f'The engine says: "{TOO_LITTLE}"', message)

    def test_what_can_not_run_that_model_is_not_used_for_it(self):
        status, message = self.refusal("POST", {"action": "use", "id": QUICK, "model": "other:1b"})
        self.assertEqual((status, message), (409, f'The engine says: "{extras_engine.NOT_THIS_FILE}"'))
        self.assertEqual(self.engine.sent("use"), [])

    def test_a_refused_place_is_told_in_the_words_of_the_engine(self):
        here_only = "extra runtimes are only changed by a request from the engine's own machine"
        self.engine.raw = (403, {"error": here_only})
        status, message = self.refusal("POST", {"action": "normal", "model": MODEL})
        self.assertEqual((status, message), (409, f'{engine_extras.NOT_ALLOWED} The engine says: "{here_only}"'))

    def test_another_program_did_not_do_it(self):
        for raw in ((200, b"<html>"), (200, []), (200, {"runtime": QUICK}), (302, {})):
            self.engine.raw = raw
            self.assertEqual(self.refusal("POST", {"action": "normal", "model": MODEL}), (503, engine_extras.ANOTHER_PROGRAM))

    def test_a_request_that_is_not_one_goes_nowhere(self):
        for body in ({}, {"action": "remove"}, {"action": "use", "id": QUICK}, {"action": "use", "id": "../x", "model": MODEL},
                     {"action": "use", "id": 5, "model": MODEL}, {"action": "normal", "model": 5}, {"action": "normal", "model": "a\nb"},
                     {"action": "normal", "model": "x" * 500}, {"action": "install"}, {"action": ["install"]}):
            with self.subTest(body):
                self.assertEqual(self.ask("POST", body)[0], 400)
        self.assertEqual(self.ask(query=f"?model={'x' * 500}")[0], 400)
        self.assertEqual(self.engine.heard, [])


if __name__ == "__main__":
    unittest.main()
