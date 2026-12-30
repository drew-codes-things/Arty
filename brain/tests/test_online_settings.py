import json
import logging
import stat
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from online_fakes import CHAT, KEY, MESSAGES, MODEL, NAME, PROVIDER, OnlineCase, provider_settings  # noqa: E402
from test_review_brain import KEY as OWN_KEY, Server  # noqa: E402

import brain  # noqa: E402
import connections  # noqa: E402
import models  # noqa: E402
import online_models  # noqa: E402
import online_settings  # noqa: E402
import secret_scrub  # noqa: E402

ADDRESS = "https://api.example.com/v1"
OTHER_KEY = "another-made-up-key-88"
HOME = {"name": "home:14b", "billions": 14.0, "tools": True, "vision": False, "embedding": False, "thinking": True}
CONFIG = {"model": "home:14b", "persona": "", "system_prompt": "", "options": {}, "tool_groups": {}, "approval": {}}
ROUTE = "/v1/online-models"


class Rules(OnlineCase):
    def refused(self, **changes):
        with self.assertRaises(online_models.OnlineModelError) as refusal:
            online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT, **changes))
        return str(refusal.exception)

    def test_only_safe_addresses_are_saved(self):
        for address in ("http://api.example.com/v1", "ftp://api.example.com", "https://name:pass@api.example.com", "", None,
                        "https://api.example.com/v1?key=1", "https://api.example.com/#x", "https://", "https://a b.example",
                        "https://api.example.com:99999", "file:///etc/passwd", "https://api.example.com\\@evil.example"):
            with self.subTest(address=address):
                self.assertIn("address must be https", self.refused(address=address))
        for address in (ADDRESS, "http://127.0.0.1:9000", "http://192.168.7.7/v1", "http://localhost:1/v1"):
            with self.subTest(address=address):
                online_models.save_provider(PROVIDER, provider_settings(address, CHAT))
        self.assertFalse(self.settings_file.read_text().count(ADDRESS))

    def test_the_whole_call_address_is_trimmed_to_its_base(self):
        for style, path in online_models.STYLE_PATHS.items():
            online_models.save_provider(PROVIDER, provider_settings(f"{ADDRESS}{path}/", style))
            self.assertEqual(online_models.find(NAME).address, ADDRESS)

    def test_bad_settings_are_refused(self):
        bad = ({"style": "other"}, {"style": None}, {"key": "short"}, {"key": "has a space in it"}, {"key": ""}, {"models": []},
               {"models": [{"model": "a b"}]}, {"models": [{"model": "a"}, {"model": "a"}]}, {"monthly_cap": -1},
               {"monthly_cap": True}, {"monthly_cap": float("nan")}, {"input_price": "2"}, {"timeout_seconds": 0},
               {"headers": {"Authorization": "x"}}, {"headers": {"X-A": "a\r\nb"}}, {"name": ""}, {"surprise": 1},
               {"reply_limit_field": "tokens"})
        for changes in bad:
            with self.subTest(changes=changes):
                self.refused(**changes)
        self.assertFalse(self.settings_file.exists())

    def test_the_file_is_readable_only_by_its_owner(self):
        online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT))
        self.assertEqual(stat.S_IMODE(self.settings_file.stat().st_mode), 0o600)
        self.assertEqual([path.name for path in self.settings_file.parent.iterdir()], [self.settings_file.name])

    def test_a_kept_key_never_moves_to_another_address(self):
        online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT, headers={"X-Team": "made-up-team"}))
        again = provider_settings(f"{ADDRESS}/beta", CHAT)
        del again["key"]
        online_models.save_provider(PROVIDER, again)
        self.assertEqual((online_models.find(NAME).key, online_models.find(NAME).headers), (KEY, {"X-Team": "made-up-team"}))
        with self.assertRaises(online_models.OnlineModelError):
            online_models.save_provider(PROVIDER, {**again, "address": "https://other.example.com/v1"})
        self.assertEqual(online_models.find(NAME).address, f"{ADDRESS}/beta")

    def test_the_key_stays_out_of_logs_and_representations(self):
        online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT, key=OTHER_KEY))
        self.assertNotIn(OTHER_KEY, repr(online_models.find(NAME)))
        secret_scrub.forget_all()
        online_models.choices()
        self.assertNotIn(OTHER_KEY, secret_scrub.scrubbed(f"sent {OTHER_KEY}"))

    def test_an_unreadable_file_turns_online_models_off_and_is_never_overwritten(self):
        self.settings_file.parent.mkdir(parents=True)
        self.settings_file.write_text("{broken")
        with self.assertLogs("brain.online_models", logging.WARNING):
            self.assertEqual(online_models.choices(), [])
        with self.assertRaises(online_models.UnreadableSettings):
            online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT))
        self.assertEqual(self.settings_file.read_text(), "{broken")

    def test_removing_a_model_clears_the_choices_that_used_it(self):
        online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT))
        online_models.save_choices({"auto_model": NAME, "takeover_model": NAME})
        self.assertEqual(online_models.auto_choice().name, NAME)
        online_models.delete_provider(PROVIDER)
        self.assertIsNone(online_models.auto_choice())
        self.assertIsNone(online_models.takeover_choice())
        with self.assertRaises(online_models.OnlineModelError):
            online_models.save_choices({"auto_model": NAME})


class Routes(OnlineCase, Server):
    def setUp(self):
        OnlineCase.setUp(self)
        Server.setUp(self)
        for patch in (unittest.mock.patch.object(connections, "load_config", return_value=dict(CONFIG)),
                      unittest.mock.patch.object(brain, "local_addon", None),
                      unittest.mock.patch.object(models, "engine_models", return_value=[HOME]),
                      unittest.mock.patch.object(models, "arty_models", return_value=["home:14b"]),
                      unittest.mock.patch.object(models, "solo_models", return_value=[]),
                      unittest.mock.patch.object(models, "toolless_allowed", return_value=False),
                      unittest.mock.patch.object(models, "model_labels", return_value={})):
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self, method, path=ROUTE, body=None, **options):
        status, answer = self.request(method, path, body, **options)
        self.assertNotIn(KEY.encode(), answer)
        return status, json.loads(answer)

    def ask_agreed(self, method, path=ROUTE, body=None):
        status, answer = self.ask(method, path, body)
        self.assertEqual((status, answer.get("type")), (409, "needs_yes"), answer)
        agreed = {**(body or {}), "agreed": [ask["sentence"] for ask in answer["asks"]]}
        self.assertEqual(self.ask(method, path, agreed)[1].get("type"), "needs_key")
        self.assertEqual(self.ask(method, path, {**agreed, "owner_key": "not-the-key"})[1].get("type"), "needs_key")
        return self.ask(method, path, {**agreed, "owner_key": OWN_KEY})

    def test_a_provider_is_added_listed_and_removed_and_its_key_never_comes_back(self):
        self.assertEqual(self.ask("GET")[1]["providers"], [])
        status, listed = self.ask("PUT", f"{ROUTE}/{PROVIDER}", provider_settings(
            ADDRESS, MESSAGES, monthly_cap=10, headers={"X-Team": "made-up-team"}))
        self.assertEqual(status, 200)
        provider = listed["providers"][0]
        self.assertEqual((provider["id"], provider["has_key"], provider["header_names"], provider["style"]),
                         (PROVIDER, True, ["X-Team"], MESSAGES))
        self.assertEqual((provider["models"][0]["id"], provider["spent_this_month"]), (NAME, 0.0))
        self.assertIn(MODEL, provider["warnings"][0])
        self.assertNotIn("made-up-team", json.dumps(listed))
        self.assertEqual(self.ask_agreed("PUT", body={"auto_model": NAME, "takeover_model": None})[1]["auto_model"], NAME)
        self.assertEqual(self.ask_agreed("DELETE", f"{ROUTE}/{PROVIDER}")[1]["providers"], [])
        self.assertEqual(self.ask("DELETE", f"{ROUTE}/{PROVIDER}")[0], 404)

    def test_a_risky_change_asks_like_the_settings_and_saves_nothing_before_the_yes(self):
        start = provider_settings(ADDRESS, CHAT, headers={"X-Team": "made-up-team"}, monthly_cap=5, input_price=2, output_price=2)
        self.assertEqual(self.ask("PUT", f"{ROUTE}/{PROVIDER}", start)[0], 200)
        moved = {**start, "address": "https://other.example.com/v1"}
        for changed, told in (({**start, "key": OTHER_KEY}, "another key"), ({**start, "headers": {"X-Team": "other"}}, "other extra headers"),
                              (moved, "https://other.example.com/v1"), ({**start, "monthly_cap": None}, "spend more")):
            with self.subTest(told):
                kept = self.settings_file.read_text()
                status, answer = self.ask("PUT", f"{ROUTE}/{PROVIDER}", changed)
                self.assertEqual((status, answer.get("type")), (409, "needs_yes"), answer)
                self.assertIn(told, answer["asks"][0]["sentence"])
                self.assertNotIn(OTHER_KEY, json.dumps(answer))
                self.assertEqual(self.settings_file.read_text(), kept)
                self.assertEqual(self.ask_agreed("PUT", f"{ROUTE}/{PROVIDER}", changed)[0], 200)
                self.assertNotIn("owner_key", self.settings_file.read_text())
                online_models.save_provider(PROVIDER, start)

    def test_a_harmless_change_does_not_ask(self):
        start = provider_settings(ADDRESS, CHAT, monthly_cap=5)
        for changed in (start, {**start, "name": "Renamed"}, {**start, "monthly_cap": 4}):
            self.assertEqual(self.ask("PUT", f"{ROUTE}/{PROVIDER}", changed)[0], 200)
        self.assertEqual(self.ask("PUT", body={"auto_model": None})[0], 200)

    def test_bad_requests_say_why_without_the_key(self):
        status, answer = self.ask("PUT", f"{ROUTE}/{PROVIDER}", provider_settings("http://api.example.com", CHAT))
        self.assertEqual(status, 400)
        self.assertIn("https", answer["error"]["message"])
        self.assertEqual(self.ask("PUT", f"{ROUTE}/Bad_Id", provider_settings(ADDRESS, CHAT))[0], 400)
        self.assertEqual(self.ask("PUT", body={"auto_model": "remote/online/none/x"})[0], 400)
        self.assertEqual(self.ask("GET", f"{ROUTE}/{PROVIDER}")[0], 404)
        self.assertEqual(self.ask("DELETE", f"{ROUTE}/{PROVIDER}", ["not an object"])[0], 400)

    def test_only_the_main_key_may_look_or_change(self):
        with unittest.mock.patch.object(brain, "is_device_key", return_value=True):
            for method in ("GET", "PUT", "DELETE"):
                with self.subTest(method=method):
                    status, answer = self.ask(method, f"{ROUTE}/{PROVIDER}", {} if method == "PUT" else None,
                                              headers={"Authorization": "Bearer arty_dev_made_up"})
                    self.assertEqual((status, answer["error"]["message"]), (403, online_settings.NEEDS_MAIN_KEY))
        self.assertEqual(self.ask("GET", authorised=False)[0], 401)

    def test_the_picker_shows_online_models_beside_the_other_remote_ones(self):
        plain = self.ask("GET", "/v1/models?remote=1")[1]["data"]
        online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT))
        listed = self.ask("GET", "/v1/models?remote=1")[1]["data"]
        self.assertEqual(listed[:-1], plain)
        self.assertEqual((listed[-1]["id"], listed[-1]["label"]), (f"arty/{NAME}", "Acme Big"))
        self.assertEqual(self.ask("GET", "/v1/models")[1]["data"], plain)

    def test_the_auto_entry_names_the_online_model_only_when_chosen(self):
        online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT))
        self.assertNotIn("Acme", self.ask("GET", "/v1/models")[1]["auto"]["description"])
        online_models.save_choices({"auto_model": NAME})
        self.assertIn("hard questions on Acme Big", self.ask("GET", "/v1/models")[1]["auto"]["description"])


if __name__ == "__main__":
    unittest.main()
