import json
import socket
import sys
import threading
import time
import unittest
import unittest.mock
import urllib.error
from datetime import timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from online_fakes import CHAT, FakeProvider, KEY as SERVICE_KEY, MODEL, NAME, PROVIDER, Script, provider_settings  # noqa: E402
from settings_fakes import EMBEDDER, FREE, INSTALLED, MAIN, SEER, SMALL, SettingsCase, model  # noqa: E402

import connection_test  # noqa: E402
import models  # noqa: E402
import online_budget  # noqa: E402
import online_models  # noqa: E402
import secret_scrub  # noqa: E402
import settings_book  # noqa: E402

ADDRESS = "https://api.example.com/v1"
SECRET = "made-up-secret-value-771"
OTHER_KEY = "another-made-up-key-88"


class Models(SettingsCase):
    def problem(self, name, value):
        status, answer = self.save("models", {name: value})
        self.assertEqual(status, 400, (name, value, answer))
        return answer["problems"][name]

    def test_a_model_is_added_with_its_name_size_and_numbers_and_taken_out_again(self):
        values = {"arty_models": [MAIN, SEER, FREE], "model_labels": {MAIN: "Home", SEER: "Looker"},
                  "model_windows.num_ctx": {MAIN: 8192, SEER: 16384},
                  "agent_options.models": {SEER: {"temperature": 0.3, "without_thinking": {"top_k": 20}}}}
        status, answer = self.save_agreed("models", values)
        self.assertEqual(status, 200, answer)
        config = self.config()
        self.assertEqual((config["arty_models"], config["model_labels"][SEER], config["model_windows"]["num_ctx"][SEER]),
                         ([MAIN, SEER, FREE], "Looker", 16384))
        self.assertEqual(config["agent_options"]["models"][SEER], values["agent_options.models"][SEER])
        self.assertEqual(self.save("models", {"arty_models": [MAIN, SEER]})[0], 200)
        self.assertEqual(self.config()["arty_models"], [MAIN, SEER])

    def test_the_reason_stands_beside_the_model_it_is_about(self):
        status, answer = self.save("models", {"model_windows.num_ctx": {MAIN: 50000, SEER: 100}, "model_labels": {MAIN: ""},
                                              "agent_options.models": {SEER: {"temperature": 9}, MAIN: {"speed": 1}}})
        self.assertEqual((status, sorted(answer["problems"])), (400, [
            f"agent_options.models/{MAIN}", f"agent_options.models/{SEER}", f"model_labels/{MAIN}",
            f"model_windows.num_ctx/{MAIN}", f"model_windows.num_ctx/{SEER}"]))
        self.assertIn("40960", answer["problems"][f"model_windows.num_ctx/{MAIN}"].replace(",", ""))

    def test_a_main_model_that_would_lock_the_owner_out_is_refused(self):
        for wanted in ("missing:1b", EMBEDDER, SMALL, "", "remote/other/big", None, FREE):
            self.assertTrue(self.problem("model", wanted))
        self.assertIn("can't use tools", self.problem("model", SMALL))
        self.assertIn("can't chat", self.problem("model", EMBEDDER))
        self.assertTrue(self.problem("arty_models", [SEER]))
        self.assertTrue(self.problem("helper_models", [MAIN]))
        self.assertEqual(self.config()["model"], MAIN)

    def test_a_model_still_in_use_is_not_taken_out(self):
        self.assertTrue(self.problem("arty_models", [MAIN]))
        self.assertEqual(self.save("models", {"arty_models": [MAIN], "vision_model": ""})[0], 200)

    def test_a_new_main_model_is_told_to_those_who_wait_for_it(self):
        told = []
        self.patch(models, "pick_listeners", [told.append])
        self.assertEqual(self.save("models", {"model": SEER})[0], 200)
        self.assertEqual(told, [SEER])

    def test_a_main_model_without_safety_rules_asks(self):
        _, plan = self.ask("POST", "/models/check", {"values": {"arty_models": [MAIN, SEER, FREE], "model": FREE}})
        self.assertIn("model", [ask["setting"] for ask in plan["asks"]])
        for values in ({"arty_models": []}, {"coding_model": FREE}):
            _, plan = self.ask("POST", "/models/check", {"values": values})
            self.assertEqual([ask["setting"] for ask in plan["asks"]], list(values))

    def test_a_model_for_pictures_without_safety_rules_asks(self):
        seeing = model("eyes-abl:9b", vision=True)
        self.patch(models, "engine_models", lambda refresh=False: [*INSTALLED, seeing])
        self.save_agreed("models", {"arty_models": []})
        self.assertEqual(self.save("models", {"vision_model": seeing["name"]})[1].get("type"), "needs_yes")

    def test_an_online_model_is_never_the_main_model(self):
        online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT))
        self.save("models", {"arty_models": []})
        for name in ("model", "coding_model"):
            self.assertIn("someone else's server", self.problem(name, NAME))

    def test_an_undo_leaves_later_numbers_of_the_same_model(self):
        self.save("models", {"agent_options.models": {MAIN: {"temperature": 1, "top_p": 0.5}}})
        self.save("models", {"agent_options.models": {MAIN: {"temperature": 0.5, "top_p": 0.5}}})
        version = self.versions()[0]["id"]
        self.save("models", {"agent_options.models": {MAIN: {"temperature": 0.5, "top_k": 9}}})
        self.assertEqual(self.undo(version)[0], 200)
        self.assertEqual(self.config()["agent_options"]["models"], {MAIN: {"temperature": 1, "top_k": 9}})

    def test_a_silent_engine_refuses_new_names_but_not_other_changes(self):
        def silent(refresh=False):
            raise urllib.error.URLError("down")
        self.patch(models, "engine_models", silent)
        self.assertFalse(self.view("models")["engine_answers"])
        self.assertTrue(self.problem("solo_models", [SEER]))
        self.assertEqual(self.save("models", {"vram_budget_mb": 9000})[0], 200)

    def test_a_model_for_pictures_has_to_see(self):
        self.assertTrue(self.problem("vision_model", MAIN))

    def test_an_undo_leaves_later_names(self):
        self.save("models", {"model_labels": {MAIN: "One"}})
        named = self.versions()[0]["id"]
        self.save("models", {"model_labels": {MAIN: "One", SEER: "Two"}})
        self.assertEqual(self.undo(named)[0], 200)
        self.assertEqual(self.config()["model_labels"], {MAIN: "Home", SEER: "Two"})

    def test_the_chat_command_writes_the_file_the_same_way(self):
        models._write_main_model(SEER)
        self.assertEqual(self.config()["model"], SEER)
        self.assertEqual([path.name for path in self.folder.iterdir() if path.name.startswith((".", "brain.json."))], [])


class Connections(SettingsCase):
    def add(self, address=ADDRESS, **changes):
        settings = provider_settings(address, CHAT, **changes)
        return self.save("connections", {"providers": {**self.value("providers", "connections"), PROVIDER: settings}})

    def replace(self, **changes):
        return self.save_agreed("connections", {"providers": {PROVIDER: provider_settings(ADDRESS, CHAT, **changes)}})

    def shown(self):
        return self.value("providers", "connections")[PROVIDER]

    def fake(self, *scripts):
        fake = FakeProvider(CHAT)
        self.addCleanup(fake.close)
        fake.scripts = list(scripts)
        return fake

    def test_a_connection_is_added_changed_and_removed_and_its_key_never_comes_back(self):
        status, view = self.add(headers={"X-Team": SECRET})
        self.assertEqual(status, 200, view)
        self.assertEqual((self.shown()["has_key"], self.shown()["header_names"]), (True, ["X-Team"]))
        kept = (self.folder / "state" / "versions.json").read_text()
        for told in (json.dumps(view), json.dumps(self.view("connections")), json.dumps(self.versions()), kept):
            self.assertNotIn(SERVICE_KEY, told)
            self.assertNotIn(SECRET, told)
        self.assertEqual(self.save("connections", {"providers": {PROVIDER: {**self.shown(), "name": "Renamed"}}})[0], 200)
        self.assertEqual((online_models.find(NAME).key, online_models.find(NAME).headers), (SERVICE_KEY, {"X-Team": SECRET}))
        self.assertEqual(self.save("connections", {"providers": {}})[1].get("type"), "needs_yes")
        self.assertEqual(self.save_agreed("connections", {"providers": {}})[0], 200)
        self.assertEqual(online_models.choices(), [])

    def test_a_saved_key_never_goes_to_another_address(self):
        self.add()
        fake = self.fake()
        moved = {**self.shown(), "address": fake.address}
        status, answer = self.save("connections", {"providers": {PROVIDER: moved}})
        self.assertEqual((status, list(answer.get("problems", {}))), (400, [f"providers/{PROVIDER}"]), answer)
        status, answer = self.try_connection({"id": PROVIDER, "provider": moved})
        self.assertFalse(answer.get("works"))
        self.assertEqual(fake.seen, [])

    def test_a_connection_is_tested_before_it_is_saved(self):
        fake = self.fake(Script("OK"), Script(status=401, body=b"no " + SERVICE_KEY.encode()))
        draft = {"id": PROVIDER, "provider": provider_settings(fake.address, CHAT)}
        status, worked = self.try_connection(draft)
        self.assertEqual((status, worked.get("works"), worked.get("model")), (200, True, MODEL), worked)
        self.assertEqual(fake.seen[0]["headers"]["Authorization"], f"Bearer {SERVICE_KEY}")
        with self.assertLogs("brain", "WARNING") as logged:
            status, refused = self.try_connection(draft)
        self.assertEqual((status, refused["works"]), (200, False))
        self.assertNotIn(SERVICE_KEY, "".join(logged.output))
        self.assertIn(secret_scrub.MASK, "".join(logged.output))
        self.assertNotIn(SERVICE_KEY, json.dumps(refused))
        self.assertEqual((len(fake.seen), self.value("providers", "connections")), (2, {}))
        self.assertEqual(self.ask("POST", "/connections/test", {**draft, "model": "none"})[0], 400)
        self.assertEqual(self.ask("POST", "/connections/test", {"id": PROVIDER, "provider": {"address": "ftp://x"}})[0], 400)

    def draft(self, address, **changes):
        return {"id": PROVIDER, "provider": provider_settings(address, CHAT, **changes)}

    def test_a_test_of_a_private_address_says_so_and_asks(self):
        fake = self.fake()
        status, answer = self.ask("POST", "/connections/test", self.draft(fake.address))
        self.assertEqual((status, answer["type"], fake.seen), (409, "needs_yes", []))
        self.assertIn("127.0.0.1 is inside your own network", answer["asks"][0]["sentence"])
        elsewhere = {**self.draft("http://127.0.0.2:9/v1"), "agreed": [answer["asks"][0]["sentence"]]}
        self.assertEqual(self.ask("POST", "/connections/test", elsewhere)[0], 409)
        self.assertTrue(self.try_connection(self.draft(fake.address))[1]["works"])

    def test_a_name_that_leads_into_the_home_network_is_private_too(self):
        for address, is_private in (("192.168.7.5", True), ("100.64.0.1", True), ("fe80::1%2", True), ("::ffff:10.0.0.1", True), ("8.8.8.8", False)):
            found = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))]
            with self.subTest(address), unittest.mock.patch.object(connection_test.socket, "getaddrinfo", return_value=found):
                self.assertEqual(bool(connection_test.question_about("https://box.example.com/v1")), is_private)

    def test_only_a_few_tests_a_minute_are_sent(self):
        fake = self.fake()
        draft = self.draft(fake.address)
        answers = [self.try_connection(draft) for _ in range(connection_test.MOST_TESTS_A_MINUTE + 1)]
        self.assertEqual([status for status, _ in answers], [200] * connection_test.MOST_TESTS_A_MINUTE + [429])
        self.assertEqual(answers[-1][1]["error"]["message"], connection_test.TOO_MANY)
        self.assertEqual(len(fake.seen), connection_test.MOST_TESTS_A_MINUTE)
        self.patch(connection_test, "MINUTE", 0)
        self.assertEqual(self.try_connection(draft)[0], 200)

    def test_no_question_about_a_private_address_when_no_test_would_be_sent(self):
        draft = self.draft(self.fake().address)
        for _ in range(connection_test.MOST_TESTS_A_MINUTE):
            self.assertEqual(self.ask("POST", "/connections/test", draft)[0], 409)
            connection_test.count_a_test()
        with unittest.mock.patch.object(connection_test, "addresses_of") as looked_up:
            status, answer = self.ask("POST", "/connections/test", draft)
        self.assertEqual((status, answer["error"]["message"]), (429, connection_test.TOO_MANY))
        looked_up.assert_not_called()

    def timed(self, address):
        self.patch(connection_test, "TEST_SECONDS", 0.5)
        started = time.monotonic()
        with self.assertLogs("brain", "WARNING"):
            status, answer = self.try_connection(self.draft(address, timeout_seconds=6))
        self.assertEqual((status, answer["works"]), (200, False))
        self.assertIn("took too long", answer["message"])
        self.assertLess(time.monotonic() - started, 4)

    def test_a_service_that_never_says_hello_ends_the_test_in_time(self):
        silent = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(silent.close)
        self.timed(f"https://127.0.0.1:{silent.getsockname()[1]}/v1")

    def test_a_service_that_answers_drop_by_drop_ends_the_test_in_time(self):
        service, is_over = socket.create_server(("127.0.0.1", 0)), threading.Event()
        self.addCleanup(service.close)
        self.addCleanup(is_over.set)

        def drip():
            line, _ = service.accept()
            with line:
                line.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n")
                while not is_over.wait(0.1):
                    try:
                        line.sendall(b" ")
                    except OSError:
                        return

        threading.Thread(target=drip, daemon=True).start()
        self.timed(f"http://127.0.0.1:{service.getsockname()[1]}/v1")

    def test_a_test_counts_for_the_monthly_limit_and_stops_at_it(self):
        fake = self.fake()
        zone = timezone.utc
        for cap, works in ((0.000001, False), (5, True)):
            _, answer = self.try_connection(self.draft(fake.address, monthly_cap=cap, input_price=1, output_price=1))
            self.assertEqual((answer["works"], len(fake.seen)), (works, int(works)), answer)
            self.assertEqual(online_budget.spent_this_month(PROVIDER, zone) > 0, works)
        spent = online_budget.spent_this_month(PROVIDER, zone)
        self.assertLess(spent, 0.0005)

    def test_only_so_many_connections_are_kept(self):
        def connections_named(count):
            return {"providers": {f"acme-{number}": provider_settings(ADDRESS, CHAT) for number in range(count)}}
        most = online_models.MOST_PROVIDERS
        self.assertIn(f"at most {most}", self.save("connections", connections_named(most + 1))[1]["problems"]["providers"])
        self.assertEqual(self.save("connections", connections_named(most))[0], 200)

    def test_saved_headers_never_go_to_another_address_nor_get_lost_unsaid(self):
        self.add(headers={"X-Team": SECRET})
        moved = {**self.shown(), "address": "https://other.example.com/v1", "key": OTHER_KEY}
        status, answer = self.save("connections", {"providers": {PROVIDER: moved}})
        self.assertEqual(status, 400, answer)
        self.assertIn("extra headers", answer["problems"][f"providers/{PROVIDER}"])
        self.assertEqual(self.save_agreed("connections", {"providers": {PROVIDER: {**moved, "headers": {}}}})[0], 200)
        self.assertEqual((online_models.find(NAME).key, online_models.find(NAME).headers), (OTHER_KEY, {}))

    def test_moving_the_connection_hard_questions_go_to_asks(self):
        self.add()
        self.save_agreed("connections", {"auto_model": NAME})
        moved = {**self.shown(), "address": "https://other.example.com/v1", "key": OTHER_KEY}
        status, answer = self.save("connections", {"providers": {PROVIDER: moved}})
        self.assertEqual((status, answer.get("type")), (409, "needs_yes"))
        self.assertIn("https://other.example.com/v1", answer["asks"][0]["sentence"])
        self.assertEqual(online_models.auto_choice().address, ADDRESS)

    def test_a_connection_changed_between_the_check_and_the_write_is_noticed(self):
        self.add()
        change = online_models.change_saved

        def after_another(changed):
            online_models.save_provider(PROVIDER, provider_settings(ADDRESS, CHAT, key=OTHER_KEY))
            return change(changed)

        self.patch(online_models, "change_saved", after_another)
        status, answer = self.save("connections", {"providers": {PROVIDER: {**self.shown(), "name": "Renamed"}}})
        self.assertEqual((status, answer.get("type")), (409, "changed_elsewhere"))
        self.assertEqual(online_models.find(NAME).key, OTHER_KEY)
        self.assertEqual(self.shown()["name"], "Acme")

    def test_a_saved_key_and_header_are_masked_wherever_they_turn_up(self):
        key, header = "fresh-made-up-key-5501", "fresh-made-up-header-5502"
        self.add(key=key, headers={"X-Team": header})
        self.assertEqual(secret_scrub.scrubbed(f"{key} {header}"), f"{secret_scrub.MASK} {secret_scrub.MASK}")

    def test_an_undo_leaves_later_changes_of_the_same_connection(self):
        self.add()
        first, second, third = ({"model": name, "label": None} for name in (MODEL, "second", "third"))
        self.save("connections", {"providers": {PROVIDER: {**self.shown(), "name": "Renamed", "models": [first, second]}}})
        version = self.versions()[0]["id"]
        self.save("connections", {"providers": {PROVIDER: {**self.shown(), "timeout_seconds": 9, "models": [first, second, third]}}})
        self.assertEqual(self.undo(version)[0], 200)
        shown = self.shown()
        self.assertEqual((shown["name"], shown["timeout_seconds"], [kept["model"] for kept in shown["models"]]), ("Acme", 9, [MODEL, "third"]))
        self.assertEqual(online_models.find(NAME).key, SERVICE_KEY)

    def test_an_undo_of_a_removal_leaves_a_connection_that_was_added_again(self):
        self.add()
        self.save_agreed("connections", {"providers": {}})
        version = self.versions()[0]["id"]
        self.add(name="Newer")
        self.assertEqual(self.undo(version, keys={PROVIDER: OTHER_KEY})[0], 400)
        self.assertEqual((self.shown()["name"], online_models.find(NAME).key), ("Newer", SERVICE_KEY))

    def test_a_replaced_key_is_not_put_back(self):
        self.add()
        self.replace(key=OTHER_KEY)
        status, answer = self.undo(self.versions()[0]["id"])
        self.assertEqual((status, answer.get("problems")), (400, {"providers": settings_book.NEW_KEY_STAYS}))
        self.replace(key=SERVICE_KEY, name="Renamed")
        self.assertEqual(self.undo(self.versions()[0]["id"])[0], 200)
        self.assertEqual((self.shown()["name"], online_models.find(NAME).key), ("Acme", SERVICE_KEY))

    def test_sending_questions_by_itself_and_a_higher_limit_ask(self):
        self.add(monthly_cap=5, input_price=1, output_price=1)
        for values in ({"auto_model": NAME}, {"takeover_model": NAME}, {"providers": {PROVIDER: {**self.shown(), "monthly_cap": None}}}):
            with self.subTest(list(values)):
                self.assertEqual(self.save("connections", values)[1].get("type"), "needs_yes")
                self.assertEqual(self.save_agreed("connections", values)[0], 200)
        self.assertEqual(self.save("connections", {"auto_model": "remote/online/none/x"})[0], 400)

    def test_a_change_of_only_the_key_is_noticed_by_another_device(self):
        self.add()
        opened = self.view("connections")["revision"]
        self.assertEqual(self.replace(key=OTHER_KEY)[0], 200)
        self.assertNotEqual(self.view("connections")["revision"], opened)
        self.assertEqual(online_models.find(NAME).key, OTHER_KEY)

    def test_a_removed_connection_comes_back_once_its_key_is_typed(self):
        self.add()
        self.save_agreed("connections", {"providers": {}})
        version = self.versions()[0]["id"]
        self.assertIn("key", self.undo(version)[1]["problems"][f"providers/{PROVIDER}"])
        self.assertEqual(self.undo(version, keys={PROVIDER: SERVICE_KEY})[0], 200)
        self.assertEqual(online_models.find(NAME).key, SERVICE_KEY)

    def test_a_connection_that_comes_back_says_its_extra_headers_have_to_be_typed_again(self):
        self.add(headers={"X-Team": SECRET})
        asked = self.save("connections", {"providers": {}})[1]["asks"][0]["sentence"]
        self.assertIn("extra headers", asked)
        self.save_agreed("connections", {"providers": {}})
        status, view = self.undo(self.versions()[0]["id"], keys={PROVIDER: SERVICE_KEY})
        self.assertEqual(status, 200, view)
        self.assertIn("X-Team", view["warning"])
        self.assertIn("Acme", view["warning"])
        self.assertEqual(self.shown()["header_names"], [])
        self.assertNotIn(SECRET, (self.folder / "state" / "versions.json").read_text())

    def test_a_connection_without_extra_headers_comes_back_without_a_warning(self):
        self.add()
        self.assertNotIn("headers", self.save("connections", {"providers": {}})[1]["asks"][0]["sentence"])
        self.save_agreed("connections", {"providers": {}})
        self.assertEqual(self.undo(self.versions()[0]["id"], keys={PROVIDER: SERVICE_KEY})[1]["warning"], "")

    def test_undoing_only_the_removal_of_extra_headers_says_why_it_cannot(self):
        self.add(headers={"X-Team": SECRET})
        self.replace(headers={})
        status, answer = self.undo_at_once()
        self.assertEqual(status, 400, answer)
        self.assertIn("X-Team", answer["problems"]["version"])

    def undo_at_once(self):
        version = self.versions()[0]["id"]
        return self.ask("POST", f"/versions/{version}/undo", {"revision": self.view("connections")["revision"], "via": "iphone"})


if __name__ == "__main__":
    unittest.main()
