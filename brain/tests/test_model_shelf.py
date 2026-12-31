import json
import os
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import shelf_engine  # noqa: E402
from settings_fakes import SettingsCase  # noqa: E402
from shelf_engine import (  # noqa: E402
    BIG, FIRST_CARD, GB, MAIN, MEANING, OFFERED, PARTLY, SECOND, SECOND_CARD, SOURCE, SPARE, TOO_BIG, UNSIZED, WHY, WHY_TOO_BIG)

import crisis_meaning  # noqa: E402
import engine_advice  # noqa: E402
import engine_cards  # noqa: E402
import engine_key  # noqa: E402
import engine_pulls  # noqa: E402
import extra_runtimes  # noqa: E402
import model_shelf  # noqa: E402
import models  # noqa: E402
import native_tools  # noqa: E402
import settings_catalogue as catalogue  # noqa: E402
import settings_routes  # noqa: E402

ROUTE = "/v1/engine/models"
CLOSED_PORT = "http://127.0.0.1:9"
REAL_ENGINE_MODELS = models.engine_models
WAIT_SECONDS = 10


class ShelfCase(SettingsCase):
    def setUp(self):
        super().setUp()
        self.engine = shelf_engine.ShelfEngine()
        self.addCleanup(self.engine.close)
        self.patch(models, "engine_models", REAL_ENGINE_MODELS)
        self.point_at(self.engine.root)
        self.patch(engine_key, "ARTY_ENGINE_KEY", shelf_engine.KEY)
        self.patch(engine_pulls, "MODELS_FOLDER", self.folder)
        self.has_free(100 * GB)
        self.start_anew()
        self.addCleanup(lambda: engine_pulls.note_file().unlink(missing_ok=True))

    def start_anew(self):
        self.patch(model_shelf, "downloads", engine_pulls.Downloads())
        self.patch(model_shelf, "questions", model_shelf.Questions())

    def point_at(self, address):
        for module in (engine_key, extra_runtimes, models):
            self.patch(module, "ARTY_ENGINE_URL", address)

    def has_free(self, size):
        self.patch(engine_pulls.shutil, "disk_usage", lambda _: unittest.mock.Mock(free=size))

    def shelf(self, method="GET", body=None, path="", **options):
        status, answer = self.request(method, f"{ROUTE}{path}", body, **options)
        return status, json.loads(answer)

    def listing(self):
        status, answer = self.shelf()
        self.assertEqual(status, 200, answer)
        return answer

    def entry(self, name):
        return next(model for model in self.listing()["models"] if model["name"] == name)

    def refusal(self, action, name, **more):
        status, answer = self.shelf("POST", {"action": action, "model": name, **more})
        self.assertGreaterEqual(status, 400, answer)
        self.assertNotEqual(answer["error"].get("type"), "needs_approval", answer)
        return status, answer["error"]["message"]

    def question(self, action, name):
        status, answer = self.shelf("POST", {"action": action, "model": name})
        self.assertEqual((status, answer["error"].get("type")), (409, "needs_approval"), answer)
        return answer["error"]

    def agreed(self, action, name):
        return self.shelf("POST", {"action": action, "model": name, "agreed": self.question(action, name)["agree"]})

    def start_download(self):
        self.assertEqual(self.agreed("download", OFFERED), (200, {"done": True}))

    def outcome(self):
        ends = time.monotonic() + WAIT_SECONDS
        while (shown := self.shelf(path="/download")[1])["downloading"] and time.monotonic() < ends:
            time.sleep(0.02)
        return shown["last_download"]

    def pulls(self):
        return self.engine.sent("POST", "/api/pull")

    def deletes(self):
        return self.engine.sent("DELETE", "/api/delete")


class TheList(ShelfCase):
    def test_it_shows_size_fit_and_use(self):
        shown = {model["name"]: (model["bytes"], model["fits"], model["in_use"]) for model in self.listing()["models"]}
        self.assertEqual(shown, {MAIN: (9 * GB, True, "Main model, Model for code"), SPARE: (4 * GB, True, ""), BIG: (40 * GB, False, ""),
                                 MEANING: (GB // 4, True, model_shelf.MEANING_ROLE)})

    def test_it_offers_every_model_the_engine_knows_in_its_order_with_size_and_fit(self):
        listing = self.listing()
        self.assertEqual([(offer["name"], engine_pulls.size_words(offer["bytes"]), offer["fits"], offer["why_not"]) for offer in listing["offers"]],
                         [(OFFERED, "5.0 GB", "fits", ""), (SPARE, "4.0 GB", "fits", model_shelf.HERE_ALREADY), (SECOND, "3.0 GB", "fits", ""),
                          (PARTLY, "18.0 GB", "partly", ""), (UNSIZED, "less than 1 MB", "unknown", model_shelf.SIZE_NOT_KNOWN)])
        self.assertEqual((listing["offers"][0]["why"], listing["offers"][0]["is_estimated"], listing["offers"][1]["is_estimated"]), (WHY, True, False))
        self.assertEqual((listing["offers"][4]["bytes"], listing["offer_note"], listing["free_bytes"], listing["limits"]), (0, "", 100 * GB, []))
        self.assertEqual(listing["left_out"], [{"name": TOO_BIG, "why": WHY_TOO_BIG}])
        self.assertNotIn(SOURCE, json.dumps(listing))

    def test_what_does_not_fit_on_the_disk_is_said_in_the_list(self):
        self.has_free(6 * GB)
        reasons = {offer["name"]: offer["why_not"] for offer in self.listing()["offers"]}
        self.assertEqual((reasons[OFFERED], reasons[SECOND]), ("", ""))
        self.assertIn("needs 18.0 GB, 6.0 GB is free", reasons[PARTLY])

    def test_an_entry_it_can_not_read_is_left_out_of_the_list(self):
        self.engine.suggestion["models"] += ["x", {"model": 7, "pull": "x"}, {"model": "a\nb", "pull": "x"}, {"model": "no-source:1b", "size_mb": 5, "fits": "fits"},
                                             shelf_engine.known_model("odd:1b", GB, fits=["fits"]), {**shelf_engine.known_model("text:1b", GB), "size_mb": "954"}]
        self.engine.suggestion["left_out"] += [None, {"why": "nameless"}]
        listing = self.listing()
        self.assertEqual([(offer["name"], offer["why_not"]) for offer in listing["offers"][5:]],
                         [("odd:1b", model_shelf.SIZE_NOT_KNOWN), ("text:1b", model_shelf.SIZE_NOT_KNOWN)])
        self.assertEqual(len(listing["left_out"]), 1)

    def test_a_broken_list_of_models_is_told_plainly(self):
        for tags in ({"models": "text"}, {"models": None}, {"models": ["home:14b"]}, {"models": [{"size": 5}]}, {"models": [{"name": 7}]}, []):
            with self.subTest(tags=tags):
                self.engine.raw = {"/api/tags": (200, tags)}
                self.assertEqual(self.shelf(), (503, {"error": {"message": engine_pulls.ANOTHER_PROGRAM}}))
                self.assertEqual(self.refusal("remove", SPARE), (503, engine_pulls.ANOTHER_PROGRAM))
        self.assertEqual(self.deletes(), [])

    def test_a_size_that_is_no_number_is_not_known(self):
        for size in ("4 GB", None, -5, True, [4], {}, 4.5):
            with self.subTest(size=size):
                self.engine.sizes[SPARE] = size
                entry = self.entry(SPARE)
                self.assertEqual((entry["bytes"], entry["fits"]), (0, None))

    def test_a_model_that_runs_on_another_server_is_not_shown(self):
        self.engine.sizes["remote/theirs:70b"] = 0
        self.assertNotIn("remote/theirs:70b", [model["name"] for model in self.listing()["models"]])
        self.assertEqual(self.refusal("remove", "remote/theirs:70b"), (404, model_shelf.NO_SUCH_MODEL))

    def test_a_disk_it_can_not_see_is_not_guessed(self):
        self.patch(engine_pulls, "MODELS_FOLDER", self.folder / "missing")
        listing = self.listing()
        self.assertIsNone(listing["free_bytes"])
        self.assertIn(model_shelf.ROOM_NOT_SEEN, listing["limits"])
        self.assertIsNone(engine_pulls.free_bytes("http://192.0.2.9:11438"))

    def test_a_size_the_engine_does_not_tell_is_not_judged(self):
        self.engine.sizes[SPARE] = 0
        self.assertIsNone(self.entry(SPARE)["fits"])
        self.assertIn("size not known", self.question("remove", SPARE)["message"])

    def test_an_engine_without_a_suggestion_still_shows_its_models(self):
        for raw, note, only_lists in (((404, {}), engine_advice.NO_SUGGESTION, False), ((501, {"error": "no"}), engine_advice.ONLY_LISTS, True),
                                      ((200, b"<html>"), engine_pulls.ANOTHER_PROGRAM, False), ((200, {"suggested": "x:1b"}), engine_pulls.ANOTHER_PROGRAM, False),
                                      ((200, {"suggested": {"model": 7, "pull": "x"}}), engine_pulls.ANOTHER_PROGRAM, False),
                                      ((200, {"suggested": {"model": "x:1b"}}), engine_pulls.ANOTHER_PROGRAM, False),
                                      ((200, {"suggested": None, "models": "x:1b"}), engine_pulls.ANOTHER_PROGRAM, False),
                                      ((200, {"suggested": {"model": "x:1b"}, "models": [{"model": "x:1b", "fits": "fits", "size_mb": 9}]}), engine_pulls.ANOTHER_PROGRAM, False),
                                      ((200, {"suggested": None, "why": "nothing fits"}), 'The engine says: "nothing fits"', False)):
            with self.subTest(raw=raw):
                self.engine.raw = {"/api/suggest": raw}
                listing = self.listing()
                self.assertEqual((listing["offers"], len(listing["models"]), listing["only_lists"]), ([], 4, only_lists))
                self.assertIn(note, listing["offer_note"])

    def test_a_silent_engine_is_told_plainly(self):
        self.point_at(CLOSED_PORT)
        self.assertEqual(self.shelf(), (503, {"error": {"message": engine_pulls.NOT_ANSWERING}}))

    def test_an_unknown_address_or_action_is_refused(self):
        self.assertEqual(self.shelf(path="/other")[0], 404)
        self.assertEqual(self.shelf("POST", {"action": "cancel"}, path="/download")[0], 404)
        self.assertEqual(self.refusal("load", SPARE), (400, model_shelf.BAD_ACTION))
        for name in (None, "", 7, [SPARE], "a\nb", "x" * 400):
            self.assertEqual(self.refusal("remove", name), (400, model_shelf.BAD_MODEL))


class TheCards(ShelfCase):
    def has_two_cards(self, *models_on_them, second="Small Card", note=""):
        self.engine.layout = {**self.engine.layout, "note": note, "models": list(models_on_them), "cards": [
            shelf_engine.card(FIRST_CARD, "Big Card", 24576, 20480), shelf_engine.card(SECOND_CARD, second, 12288, None)]}

    def test_one_card_leaves_nothing_to_choose(self):
        listing = self.listing()
        self.assertEqual((len(listing["cards"]), listing["cards_note"], listing["cards_how"], self.entry(MAIN)["card"]), (1, "", "", None))

    def test_two_cards_are_shown_with_the_card_or_split_of_each_model(self):
        split = [{"id": FIRST_CARD, "weight": 22}, {"id": SECOND_CARD, "weight": 11}]
        self.has_two_cards(shelf_engine.placed(MAIN, SECOND_CARD, FIRST_CARD, "fits on this card"), shelf_engine.placed(SPARE, "auto", SECOND_CARD, "small"),
                           shelf_engine.placed(BIG, split, split, "too large for one card", "layer"))
        listing = self.listing()
        self.assertEqual(listing["cards"], [{"id": FIRST_CARD, "name": "Big Card", "bytes": 24576 * 2 ** 20, "free_bytes": 20480 * 2 ** 20},
                                            {"id": SECOND_CARD, "name": "Small Card", "bytes": 12288 * 2 ** 20, "free_bytes": None}])
        self.assertEqual((listing["cards_note"], listing["cards_how"]), ("", engine_cards.HOW_IN_THE_FILE))
        words = "split over Card 1 (67%) and Card 2 (33%)"
        self.assertEqual({model["name"]: model["card"] for model in listing["models"]}, {
            MAIN: {"now": "Card 2", "suggested": "Card 1", "why": "fits on this card"},
            SPARE: {"now": engine_advice.AUTOMATIC, "suggested": "Card 2", "why": "small"},
            BIG: {"now": words, "suggested": words, "why": "too large for one card"}, MEANING: None})

    def test_a_card_that_is_gone_and_a_choice_it_can_not_read_are_not_guessed(self):
        for now, words in (("GPU-gone", "a card that isn't there now (GPU-gone)"), (None, "not known"), (7, "not known"), ([], "not known"), ([7], "not known"),
                           ([{"id": FIRST_CARD, "weight": 0}], "not known"), ([{"id": FIRST_CARD, "weight": "9"}], "not known"),
                           ([{"weight": 1}], "split over not known (100%)")):
            with self.subTest(now=now):
                self.has_two_cards(shelf_engine.placed(MAIN, now, "auto", ""))
                self.assertEqual(self.entry(MAIN)["card"]["now"], words)

    def test_the_engines_reason_for_no_layout_is_told(self):
        self.has_two_cards(note="the driver gives no id")
        listing = self.listing()
        self.assertEqual((listing["cards_note"], listing["cards_how"]), ('The engine says: "the driver gives no id"', ""))

    def test_a_very_long_answer_is_cut(self):
        self.has_two_cards(*(shelf_engine.placed(f"m{number}:1b", "auto", "auto", "") for number in range(250)))
        self.engine.layout["cards"] = [shelf_engine.card(f"GPU-{number}", "Card", 1000, None) for number in range(250)]
        self.engine.suggestion["models"] += [shelf_engine.known_model(f"m{number}:1b", GB) for number in range(250)]
        self.engine.suggestion["left_out"] = [{"model": f"m{number}:1b", "why": "no"} for number in range(250)]
        listing, layout = self.listing(), engine_advice.layout()
        self.assertEqual([len(found) for found in (listing["offers"], listing["left_out"], listing["cards"], layout.use)], [200] * 4)

    def test_an_engine_that_tells_no_cards_still_shows_its_models(self):
        for raw, reason in (((404, {"error": "not found"}), engine_advice.NO_CARDS_TOLD), ((200, b"<html>"), engine_pulls.ANOTHER_PROGRAM),
                            ((200, {}), engine_pulls.ANOTHER_PROGRAM), ((200, {"cards": "two"}), engine_pulls.ANOTHER_PROGRAM), ((500, {"error": "no driver"}), "no driver")):
            with self.subTest(raw=raw):
                self.engine.raw = {"/api/gpu-layout": raw}
                listing = self.listing()
                self.assertEqual((listing["cards"], len(listing["models"]), len(listing["limits"])), ([], 4, 1))
                self.assertIn(reason, listing["limits"][0])

    def test_an_action_with_another_name_chooses_no_card(self):
        self.has_two_cards(shelf_engine.placed(MAIN, "auto", FIRST_CARD, "fits"))
        for action in ("card", "gpu", "auto"):
            self.assertEqual(self.refusal(action, MAIN, gpu=FIRST_CARD), (400, model_shelf.BAD_ACTION))
        self.assertEqual(self.engine.heard, [])


class WhoMay(ShelfCase):
    def test_only_the_main_key_sees_or_changes_it(self):
        ways = (("GET", "", None), ("GET", "/download", None), *(("POST", "", {"action": action, "model": SPARE}) for action in ("download", "cancel", "remove")))
        for method, path, body in ways:
            self.assertEqual(self.shelf(method, body, path, authorised=False)[0], 401)
        with unittest.mock.patch("brain.is_main_key", return_value=False), unittest.mock.patch("brain.is_device_key", return_value=True):
            for method, path, body in ways:
                status, answer = self.shelf(method, body, path)
                self.assertEqual((status, answer["error"]["message"]), (403, model_shelf.NEEDS_MAIN_KEY))
        self.assertEqual(self.engine.heard, [])

    def test_a_guest_with_the_room_key_gets_nothing(self):
        with unittest.mock.patch("brain.is_main_key", return_value=False), unittest.mock.patch("brain.is_room_key", return_value=True):
            for method, body in (("GET", None), ("POST", {"action": "remove", "model": SPARE})):
                self.assertGreaterEqual(self.shelf(method, body)[0], 400)
        self.assertEqual(self.engine.heard, [])

    def test_nothing_is_changed_until_the_owner_allowed_it(self):
        for switch in (None, False, "yes", 1):
            self.write_config({**self.config(), "settings_in_apps": switch})
            for action, name in (("download", OFFERED), ("remove", SPARE)):
                self.assertEqual(self.refusal(action, name), (403, settings_routes.why_not()))
            listing = self.listing()
            self.assertEqual((listing["can_change"], listing["why_not"]), (False, settings_routes.why_not()))
        self.assertEqual((self.pulls(), self.deletes()), ([], []))

    def test_no_tool_of_the_model_reaches_it(self):
        code = Path(native_tools.__file__).parent
        users = {path.name for path in code.glob("*.py") if "model_shelf" in path.read_text(encoding="utf-8")}
        self.assertEqual(users, {"brain.py"})


class Removing(ShelfCase):
    def test_the_question_names_the_model_and_its_size_and_nothing_goes_before_the_yes(self):
        message = self.question("remove", SPARE)["message"]
        self.assertIn(f'"{SPARE}" (4.0 GB)', message)
        self.assertEqual(self.deletes(), [])
        self.assertEqual(self.agreed("remove", SPARE), (200, {"done": True}))
        self.assertEqual(self.deletes(), [{"model": SPARE}])
        self.assertNotIn(SPARE, [model["name"] for model in self.listing()["models"]])

    def test_a_yes_counts_once_and_only_for_its_model_and_size(self):
        code = self.question("remove", SPARE)["agree"]
        for name, agreed in ((BIG, code), (SPARE, "guess"), (SPARE, True), (SPARE, [code])):
            self.assertEqual(self.shelf("POST", {"action": "remove", "model": name, "agreed": agreed})[1]["error"]["type"], "needs_approval")
        code = self.question("remove", SPARE)["agree"]
        self.engine.sizes[SPARE] = 5 * GB
        status, answer = self.shelf("POST", {"action": "remove", "model": SPARE, "agreed": code})
        self.assertIn("5.0 GB", answer["error"]["message"])
        code = self.question("remove", SPARE)["agree"]
        self.patch(model_shelf, "QUESTION_SECONDS", -1)
        self.assertEqual(self.shelf("POST", {"action": "remove", "model": SPARE, "agreed": code})[0], 409)
        self.assertEqual(self.deletes(), [])

    def test_a_yes_that_was_used_removes_nothing_again(self):
        code = self.question("remove", SPARE)["agree"]
        self.assertEqual(self.shelf("POST", {"action": "remove", "model": SPARE, "agreed": code}), (200, {"done": True}))
        self.engine.sizes[SPARE] = 4 * GB
        status, answer = self.shelf("POST", {"action": "remove", "model": SPARE, "agreed": code})
        self.assertEqual((status, answer["error"].get("type")), (409, "needs_approval"))
        self.assertEqual(len(self.deletes()), 1)

    def test_a_yes_does_not_cover_other_contents_of_the_same_size(self):
        code = self.question("remove", SPARE)["agree"]
        self.engine.digests[SPARE] = "sha-another"
        status, answer = self.shelf("POST", {"action": "remove", "model": SPARE, "agreed": code})
        self.assertEqual((status, answer["error"].get("type"), self.deletes()), (409, "needs_approval", []))

    def test_a_model_held_by_the_pcs_card_is_in_use(self):
        self.write_config({**self.config(), "manual_rpc_models": [SPARE]})
        with unittest.mock.patch.object(models, "manual_rpc_in_use", return_value=True):
            self.assertIn(model_shelf.LOADED_NOW, self.refusal("remove", SPARE)[1])
        self.assertEqual(self.deletes(), [])

    def test_a_job_under_an_older_name_protects_the_model(self):
        self.write_config({**self.config(), "model": "older/name:14b"})
        self.engine.old_names["older/name:14b"] = SPARE
        self.assertIn("Main model", self.refusal("remove", SPARE)[1])
        self.assertEqual(self.deletes(), [])

    def test_nothing_is_removed_when_the_name_of_a_job_can_not_be_looked_up(self):
        code = self.question("remove", SPARE)["agree"]
        self.write_config({**self.config(), "model": "older/name:14b"})
        self.engine.old_names["older/name:14b"] = SPARE
        for raw in ((500, {}), (200, b"<html>"), (200, {"id": 7}), (401, {})):
            with self.subTest(raw=raw):
                self.engine.raw = {"/v1/models/older/name:14b": raw}
                self.assertEqual(self.refusal("remove", SPARE, agreed=code), (503, model_shelf.NOT_KNOWN_WHICH.format(name="older/name:14b", label="Main model")))
                self.assertEqual(self.shelf()[0], 200)
        self.assertEqual(self.deletes(), [])

    def test_a_job_whose_model_is_gone_or_online_stops_no_removal(self):
        self.write_config({**self.config(), "vision_model": "gone:7b", "audio_model": "remote/theirs:7b"})
        self.engine.sizes.pop(MEANING)
        self.assertNotIn(crisis_meaning.MEANING_MODEL, self.engine.sizes)
        self.assertEqual(self.agreed("remove", SPARE), (200, {"done": True}))
        self.assertEqual(self.engine.sent("GET", "/v1/models/remote/theirs:7b"), [])

    def test_an_answer_with_a_name_that_is_not_on_the_list_removes_nothing(self):
        code = self.question("remove", SPARE)["agree"]
        self.write_config({**self.config(), "model": "older/name:14b"})
        self.engine.raw = {"/v1/models/older/name:14b": (200, {"id": "somebody/else:14b"})}
        self.assertEqual(self.refusal("remove", SPARE, agreed=code), (503, model_shelf.NOT_KNOWN_WHICH.format(name="older/name:14b", label="Main model")))
        self.assertEqual(self.deletes(), [])

    def test_a_job_of_an_online_model_is_not_looked_up_on_the_engine(self):
        self.patch(model_shelf.online_models, "entry", lambda name: {"model": "big"} if name == "acme/big" else None)
        self.write_config({**self.config(), "audio_model": "acme/big"})
        self.engine.raw = {"/v1/models/acme/big": (500, {})}
        self.assertEqual(self.agreed("remove", SPARE), (200, {"done": True}))

    def test_a_setting_nobody_listed_here_protects_its_model_too(self):
        for more, told in (({"brand_new_pass": {"model": SPARE}}, "brand_new_pass.model"), ({"judge_model": SPARE}, "judge_model"),
                           ({"fresh": {"deep": {"night_models": [BIG, SPARE]}}}, "fresh.deep.night_models"), ({"reads_with": SPARE}, "reads_with"),
                           ({"shared_rooms": {"models": ["*"], "roles": {"code": ["older/name:7b"]}}}, "shared_rooms.roles.code")):
            with self.subTest(told):
                self.engine.old_names["older/name:7b"] = SPARE
                before = self.config()
                self.write_config({**before, **more})
                self.assertIn(told, self.refusal("remove", SPARE)[1])
                self.assertEqual(self.entry(SPARE)["in_use"], told if told != "shared_rooms.roles.code" else "")
                self.write_config(before)
        self.assertEqual(self.deletes(), [])

    def test_names_and_patterns_that_give_no_job_stop_no_removal(self):
        self.write_config({**self.config(), "unrestricted_models": ["*spare*", SPARE], "model_labels": {SPARE: SPARE}, "model_aliases": {SPARE: [SPARE]},
                           "model_strengths": {SPARE: SPARE}, "shared_rooms": {"models": ["*"]}})
        self.assertEqual(self.agreed("remove", SPARE), (200, {"done": True}))

    def test_a_pattern_is_not_looked_up_as_the_name_of_a_model(self):
        self.write_config({**self.config(), "shared_rooms": {"models": ["*"], "roles": {"code": ["spa*"]}}})
        self.engine.raw = {f"/v1/models/{name}": (500, {}) for name in ("*", "%2A", "spa*", "spa%2A")}
        self.assertEqual(self.agreed("remove", SPARE), (200, {"done": True}))

    def test_words_that_pick_tools_are_no_names_of_models(self):
        self.engine.sizes["phi:latest"] = GB
        self.write_config({**self.config(), "tool_groups": {"models": {"keywords": ["model", "phi"]}}})
        self.engine.raw = {"/v1/models/model": (500, {})}
        self.assertEqual(self.agreed("remove", "phi:latest"), (200, {"done": True}))

    def test_the_model_that_looks_at_the_desktop_is_protected(self):
        with unittest.mock.patch.dict(os.environ, {model_shelf.LOOKER_SETTING: SPARE}):
            self.assertIn(model_shelf.LOOKER_ROLE, self.refusal("remove", SPARE)[1])
        self.assertEqual(self.deletes(), [])
        usual = [(model_shelf.LOOKER_ROLE, model_shelf.USUAL_LOOKER)]
        with unittest.mock.patch.dict(os.environ):
            os.environ.pop(model_shelf.LOOKER_SETTING, None)
            for is_an_easy_install, named in ((False, usual), (True, [])):
                with unittest.mock.patch.object(model_shelf.setup_state, "is_done", return_value=is_an_easy_install):
                    self.assertEqual(model_shelf.names_of_the_looker(), named)
        server = (Path(model_shelf.__file__).parents[1] / "mcp" / "workspace_server.py").read_text(encoding="utf-8")
        self.assertIn(f'os.environ.get("{model_shelf.LOOKER_SETTING}", "{model_shelf.USUAL_LOOKER}")', server)

    def test_every_page_setting_that_picks_a_model_protects_it_or_is_named_in_the_question(self):
        picking = [setting for setting in catalogue.SETTINGS.values() if setting.kind in (catalogue.MODEL, catalogue.MODELS)]
        self.assertGreater(len(picking), 5)
        for setting in picking:
            group, _, name = setting.name.partition(".")
            value = [MAIN, SPARE] if setting.kind == catalogue.MODELS else SPARE
            before = self.config()
            self.write_config({**before, "arty_models": [], group: {**(before.get(group) or {}), name: value} if name else value})
            with self.subTest(setting.name):
                self.assertIn(setting.label, self.shelf("POST", {"action": "remove", "model": SPARE})[1]["error"]["message"])
            self.write_config(before)
        self.assertEqual(self.deletes(), [])

    def test_the_question_names_the_list_of_the_pcs_card(self):
        self.write_config({**self.config(), "manual_rpc_models": [SPARE]})
        self.assertIn('still named under "Models that also need your PC\'s graphics card"', self.question("remove", SPARE)["message"])

    def test_the_question_names_every_list_the_model_is_on(self):
        for path in model_shelf.LISTS:
            self.write_config({**self.config(), "arty_models": [MAIN], path: [MAIN, SPARE]})
            with self.subTest(path):
                self.assertIn(f'still named under "{model_shelf.role_label(path)}"', self.question("remove", SPARE)["message"])
            self.write_config({**self.config(), path: []})
        self.assertNotIn("still named", self.question("remove", SPARE)["message"])

    def test_a_list_that_gained_the_model_after_the_question_asks_again(self):
        code = self.question("remove", SPARE)["agree"]
        self.write_config({**self.config(), "solo_models": [SPARE]})
        status, answer = self.shelf("POST", {"action": "remove", "model": SPARE, "agreed": code})
        self.assertEqual((status, answer["error"].get("type"), self.deletes()), (409, "needs_approval", []))

    def test_a_model_in_use_is_never_removed(self):
        self.engine.loaded = [BIG]
        for name, use in ((MAIN, "Main model"), (MEANING, model_shelf.MEANING_ROLE), (BIG, model_shelf.LOADED_NOW)):
            status, message = self.refusal("remove", name)
            self.assertEqual(status, 409)
            self.assertIn(use, message)
        self.assertEqual(self.deletes(), [])

    def test_every_role_a_model_can_have_protects_it(self):
        for path in model_shelf.ROLES:
            group, _, name = path.partition(".")
            value = [SPARE] if path == "helper_models" else SPARE
            config = self.config()
            changed = {**(config.get(group) or {}), name: value} if name else value
            self.write_config({**config, group: changed})
            with self.subTest(path):
                self.assertIn(model_shelf.role_label(path), self.refusal("remove", SPARE)[1])
            self.write_config(config)

    def test_a_model_that_came_into_use_after_the_question_stays(self):
        code = self.question("remove", SPARE)["agree"]
        self.write_config({**self.config(), "model": SPARE})
        self.assertIn("Main model", self.refusal("remove", SPARE, agreed=code)[1])
        self.assertEqual(self.deletes(), [])

    def test_it_removes_nothing_when_the_use_is_not_known(self):
        for raw in ((500, {}), (200, []), (200, {"models": None}), (200, {"models": [SPARE]})):
            with self.subTest(raw=raw):
                self.engine.raw = {"/api/ps": raw}
                self.assertEqual(self.refusal("remove", SPARE), (503, model_shelf.NOT_KNOWN_WHETHER_LOADED))

    def test_a_refusal_of_the_engine_is_told_in_its_words(self):
        self.engine.raw = {"/api/delete": (405, {"error": shelf_engine.NOT_ITS_OWN})}
        status, answer = self.agreed("remove", SPARE)
        self.assertEqual((status, answer["error"]["message"]), (409, f'The engine says: "{shelf_engine.NOT_ITS_OWN}"'))

    def test_a_model_that_is_not_there_is_not_asked_about(self):
        self.assertEqual(self.refusal("remove", "gone:1b"), (404, model_shelf.NO_SUCH_MODEL))


class Downloading(ShelfCase):
    def test_it_asks_first_then_downloads_what_the_engine_offers(self):
        message = self.question("download", OFFERED)["message"]
        for told in (OFFERED, WHY, "100.0 GB is free", "It needs about 5.0 GB."):
            self.assertIn(told, message)
        self.assertEqual(self.pulls(), [])
        self.start_download()
        self.assertEqual(self.outcome(), {"name": OFFERED, "ok": True, "cancelled": False, "message": ""})
        self.assertEqual(self.pulls(), [{"model": SOURCE, "stream": True}])
        listing = self.listing()
        self.assertIn(OFFERED, [model["name"] for model in listing["models"]])
        self.assertEqual((listing["offers"][0]["why_not"], listing["offer_note"]),
                         (model_shelf.HERE_ALREADY, model_shelf.SUGGESTED_IS_HERE.format(name=OFFERED)))
        self.assertEqual(self.refusal("download", OFFERED), (409, model_shelf.HERE_ALREADY))
        self.assertFalse(engine_pulls.note_file().exists())

    def test_any_model_that_fits_can_be_picked(self):
        self.assertEqual(self.agreed("download", SECOND), (200, {"done": True}))
        self.assertEqual(self.outcome()["name"], SECOND)
        self.assertEqual(self.pulls(), [{"model": SECOND, "stream": True}])

    def test_what_is_left_out_here_or_without_a_size_is_not_downloaded(self):
        for name, refusal in ((TOO_BIG, (404, model_shelf.NOT_OFFERED)), (SPARE, (409, model_shelf.HERE_ALREADY)), (UNSIZED, (409, model_shelf.SIZE_NOT_KNOWN))):
            self.assertEqual(self.refusal("download", name), refusal)
        self.assertEqual(self.pulls(), [])

    def test_a_yes_does_not_cover_another_size(self):
        code = self.question("download", OFFERED)["agree"]
        self.engine.suggestion["suggested"]["size_mb"] += 1000
        self.assertEqual(self.shelf("POST", {"action": "download", "model": OFFERED, "agreed": code})[1]["error"]["type"], "needs_approval")
        self.assertEqual(self.pulls(), [])

    def test_no_other_name_or_address_can_be_sent(self):
        for name in (SOURCE, "hf.co/Someone/Else:Q4", "https://evil.example/x.gguf", "other:7b"):
            self.assertEqual(self.refusal("download", name), (404, model_shelf.NOT_OFFERED))
        code = self.question("download", OFFERED)["agree"]
        self.shelf("POST", {"action": "download", "model": OFFERED, "agreed": code, "source": "hf.co/Someone/Else:Q4", "pull": "other:7b"})
        self.outcome()
        self.assertEqual(self.pulls(), [{"model": SOURCE, "stream": True}])

    def test_a_yes_does_not_cover_another_source(self):
        code = self.question("download", OFFERED)["agree"]
        self.engine.suggestion["suggested"]["pull"] = "hf.co/Someone/Else:Q4"
        self.assertEqual(self.shelf("POST", {"action": "download", "model": OFFERED, "agreed": code})[1]["error"]["type"], "needs_approval")
        self.assertEqual(self.pulls(), [])

    def test_progress_is_shown_and_a_second_download_waits(self):
        self.engine.pauses = True
        self.start_download()
        self.assertTrue(self.engine.has_paused.wait(WAIT_SECONDS))
        ends = time.monotonic() + WAIT_SECONDS
        while not (shown := self.shelf(path="/download")[1])["downloading"]["total"] and time.monotonic() < ends:
            time.sleep(0.02)
        self.assertEqual(shown, {"downloading": {"name": OFFERED, "total": 5 * GB, "completed": GB}, "last_download": None})
        self.assertEqual(self.refusal("download", OFFERED), (409, engine_pulls.STILL_DOWNLOADING))
        self.engine.goes_on.set()
        self.assertTrue(self.outcome()["ok"])
        self.assertEqual(len(self.pulls()), 1)

    def test_two_yeses_at_the_same_time_start_one_download(self):
        self.engine.pauses = True
        pull = engine_pulls.Pull(extra_runtimes.the_engine(), SOURCE, None)
        first, second = (self.question("download", OFFERED)["agree"] for _ in range(2))
        self.shelf("POST", {"action": "download", "model": OFFERED, "agreed": first})
        with self.assertRaises(engine_pulls.Trouble):
            model_shelf.downloads.start(OFFERED, pull, list)
        self.assertEqual(self.refusal("download", OFFERED, agreed=second), (409, engine_pulls.STILL_DOWNLOADING))
        self.engine.goes_on.set()
        self.outcome()
        self.assertEqual(len(self.pulls()), 1)

    def test_a_download_somebody_else_started_is_respected(self):
        self.patch(models, "_pulls", {"other:7b"})
        self.assertEqual(self.refusal("download", OFFERED), (409, engine_pulls.STILL_DOWNLOADING))
        self.patch(models, "_pulls", set())
        self.engine.raw = {"/api/pull": (409, {"error": shelf_engine.BUSY})}
        self.start_download()
        self.assertIn(shelf_engine.BUSY, self.outcome()["message"])

    def test_cancelling_hangs_up_on_the_engine(self):
        self.engine.pauses = True
        self.start_download()
        self.assertTrue(self.engine.has_paused.wait(WAIT_SECONDS))
        self.assertEqual(self.refusal("cancel", SPARE), (409, engine_pulls.NOT_DOWNLOADING))
        self.write_config({**self.config(), "settings_in_apps": False})
        self.assertEqual(self.shelf("POST", {"action": "cancel", "model": OFFERED}), (200, {"done": True}))
        self.assertEqual(self.outcome(), {"name": OFFERED, "ok": False, "cancelled": True, "message": engine_pulls.CANCELLED})
        self.assertTrue(self.engine.client_left.wait(WAIT_SECONDS))
        self.assertEqual(self.refusal("cancel", OFFERED), (409, engine_pulls.NOT_DOWNLOADING))

    def test_a_download_cancelled_before_it_connects_never_starts(self):
        pull = engine_pulls.Pull(extra_runtimes.the_engine(), SOURCE, None)
        pull.cancel()
        self.assertEqual(pull.run(), engine_pulls.CANCELLED)
        self.assertEqual(self.pulls(), [])

    def test_a_broken_download_is_told_and_can_be_tried_again(self):
        for last, told in ((None, engine_pulls.BROKE_OFF), ({"error": "the checksum is wrong"}, "the checksum is wrong"),
                           (b"<html>", engine_pulls.ANOTHER_PROGRAM), (b"x" * (engine_pulls.MOST_LINE_BYTES + 5), engine_pulls.ANOTHER_PROGRAM)):
            with self.subTest(told=told):
                self.engine.last_line = last
                self.start_download()
                outcome = self.outcome()
                self.assertFalse(outcome["ok"])
                self.assertIn(told, outcome["message"])
        self.engine.last_line = {"status": "success"}
        self.start_download()
        self.assertTrue(self.outcome()["ok"])

    def test_an_engine_that_goes_quiet_is_given_up(self):
        self.patch(engine_pulls, "STALL_SECONDS", 0.3)
        self.engine.pauses = True
        self.start_download()
        self.assertEqual(self.outcome()["message"], engine_pulls.STALLED)

    def test_a_download_that_never_ends_is_given_up(self):
        self.patch(engine_pulls, "MOST_SECONDS", 0.5)
        self.engine.pauses = True
        self.start_download()
        self.assertEqual(self.outcome()["message"], engine_pulls.TOO_LONG)

    def test_a_restart_in_the_middle_is_told_until_the_model_is_there(self):
        self.engine.pauses = True
        self.start_download()
        self.assertTrue(self.engine.has_paused.wait(WAIT_SECONDS))
        self.assertTrue(engine_pulls.note_file().exists())
        running = model_shelf.downloads
        self.start_anew()
        self.assertEqual(self.listing()["last_download"], {"name": OFFERED, "ok": False, "cancelled": False, "message": engine_pulls.RESTARTED})
        self.engine.sizes[OFFERED] = 5 * GB
        self.assertIsNone(self.listing()["last_download"])
        running.cancel(OFFERED)

    def test_a_note_that_can_not_be_read_is_no_download(self):
        for text in ("", "[]", "{}", '{"name": 7}', "{"):
            engine_pulls.note_file().write_text(text)
            self.assertIsNone(self.listing()["last_download"])

    def test_a_full_brain_disk_starts_nothing(self):
        code = self.question("download", OFFERED)["agree"]
        self.patch(engine_pulls.private_files, "write_json", unittest.mock.Mock(side_effect=OSError(28, "full")))
        self.assertEqual(self.refusal("download", OFFERED, agreed=code), (503, engine_pulls.NOT_NOTED))
        self.assertEqual(self.pulls(), [])


class TooLittleRoom(ShelfCase):
    def test_a_full_disk_is_said_before_anything_starts(self):
        self.has_free(engine_pulls.LEFT_FREE_BYTES)
        status, message = self.refusal("download", OFFERED)
        self.assertEqual(status, 409)
        self.assertIn("not enough room", message)
        self.assertEqual(self.pulls(), [])

    def test_a_size_that_does_not_fit_is_said_before_anything_starts(self):
        code = self.question("download", OFFERED)["agree"]
        needed = self.listing()["offers"][0]["bytes"]
        self.has_free(needed + engine_pulls.LEFT_FREE_BYTES - 1)
        self.assertEqual(self.refusal("download", OFFERED, agreed=code)[0], 409)
        self.assertEqual(self.pulls(), [])
        self.has_free(needed + engine_pulls.LEFT_FREE_BYTES)
        self.engine.lines = []
        self.start_download()
        self.assertTrue(self.outcome()["ok"])

    def test_a_size_that_does_not_fit_ends_it_at_the_first_word_about_it(self):
        self.has_free(4 * GB)
        self.engine.suggestion["suggested"]["size_mb"] = 2000
        self.engine.lines = [{"status": "pulling 01", "total": 5 * GB, "completed": 0}]
        self.engine.pauses = True
        self.start_download()
        self.assertIn("needs 5.0 GB, 4.0 GB is free", self.outcome()["message"])
        self.assertTrue(self.engine.client_left.wait(WAIT_SECONDS))

    def test_what_is_there_already_is_not_counted_again(self):
        self.engine.last_line = None
        self.start_download()
        self.assertFalse(self.outcome()["ok"])
        self.engine.last_line = {"status": "success"}
        self.has_free(3 * GB)
        self.assertIn("Part of it may be there already", self.question("download", OFFERED)["message"])
        self.engine.lines = [{"status": "pulling 01", "total": 5 * GB, "completed": done * GB} for done in (3, 4, 5)]
        self.start_download()
        self.assertTrue(self.outcome()["ok"])

    def test_a_download_of_another_model_that_broke_off_leaves_the_check_as_it_is(self):
        self.engine.last_line = None
        self.start_download()
        self.assertFalse(self.outcome()["ok"])
        self.assertNotIn("Part of it may be there", self.question("download", SECOND)["message"])
        self.has_free(3 * GB)
        self.assertIn("not enough room", self.refusal("download", SECOND)[1])

    def test_the_parts_are_added_up(self):
        self.has_free(8 * GB)
        self.engine.lines = [{"status": f"pulling {part}", "total": size * GB, "completed": 0} for part, size in ((1, 5), (2, 4), (1, 5))]
        self.start_download()
        self.assertIn("needs 9.0 GB", self.outcome()["message"])

    def pull_with(self, free, *lines):
        self.engine.lines = lines
        return engine_pulls.Pull(extra_runtimes.the_engine(), SOURCE, free).run()

    def test_two_parts_of_the_same_size_both_count(self):
        parts = [{"status": f"pulling {part}", "digest": f"sha256:{part}", "total": 5 * GB, "completed": 0} for part in ("aa", "bb")]
        self.assertIn("needs 10.0 GB, 8.0 GB is free", self.pull_with(8 * GB, *parts))
        without_digest = [{name: value for name, value in part.items() if name != "digest"} for part in parts]
        self.assertIn("needs 10.0 GB", self.pull_with(8 * GB, *without_digest))
        self.assertEqual(self.pull_with(12 * GB, *parts), "")

    def test_a_part_is_known_by_its_digest_and_not_by_its_changing_words(self):
        part = {"digest": "sha256:aa", "total": 5 * GB, "completed": 0}
        self.assertEqual(self.pull_with(7 * GB, {**part, "status": "pulling"}, {**part, "status": "checking"}), "")
        self.assertIn("needs 10.0 GB", self.pull_with(7 * GB, {**part, "status": "pulling"}, {**part, "status": "pulling", "digest": "sha256:bb"}))

    def test_what_came_down_since_the_start_still_counts(self):
        first = [{"digest": "sha256:aa", "total": 5 * GB, "completed": done * GB} for done in (0, 4)]
        self.assertIn("needs 8.0 GB", self.pull_with(8 * GB, *first, {"digest": "sha256:bb", "total": 3 * GB, "completed": 0}))

    def test_a_total_beyond_belief_is_checked_like_any_other(self):
        for total in (10 ** 15, 10 ** 15 + 1, 10 ** 400):
            with self.subTest(digits=len(str(total))):
                self.assertIn("not enough room", self.pull_with(100 * GB, {"status": "pulling aa", "total": total, "completed": 0}))

    def test_a_total_that_grows_counts_once_and_is_looked_at_again(self):
        growing = [{"status": "pulling aa", "digest": "sha256:aa", "total": total * GB, "completed": 0} for total in (4, 5, 6, 7)]
        self.assertEqual(self.pull_with(20 * GB, *growing), "")
        self.assertIn("needs 6.0 GB", self.pull_with(6 * GB, *growing))

    def test_exactly_enough_room_is_enough(self):
        line = {"status": "pulling aa", "total": 5 * GB, "completed": 0}
        self.assertEqual(self.pull_with(5 * GB + engine_pulls.LEFT_FREE_BYTES, line), "")
        self.assertIn("not enough room", self.pull_with(5 * GB + engine_pulls.LEFT_FREE_BYTES - 1, line))
        self.assertEqual(self.pull_with(None, line), "")

    def test_without_a_view_of_the_disk_the_question_says_so(self):
        self.patch(engine_pulls, "MODELS_FOLDER", self.folder / "missing")
        self.assertIn("can't see how much room", self.question("download", OFFERED)["message"])


if __name__ == "__main__":
    unittest.main()
