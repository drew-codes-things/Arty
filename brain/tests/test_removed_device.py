import http.client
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

from test_review_brain import Server  # noqa: E402

import allow_cards  # noqa: E402
import brain  # noqa: E402
import devices  # noqa: E402
import keepalive  # noqa: E402
import share_links  # noqa: E402
import signed_out  # noqa: E402
import store  # noqa: E402

WAIT_SECONDS = 5
SETTLE_SECONDS = 0.3
SECRET_TEXT = "restart the garden server"
EARLY, LATE = "The first words. ", "The words after the removal."


def linked_device(name="Pixel 9"):
    key = devices.new_device_key()
    return key, store.add_device(name, "192.0.2.50", devices.key_hash(key))


def waiting_card(text=SECRET_TEXT):
    task = store.create_task("Fix it", "fix it", "self-heal")
    return allow_cards.hold_task_on_card(task["id"], {"kind": "approval", "message": text, "call": {"name": "x"}}, status="waiting")


class RemovedDevice(Server):
    def setUp(self):
        super().setUp()
        share_links.init()
        self.key, self.device_id = linked_device()

    def as_device(self):
        return {"Authorization": f"Bearer {self.key}"}

    def remove(self):
        self.assertEqual(self.request("DELETE", f"/v1/devices/{self.device_id}")[0], 200)

    def in_background(self, work):
        found = []
        thread = threading.Thread(target=lambda: found.append(work()), daemon=True)
        thread.start()
        time.sleep(SETTLE_SECONDS)
        return thread, found


class ADeviceRemovedWhileItWaits(RemovedDevice):
    def test_a_card_raised_after_the_removal_never_reaches_its_open_request(self):
        after = store.latest_allow_card_version()
        thread, found = self.in_background(lambda: self.request(
            "GET", f"/v1/allow-cards?after={after}&wait=5", headers=self.as_device(), authorised=False))
        self.remove()
        waiting_card()
        thread.join(WAIT_SECONDS * 2)
        status, body = found[0]
        self.assertEqual(status, 401)
        self.assertNotIn(SECRET_TEXT, body.decode())

    def test_an_update_after_the_removal_never_reaches_its_open_request(self):
        after = store.latest_announcement_id()
        thread, found = self.in_background(lambda: self.request(
            "GET", f"/v1/announcements?after={after}&wait=5", headers=self.as_device(), authorised=False))
        self.remove()
        brain.record_announcement("Reminder", SECRET_TEXT, [], False)
        thread.join(WAIT_SECONDS * 2)
        self.assertEqual(found[0][0], 401)
        self.assertNotIn(SECRET_TEXT, found[0][1].decode())

    def test_a_request_whose_body_comes_after_the_removal_does_nothing(self):
        body = json.dumps({"instructions": "copy the files"}).encode()
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=WAIT_SECONDS)
        self.addCleanup(connection.close)
        connection.putrequest("POST", "/v1/tasks")
        for name, value in {**self.as_device(), "Content-Length": str(len(body))}.items():
            connection.putheader(name, value)
        connection.endheaders()
        time.sleep(SETTLE_SECONDS)
        before = store.list_tasks()
        self.remove()
        connection.send(body)
        self.assertEqual(connection.getresponse().status, 401)
        self.assertEqual(store.list_tasks(), before)

    def test_another_device_still_gets_the_card(self):
        other, _ = linked_device("Tablet")
        after = store.latest_allow_card_version()
        self.remove()
        waiting_card()
        status, body = self.request("GET", f"/v1/allow-cards?after={after}", headers={"Authorization": f"Bearer {other}"},
                                    authorised=False)
        self.assertEqual((status, json.loads(body)["cards"][0]["text"]), (200, SECRET_TEXT))


class AReplyStopsAtTheRemoval(RemovedDevice):
    def test_the_words_written_after_the_removal_are_not_sent(self):
        reached, release = threading.Event(), threading.Event()

        def turn(messages, *_, on_text=None, **__):
            on_text(EARLY)
            reached.set()
            release.wait(WAIT_SECONDS)
            on_text(LATE)
            return EARLY + LATE, [], {}, None

        body = {"messages": [{"role": "user", "content": "tell me a story"}], "stream": True}
        with unittest.mock.patch.object(brain, "run_turn", turn):
            thread, found = self.in_background(lambda: self.request("POST", "/v1/chat/completions", body, self.as_device(),
                                                                    authorised=False))
            self.assertTrue(reached.wait(WAIT_SECONDS))
            self.remove()
            release.set()
            thread.join(WAIT_SECONDS * 2)
        sent = found[0][1].decode()
        self.assertIn(EARLY.strip(), sent)
        self.assertNotIn(LATE, sent)


    def test_a_turn_picked_up_as_a_stream_stops_there_too(self):
        reached, release = threading.Event(), threading.Event()

        def turn(messages, *_, on_text=None, **__):
            on_text(EARLY)
            reached.set()
            release.wait(WAIT_SECONDS)
            on_text(LATE)
            return EARLY + LATE, [], {}, None

        body = {"messages": [{"role": "user", "content": "tell me a story"}], "chat_id": "chat-1", "turn_id": "turn-removed-1"}
        with unittest.mock.patch.object(brain, "run_turn", turn), unittest.mock.patch.object(brain, "chat_jobs", brain.ChatJobs()):
            self.assertEqual(self.request("POST", "/v1/chat/jobs", body)[0], 202)
            self.assertTrue(reached.wait(WAIT_SECONDS))
            thread, found = self.in_background(lambda: self.request("POST", "/v1/chat/completions", {**body, "stream": True},
                                                                    self.as_device(), authorised=False))
            self.remove()
            release.set()
            thread.join(WAIT_SECONDS * 2)
        sent = found[0][1].decode()
        self.assertIn(EARLY.strip(), sent)
        self.assertNotIn(LATE, sent)


class WhoIsGone(unittest.TestCase):
    def test_only_the_removed_key_is_gone(self):
        key, other = devices.new_device_key(), devices.new_device_key()
        signed_out.note(devices.key_hash(key))
        self.assertTrue(signed_out.is_key_gone(f"Bearer {key}"))
        self.assertFalse(signed_out.is_key_gone(f"Bearer {other}"))
        self.assertFalse(signed_out.is_key_gone("Bearer not-a-device-key"))

    def test_a_stream_that_may_not_send_closes(self):
        pipe, allowed = unittest.mock.Mock(), [True]
        stream = keepalive.Stream(pipe, may_send=lambda: allowed[0])
        self.assertTrue(stream.write(b"one"))
        allowed[0] = False
        self.assertFalse(stream.write(b"two"))
        self.assertFalse(stream.open)
        pipe.write.assert_called_once_with(b"one")


if __name__ == "__main__":
    unittest.main()
