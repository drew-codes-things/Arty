import json
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_brain import KEY, Server  # noqa: E402

import allow_cards  # noqa: E402
import brain  # noqa: E402
import device_presence  # noqa: E402
import devices  # noqa: E402
import group_chat  # noqa: E402
import share_links  # noqa: E402
import store  # noqa: E402

PHONE, TABLET = device_presence.Device("device:1", "Pixel 9"), device_presence.Device("device:2", "Tablet")
QUESTION = "restart the web server"
WAIT_SECONDS = 10


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class WhichDeviceIsHeld(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.presence = device_presence.Presence(self.clock)

    def test_nobody_until_a_device_says_so(self):
        self.assertIsNone(self.presence.held())

    def test_the_device_touched_last_is_the_one(self):
        self.presence.note(PHONE, 0)
        self.presence.note(TABLET, 0)
        self.assertEqual(self.presence.held(), TABLET)
        self.presence.note(PHONE, 0)
        self.assertEqual(self.presence.held(), PHONE)

    def test_a_late_message_about_an_earlier_touch_does_not_take_over(self):
        self.presence.note(PHONE, 0)
        self.presence.note(TABLET, 30)
        self.assertEqual(self.presence.held(), PHONE)

    def test_a_device_put_down_is_no_longer_held(self):
        self.presence.note(PHONE, 0)
        self.clock.now += device_presence.IN_USE_SECONDS
        self.assertIsNone(self.presence.held())

    def test_a_device_that_says_it_was_left_gives_way_to_the_one_before(self):
        self.presence.note(TABLET, 5)
        self.presence.note(PHONE, 0)
        self.presence.forget(PHONE.id)
        self.assertEqual(self.presence.held(), TABLET)


class Devices(Server):
    def setUp(self):
        super().setUp()
        share_links.init()
        with store.connect() as connection:
            connection.executescript(store.ALLOW_CARDS_SCHEMA)
            connection.execute("DELETE FROM allow_cards")
        patcher = unittest.mock.patch.object(device_presence, "presence", device_presence.Presence())
        patcher.start()
        self.addCleanup(patcher.stop)
        self.phone, self.phone_id = self.linked("Pixel 9")
        self.tablet, _ = self.linked("Tablet")

    def linked(self, name):
        key = devices.new_device_key()
        return key, store.add_device(name, "192.0.2.50", devices.key_hash(key))

    def ask(self, method, path, body=None, key=KEY):
        status, sent = self.request(method, path, body, {"Authorization": f"Bearer {key}"}, authorised=False)
        return status, json.loads(sent)

    def in_use(self, key, **fields):
        return self.ask("POST", "/v1/device/in-use", {"in_use": True, **fields}, key)

    def waiting_card(self):
        task = store.create_task("Fix it", "fix it", "self-heal")
        return allow_cards.hold_task_on_card(task["id"], {"kind": "approval", "message": QUESTION, "call": {"name": "x"}},
                                             status="waiting")

    def offers(self, key, via=""):
        cards = self.ask("GET", f"/v1/allow-cards?after=0&via={via}", key=key)[1]["cards"]
        return [(card["offer"], card["offered_to"]) for card in cards]


class SayingItIsInUse(Devices):
    def test_the_answer_says_which_device_is_held_and_for_how_long(self):
        status, told = self.in_use(self.phone)
        self.assertEqual((status, told), (200, {"in_use": True, "device_in_use": "Pixel 9", "cards": [],
                                                "lasts_seconds": device_presence.IN_USE_SECONDS}))

    def test_nothing_but_the_time_is_taken(self):
        for extra in ({"location": "home"}, {"text": "hello"}, {"app": "mail"}):
            self.assertEqual(self.in_use(self.phone, **extra)[0], 400, extra)
        self.assertIsNone(device_presence.presence.held())

    def test_a_bad_time_or_a_missing_yes_is_refused(self):
        for bad in ({"seconds_ago": -1}, {"seconds_ago": "now"}, {"seconds_ago": True}, {"seconds_ago": None}, {"in_use": "yes"}):
            self.assertEqual(self.in_use(self.phone, **bad)[0], 400, bad)

    def test_arty_s_own_key_has_to_say_which_device_it_is(self):
        self.assertEqual(self.in_use(KEY)[0], 400)
        self.assertEqual(self.in_use(KEY, via="telegram")[0], 400)
        self.assertEqual(self.in_use(KEY, via="desktop")[1]["device_in_use"], "Arty Desktop")

    def test_a_removed_device_is_not_held_any_more(self):
        self.in_use(self.phone)
        self.ask("DELETE", f"/v1/devices/{self.phone_id}")
        self.assertIsNone(device_presence.presence.held())
        self.assertEqual(self.in_use(self.phone)[0], 401)
        self.assertIsNone(device_presence.presence.held())

    def test_a_group_and_another_account_never_feed_it(self):
        self.assertEqual(self.request("POST", "/v1/device/in-use", {"in_use": True, "via": "desktop"},
                                      {brain.OTHER_ACCOUNT_HEADER: "1"})[0], 403)
        self.assertEqual(self.ask("POST", "/v1/device/in-use", {"in_use": True, "via": "desktop", group_chat.SPEAKER: "Sam"})[0], 400)
        self.assertIsNone(device_presence.presence.held())

    def test_a_device_removed_while_it_says_so_is_not_held(self):
        note = device_presence.note_in_use

        def removed_meanwhile(caller, request):
            self.ask("DELETE", f"/v1/devices/{self.phone_id}")
            return note(caller, request)
        with unittest.mock.patch.object(device_presence, "note_in_use", side_effect=removed_meanwhile):
            self.assertEqual(self.in_use(self.phone)[0], 401)
        self.assertIsNone(device_presence.presence.held())

    def test_the_log_names_no_device(self):
        with self.assertLogs("brain", "INFO") as logged:
            self.in_use(self.phone)
        self.assertNotIn("Pixel", "\n".join(logged.output))


class TheCardGoesToTheHeldDeviceFirst(Devices):
    def test_it_is_offered_there_and_stays_visible_on_the_others(self):
        self.in_use(self.phone)
        self.waiting_card()
        self.assertEqual(self.offers(self.phone), [("here", "Pixel 9")])
        self.assertEqual(self.offers(self.tablet), [("elsewhere", "Pixel 9")])
        self.assertEqual(self.offers(KEY), [("elsewhere", "Pixel 9")])

    def test_with_no_device_in_use_it_is_offered_everywhere(self):
        self.waiting_card()
        self.assertEqual(self.offers(self.phone), [("everywhere", None)])
        self.assertEqual(self.offers(self.tablet), [("everywhere", None)])

    def test_picking_up_another_device_brings_the_waiting_card_there(self):
        self.in_use(self.phone)
        card = self.waiting_card()
        told = self.in_use(self.tablet)[1]
        self.assertEqual([(shown["id"], shown["offer"]) for shown in told["cards"]], [(card, "here")])
        self.assertEqual(self.offers(self.phone), [("elsewhere", "Tablet")])

    def test_arty_s_own_key_is_told_apart_by_via(self):
        self.in_use(KEY, via="desktop")
        self.waiting_card()
        self.assertEqual(self.offers(KEY, "desktop"), [("here", "Arty Desktop")])
        self.assertEqual(self.offers(KEY, "iphone"), [("elsewhere", "Arty Desktop")])

    def test_the_other_device_may_answer_and_the_held_one_sees_who_did(self):
        self.in_use(self.phone)
        card, before = self.waiting_card(), store.latest_allow_card_version()
        found = []
        waiting = threading.Thread(target=lambda: found.append(self.ask("GET", f"/v1/allow-cards?after={before}&wait=8", key=self.phone)))
        waiting.start()
        time.sleep(0.3)
        started = time.monotonic()
        self.assertEqual(self.ask("POST", f"/v1/allow-cards/{card}/deny", {"via": "android"}, self.tablet)[0], 200)
        waiting.join(WAIT_SECONDS)
        self.assertLess(time.monotonic() - started, 2)
        settled = found[0][1]["cards"][0]
        self.assertEqual((settled["state"], settled["line"], settled["offer"]), ("denied", "Denied by the Android app (Tablet)", None))
        self.assertEqual(self.in_use(self.phone)[1]["cards"], [])

    def test_two_answers_at_the_same_moment_give_one_result(self):
        card = self.waiting_card()
        gate, statuses = threading.Barrier(2), []

        def answer(key, word):
            gate.wait()
            statuses.append(self.ask("POST", f"/v1/allow-cards/{card}/{word}", {"via": "android"}, key)[0])

        both = [threading.Thread(target=answer, args=pair) for pair in ((self.phone, "allow"), (self.tablet, "deny"))]
        for thread in both:
            thread.start()
        for thread in both:
            thread.join(WAIT_SECONDS)
        self.assertEqual(sorted(statuses), [200, 409])

    def test_being_held_is_no_answer_and_does_not_open_the_answer_route(self):
        self.in_use(self.phone)
        card = self.waiting_card()
        self.assertEqual(self.ask("POST", f"/v1/allow-cards/{card}/allow", {}, self.phone)[0], 403)
        self.assertEqual(store.get_allow_card(card)["state"], allow_cards.PENDING)

    def test_a_device_that_is_not_the_held_one_gets_no_cards(self):
        self.waiting_card()
        self.in_use(self.tablet)
        for late_or_left in ({"seconds_ago": 60}, {"in_use": False}):
            told = self.in_use(self.phone, **late_or_left)[1]
            self.assertEqual((told["in_use"], told["device_in_use"], told["cards"]), (False, "Tablet", []), late_or_left)

    def test_an_expired_card_is_not_offered(self):
        card = self.waiting_card()
        with store.connect() as connection:
            connection.execute("UPDATE allow_cards SET expires = ? WHERE id = ?", (time.time() - 1, card))
        self.assertEqual(self.in_use(self.phone)[1]["cards"], [])


if __name__ == "__main__":
    unittest.main()
