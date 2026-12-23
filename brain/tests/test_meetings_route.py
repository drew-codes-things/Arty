import http.client
import json
import select
import socket
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_brain import KEY, Server  # noqa: E402

import brain  # noqa: E402
import media  # noqa: E402
import meetings  # noqa: E402
import web_app_tools  # noqa: E402

SOUND = b"made up sound"
ANSWER_WITHIN_TRIES = 100
TRY_SECONDS = 0.1
HEARD = "[00:05] Speaker 1: I'll send the budget."


class MeetingRoutes(Server):
    def setUp(self):
        super().setUp()
        meetings.init()

    def ask(self, method, path, body=None, status=200, **options):
        found, answer = self.request(method, path, body=body, **options)
        self.assertEqual(status, found, answer)
        return json.loads(answer)

    def send_sound(self, path, headers=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=60)
        self.addCleanup(connection.close)
        connection.request("POST", path, body=SOUND, headers={"Authorization": f"Bearer {KEY}", **(headers or {})})
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_a_meeting_from_start_to_note(self):
        started = self.ask("POST", "/v1/meetings", {"consent": True, "title": "Budget"}, status=201)
        self.assertEqual((meetings.CONSENT_REMINDER, meetings.RECORDING_LAW_NOTE),
                         (started["consent_reminder"], started["recording_law_note"]))
        path = f"/v1/meetings/{started['id']}"
        with mock.patch.object(media, "transcribe_in_memory", return_value=f"(language: en)\n{HEARD}") as heard:
            status, piece = self.send_sound(f"{path}/audio?part=1&start=60")
        self.assertEqual((200, "[01:05] Speaker 1: I'll send the budget."), (status, piece["text"]))
        self.assertEqual(SOUND, heard.call_args.args[0])
        self.assertEqual("queued", self.ask("POST", f"{path}/stop", {}, status=202)["status"])
        self.assertEqual(409, self.send_sound(f"{path}/audio?part=2&start=90")[0])
        with mock.patch.object(web_app_tools, "is_set_up", return_value=False):
            self.assertTrue(meetings.work_through_one(lambda prompt, json_mode=False: '{"items": []}', mock.Mock()))
        self.assertIn("I'll send the budget", self.ask("GET", path)["note"])
        self.assertIn(started["id"], [meeting["id"] for meeting in self.ask("GET", "/v1/meetings")["meetings"]])
        self.ask("DELETE", path)
        self.ask("GET", path, status=404)

    def answer_to_a_slow_piece(self, path, sent_each_try):
        with socket.create_connection(self.server.server_address, timeout=60) as phone:
            phone.sendall(f"POST {path}/audio?part=1&start=0 HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {KEY}\r\n"
                          "Content-Length: 5000\r\n\r\n".encode())
            for _ in range(ANSWER_WITHIN_TRIES):
                if select.select([phone], [], [], TRY_SECONDS)[0]:
                    return phone.recv(5000).decode()
                phone.sendall(sent_each_try)
        return "no answer"

    def test_a_piece_that_stalls_or_drips_in_is_given_up_after_one_deadline(self):
        path = f"/v1/meetings/{meetings.start({'consent': True})['id']}"
        timeouts, send_json = [], brain.Handler.send_json

        def answered(handler, *arguments, **options):
            timeouts.append(handler.connection.gettimeout())
            return send_json(handler, *arguments, **options)
        with mock.patch.object(meetings, "PIECE_ARRIVES_SECONDS", 0.5), mock.patch.object(brain.Handler, "send_json", answered):
            for sent_each_try in (b"", b"x"):
                with self.subTest(sent_each_try=sent_each_try):
                    self.assertRegex(self.answer_to_a_slow_piece(path, sent_each_try), r"\AHTTP/1\.\d 400 ")
        self.assertEqual([brain.REQUEST_IDLE_SECONDS] * 2, timeouts)

    def test_no_consent_no_meeting(self):
        for body in ({}, {"consent": "yes"}):
            refused = self.ask("POST", "/v1/meetings", body, status=400)
            self.assertIn(meetings.CONSENT_REMINDER, refused["error"]["message"])

    def test_only_the_owners_keys_reach_a_meeting(self):
        made = self.ask("POST", "/v1/meetings", {"consent": True}, status=201)["id"]
        routes = (("GET", "/v1/meetings"), ("POST", "/v1/meetings"), ("GET", f"/v1/meetings/{made}"),
                  ("POST", f"/v1/meetings/{made}/stop"), ("POST", f"/v1/meetings/{made}/audio?part=1&start=0"),
                  ("DELETE", f"/v1/meetings/{made}"))
        for method, path in routes:
            with self.subTest(method=method, path=path):
                self.ask(method, path, status=401, authorised=False)
                self.ask(method, path, status=403, headers={brain.OTHER_ACCOUNT_HEADER: brain.OTHER_ACCOUNT_MARK})
        self.assertEqual("recording", self.ask("GET", f"/v1/meetings/{made}")["status"])


if __name__ == "__main__":
    unittest.main()
