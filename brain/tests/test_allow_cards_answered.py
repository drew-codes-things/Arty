import json
import sys
import threading
import time
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_review_brain import Server  # noqa: E402

import agent_loop  # noqa: E402
import allow_cards  # noqa: E402
import announcements  # noqa: E402
import background_tasks  # noqa: E402
import inbox_tidy  # noqa: E402
import remote_sessions  # noqa: E402
import store  # noqa: E402

RACERS = 12


def waiting_task(message="restart the web server"):
    task = store.create_task("Fix: web is down", "web went down.", "self-heal")
    card = allow_cards.hold_task_on_card(task["id"], {
        "kind": "approval", "message": message, "call": {"name": "homelab__restart_guest", "arguments": {"vmid": 1}}},
        status="waiting")
    return task["id"], card


def at_once(calls):
    start = threading.Barrier(len(calls))
    results = [None] * len(calls)

    def run(index, call):
        start.wait()
        results[index] = call()

    threads = [threading.Thread(target=run, args=(index, call)) for index, call in enumerate(calls)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    return results


class FirstAnswerWins(unittest.TestCase):
    def setUp(self):
        store.init()

    def test_one_answer_closes_the_card_and_names_who_answered(self):
        task_id, card_id = waiting_task()
        status, _ = background_tasks.decide_task(task_id, "approve", by="Telegram")
        card = store.get_allow_card(card_id)
        self.assertEqual(status, 200)
        self.assertEqual((card["state"], card["answered_by"]), (allow_cards.ALLOWED, "Telegram"))
        self.assertEqual(allow_cards.closed_line(card), "Allowed by Telegram")
        self.assertEqual(store.get_task(task_id)["status"], "queued")

    def test_a_second_answer_is_refused_politely(self):
        task_id, _ = waiting_task()
        background_tasks.decide_task(task_id, "deny", by="Discord")
        status, message = background_tasks.decide_task(task_id, "approve", by="the iPhone app")
        self.assertEqual(status, 409)
        self.assertIn("already denied by Discord", message)
        self.assertEqual(store.get_task(task_id)["waiting"]["decision"], "deny")

    def test_answers_racing_on_threads_close_it_exactly_once(self):
        task_id, card_id = waiting_task()
        calls = [lambda index=index: background_tasks.decide_task(task_id, "approve" if index % 2 else "deny", by=f"device {index}")
                 for index in range(RACERS)]
        results = at_once(calls)
        self.assertEqual(sum(1 for status, _ in results if status == 200), 1)
        winner = next(index for index, (status, _) in enumerate(results) if status == 200)
        card = store.get_allow_card(card_id)
        self.assertEqual(card["answered_by"], f"device {winner}")
        self.assertEqual(store.get_task(task_id)["waiting"]["decision"], "approve" if winner % 2 else "deny")

    def test_an_answer_racing_a_cancel_leaves_card_and_task_agreeing(self):
        for _ in range(5):
            task_id, card_id = waiting_task()
            approved, cancelled = at_once([lambda: background_tasks.decide_task(task_id, "approve", by="Telegram"),
                                           lambda: background_tasks.decide_task(task_id, "cancel")])
            card, task = store.get_allow_card(card_id), store.get_task(task_id)
            if approved[0] == 200:
                self.assertEqual(card["state"], allow_cards.ALLOWED)
                self.assertIn(task["status"], ("queued", "cancelled"))
            else:
                self.assertEqual((card["state"], task["status"]), (allow_cards.WITHDRAWN, "cancelled"))
                self.assertIn("withdrawn", approved[1])
            self.assertEqual(cancelled[0], 200)

    def test_an_old_card_from_an_earlier_question_cannot_be_replayed(self):
        task_id, old_card = waiting_task()
        background_tasks.decide_task(task_id, "approve", by="Telegram")
        new_card = allow_cards.hold_task_on_card(task_id, {"kind": "approval", "message": "restart the backup job",
                                                           "call": {"name": "homelab__restart_guest"}}, status="waiting")
        status, message = background_tasks.decide_task(task_id, "approve", by="Discord", card_id=old_card)
        self.assertEqual(status, 409)
        self.assertIn("already allowed by Telegram", message)
        self.assertEqual(store.get_allow_card(new_card)["state"], allow_cards.PENDING)

    def test_an_expired_card_cannot_be_answered_or_revived(self):
        task_id, card_id = waiting_task()
        with store.connect() as connection:
            connection.execute("UPDATE allow_cards SET expires = ? WHERE id = ?", (time.time() - 1, card_id))
        status, message = background_tasks.decide_task(task_id, "approve", by="Telegram")
        self.assertEqual(status, 410)
        self.assertIn("expired", message)
        allow_cards.feed(allow_cards.OWNER, 0, 0)
        self.assertEqual(store.get_allow_card(card_id)["state"], allow_cards.EXPIRED)
        self.assertEqual(background_tasks.decide_task(task_id, "approve", by="Telegram")[0], 410)

    def test_a_card_belongs_to_its_owner_only(self):
        _, card_id = waiting_task()
        self.assertIsNone(allow_cards.owned_card(card_id, "another account"))
        self.assertIsNone(allow_cards.owned_card("not-a-card-id", allow_cards.OWNER))
        self.assertIsNotNone(allow_cards.owned_card(card_id, allow_cards.OWNER))

    def test_closing_a_card_tells_the_apps_through_their_feed(self):
        task_id, _ = waiting_task()
        before = store.latest_announcement_id()
        background_tasks.decide_task(task_id, "approve", by="Telegram")
        answered = [item for item in store.list_announcements(before) if item["kind"] == "answered"]
        self.assertEqual([(item["task_id"], item["category"]) for item in answered], [(task_id, "approvals")])
        self.assertTrue(answered[0]["message"].startswith("Allowed by Telegram: restart the web server"))

    def test_a_task_waiting_from_before_cards_gets_one_when_answered(self):
        task = store.create_task("Old", "old", "self-heal")
        store.update_task(task["id"], status="waiting", waiting={"kind": "approval", "message": "restart", "call": {"name": "x"}})
        self.assertEqual(background_tasks.decide_task(task["id"], "approve", by="Telegram")[0], 200)
        self.assertEqual(store.newest_task_card(task["id"])["answered_by"], "Telegram")

    def test_who_answered_is_a_label_never_a_key(self):
        main = remote_sessions.Caller(remote_sessions.MAIN_KEY_ID, allow_cards.MAIN_KEY_LABEL, True)
        phone = remote_sessions.Caller("device:3", "Pixel 9", False)
        self.assertEqual(allow_cards.answer_label(main, "telegram"), "Telegram")
        self.assertEqual(allow_cards.answer_label(phone, "android"), "the Android app (Pixel 9)")
        self.assertEqual(allow_cards.answer_label(phone, "made-up <b>"), "Pixel 9")
        self.assertEqual(allow_cards.answer_label(main, None), allow_cards.MAIN_KEY_LABEL)

    def test_a_device_named_like_the_main_key_still_answers_as_that_device(self):
        lookalike = remote_sessions.Caller("device:4", allow_cards.MAIN_KEY_LABEL, False)
        self.assertEqual(allow_cards.answer_label(lookalike, "telegram"), f"Telegram ({allow_cards.MAIN_KEY_LABEL})")
        self.assertEqual(allow_cards.answer_label(lookalike, None), allow_cards.MAIN_KEY_LABEL)



def past_due(card_id):
    with store._cards_connection() as connection:
        connection.execute("UPDATE allow_cards SET expires = ? WHERE id = ?", (time.time() - 1, card_id))


class ExpiryAndTiming(unittest.TestCase):
    def setUp(self):
        store.init()

    def test_a_task_whose_card_expires_stops_waiting_and_records_the_step_as_not_run(self):
        task_id, card_id = waiting_task("restart the print server")
        store.update_task(task_id, history={"messages": [{"role": "user", "content": "web went down."}]})
        past_due(card_id)
        before = store.latest_announcement_id()
        allow_cards.feed(allow_cards.OWNER, 0, 0)
        task = store.get_task(task_id)
        self.assertEqual((task["status"], task["waiting"]), ("cancelled", None))
        self.assertTrue(task["result"].startswith("Not done: nobody answered"))
        last = task["history"]["messages"][-1]
        self.assertEqual((last["tool_name"], last["content"]), ("homelab__restart_guest", allow_cards.EXPIRED_RESULT))
        self.assertFalse(agent_loop.acted(last))
        told = [item["message"] for item in store.list_announcements(before) if item["kind"] == "answered"]
        self.assertEqual(told, ["Expired: restart the print server"])
        self.assertEqual(background_tasks.decide_task(task_id, "approve", by="Telegram", card_id=card_id)[0], 410)

    def test_an_expiring_card_never_ends_a_task_that_already_moved_on(self):
        task_id, old_card = waiting_task()
        background_tasks.decide_task(task_id, "approve", by="Telegram")
        new_card = allow_cards.hold_task_on_card(task_id, {"kind": "approval", "message": "restart the backup job",
                                                           "call": {"name": "homelab__restart_guest"}}, status="waiting")
        with store._cards_connection() as connection:
            connection.execute("UPDATE allow_cards SET state = 'pending', expires = ? WHERE id = ?", (time.time() - 1, old_card))
        allow_cards.expire_due()
        task = store.get_task(task_id)
        self.assertEqual((task["status"], task["waiting"]["card"]), ("waiting", new_card))
        self.assertEqual(store.get_allow_card(new_card)["state"], allow_cards.PENDING)

    def test_a_press_the_moment_a_card_appears_is_answered_not_refused(self):
        pressed = []

        def answer_at_once():
            if pressed:
                return
            card = store.allow_cards_after(store.latest_allow_card_version() - 1, allow_cards.OWNER)[-1]
            pressed.append(None)
            pressed[0] = background_tasks.decide_task(card["task_id"], "approve", by="Telegram", card_id=card["id"])
        change = inbox_tidy.Change("m1", "archive", "", "news@shop.example", "Shop", "Sale")
        run = types.SimpleNamespace(services=types.SimpleNamespace(send=lambda *args, **kwargs: None), state={})
        with unittest.mock.patch.object(allow_cards, "tell_followers", answer_at_once):
            inbox_tidy.open_card(run, [change])
        self.assertEqual(pressed[0][0], 200, pressed)
        self.assertEqual(store.get_task(run.state["open_task"])["status"], "queued")

    def test_a_wait_is_a_finite_number_of_seconds_up_to_the_limit(self):
        for bad in ("nan", "inf", "-inf", "soon"):
            with self.assertRaises(ValueError):
                announcements.wait_seconds(bad)
        self.assertEqual(announcements.wait_seconds("99"), announcements.ANNOUNCEMENT_WAIT_SECONDS)
        self.assertEqual(announcements.wait_seconds("-3"), 0.0)
        self.assertEqual(announcements.wait_seconds(2.5), 2.5)


class FeedAndAnswersOverHttp(Server):
    def test_a_wait_that_is_not_a_finite_number_is_refused_on_both_feeds(self):
        for path in ("/v1/allow-cards", "/v1/announcements"):
            for wait in ("nan", "inf", "-inf"):
                self.assertEqual(self.request("GET", f"{path}?after=0&wait={wait}", seconds=10)[0], 400, (path, wait))

    def test_the_feed_shows_a_new_card_then_who_answered_it(self):
        _, last = allow_cards.feed(allow_cards.OWNER, 0, 0)
        task_id, card_id = waiting_task()
        status, body = self.request("GET", f"/v1/allow-cards?after={last}&wait=0")
        cards = json.loads(body)["cards"]
        self.assertEqual(status, 200)
        self.assertEqual([(card["id"], card["state"], card["task_id"]) for card in cards], [(card_id, "pending", task_id)])
        self.assertNotIn("owner", cards[0])
        status, body = self.request("POST", f"/v1/allow-cards/{card_id}/allow", body={"via": "telegram"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["card"]["line"], "Allowed by Telegram")
        status, body = self.request("GET", f"/v1/allow-cards?after={json.loads(self.request('GET', '/v1/allow-cards')[1])['last'] - 1}")
        self.assertEqual(json.loads(body)["cards"][-1]["state"], "allowed")

    def test_a_long_poll_wakes_when_another_device_answers(self):
        task_id, card_id = waiting_task()
        _, last = allow_cards.feed(allow_cards.OWNER, 0, 0)
        answered = threading.Timer(0.3, lambda: background_tasks.decide_task(task_id, "deny", by="Discord"))
        answered.start()
        self.addCleanup(answered.cancel)
        started = time.monotonic()
        status, body = self.request("GET", f"/v1/allow-cards?after={last}&wait=10")
        self.assertEqual(status, 200)
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(json.loads(body)["cards"][0]["line"], "Denied by Discord")

    def test_a_second_answer_over_http_is_a_polite_409(self):
        _, card_id = waiting_task()
        self.assertEqual(self.request("POST", f"/v1/allow-cards/{card_id}/deny", body={"via": "discord"})[0], 200)
        status, body = self.request("POST", f"/v1/allow-cards/{card_id}/allow", body={"via": "telegram"})
        self.assertEqual(status, 409)
        self.assertIn("already denied by Discord", json.loads(body)["message"])

    def test_the_task_route_names_the_device_that_answered(self):
        task_id, card_id = waiting_task()
        status, _ = self.request("POST", f"/v1/tasks/{task_id}/approve", body={"via": "iphone"})
        self.assertEqual(status, 200)
        self.assertEqual(store.get_allow_card(card_id)["answered_by"], "the iPhone app")

    def test_made_up_or_unknown_card_ids_are_not_found(self):
        for card_id in ("0123456789abcdef", "../../tasks/1", "x" * 16):
            status, _ = self.request("POST", f"/v1/allow-cards/{card_id}/allow", body={})
            self.assertIn(status, (400, 404), card_id)

    def test_a_card_of_another_owner_is_not_found(self):
        card = store.add_allow_card(allow_cards.new_card_id(), "someone else", allow_cards.TASK_KIND, "send", time.time() + 60, task_id=1)
        status, _ = self.request("POST", f"/v1/allow-cards/{card['id']}/allow", body={})
        self.assertEqual(status, 404)
        self.assertEqual(store.get_allow_card(card["id"])["state"], allow_cards.PENDING)

    def test_the_feed_needs_a_key(self):
        self.assertEqual(self.request("GET", "/v1/allow-cards", authorised=False)[0], 401)
        self.assertEqual(self.request("POST", "/v1/allow-cards/0123456789abcdef/allow", body={}, authorised=False)[0], 401)

    def test_a_notification_link_answer_is_labelled_as_one(self):
        task_id, card_id = waiting_task()
        token = store.get_task(task_id)["token"]
        status, _ = self.request("POST", f"/hooks/tasks/{task_id}/approve?token={token}", authorised=False)
        self.assertEqual(status, 200)
        self.assertEqual(store.get_allow_card(card_id)["answered_by"], allow_cards.NOTIFICATION_LINK_LABEL)


if __name__ == "__main__":
    unittest.main()
