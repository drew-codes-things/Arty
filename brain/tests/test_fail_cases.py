import json
import os
import stat
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_brain import KEY, Server  # noqa: E402

import brain  # noqa: E402
import case_scrub  # noqa: E402
import connections  # noqa: E402
import fail_cases  # noqa: E402
import ratings  # noqa: E402
import store  # noqa: E402
import turn_records  # noqa: E402

API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"
OWNER = "Morgan Pryce"
HOME_TOWN = "Little Hamlet"
CONFIG = {"user_name": OWNER, "weather": {"place": HOME_TOWN, "latitude": 1.0, "longitude": 1.0}, "model": "bonsai"}
EMAIL = "morgan.pryce@example.org"
PHONE = "+44 7700 900123"
KEY_TEXT = "sk-abcdefghijklmnopqrstuvwxyz0123456789"
ADDRESS = "12 Acacia Avenue"
POSTCODE = "CF10 1AA"
LAN_ADDRESS = "192.168.7.20"
FILE_ON_DISK = "/home/morgan/notes/shopping.txt"
PERSONAL = (OWNER, "Morgan", "Pryce", HOME_TOWN, EMAIL, PHONE, KEY_TEXT, ADDRESS, POSTCODE, LAN_ADDRESS, "/home/morgan")
FIRST_MODEL, SECOND_MODEL = "bonsai", "qwen-small"


def tool_call(name, arguments):
    return {"function": {"name": name, "arguments": arguments}}


def said(text="", *calls):
    return {"role": "assistant", "content": text, "tool_calls": list(calls)}


class ScriptedModels:
    def __init__(self, scripts):
        self.scripts = {model: list(steps) for model, steps in scripts.items()}
        self.seen = []
        self.active = 0
        self.most_active = 0
        self.lock = threading.Lock()

    def __call__(self, model, messages, tools):
        with self.lock:
            self.active += 1
            self.most_active = max(self.most_active, self.active)
        try:
            self.seen.append((model, [dict(message) for message in messages], tools))
            return self.scripts[model].pop(0)
        finally:
            with self.lock:
                self.active -= 1


def failed_task_history():
    request = (f"Background task #1: shopping\n\nI'm {OWNER}. Add eggs to {FILE_ON_DISK} and email {EMAIL} "
               f"or ring {PHONE}; I live at {ADDRESS}, {POSTCODE}, the box is {LAN_ADDRESS}, key {KEY_TEXT}.")
    return {"messages": [
        {"role": "user", "content": request},
        said("", tool_call("read_file", {"path": FILE_ON_DISK})),
        {"role": "tool", "tool_name": "read_file", "content": f"milk\nbread\nfor {OWNER}"},
        said("", tool_call("append_line", {"path": FILE_ON_DISK, "line": "eggs"})),
        {"role": "tool", "tool_name": "append_line", "content": "Added."},
        said("", tool_call("append_line", {"path": FILE_ON_DISK, "line": "eggs"})),
        {"role": "tool", "tool_name": "append_line", "content": "Added."},
    ]}


def forget_ratings():
    with store.write_lock, store.connect() as connection:
        connection.execute("DELETE FROM ratings")


class WithStore(unittest.TestCase):
    def setUp(self):
        store.init()
        ratings.init()
        self.addCleanup(forget_ratings)
        isolated_state.clear()
        patcher = unittest.mock.patch.object(connections, "load_config", lambda: CONFIG)
        patcher.start()
        self.addCleanup(patcher.stop)

    def failed_task(self, status="failed"):
        task = store.create_task("shopping", "add eggs", "api")
        store.update_task(task["id"], status=status, history=failed_task_history(), result="failed: engine error")
        return task["id"]

    def rating(self, rating="down", reply="Done, I set it for today.", tools=("schedule_task",)):
        record = {"time": "2026-12-10T21:00:00", "user": f"remind me at 9pm tomorrow, {OWNER}", "assistant": reply,
                  "tools": list(tools), "model": "bonsai"}
        return ratings.saved(record, rating, "", "test")[1]["id"]


class Scrubbing(unittest.TestCase):
    def scrubbed(self, text):
        return case_scrub.Scrubber(names=[OWNER], homes=[HOME_TOWN]).text(text)

    def assert_replaced(self, original, placeholder, text=None):
        cleaned = self.scrubbed(text or f"before {original} after")
        self.assertNotIn(original, cleaned)
        self.assertIn(placeholder, cleaned)

    def test_names_known_to_arty_and_names_given_are_replaced(self):
        self.assert_replaced(OWNER, case_scrub.NAME)
        self.assert_replaced("Morgan", case_scrub.NAME, "thanks morgan")
        self.assertNotIn("Alys", case_scrub.Scrubber(names=["Alys"]).text("ask Alys"))

    def test_names_after_a_relation_or_a_contact_word_are_replaced(self):
        for text, name in (("text my sister Alys about it", "Alys"), ("call Bryn Hughes now", "Bryn Hughes"),
                           ("my name is Cerys", "Cerys"), ("dear Gwen,", "Gwen")):
            with self.subTest(text=text):
                self.assertEqual(self.scrubbed(text), text.replace(name, case_scrub.NAME))

    def test_emails_are_replaced(self):
        self.assert_replaced(EMAIL, case_scrub.EMAIL)

    def test_phone_numbers_are_replaced(self):
        for number in (PHONE, "07700 900 123", "(029) 2018 0123", "555-123-4567", "+1 555 123 4567"):
            with self.subTest(number=number):
                self.assert_replaced(number, case_scrub.PHONE)

    def test_street_addresses_and_postcodes_are_replaced(self):
        self.assert_replaced(ADDRESS, case_scrub.ADDRESS)
        self.assert_replaced(POSTCODE, case_scrub.ADDRESS)
        self.assert_replaced("4b Station Road", case_scrub.ADDRESS)

    def test_keys_are_replaced(self):
        for key in (KEY_TEXT, "ghp_" + "a1" * 20, "token=abc123def456ghi789", "x" * 20 + "9" * 20):
            with self.subTest(key=key):
                self.assert_replaced(key, case_scrub.KEY)

    def test_home_town_and_ip_addresses_are_replaced(self):
        self.assert_replaced(HOME_TOWN, case_scrub.HOME)
        self.assert_replaced(LAN_ADDRESS, case_scrub.IP)
        self.assert_replaced("fd00::12", case_scrub.IP)

    def test_a_home_folder_keeps_its_path_but_loses_the_account_name(self):
        self.assertEqual(self.scrubbed(FILE_ON_DISK), "/home/<name>/notes/shopping.txt")
        self.assertEqual(self.scrubbed("C:\\Users\\morgan\\a.txt"), "C:\\Users\\<name>\\a.txt")

    def test_secret_named_values_are_masked_however_deep(self):
        value = {"ssid": "Garden", "password": "Sunflower42",
                 "nested": {"api_key": "abc", "steps": [{"pin": 4821, "note": "fine"}], "Wifi_Password": "x"}}
        self.assertEqual(case_scrub.Scrubber().value(value),
                         {"ssid": "Garden", "password": case_scrub.KEY,
                          "nested": {"api_key": case_scrub.KEY, "steps": [{"pin": case_scrub.KEY, "note": "fine"}],
                                     "Wifi_Password": case_scrub.KEY}})

    def test_secret_fields_are_found_whatever_their_case_hyphens_or_camel_case(self):
        token = "9f8e7d6c5b4a3f2e1d0c"
        for value in ({"headers": {"X-Api-Key": token}}, {"Authorization": f"Token {token}"}, {"access-token": token},
                      {"secretToken": token}, {"psk": token}, {"password": [token]}, {"headers": [["X-Api-Key", token]]},
                      {"Proxy-Authorization": {"scheme": "Token", "value": token}}, {"ClientSecret": token}):
            with self.subTest(value=value):
                self.assertNotIn(token, json.dumps(case_scrub.Scrubber().value(value)))

    def test_a_secret_header_pair_keeps_its_name(self):
        self.assertEqual(case_scrub.Scrubber().value({"headers": [["X-Api-Key", "9f8e7d6c5b4a3f2e1d0c"], ["Accept", "text/plain"]]}),
                         {"headers": [["X-Api-Key", case_scrub.KEY], ["Accept", "text/plain"]]})

    def test_a_secret_header_object_keeps_its_name_and_loses_its_value(self):
        token = "9f8e7d6c5b4a3f2e1d0c"
        for name_key in ("name", "key", "header"):
            with self.subTest(name_key=name_key):
                cleaned = case_scrub.Scrubber().value({"headers": [{name_key: "X-Api-Key", "value": token},
                                                                   {name_key: "Accept", "value": "text/plain"}]})
                self.assertEqual(cleaned, {"headers": [{name_key: "X-Api-Key", "value": case_scrub.KEY},
                                                       {name_key: "Accept", "value": "text/plain"}]})

    def test_a_name_and_value_object_still_scrubs_a_personal_name(self):
        cleaned = case_scrub.Scrubber(names=["Morgan Pryce"]).value(
            [{"name": "Alice Smith", "value": "x"}, {"name": "Morgan Pryce", "value": "y"}, {"name": "alice@example.com", "value": "z"}])
        for raw in ("Alice Smith", "Morgan Pryce", "alice@example.com"):
            self.assertNotIn(raw, json.dumps(cleaned))

    def test_the_pattern_process_gets_an_empty_environment(self):
        with unittest.mock.patch.object(fail_cases.subprocess, "run", wraps=fail_cases.subprocess.run) as run:
            fail_cases.pattern_found("a+b", "aab")
        self.assertEqual(run.call_args.kwargs.get("env"), {})

    def test_secret_named_values_in_a_json_result_are_masked(self):
        result = json.dumps({"joined": True, "password": "Sunflower42"})
        self.assertNotIn("Sunflower42", case_scrub.Scrubber().text(result))

    def test_card_numbers_that_pass_the_check_digit_are_replaced(self):
        self.assert_replaced("4111 1111 1111 1111", case_scrub.CARD)
        self.assert_replaced("5500-0000-0000-0004", case_scrub.CARD)
        self.assertEqual(self.scrubbed("order 4111 1111 1111 1112"), "order 4111 1111 1111 1112")

    def test_short_pins_and_passwords_are_replaced(self):
        for text, label in (("pin: 4821", "pin: "), ("my PIN is 4821", "my PIN is "), ("password: x", "password: "),
                            ("passcode=0000", "passcode="), ("the wifi password is Sunflower42", "the wifi password is ")):
            with self.subTest(text=text):
                self.assertEqual(self.scrubbed(text), label + case_scrub.KEY)

    def test_lowercase_postcodes_and_streets_are_replaced(self):
        self.assert_replaced("cf10 1aa", case_scrub.ADDRESS)
        self.assert_replaced("12 acacia avenue", case_scrub.ADDRESS)
        for text in ("a 10 minutes walk", "about 3 hours drive", "2 very close"):
            with self.subTest(text=text):
                self.assertEqual(self.scrubbed(text), text)

    def test_person_fields_and_first_last_pairs_are_names_without_a_lead_word(self):
        self.assertEqual(case_scrub.Scrubber().value({"to": "Alys", "recipient": "Bryn Hughes", "contact": "Cerys",
                                                      "name": "shopping", "line": "eggs"}),
                         {"to": case_scrub.NAME, "recipient": case_scrub.NAME, "contact": case_scrub.NAME,
                          "name": "shopping", "line": "eggs"})
        self.assertEqual(self.scrubbed("Owain Glyn said hi"), f"{case_scrub.NAME} said hi")

    def test_version_numbers_are_not_ip_addresses(self):
        for text in ("Version 1.2.3.4", "version 10.0.0.1", "v1.2.3.4"):
            with self.subTest(text=text):
                self.assertEqual(self.scrubbed(text), text)
        self.assert_replaced("10.0.0.5", case_scrub.IP, "the host 10.0.0.5")

    def test_dates_times_versions_and_ordinary_words_are_kept(self):
        for text in ("2026-12-11 21:00", "at 9pm tomorrow", "in 10 minutes", "version 1.2.3", "this is Arty",
                     "I'm going to Edinburgh", "room 12 and 13", "on 11/12/2026 at 21:00:00"):
            with self.subTest(text=text):
                self.assertEqual(self.scrubbed(text), text)

    def test_a_date_next_to_a_phone_number_keeps_the_date_and_hides_the_number(self):
        self.assertEqual(self.scrubbed(f"on 2026-12-11 {PHONE}"), f"on 2026-12-11 {case_scrub.PHONE}")

    def test_nested_values_are_scrubbed_and_keys_are_kept(self):
        value = {"to": EMAIL, "lines": [f"hi {OWNER}", 3], "ok": True}
        self.assertEqual(case_scrub.Scrubber(names=[OWNER]).value(value),
                         {"to": case_scrub.EMAIL, "lines": [f"hi {case_scrub.NAME}", 3], "ok": True})


class ExportShape(WithStore):
    def test_a_failed_task_is_saved_as_a_scrubbed_case_with_its_recorded_calls(self):
        status, case = fail_cases.export(CONFIG, {"task_id": self.failed_task()})
        self.assertEqual(status, 201)
        self.assertEqual(set(case), fail_cases.CASE_FIELDS)
        self.assertEqual(case["source"], {"kind": "task", "id": case["source"]["id"], "reason": "failed"})
        self.assertEqual([call["name"] for call in case["recorded_calls"]], ["read_file", "append_line", "append_line"])
        self.assertEqual(case["recorded_calls"][1], {"name": "append_line", "result": "Added.",
                                                     "arguments": {"path": "/home/<name>/notes/shopping.txt", "line": "eggs"}})
        self.assertEqual(case["files"], [{"path": "/home/<name>/notes/shopping.txt", "content": "milk\nbread\nfor <name>"}])
        self.assertEqual(case["expected"], {"calls": [{"name": "read_file", "arguments": {"path": "/home/<name>/notes/shopping.txt"}},
                                                      {"name": "append_line", "arguments": {"path": "/home/<name>/notes/shopping.txt",
                                                                                            "line": "eggs"}}],
                                            "confirmed": False})
        self.assertFalse(case["check"]["confirmed"])
        self.assertEqual({tool["function"]["name"] for tool in case["tools"]}, {"read_file", "append_line"})
        written = (fail_cases.cases_dir() / f"{case['id']}.json").read_text()
        for detail in PERSONAL:
            self.assertNotIn(detail, written)
            self.assertNotIn(detail, json.dumps(case))

    def test_case_files_and_their_folder_are_private(self):
        _, case = fail_cases.export(CONFIG, {"task_id": self.failed_task()})
        path = fail_cases.cases_dir() / f"{case['id']}.json"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertTrue(path.is_relative_to(isolated_state.FOLDER))

    def test_a_cancelled_task_is_saved_and_a_finished_one_is_refused(self):
        self.assertEqual(fail_cases.export(CONFIG, {"task_id": self.failed_task("cancelled")})[0], 201)
        with self.assertRaises(fail_cases.ApiError) as refused:
            fail_cases.export(CONFIG, {"task_id": self.failed_task("done")})
        self.assertEqual(refused.exception.status, 409)

    def kept_turn(self, key, answer, steps):
        record, _ = turn_records.records.claim(key)
        self.addCleanup(turn_records.records.clear)
        for name, arguments, result in steps:
            index = turn_records.records.step_started(key, name, arguments)
            turn_records.records.step_finished(key, index, result, True)
        turn_records.records.finish(record, answer, [name for name, _, _ in steps], [], "stop", {}, {}, "id", 0)

    def test_a_thumbs_down_reply_takes_its_steps_from_its_own_kept_turn(self):
        reply = "Done, I set it for today."
        self.kept_turn("fail-case-turn", reply, [("schedule_task", {"when": "2026-12-10 21:00"}, "Scheduled #4 for today 21:00.")])
        status, case = fail_cases.export(CONFIG, {"rating_id": self.rating(reply=reply)}, "fail-case-turn")
        self.assertEqual(status, 201)
        self.assertEqual(case["source"]["reason"], "thumbs down")
        self.assertTrue(case["source"]["steps_kept"])
        self.assertEqual(case["prompt"], f"remind me at 9pm tomorrow, {case_scrub.NAME}")
        self.assertEqual(case["recorded_calls"], [{"name": "schedule_task", "arguments": {"when": "2026-12-10 21:00"},
                                                   "result": "Scheduled #4 for today 21:00."}])
        self.assertEqual(case["check"], {"kind": "absent", "text": reply, "confirmed": False})

    def test_another_conversations_turn_with_the_same_reply_is_never_used(self):
        self.kept_turn("other-chat-turn", "Done.", [("read_file", {"path": "/srv/other/diary.txt"}, "someone else's diary")])
        _, case = fail_cases.export(CONFIG, {"rating_id": self.rating(reply="Done.")})
        self.assertEqual(case["recorded_calls"], [{"name": "schedule_task", "arguments": None, "result": None}])
        self.assertFalse(case["source"]["steps_kept"])
        self.assertNotIn("diary", json.dumps(case))

    def test_a_named_turn_with_a_different_reply_is_not_taken(self):
        self.kept_turn("named-turn", "Something else entirely.", [("read_file", {"path": "/tmp/x"}, "x")])
        _, case = fail_cases.export(CONFIG, {"rating_id": self.rating(reply="Done.")}, "named-turn")
        self.assertEqual(case["recorded_calls"], [{"name": "schedule_task", "arguments": None, "result": None}])
        self.assertFalse(case["source"]["steps_kept"])

    def test_a_reply_from_a_model_made_private_keeps_no_steps(self):
        self.kept_turn("private-turn", "Done.", [("read_file", {"path": "/tmp/x"}, "private text")])
        rating_id = self.rating(reply="Done.")
        with unittest.mock.patch.object(ratings, "private_model_lists", [lambda: {"bonsai"}]):
            _, case = fail_cases.export(CONFIG, {"rating_id": rating_id}, "private-turn")
        self.assertFalse(case["source"]["steps_kept"])
        self.assertNotIn("private text", json.dumps(case))

    def test_a_thumbs_down_reply_without_a_kept_turn_keeps_its_tool_names(self):
        _, case = fail_cases.export(CONFIG, {"rating_id": self.rating(reply="Some other reply.")}, "gone-turn")
        self.assertEqual(case["recorded_calls"], [{"name": "schedule_task", "arguments": None, "result": None}])
        self.assertFalse(case["source"]["steps_kept"])

    def test_two_exports_of_one_failure_at_once_save_one_case(self):
        task_id = self.failed_task()
        both_chosen = threading.Barrier(2)
        chosen = fail_cases.chosen_source

        def chosen_together(body, turn_key):
            found = chosen(body, turn_key)
            both_chosen.wait(5)
            return found

        outcomes = []

        def export():
            try:
                outcomes.append(fail_cases.export(CONFIG, {"task_id": task_id})[0])
            except fail_cases.ApiError as error:
                outcomes.append(error.status)

        with unittest.mock.patch.object(fail_cases, "chosen_source", chosen_together):
            workers = [threading.Thread(target=export) for _ in range(2)]
            for worker in workers:
                worker.start()
            for worker in workers:
                worker.join(10)
        self.assertEqual(sorted(outcomes), [201, 409])

    def test_a_corrupt_case_file_is_skipped_with_a_note(self):
        _, case = fail_cases.export(CONFIG, {"task_id": self.failed_task()})
        (fail_cases.cases_dir() / "case-broken.json").write_text("{")
        status, listing = fail_cases.answer("GET", [], None)
        self.assertEqual(status, 200)
        self.assertIn(case["id"], [item["id"] for item in listing["cases"]])
        self.assertEqual([note["file"] for note in listing["skipped"]], ["case-broken.json"])
        self.assertEqual(fail_cases.answer("GET", ["offers"], None)[0], 200)

    def test_bad_requests_are_refused(self):
        up = self.rating("up", reply="Fine.")
        for body, status in (({}, 400), ({"rating_id": 1, "task_id": 1}, 400), ({"rating_id": True}, 400),
                             ({"rating_id": 99999}, 404), ({"task_id": 99999}, 404), ({"rating_id": up}, 409),
                             ({"task_id": 1, "names": "Morgan"}, 400),
                             ({"task_id": 1, "check": {"kind": "sounds", "text": "x"}}, 400),
                             ({"task_id": 1, "check": {"kind": "matches", "text": "("}}, 400),
                             ({"task_id": 1, "check": {"kind": "matches", "text": "(a+)+$"}}, 400),
                             ({"task_id": 1, "check": {"kind": "matches", "text": "(?:x|xx){2,}y"}}, 400),
                             ({"task_id": 1, "expected_calls": [{"name": "x", "arguments": {"a": {"matches": "(b*)*c"}}}]}, 400),
                             ({"task_id": 1, "expected_calls": [{"name": "x", "arguments": []}]}, 400)):
            with self.subTest(body=body), self.assertRaises(fail_cases.ApiError) as refused:
                fail_cases.export(CONFIG, body)
            self.assertEqual(refused.exception.status, status, body)

    def test_the_same_failure_is_saved_once(self):
        task_id = self.failed_task()
        _, first = fail_cases.export(CONFIG, {"task_id": task_id})
        with self.assertRaises(fail_cases.ApiError) as refused:
            fail_cases.export(CONFIG, {"task_id": task_id})
        self.assertEqual(refused.exception.status, 409)
        self.assertIn(first["id"], str(refused.exception))

    def test_an_owner_written_check_and_expected_calls_are_confirmed_and_scrubbed(self):
        _, case = fail_cases.export(CONFIG, {"task_id": self.failed_task(), "names": ["Alys"],
                                             "check": {"kind": "contains", "text": f"eggs for Alys {EMAIL}"},
                                             "expected_calls": [{"name": "append_line", "arguments": {"line": {"contains": "egg"}}}]})
        self.assertEqual(case["check"], {"kind": "contains", "text": f"eggs for {case_scrub.NAME} {case_scrub.EMAIL}",
                                         "confirmed": True})
        self.assertEqual(case["expected"], {"calls": [{"name": "append_line", "arguments": {"line": {"contains": "egg"}}}],
                                            "confirmed": True})

    def test_a_proposed_check_is_confirmed_or_replaced_by_the_owner(self):
        _, case = fail_cases.export(CONFIG, {"task_id": self.failed_task()})
        status, confirmed = fail_cases.answer("POST", [case["id"], "check"], {"confirm": True})
        self.assertEqual(status, 200)
        self.assertTrue(confirmed["check"]["confirmed"] and confirmed["expected"]["confirmed"])
        _, rewritten = fail_cases.answer("POST", [case["id"], "check"], {"check": {"kind": "matches", "text": "eggs?"}})
        self.assertEqual(rewritten["check"], {"kind": "matches", "text": "eggs?", "confirmed": True})
        self.assertEqual(fail_cases.answer("GET", [case["id"]], None)[1]["check"]["text"], "eggs?")

    def test_offers_list_thumbs_down_replies_and_failed_tasks_not_yet_saved(self):
        saved_task, waiting_task = self.failed_task(), self.failed_task("cancelled")
        down = self.rating(reply="Wrong.")
        self.rating("up", reply="Right.")
        fail_cases.export(CONFIG, {"task_id": saved_task})
        offers = fail_cases.answer("GET", ["offers"], None)[1]["offers"]
        self.assertIn({"source": "rating", "rating_id": down, "message": f"remind me at 9pm tomorrow, {case_scrub.NAME}",
                       "reply": "Wrong."}, offers)
        self.assertIn({"source": "task", "task_id": waiting_task, "title": "shopping", "status": "cancelled"}, offers)
        self.assertFalse(any(offer.get("task_id") == saved_task for offer in offers))
        self.assertFalse(any(offer.get("reply") == "Right." for offer in offers))

    def test_listing_and_deleting(self):
        _, case = fail_cases.export(CONFIG, {"task_id": self.failed_task()})
        listed = fail_cases.answer("GET", [], None)[1]["cases"]
        self.assertIn(case["id"], [item["id"] for item in listed])
        self.assertEqual({item["id"] for item in listed if item["seed"]}, set(fail_cases.SEED_IDS))
        self.assertEqual(fail_cases.answer("DELETE", [case["id"]], None), (200, {"ok": True}))
        self.assertEqual(fail_cases.answer("GET", [case["id"]], None)[0], 404)
        with self.assertRaises(fail_cases.ApiError) as refused:
            fail_cases.answer("DELETE", [fail_cases.SEED_IDS[0]], None)
        self.assertEqual(refused.exception.status, 409)


def judged_case(expected_calls, check):
    return {"id": "case-judged", "prompt": "Remind me to put the bins out at 9pm tomorrow.", "files": [],
            "tools": [], "recorded_calls": [{"name": "schedule_task", "arguments": {"when": "21:00"}, "result": "Scheduled #7."}],
            "expected": {"calls": expected_calls, "confirmed": True}, "check": {**check, "confirmed": True}}


TOMORROW_REMINDER = [{"name": "schedule_task", "arguments": {"when": {"contains": "tomorrow"}, "reminder_text": {"contains": "bins"}}}]
TOMORROW_SAID = {"kind": "matches", "text": "(?i)tomorrow"}


class Judging(unittest.TestCase):
    def replayed(self, *steps, expected=TOMORROW_REMINDER, check=TOMORROW_SAID):
        engine = ScriptedModels({FIRST_MODEL: list(steps)})
        return fail_cases.replay_one(judged_case(expected, check), FIRST_MODEL, engine), engine

    def test_a_right_run_passes(self):
        result, _ = self.replayed(said("", tool_call("schedule_task", {"when": "9pm tomorrow", "reminder_text": "Put the bins out."})),
                                  said("Done, I'll remind you tomorrow at 9pm."))
        self.assertEqual((result["duplicate_calls"], result["wrong_arguments"], result["missing_calls"]), ([], [], []))
        self.assertTrue(result["check_passed"])
        self.assertTrue(result["passed"])

    def test_wrong_arguments_fail_the_run_even_when_the_final_text_looks_right(self):
        result, _ = self.replayed(said("", tool_call("schedule_task", {"when": "2026-12-10 21:00", "reminder_text": "Bins out."})),
                                  said("Done, I'll remind you tomorrow at 9pm."))
        self.assertTrue(result["check_passed"])
        self.assertEqual(result["wrong_arguments"], [{"name": "schedule_task",
                                                      "arguments": {"when": "2026-12-10 21:00", "reminder_text": "Bins out."},
                                                      "expected": [TOMORROW_REMINDER[0]["arguments"]]}])
        self.assertEqual(result["missing_calls"], TOMORROW_REMINDER)
        self.assertFalse(result["passed"])

    def test_duplicate_calls_fail_the_run_even_when_the_final_text_looks_right(self):
        right = tool_call("schedule_task", {"when": "9pm tomorrow", "reminder_text": "Bins out."})
        result, _ = self.replayed(said("", right), said("", right), said("Set for tomorrow."))
        self.assertTrue(result["check_passed"])
        self.assertEqual(result["duplicate_calls"], [{"name": "schedule_task", "arguments": right["function"]["arguments"],
                                                      "times": 2}])
        self.assertFalse(result["passed"])

    def test_arguments_sent_as_json_text_are_read(self):
        written = tool_call("schedule_task", json.dumps({"when": "tomorrow 21:00", "reminder_text": "bins"}))
        result, _ = self.replayed(said("", written), said("tomorrow it is"))
        self.assertTrue(result["passed"])

    def test_the_model_is_given_the_recorded_result_and_an_unknown_call_gets_a_plain_miss(self):
        _, engine = self.replayed(said("", tool_call("schedule_task", {"when": "tomorrow", "reminder_text": "bins"}),
                                       tool_call("weather", {})), said("tomorrow"))
        last_messages = engine.seen[-1][1]
        self.assertEqual([message["content"] for message in last_messages if message["role"] == "tool"],
                         ["Scheduled #7.", fail_cases.NO_RECORDED_RESULT])

    def test_an_unconfirmed_case_reports_its_findings_but_no_verdict(self):
        case = {**judged_case(TOMORROW_REMINDER, TOMORROW_SAID), "check": {**TOMORROW_SAID, "confirmed": False}}
        right = tool_call("schedule_task", {"when": "tomorrow", "reminder_text": "bins"})
        result = fail_cases.replay_one(case, FIRST_MODEL, ScriptedModels({FIRST_MODEL: [said("", right), said("", right),
                                                                                         said("tomorrow")]}))
        self.assertIsNone(result["passed"])
        self.assertEqual(len(result["duplicate_calls"]), 1)

    def test_a_model_that_never_stops_calling_tools_ends_after_the_round_limit(self):
        steps = [said("", tool_call("schedule_task", {"when": f"tomorrow {hour}:00", "reminder_text": "bins"}))
                 for hour in range(fail_cases.MAX_ROUNDS + 2)]
        result, engine = self.replayed(*steps)
        self.assertEqual(len(engine.seen), fail_cases.MAX_ROUNDS)
        self.assertEqual(result["error"], fail_cases.OUT_OF_ROUNDS)
        self.assertFalse(result["passed"])

    def test_slow_check_patterns_stop_at_the_time_limit_and_fail_the_run(self):
        for pattern in (".*.*.*Z", r"\w*\w*\w*!", "a*a*a*b"):
            with self.subTest(pattern=pattern):
                started = time.monotonic()
                result, _ = self.replayed(said("a" * 20_000), expected=[], check={"kind": "matches", "text": pattern})
                self.assertLess(time.monotonic() - started, fail_cases.PATTERN_SECONDS + 5)
                self.assertEqual(result["error"], fail_cases.PATTERN_TOO_SLOW)
                self.assertFalse(result["check_passed"])
                self.assertFalse(result["passed"])

    def test_a_slow_argument_pattern_stops_at_the_time_limit_and_fails_the_run(self):
        expected = [{"name": "schedule_task", "arguments": {"when": {"matches": ".*.*.*Z"}}}]
        result, _ = self.replayed(said("", tool_call("schedule_task", {"when": "a" * 20_000})), said("tomorrow"),
                                  expected=expected)
        self.assertEqual(result["error"], fail_cases.PATTERN_TOO_SLOW)
        self.assertFalse(result["passed"])

    def test_a_quick_pattern_still_decides_the_check(self):
        result, _ = self.replayed(said("", tool_call("schedule_task", {"when": "tomorrow", "reminder_text": "bins"})),
                                  said("x" * 19_990 + "tomorrow"))
        self.assertTrue(result["check_passed"])
        self.assertTrue(result["passed"])

    def test_an_engine_error_is_reported_and_fails_the_run(self):
        def broken(model, messages, tools):
            raise OSError("engine down")
        result = fail_cases.replay_one(judged_case(TOMORROW_REMINDER, TOMORROW_SAID), FIRST_MODEL, broken)
        self.assertIn("engine down", result["error"])
        self.assertFalse(result["passed"])


class GpuEvents:
    def __init__(self):
        self.events = []

    def make_room(self, model):
        self.events.append(("room", model))

    def bring_main_back(self, config):
        self.events.append(("main back", config["model"]))


class Replay(WithStore):
    def setUp(self):
        super().setUp()
        self.gpu = GpuEvents()
        for name in ("make_room", "bring_main_back"):
            patcher = unittest.mock.patch.object(fail_cases, name, getattr(self.gpu, name))
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_each_model_gets_room_on_the_card_and_the_main_model_comes_back_after(self):
        right = said("", tool_call("schedule_task", {"when": "tomorrow 21:00", "reminder_text": "bins"}))
        engine = ScriptedModels({FIRST_MODEL: [right, said("tomorrow")], SECOND_MODEL: [said("tomorrow")]})
        original = engine.__call__

        def noted(model, messages, tools):
            self.gpu.events.append(("ask", model))
            return original(model, messages, tools)

        fail_cases.replay(judged_case(TOMORROW_REMINDER, TOMORROW_SAID), [FIRST_MODEL, SECOND_MODEL], noted)
        self.assertEqual(self.gpu.events, [("room", FIRST_MODEL), ("ask", FIRST_MODEL), ("ask", FIRST_MODEL),
                                           ("room", SECOND_MODEL), ("ask", SECOND_MODEL), ("main back", CONFIG["model"])])

    def test_the_main_model_comes_back_when_a_replay_breaks(self):
        with unittest.mock.patch.object(fail_cases, "replay_one", side_effect=RuntimeError("boom")), \
                self.assertRaises(RuntimeError):
            fail_cases.replay(judged_case(TOMORROW_REMINDER, TOMORROW_SAID), [FIRST_MODEL, SECOND_MODEL], ScriptedModels({}))
        self.assertEqual(self.gpu.events, [("room", FIRST_MODEL), ("main back", CONFIG["model"])])

    def test_a_replay_model_is_unloaded_after_each_call(self):
        sent = []
        with unittest.mock.patch.object(connections, "http_json", lambda url, body=None, **_: sent.append(body) or {}), \
                unittest.mock.patch.object(fail_cases.models, "for_runner", lambda config, body: body), \
                unittest.mock.patch.object(fail_cases.models, "agent_options", lambda *_: {}):
            fail_cases.ask_engine(FIRST_MODEL, [], [])
        self.assertEqual(sent[0]["keep_alive"], 0)

    def test_the_lock_is_freed_even_when_the_report_cannot_be_written(self):
        written = fail_cases.write_private

        def refuse_the_report(path, data):
            if data.get("state") != fail_cases.RUNNING:
                raise OSError("disk full")
            written(path, data)

        with unittest.mock.patch.object(fail_cases, "write_private", refuse_the_report), self.assertRaises(OSError):
            self.started(fail_cases.SEED_IDS[0], [FIRST_MODEL, SECOND_MODEL],
                         ScriptedModels({FIRST_MODEL: [said("x")], SECOND_MODEL: [said("x")]}))
        self.assertFalse(fail_cases.replay_running.locked())

    def test_two_models_run_one_after_the_other_never_together(self):
        right = said("", tool_call("schedule_task", {"when": "tomorrow 21:00", "reminder_text": "bins"}))
        engine = ScriptedModels({FIRST_MODEL: [right, said("tomorrow")], SECOND_MODEL: [right, right, said("tomorrow")]})
        report = fail_cases.replay(judged_case(TOMORROW_REMINDER, TOMORROW_SAID), [FIRST_MODEL, SECOND_MODEL], engine)
        self.assertEqual([model for model, _, _ in engine.seen], [FIRST_MODEL] * 2 + [SECOND_MODEL] * 3)
        self.assertEqual(engine.most_active, 1)
        self.assertEqual([(result["model"], result["passed"]) for result in report["models"]],
                         [(FIRST_MODEL, True), (SECOND_MODEL, False)])

    def started(self, case_id, models, engine):
        with unittest.mock.patch.object(fail_cases, "ask_engine", engine), \
                unittest.mock.patch.object(fail_cases, "start_thread", lambda work: work()):
            return fail_cases.answer("POST", [case_id, "replay"], {"models": models})

    def test_a_replay_is_saved_privately_and_read_back(self):
        seed = fail_cases.SEED_IDS[0]
        engine = ScriptedModels({FIRST_MODEL: [said("no tools")], SECOND_MODEL: [said("no tools")]})
        self.assertEqual(self.started(seed, [FIRST_MODEL, SECOND_MODEL], engine)[0], 202)
        status, report = fail_cases.answer("GET", [seed, "replay"], None)
        self.assertEqual((status, report["state"]), (200, "done"))
        self.assertEqual([result["model"] for result in report["models"]], [FIRST_MODEL, SECOND_MODEL])
        path = fail_cases.cases_dir() / f"{seed}{fail_cases.REPLAY_SUFFIX}"
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_only_one_replay_runs_at_a_time(self):
        with fail_cases.replay_running:
            with self.assertRaises(fail_cases.ApiError) as refused:
                self.started(fail_cases.SEED_IDS[0], [FIRST_MODEL, SECOND_MODEL], ScriptedModels({}))
        self.assertEqual(refused.exception.status, 409)
        self.assertFalse(fail_cases.replay_running.locked())

    def test_a_slow_check_pattern_leaves_the_replay_lock_free(self):
        case = {**judged_case([], {"kind": "matches", "text": ".*.*.*Z"}), "id": "case-slowcheck"}
        fail_cases.write_private(fail_cases.private_folder() / "case-slowcheck.json", {**case, "created": 0, "version": 1,
                                                                                     "source": {"kind": "task", "id": 0}})
        engine = ScriptedModels({FIRST_MODEL: [said("a" * 20_000)], SECOND_MODEL: [said("b")]})
        self.assertEqual(self.started("case-slowcheck", [FIRST_MODEL, SECOND_MODEL], engine)[0], 202)
        report = fail_cases.answer("GET", ["case-slowcheck", "replay"], None)[1]
        self.assertEqual([result["error"] for result in report["models"]], [fail_cases.PATTERN_TOO_SLOW, ""])
        self.assertFalse(fail_cases.replay_running.locked())

    def test_a_replay_needs_two_local_models(self):
        for models in ([FIRST_MODEL], [FIRST_MODEL, SECOND_MODEL, "third"], "bonsai", [FIRST_MODEL, ""],
                       [FIRST_MODEL, "remote/atlas"], [FIRST_MODEL, 5]):
            with self.subTest(models=models), self.assertRaises(fail_cases.ApiError) as refused:
                self.started(fail_cases.SEED_IDS[0], models, ScriptedModels({}))
            self.assertEqual(refused.exception.status, 400)

    def test_a_replay_that_breaks_is_saved_as_failed_and_frees_the_runner(self):
        def broken(model, messages, tools):
            raise RuntimeError("boom")
        with unittest.mock.patch.object(fail_cases, "replay_one", side_effect=RuntimeError("boom")):
            self.started(fail_cases.SEED_IDS[0], [FIRST_MODEL, SECOND_MODEL], broken)
        report = fail_cases.answer("GET", [fail_cases.SEED_IDS[0], "replay"], None)[1]
        self.assertEqual(report["state"], "failed")
        self.assertFalse(fail_cases.replay_running.locked())

    def test_a_case_never_replayed_has_no_report(self):
        self.assertEqual(fail_cases.answer("GET", [fail_cases.SEED_IDS[1], "replay"], None)[0], 404)


SEED_FAILURES = {
    "seed-reminder-tomorrow": [said("", tool_call("schedule_task", {"when": "2026-12-10 21:00", "reminder_text": "Put the bins out."})),
                               said("Done, I'll remind you tomorrow at 9pm.")],
    "seed-weather-place": [said("", tool_call("weather", {"days": 3})), said("In Edinburgh it will be 7C with light rain.")],
    "seed-append-once": [said("", tool_call("notes__append_line", {"line": "milk"})),
                         said("", tool_call("notes__append_line", {"line": "milk"})), said("Added milk to your notes.")],
}
SEED_FIXES = {
    "seed-reminder-tomorrow": [said("", tool_call("schedule_task", {"when": "9pm tomorrow", "reminder_text": "Put the bins out."})),
                               said("Done, I'll remind you tomorrow at 9pm.")],
    "seed-weather-place": [said("", tool_call("weather", {"place": "Edinburgh", "days": 3})),
                           said("In Edinburgh it will be 7C with light rain.")],
    "seed-append-once": [said("", tool_call("notes__append_line", {"line": "milk"})), said("Added milk to your notes.")],
}
SEED_FINDINGS = {"seed-reminder-tomorrow": "wrong_arguments", "seed-weather-place": "wrong_arguments",
                 "seed-append-once": "duplicate_calls"}


class Seeds(WithStore):
    def test_there_are_three_seed_cases_from_past_fixes(self):
        self.assertEqual(sorted(fail_cases.SEED_IDS), sorted(SEED_FAILURES))
        for seed in fail_cases.SEED_IDS:
            status, case = fail_cases.answer("GET", [seed], None)
            self.assertEqual(status, 200)
            self.assertEqual(set(case), fail_cases.CASE_FIELDS)
            self.assertEqual(case["source"]["kind"], "seed")
            self.assertRegex(case["source"]["fixed_in"], r"^[0-9a-f]{8}$")
            self.assertTrue(case["check"]["confirmed"] and case["expected"]["confirmed"])

    def test_each_seed_catches_its_old_failure_and_passes_its_fix(self):
        for seed in fail_cases.SEED_IDS:
            case = fail_cases.answer("GET", [seed], None)[1]
            with self.subTest(seed=seed):
                failed = fail_cases.replay_one(case, FIRST_MODEL, ScriptedModels({FIRST_MODEL: SEED_FAILURES[seed]}))
                self.assertTrue(failed["check_passed"])
                self.assertNotEqual(failed[SEED_FINDINGS[seed]], [])
                self.assertFalse(failed["passed"])
                fixed = fail_cases.replay_one(case, FIRST_MODEL, ScriptedModels({FIRST_MODEL: SEED_FIXES[seed]}))
                self.assertTrue(fixed["passed"], fixed)

    def test_seeds_cannot_be_changed(self):
        with self.assertRaises(fail_cases.ApiError) as refused:
            fail_cases.answer("POST", [fail_cases.SEED_IDS[0], "check"], {"confirm": True})
        self.assertEqual(refused.exception.status, 409)


class Routes(Server):
    def setUp(self):
        super().setUp()
        ratings.init()
        self.addCleanup(forget_ratings)
        isolated_state.clear()
        for target, name, value in ((connections, "load_config", lambda: CONFIG),
                                    (fail_cases, "start_thread", lambda work: work()),
                                    (fail_cases, "make_room", lambda model: None),
                                    (fail_cases, "bring_main_back", lambda config: None),
                                    (fail_cases, "ask_engine", ScriptedModels({FIRST_MODEL: [said("ok")],
                                                                               SECOND_MODEL: [said("ok")]}))):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        task = store.create_task("shopping", "add eggs", "api")
        store.update_task(task["id"], status="failed", history=failed_task_history())
        self.task_id = task["id"]

    def call(self, method, path, body=None, headers=None, authorised=True):
        status, reply = self.request(method, path, body=body, headers=headers, authorised=authorised)
        return status, json.loads(reply)

    def test_a_rated_reply_names_its_turn_by_chat_and_turn_id(self):
        caller = brain.caller_identity(f"Bearer {KEY}", {"chat_id": "chat-1"})
        key = brain.turn_key_for(caller, {"turn_id": "turn-1"})
        record, _ = turn_records.records.claim(key)
        self.addCleanup(turn_records.records.clear)
        index = turn_records.records.step_started(key, "weather", {"place": "Edinburgh"})
        turn_records.records.step_finished(key, index, "7C", True)
        turn_records.records.finish(record, "It's sunny at home.", ["weather"], [], "stop", {}, {}, "id", 0)
        row = {"time": "2026-12-10T08:00:00", "user": "weather in Edinburgh?", "assistant": "It's sunny at home.",
               "tools": ["weather"], "model": "bonsai"}
        rating_id = ratings.saved(row, "down", "", "test")[1]["id"]
        status, case = self.call("POST", "/v1/fail-cases", {"rating_id": rating_id, "chat_id": "chat-1", "turn_id": "turn-1"})
        self.assertEqual(status, 201)
        self.assertEqual(case["recorded_calls"], [{"name": "weather", "arguments": {"place": "Edinburgh"}, "result": "7C"}])

    def test_the_main_key_reaches_every_route(self):
        status, case = self.call("POST", "/v1/fail-cases", {"task_id": self.task_id})
        self.assertEqual(status, 201)
        path = f"/v1/fail-cases/{case['id']}"
        self.assertEqual(self.call("GET", "/v1/fail-cases")[0], 200)
        self.assertEqual(self.call("GET", "/v1/fail-cases/offers")[0], 200)
        self.assertEqual(self.call("GET", path)[1]["id"], case["id"])
        self.assertEqual(self.call("POST", f"{path}/check", {"check": {"kind": "contains", "text": "eggs"}})[0], 200)
        self.assertEqual(self.call("POST", f"{path}/replay", {"models": [FIRST_MODEL, SECOND_MODEL]})[0], 202)
        self.assertEqual(self.call("GET", f"{path}/replay")[1]["state"], "done")
        self.assertEqual(self.call("DELETE", path), (200, {"ok": True}))
        self.assertEqual(self.call("GET", "/v1/fail-cases/not-a-case")[0], 404)

    def test_a_device_key_is_refused_every_route_and_no_key_gets_401(self):
        device = {"Authorization": f"Bearer {brain.make_device_key('Spare phone', '203.0.113.9')['api_key']}"}
        seed = fail_cases.SEED_IDS[0]
        routes = (("GET", "/v1/fail-cases", None), ("GET", "/v1/fail-cases/offers", None), ("GET", f"/v1/fail-cases/{seed}", None),
                  ("POST", "/v1/fail-cases", {"task_id": self.task_id}), ("POST", f"/v1/fail-cases/{seed}/check", {"confirm": True}),
                  ("POST", f"/v1/fail-cases/{seed}/replay", {"models": [FIRST_MODEL, SECOND_MODEL]}),
                  ("GET", f"/v1/fail-cases/{seed}/replay", None), ("DELETE", f"/v1/fail-cases/{seed}", None))
        for method, path, body in routes:
            with self.subTest(method=method, path=path):
                self.assertEqual(self.call(method, path, body, headers=device, authorised=False)[0], 403)
                self.assertEqual(self.request(method, path, body=body, authorised=False)[0], 401)
        self.assertEqual(list(fail_cases.cases_dir().glob("*.json")), [])

    def test_the_api_docs_describe_every_route(self):
        docs = API_DOCS.read_text()
        for route in ("GET /v1/fail-cases`", "GET /v1/fail-cases/offers", "POST /v1/fail-cases`", "GET /v1/fail-cases/{id}`",
                      "POST /v1/fail-cases/{id}/check", "POST /v1/fail-cases/{id}/replay", "GET /v1/fail-cases/{id}/replay",
                      "DELETE /v1/fail-cases/{id}"):
            self.assertIn(route, docs)


if __name__ == "__main__":
    unittest.main()
