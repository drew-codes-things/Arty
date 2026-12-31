import json
import sys
import threading
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import test_group_memory  # noqa: E402

import allow_cards  # noqa: E402
import background_tasks  # noqa: E402
import devices  # noqa: E402
import group_chat  # noqa: E402
import group_memory  # noqa: E402
import guest_pairing  # noqa: E402
import notify  # noqa: E402
import store  # noqa: E402

VISITOR, OTHER = "whatsapp:447900900111", "whatsapp:447900900222"
OWNER_SECRET = test_group_memory.OWNER_SECRET
GROUP_TEXTS = ("KNOWN", "KEPT", "KNOW_NOTHING", "FORGOTTEN", "NOTHING_TO_FORGET", "STOPPED", "REMEMBERING_AGAIN", "NOT_KEPT_HERE", "REFUSED",
               "TOO_MANY_TURNS", "ASKED_TO_BE_LEFT_OUT", "GROUP_NOTE", "FACTS_HEADING", "CANNOT_SEE")


class Guests(test_group_memory.Groups):
    def setUp(self):
        super().setUp()
        guest_pairing.init()
        self.now = 1_798_000_000.0
        with store.connect() as connection:
            for table in ("guest_people", "guest_codes", "allow_cards", "tasks", "announcements"):
                connection.execute(f"DELETE FROM {table}")
        for module in (guest_pairing, allow_cards, store):
            patch = unittest.mock.patch.object(module.time, "time", lambda: self.now)
            patch.start()
            self.addCleanup(patch.stop)
        self.told = []
        patch = unittest.mock.patch.object(notify, "send", lambda title, message, *rest, **more: self.told.append((title, message, more)))
        patch.start()
        self.addCleanup(patch.stop)

    def post(self, path, body):
        status, sent = self.request("POST", path, body)
        return status, json.loads(sent)

    def ask(self, person=VISITOR):
        status, answer = self.post("/v1/guests/ask", {"client": "whatsapp", "person": person})
        self.assertEqual(status, 200, answer)
        return answer

    def cards(self):
        return [card for card in allow_cards.feed(allow_cards.OWNER, 0, 0)[0] if card["state"] == allow_cards.PENDING]

    def press(self, answer, card=None):
        card = card or self.cards()[-1]
        return self.post(f"/v1/allow-cards/{card['id']}/{answer}", {"via": "iphone"})

    def approve(self, person=VISITOR):
        self.ask(person)
        status, answer = self.press("allow")
        self.assertEqual(status, 200, answer)

    def chat(self, person=VISITOR, text="hello", **more):
        return self.post("/v1/groups/chat", self.body(person, person, text, **more))


class Codes(Guests):
    def test_a_stranger_gets_one_code_and_the_owner_gets_a_card_with_it(self):
        answer = self.ask()
        self.assertEqual((answer["state"], answer["lasts_seconds"]), ("waiting", 3600))
        self.assertRegex(answer["code"], r"^[A-Z2-9]{4}-[A-Z2-9]{4}$")
        card, = self.cards()
        self.assertIn(answer["code"], card["text"])
        self.assertIn("ending 0111", card["text"])
        self.assertNotIn("447900900111", card["text"] + json.dumps(self.told))
        self.assertEqual(self.told[0][2]["category"], notify.APPROVALS)
        self.assertEqual(self.ask(), {"state": "waiting"})
        self.assertEqual(len(self.cards()), 1)

    def test_codes_differ(self):
        self.assertNotEqual(self.ask(VISITOR)["code"], self.ask(OTHER)["code"])

    def test_the_card_runs_out_with_the_code(self):
        self.ask()
        card, = self.cards()
        self.now += guest_pairing.CODE_LASTS_SECONDS + 1
        self.assertEqual(self.press("allow", card)[0], 410)
        self.assertFalse(guest_pairing.is_approved(VISITOR))
        self.assertIn("code", self.ask())

    def test_one_person_gets_three_codes_a_day(self):
        for _ in range(guest_pairing.MOST_CODES_PER_PERSON):
            self.assertIn("code", self.ask())
            self.now += guest_pairing.CODE_LASTS_SECONDS + 1
        self.assertEqual(self.ask(), {"state": "limited"})
        self.now += guest_pairing.DAY_SECONDS
        self.assertIn("code", self.ask())

    def test_many_numbers_raise_only_a_few_cards(self):
        answers = [self.ask(f"whatsapp:44790090{number:04}") for number in range(20)]
        self.assertEqual(sum("code" in answer for answer in answers), guest_pairing.MOST_WAITING)
        self.assertEqual(len(self.cards()), guest_pairing.MOST_WAITING)

    def test_a_few_strangers_cannot_use_up_the_codes_of_the_day(self):
        given = 0
        for _ in range(guest_pairing.MOST_CODES_PER_PERSON):
            for number in range(4):
                given += "code" in self.ask(f"whatsapp:44790090{number:04}")
                self.now += guest_pairing.CODE_LASTS_SECONDS + 1
        self.assertEqual(given, guest_pairing.MOST_CODES_PER_DAY - guest_pairing.KEPT_FOR_NEW_PEOPLE)
        self.assertIn("code", self.ask())

    def test_all_numbers_together_get_ten_codes_a_day(self):
        given = 0
        for number in range(20):
            given += "code" in self.ask(f"whatsapp:44790090{number:04}")
            self.now += guest_pairing.CODE_LASTS_SECONDS + 1
        self.assertEqual(given, guest_pairing.MOST_CODES_PER_DAY)

    def test_two_messages_at_the_same_moment_make_one_code(self):
        answers = []
        threads = [threading.Thread(target=lambda: answers.append(guest_pairing.ask(VISITOR))) for _ in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sum("code" in answer for answer in answers), 1)

    def test_the_line_about_a_limit_holds_no_whole_number(self):
        for number in range(guest_pairing.MOST_WAITING):
            self.ask(f"whatsapp:44790090{number:04}")
        with self.assertLogs("brain.guests") as logged:
            self.assertEqual(self.ask(), {"state": "limited"})
        self.assertIn("ending 0111", " ".join(logged.output))
        self.assertNotIn("447900900111", " ".join(logged.output))

    def test_no_log_line_holds_the_code_or_the_whole_number(self):
        with self.assertLogs(level="DEBUG") as logged:
            code = self.ask()["code"]
        self.assertNotIn(code, " ".join(logged.output))
        self.assertNotIn("447900900111", " ".join(logged.output))


class Expected(Guests):
    def expect(self, person=VISITOR):
        status, answer = self.post("/v1/guests/expect", {"client": "whatsapp", "person": person})
        self.assertEqual(status, 200, answer)
        return answer

    def use_up_the_day(self):
        for number in range(guest_pairing.MOST_CODES_PER_DAY):
            self.assertIn("code", self.ask(f"whatsapp:44790090{number:04}"))
            self.now += guest_pairing.CODE_LASTS_SECONDS + 1
        self.assertEqual(self.ask(), {"state": "limited"})

    def test_someone_the_owner_expects_gets_one_code_when_the_day_is_used_up(self):
        self.use_up_the_day()
        cards = len(self.cards())
        self.assertEqual(self.expect(), {"state": "expected", "lasts_seconds": guest_pairing.DAY_SECONDS})
        self.assertEqual((len(self.cards()), self.chat()[0], self.ask(OTHER)), (cards, 409, {"state": "limited"}))
        self.assertIn("code", self.ask())
        self.assertEqual((len(self.cards()), self.chat()[0]), (cards + 1, 409))
        self.now += guest_pairing.CODE_LASTS_SECONDS + 1
        self.assertEqual(self.ask(), {"state": "limited"})

    def test_someone_expected_gets_a_code_while_three_strangers_wait(self):
        for number in range(guest_pairing.MOST_WAITING):
            self.ask(f"whatsapp:44790090{number:04}")
        self.assertEqual(self.ask(), {"state": "limited"})
        self.expect()
        self.assertIn("code", self.ask())

    def test_an_expected_code_takes_none_from_strangers(self):
        self.expect()
        self.ask()
        with store.connect() as connection:
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM guest_codes").fetchone()[0], 0)

    def test_expecting_someone_lasts_a_day(self):
        self.use_up_the_day()
        self.expect(OTHER)
        self.now += guest_pairing.DAY_SECONDS
        self.assertEqual(guest_pairing.listed(), [])
        self.use_up_the_day()
        self.assertEqual(self.ask(OTHER), {"state": "limited"})

    def test_someone_is_expected_for_a_whole_day_and_no_longer(self):
        self.use_up_the_day()
        for seconds, state in ((86_399, "waiting"), (86_400, "limited")):
            with self.subTest(seconds=seconds):
                guest_pairing.remove(OTHER)
                self.assertEqual(self.expect(OTHER)["lasts_seconds"], 86_400)
                self.now += seconds
                with unittest.mock.patch.object(guest_pairing, "MOST_CODES_PER_DAY", 0):
                    self.assertEqual(self.ask(OTHER)["state"], state)

    def test_expecting_waits_until_a_decision_is_made(self):
        done = threading.Event()
        expecting = threading.Thread(target=lambda: (guest_pairing.expect(VISITOR), done.set()))
        with guest_pairing._deciding:
            expecting.start()
            self.assertFalse(done.wait(0.3))
            self.assertEqual(guest_pairing.listed(), [])
        expecting.join(10)
        self.assertEqual([guest["state"] for guest in guest_pairing.listed()], ["expected"])

    def test_someone_denied_can_be_expected_again(self):
        self.ask()
        self.press("deny")
        self.expect()
        self.assertEqual(self.request("GET", "/v1/guests")[1].count(b"expected"), 1)
        self.assertIn("code", self.ask())
        self.press("allow")
        self.assertTrue(guest_pairing.is_approved(VISITOR))

    def deny(self):
        self.ask()
        self.press("deny")

    def test_a_deny_comes_back_when_nobody_uses_the_code_or_allows_it(self):
        self.deny()
        for times in range(2):
            with self.subTest(times=times):
                self.expect()
                self.now += guest_pairing.DAY_SECONDS
                self.assertEqual([guest["state"] for guest in guest_pairing.listed()], ["denied"])
                self.assertEqual(self.ask(), {"state": "denied"})
        self.expect()
        self.assertIn("code", self.ask())
        self.now += guest_pairing.CODE_LASTS_SECONDS
        self.ask(OTHER)
        self.assertEqual(self.ask(), {"state": "denied"})
        self.assertFalse(guest_pairing.is_approved(VISITOR))

    def test_only_a_remove_or_an_allow_lifts_a_deny(self):
        self.deny()
        self.expect()
        self.ask()
        self.press("allow")
        self.assertEqual(self.ask(), {"state": "approved"})
        guest_pairing.remove(VISITOR)
        self.expect()
        self.now += guest_pairing.DAY_SECONDS
        self.assertEqual(guest_pairing.listed(), [])
        self.assertIn("code", self.ask())

    def test_a_denied_person_whose_code_ran_out_takes_no_place_from_others(self):
        for number in range(guest_pairing.MOST_WAITING):
            person = f"whatsapp:44790090{number:04}"
            self.ask(person)
            self.press("deny")
            self.expect(person)
            self.ask(person)
        self.now += guest_pairing.CODE_LASTS_SECONDS
        self.assertIn("code", self.ask())

    def test_a_database_from_before_keeps_its_denials(self):
        with store.connect() as connection:
            connection.execute("DROP TABLE guest_people")
            connection.execute("CREATE TABLE guest_people (person TEXT PRIMARY KEY, state TEXT NOT NULL, task_id INTEGER, "
                               "asked REAL NOT NULL, expires REAL NOT NULL)")
            connection.execute("INSERT INTO guest_people VALUES (?, 'denied', NULL, 1, 2)", (VISITOR,))
        for _ in range(2):
            guest_pairing.init()
        self.expect()
        self.now += guest_pairing.DAY_SECONDS
        self.assertEqual(self.ask(), {"state": "denied"})

    def test_expecting_a_guest_or_someone_with_a_code_changes_nothing(self):
        self.ask()
        self.assertEqual(self.expect(), {"state": "waiting"})
        self.press("allow")
        self.assertEqual((self.expect(), self.ask()), ({"state": "approved"}, {"state": "approved"}))

    def test_someone_removed_is_no_longer_expected(self):
        self.expect()
        guest_pairing.remove(VISITOR)
        self.use_up_the_day()


class Deciding(Guests):
    def test_nothing_reaches_the_model_or_memory_before_the_owner_allows_it(self):
        for prepare in (lambda: None, self.ask):
            prepare()
            status, _ = self.chat(text="Remember that I live in Leeds")
            self.assertEqual(status, 409)
        self.assertEqual((self.sent, group_memory.exported()), ([], []))
        self.press("allow")
        status, answer = self.chat()
        self.assertEqual((status, answer["reply"]), (200, self.written))
        self.assertEqual(self.ask(), {"state": "approved"})

    def test_a_denied_person_stays_silent_until_they_are_removed(self):
        self.ask()
        self.assertEqual(self.press("deny")[1]["message"], guest_pairing.DENIED_RESULT)
        self.now += 5 * guest_pairing.DAY_SECONDS
        self.assertEqual(self.ask(), {"state": "denied"})
        self.assertEqual(self.chat()[0], 409)
        self.assertEqual(self.post("/v1/guests/remove", {"client": "whatsapp", "person": VISITOR}), (200, {"removed": True}))
        self.assertIn("code", self.ask())

    def test_a_card_decides_only_about_its_own_person(self):
        for answer, first_is_in in (("allow", True), ("deny", False)):
            with self.subTest(answer=answer):
                self.ask(VISITOR)
                first, = self.cards()
                self.now += 1
                self.ask(OTHER)
                self.press(answer, first)
                self.assertEqual((guest_pairing.is_approved(VISITOR), self.ask(OTHER)), (first_is_in, {"state": "waiting"}))
                self.assertEqual((group_memory.is_on(VISITOR), group_memory.is_on(OTHER)), (first_is_in, False))
                self.press("allow")
                self.assertEqual((guest_pairing.is_approved(VISITOR), guest_pairing.is_approved(OTHER)), (first_is_in, True))
                self.assertEqual((group_memory.is_on(VISITOR), group_memory.is_on(OTHER)), (first_is_in, True))
                guest_pairing.remove(VISITOR)
                guest_pairing.remove(OTHER)

    def test_someone_already_decided_about_is_not_decided_about_again(self):
        for first, state in (("allow", "approved"), ("deny", "denied")):
            with self.subTest(first=first):
                self.ask()
                task_id = self.cards()[-1]["task_id"]
                self.press(first)
                for decision in ("approve", "deny"):
                    guest_pairing.settle({"id": task_id, "waiting": {"decision": decision}})
                    self.assertEqual((self.ask(), group_memory.is_on(VISITOR)), ({"state": state}, state == "approved"))
                guest_pairing.remove(VISITOR)

    def test_an_older_card_decides_nothing_about_a_newer_code(self):
        self.ask()
        older = self.cards()[-1]["task_id"]
        self.press("deny")
        guest_pairing.expect(VISITOR)
        with unittest.mock.patch.object(store, "create_task", side_effect=OSError("disk full")), self.assertRaises(OSError):
            guest_pairing.ask(VISITOR)
        guest_pairing.settle({"id": older, "waiting": {"decision": "approve"}})
        self.assertFalse(guest_pairing.is_approved(VISITOR))
        self.assertFalse(group_memory.is_on(VISITOR))

    def test_the_answer_says_what_happened_and_needs_no_worker(self):
        self.ask()
        status, answer = self.press("allow")
        self.assertEqual((status, answer["message"]), (200, guest_pairing.APPROVED_RESULT))
        self.assertEqual(answer["card"]["line"], "Allowed by the iPhone app")
        self.assertEqual(store.list_tasks()[0]["status"], "done")

    def test_an_answer_left_by_a_restart_is_carried_out_by_the_worker(self):
        self.ask()
        with unittest.mock.patch.object(guest_pairing, "settle"), \
                unittest.mock.patch.object(store, "get_task", side_effect=lambda *a, real=store.get_task: {"result": "", **real(*a)}):
            self.press("allow")
        self.assertFalse(guest_pairing.is_approved(VISITOR))
        background_tasks.process_task(store.claim_next_task())
        self.assertTrue(guest_pairing.is_approved(VISITOR))

    def test_a_task_taken_before_its_card_is_up_decides_nothing(self):
        self.ask()
        task = store.list_tasks()[0]
        background_tasks.process_task({**task, "waiting": None})
        self.assertEqual(guest_pairing.ask(VISITOR), {"state": "waiting"})
        self.assertEqual(self.sent, [])

    def test_a_card_for_someone_removed_meanwhile_lets_nobody_in(self):
        self.ask()
        guest_pairing.remove(VISITOR)
        self.assertEqual(self.press("allow")[1]["message"], guest_pairing.GONE_RESULT)
        self.assertFalse(guest_pairing.is_approved(VISITOR))
        self.assertFalse(group_memory.is_on(VISITOR))

    def test_removing_a_guest_deletes_what_was_kept_and_shuts_them_out(self):
        self.approve()
        self.chat(text="Remember that I live in Leeds")
        self.assertEqual(group_memory.facts_for(VISITOR, VISITOR), ["I live in Leeds"])
        guest_pairing.remove(VISITOR)
        self.assertEqual((group_memory.exported(), self.chat()[0]), ([], 409))

    def test_the_owner_can_list_everyone(self):
        self.approve()
        self.ask(OTHER)
        status, body = self.request("GET", "/v1/guests")
        self.assertEqual((status, [(guest["person"], guest["state"]) for guest in json.loads(body)["guests"]]),
                         (200, [(VISITOR, "approved"), (OTHER, "waiting")]))

    def test_a_card_can_be_answered_from_whatsapp_too(self):
        self.ask()
        card, = self.cards()
        _, answer = self.post(f"/v1/allow-cards/{card['id']}/allow", {"via": "whatsapp"})
        self.assertEqual(answer["card"]["line"], "Allowed by WhatsApp")


class GuestLimits(Guests):
    def setUp(self):
        super().setUp()
        self.approve()

    def test_a_guest_turn_has_no_tools_and_nothing_about_the_owner(self):
        self.chat(text="What is your owner's boat called?")
        self.assertNotIn("tools", self.sent[-1])
        self.assertNotIn(OWNER_SECRET, self.prompt())
        self.assertIn("in a direct chat", self.prompt())

    def test_a_guest_is_not_told_that_others_read_along(self):
        self.chat(text="What is in your owner's calendar?")
        self.assertNotIn(group_chat.ONLY_IN_PRIVATE, self.prompt())

    def test_a_guest_with_a_picture_is_told_of_a_chat_and_not_of_a_group(self):
        body = self.body(VISITOR, VISITOR, "what is this?")
        body["messages"][-1]["came_with_a_picture"] = True
        reply = self.post("/v1/groups/chat", body)[1]["reply"]
        self.assertTrue(reply.startswith("I can't look at pictures or videos in a guest chat, so I only read your words."), reply)

    def test_the_owners_mark_opens_no_chat_of_someone_who_is_no_guest(self):
        self.assertEqual(self.chat(OTHER, from_owner=True)[0], 409)

    def test_nothing_of_a_guest_removed_during_the_answer_is_kept(self):
        def removed(*asked):
            guest_pairing.remove(VISITOR)
            return "Hello."

        with unittest.mock.patch.object(group_chat, "model_reply", side_effect=removed):
            self.assertEqual(self.chat()[1], {"reply": "Hello.", "keep_history": False})

    def test_a_guest_cannot_speak_in_the_chat_of_another(self):
        self.approve(OTHER)
        status, _ = self.post("/v1/groups/chat", self.body(OTHER, VISITOR, "what do you know about me"))
        self.assertEqual(status, 400)

    def test_guests_share_the_hourly_limit_of_a_group(self):
        with unittest.mock.patch.object(group_chat, "TURNS_PER_HOUR", 1):
            self.chat()
            self.assertEqual(self.chat()[1]["reply"], "I've answered a lot in this chat in the last hour, so I'm taking a break. Try again later.")

    def test_every_line_for_a_guest_speaks_of_a_chat_and_not_of_a_group(self):
        for name in GROUP_TEXTS:
            with self.subTest(name=name):
                text = getattr(group_chat, name)
                self.assertNotIn("group", group_chat.worded_for(VISITOR, text))
                self.assertEqual(group_chat.worded_for(test_group_memory.CLIMBERS, text), text)

    def test_a_kept_fact_is_shown_word_for_word(self):
        with unittest.mock.patch.object(group_memory, "facts_for", return_value=["I sing in this group"]):
            self.assertIn("- I sing in this group", self.chat(text="what do you know about me")[1]["reply"])


class Routes(Guests):
    def test_group_memory_cannot_be_used_to_let_a_guest_in(self):
        status, _ = self.post("/v1/groups/switch", {"client": "whatsapp", "group": VISITOR, "on": True})
        self.assertEqual((status, group_memory.is_on(VISITOR), self.chat()[0]), (400, False, 409))

    def test_odd_people_are_refused(self):
        for client, person in (("telegram", "telegram:447900900111"), ("whatsapp", "447900900111"), ("whatsapp", "whatsapp:12"),
                               ("whatsapp", "whatsapp:44790090011a"), ("whatsapp", None), ("whatsapp", f"{VISITOR}\n"), ("", VISITOR)):
            with self.subTest(client=client, person=person):
                self.assertEqual(self.post("/v1/guests/ask", {"client": client, "person": person})[0], 400)
        self.assertEqual(guest_pairing.listed(), [])

    def test_only_artys_own_key_may_ask_or_look(self):
        key = devices.DEVICE_KEY_PREFIX + "guest-pairing-test"
        store.add_device("phone", "192.0.2.5", devices.key_hash(key))
        for method, path in (("GET", "/v1/guests"), ("POST", "/v1/guests/ask"), ("POST", "/v1/guests/expect"), ("POST", "/v1/guests/remove")):
            with self.subTest(path=path):
                self.assertEqual(self.request(method, path, {} if method == "POST" else None, {"Authorization": f"Bearer {key}"})[0], 403)
            self.assertEqual(self.request(method, path, {} if method == "POST" else None, authorised=False)[0], 401)

    def test_an_unknown_route_is_not_found(self):
        self.assertEqual(self.post("/v1/guests/approve", {"client": "whatsapp", "person": VISITOR})[0], 404)


if __name__ == "__main__":
    unittest.main()
