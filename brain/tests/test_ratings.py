import http.client
import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_review_brain import KEY, Server  # noqa: E402

import brain  # noqa: E402
import connections  # noqa: E402
import models  # noqa: E402
import only_talks  # noqa: E402
import ratings  # noqa: E402
import store  # noqa: E402

API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"
PRIVATE_MODEL = "nova-private:latest"
REMOTE_MODEL = f"{models.REMOTE_PREFIX}atlas"


def archived(*turns):
    turns = [(user, reply, tools, REMOTE_MODEL if model == "REMOTE_MODEL" else model) for user, reply, tools, model in turns]
    folder = Path(tempfile.mkdtemp(prefix="arty-ratings-archive-"))
    start = datetime(2026, 12, 3, 9, 0)
    lines = [json.dumps({"time": (start + timedelta(minutes=number)).isoformat(timespec="seconds"), "user": user, "assistant": reply,
                         "tools": tools, "model": model})
             for number, (user, reply, tools, model) in enumerate(turns)]
    (folder / "2026-12.jsonl").write_text("\n".join(lines) + "\n")
    return {"conversations_dir": str(folder)}


TURNS = archived(
    ("what's 2+2", "4.", [], "bonsai"),
    ("say done", "Done.", [], "bonsai"),
    ("and again", "Done.", [], "bonsai"),
    ("tell me a joke", "Why did the robot cross the road? It was programmed to.", [], "bonsai"),
    ("my wifi password is hunter2, remember", "I won't keep passwords.", [], "bonsai"),
    ("the api key is ab12cd34ef56ab12cd34ef56ab12cd34ef56", "Noted that you shared a key.", [], "bonsai"),
    ("a secret story", "Once upon a time.", [], PRIVATE_MODEL),
    ("what's the weather", "Sunny and 12 C.", ["weather"], "bonsai"),
    ("who wrote dune", "Frank Herbert.", [], "REMOTE_MODEL"),
    ("email robin I'm late", "Emailing Robin now.", ["email_send"], "bonsai"),
)


class Routes(Server):
    def setUp(self):
        super().setUp()
        ratings.init()
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM ratings")
        self.config = dict(TURNS)
        for target, name, value in ((connections, "load_config", lambda: self.config),
                                    (ratings, "private_model_lists", [lambda: {PRIVATE_MODEL}])):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def call(self, method, path, body=None, authorised=True):
        status, reply = self.request(method, path, body=body, authorised=authorised)
        return status, json.loads(reply)

    def rate(self, reply, rating="up", **extra):
        return self.call("POST", "/v1/ratings", {"reply": reply, "rating": rating, **extra})

    def export(self):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        connection.request("GET", "/v1/ratings/export", headers={"Authorization": f"Bearer {KEY}"})
        response = connection.getresponse()
        body = response.read().decode()
        return response, [json.loads(line) for line in body.splitlines() if line.strip()]

    def test_a_rating_is_stored_with_its_turn_and_a_second_rating_replaces_it(self):
        status, first = self.rate("4.", note="right")
        self.assertEqual(status, 201)
        self.assertEqual(first["turn"], {"time": "2026-12-03T09:00:00", "message": "what's 2+2", "reply": "4.", "model": "bonsai"})
        status, second = self.rate("  4. ", "down")
        self.assertEqual((status, second["id"], second["rating"], second["note"]), (200, first["id"], "down", ""))
        self.assertEqual(self.call("GET", "/v1/ratings")[1]["total"], 1)

    def test_the_same_reply_twice_is_found_by_its_message(self):
        self.assertEqual(self.rate("Done.", message="say done")[1]["turn"]["message"], "say done")
        self.assertEqual(self.rate("Done.")[1]["turn"]["message"], "and again")

    def test_unknown_private_and_switched_off_ratings_are_refused_and_nothing_is_kept(self):
        cases = [({"reply": "never said"}, 404), ({"reply": "4.", "private": True}, 403), ({"reply": "4.", "incognito": True}, 403),
                 ({"reply": "Once upon a time."}, 403), ({"reply": "4.", "rating": "meh"}, 400), ({"rating": "up"}, 400),
                 ({"reply": "4.", "note": "x" * 501}, 400), ({"reply": 4}, 400)]
        for body, status in cases:
            with self.subTest(body=str(body)[:60]):
                self.assertEqual(self.call("POST", "/v1/ratings", {"rating": "up", **body})[0], status)
        self.config["ratings"] = False
        self.assertEqual(self.rate("4.")[0], 403)
        self.assertEqual(self.call("GET", "/v1/ratings")[1]["total"], 0)

    def test_the_export_holds_only_up_rated_pairs_in_the_training_format(self):
        self.rate("4.")
        self.rate("Why did the robot cross the road? It was programmed to.", note="funny")
        self.rate("Done.", "down")
        self.rate("I won't keep passwords.")
        self.rate("Noted that you shared a key.")
        self.rate("Sunny and 12 C.")
        response, records = self.export()
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Content-Type"), "application/x-ndjson")
        self.assertEqual(response.getheader("X-Arty-Left-Out"), "private=0, remote=0, secrets=2")
        self.assertEqual([record["user"] for record in records], ["what's 2+2", "tell me a joke", "what's the weather"])
        self.assertEqual(records[0], {"time": "2026-12-03T09:00:00", "user": "what's 2+2", "assistant": "4.", "tools": [],
                                      "model": "bonsai", "source": "arty-rated", "rating": "up"})
        self.assertEqual(records[1]["note"], "funny")
        self.assertEqual(records[2]["tools"], ["weather"])

    def test_a_model_made_private_later_is_left_out_of_the_export(self):
        self.rate("4.")
        with unittest.mock.patch.object(ratings, "private_model_lists", [lambda: {"bonsai"}]):
            response, records = self.export()
        self.assertEqual((records, response.getheader("X-Arty-Left-Out")), ([], "private=1, remote=0, secrets=0"))

    def test_remote_model_replies_can_be_rated_but_are_not_exported(self):
        self.assertEqual(self.rate("Frank Herbert.")[0], 201)
        response, records = self.export()
        self.assertEqual((records, response.getheader("X-Arty-Left-Out")), ([], "private=0, remote=1, secrets=0"))

    def test_a_reply_shown_with_the_undo_note_can_be_rated(self):
        status, rated = self.rate("Emailing Robin now.\n\nSending in 10 s, say undo to stop.")
        self.assertEqual((status, rated["turn"]["reply"]), (201, "Emailing Robin now."))

    def test_a_reply_shown_with_the_line_of_a_chat_only_model_can_be_rated(self):
        status, rated = self.rate(f"Frank Herbert.\n\n{only_talks.LINE}")
        self.assertEqual((status, rated["turn"]["reply"]), (201, "Frank Herbert."))

    def test_the_export_needs_the_main_key(self):
        with unittest.mock.patch.object(brain, "is_main_key", return_value=False), \
                unittest.mock.patch.object(brain, "is_device_key", return_value=True):
            response, _ = self.export()
            self.assertEqual(response.status, 403)
            self.assertEqual(self.call("GET", "/v1/ratings")[0], 200)

    def reasons(self, key=None):
        headers = {"Authorization": f"Bearer {key}"} if key else None
        status, reply = self.request("GET", "/v1/ratings", headers=headers, authorised=key is None)
        self.assertEqual(status, 200)
        return {item["turn"]["reply"]: item["note"] for item in json.loads(reply)["ratings"]}

    def rate_from(self, key, reply, note):
        return self.request("POST", "/v1/ratings", body={"reply": reply, "rating": "down", "note": note},
                            headers={"Authorization": f"Bearer {key}"}, authorised=False)[0]

    def test_a_reason_is_read_only_by_the_device_that_gave_it_and_the_main_key(self):
        phone, tablet = (brain.make_device_key(name, "127.0.0.1")["api_key"] for name in ("Sam's phone", "Robin's tablet"))
        self.assertEqual(self.rate_from(phone, "4.", "too short"), 201)
        self.rate("Done.", "down", message="and again", note="from the main key")
        self.assertEqual(self.reasons(phone), {"4.": "too short", "Done.": ""})
        self.assertEqual(self.reasons(tablet), {"4.": "", "Done.": ""})
        self.assertEqual(self.reasons(), {"4.": "too short", "Done.": "from the main key"})
        self.assertEqual(self.rate_from(tablet, "4.", "wrong sum"), 200)
        self.assertEqual((self.reasons(phone)["4."], self.reasons(tablet)["4."]), ("", "wrong sum"))

    def test_a_reason_from_before_the_record_shows_only_with_the_main_key(self):
        phone = brain.make_device_key("Sam's phone", "127.0.0.1")["api_key"]
        self.rate_from(phone, "4.", "too short")
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM made_by")
        self.assertEqual((self.reasons(phone), self.reasons()), ({"4.": ""}, {"4.": "too short"}))

    def test_ratings_are_listed_filtered_and_deleted(self):
        up = self.rate("4.")[1]
        self.rate("Done.", "down")
        self.assertEqual([item["rating"] for item in self.call("GET", "/v1/ratings?rating=down")[1]["ratings"]], ["down"])
        self.assertEqual(self.call("GET", "/v1/ratings?limit=1&offset=1")[1]["ratings"][0]["id"], up["id"])
        self.assertEqual(self.call("GET", "/v1/ratings?rating=sideways")[0], 400)
        self.assertEqual(self.call("DELETE", f"/v1/ratings/{up['id']}"), (200, {"ok": True}))
        self.assertEqual(self.call("DELETE", f"/v1/ratings/{up['id']}")[0], 404)
        self.assertEqual(self.call("DELETE", "/v1/ratings/abc")[0], 404)

    def test_a_key_is_needed(self):
        self.assertEqual(self.call("GET", "/v1/ratings", authorised=False)[0], 401)
        self.assertEqual(self.call("POST", "/v1/ratings", {"reply": "4.", "rating": "up"}, authorised=False)[0], 401)

    def test_the_docs_describe_ratings(self):
        docs = API_DOCS.read_text()
        for needle in ("POST /v1/ratings", "GET /v1/ratings/export", "private", "X-Arty-Left-Out"):
            self.assertIn(needle, docs)


class SecretsAreSpotted(unittest.TestCase):
    def test_secret_looking_text_is_spotted(self):
        for text in ("my password is x", "sk-abcdefghijklmnop1234", "eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0", "4111 1111 1111 1111",
                     "-----BEGIN RSA PRIVATE KEY-----", "ab12cd34ef56ab12cd34ef56ab12cd34ef56"):
            with self.subTest(text=text):
                self.assertTrue(ratings.holds_a_secret(text))

    def test_ordinary_text_is_not(self):
        for text in ("Sunny and 12 C.", "Call me on 07700 900123", "The meeting is at 10:30 on 2026-12-03"):
            with self.subTest(text=text):
                self.assertFalse(ratings.holds_a_secret(text))


if __name__ == "__main__":
    unittest.main()
