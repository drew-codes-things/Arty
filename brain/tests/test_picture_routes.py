import json
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

import isolated_state  # noqa: E402

isolated_state.isolate()

from picture_fakes import CHAT, SHOWS, PictureCase, shapes  # noqa: E402

import archive  # noqa: E402
import brain  # noqa: E402
import later_queue  # noqa: E402
import person_memory  # noqa: E402
import picture_making as making  # noqa: E402
import picture_store  # noqa: E402
import ratings  # noqa: E402
from picture_store import DONE, DRAWING, STOPPED, WAITING  # noqa: E402
from test_review_brain import Server  # noqa: E402

BOAT = "draw me a boat on a lake"


class Routes(PictureCase, Server):
    def setUp(self):
        PictureCase.setUp(self)
        Server.setUp(self)
        later_queue.init()
        ratings.init()
        self.config.update(conversations_dir=str(isolated_state.FOLDER / "conversations"), approval={}, options={})

    def call(self, method, path, body=None, status=200, headers=None):
        got, answer = self.request(method, path, body=body, headers=headers)
        self.assertEqual(got, status, answer[:300])
        return json.loads(answer)

    def finished(self, **options):
        row = self.asked_for(BOAT, **options)
        picture_store.moved(row["id"], (WAITING,), DRAWING)
        picture_store.finish(row["id"], shapes())
        return row["id"]

    def chat(self, said, headers=None, path="/v1/chat/completions", status=200, system="", **fields):
        messages = [*([{"role": "system", "content": system}] if system else []), {"role": "user", "content": said}]
        return self.call("POST", path, {"messages": messages, "chat_id": CHAT, "features": ["pictures"], **fields}, status, headers)

    def test_a_chat_turn_answers_at_once_and_names_the_picture(self):
        answer = self.chat(BOAT)
        self.assertEqual(answer["choices"][0]["message"]["content"], making.STARTING)
        [row] = self.pictures()
        self.assertEqual((answer["arty"]["picture"]["id"], answer["arty"]["picture"]["state"]), (row["id"], WAITING))

    def test_a_chat_job_names_the_picture_too(self):
        job = self.chat(BOAT, path="/v1/chat/jobs", status=202)
        for _ in range(100):
            if (outcome := self.call("GET", f"/v1/chat/jobs/{job['id']}"))["status"] != "running":
                break
            time.sleep(0.05)
        [row] = self.pictures()
        self.assertEqual((outcome["answer"], outcome["arty"]["picture"]["id"]), (making.STARTING, row["id"]))

    def test_an_app_that_does_not_say_it_shows_pictures_gets_a_plain_line(self):
        for features in ([], None, "pictures", {"pictures": True}):
            with self.subTest(features=features):
                answer = self.chat(BOAT, features=features)
                self.assertEqual(answer["choices"][0]["message"]["content"], making.CANT_SHOW)
                self.assertNotIn("picture", answer["arty"])
        self.assertEqual(self.pictures(), [])

    def test_shared_places_and_other_accounts_get_none(self):
        self.assertEqual(self.chat(BOAT, system=person_memory.SHARED_PLACE_NOTE)["choices"][0]["message"]["content"], making.NOT_HERE)
        picture_id = self.finished()
        for method, path in (("POST", "/v1/chat/completions"), ("GET", f"/v1/pictures?chat={CHAT}"), ("GET", f"/v1/pictures/{picture_id}/image"),
                             ("DELETE", f"/v1/pictures/{picture_id}")):
            with self.subTest(path=path):
                body = {"messages": [{"role": "user", "content": BOAT}]} if method == "POST" else None
                self.call(method, path, body, 403, {"X-Arty-Other-Account": "1"})
        self.assertEqual(len(self.pictures()), 1)

    def test_a_picture_can_be_listed_seen_and_deleted(self):
        picture_id = self.finished()
        [listed] = self.call("GET", f"/v1/pictures?chat={CHAT}")["pictures"]
        self.assertEqual((listed["id"], listed["state"], listed["description"], listed["has_picture"], listed["made_by"]),
                         (picture_id, DONE, "a boat on a lake", True, "drawn by Arty"))
        self.assertEqual(self.call("GET", f"/v1/pictures/{picture_id}"), listed)
        self.assertNotIn("chat", listed)
        self.assertEqual(self.request("GET", f"/v1/pictures/{picture_id}/image"), (200, shapes()))
        self.assertEqual(self.request("GET", f"/v1/pictures/{picture_id}/image", authorised=False)[0], 401)
        self.call("DELETE", f"/v1/pictures/{picture_id}")
        self.call("GET", f"/v1/pictures/{picture_id}", status=404)
        self.assertEqual(self.call("GET", f"/v1/pictures?chat={CHAT}"), {"pictures": []})

    def test_an_unfinished_picture_shows_nothing_and_can_be_stopped(self):
        row = self.asked_for(BOAT)
        self.call("GET", f"/v1/pictures/{row['id']}/image", status=404)
        self.assertEqual(self.call("POST", f"/v1/pictures/{row['id']}/stop", {}), {"stopped": True})
        self.assertEqual(self.call("POST", f"/v1/pictures/{row['id']}/stop", {}), {"stopped": False})
        self.assertEqual(self.call("GET", f"/v1/pictures/{row['id']}")["state"], STOPPED)

    def test_wrong_addresses_are_plain_refusals(self):
        for method, path, status in (("GET", "/v1/pictures", 400), ("GET", "/v1/pictures/nope", 404), ("GET", "/v1/pictures/nope/image", 404),
                                     ("POST", "/v1/pictures/nope/stop", 404), ("DELETE", "/v1/pictures/nope", 404), ("POST", "/v1/pictures", 404)):
            with self.subTest(path=path):
                self.call(method, path, {} if method == "POST" else None, status)

    def test_the_settings_hear_whether_pictures_work(self):
        self.assertEqual(self.call("GET", "/v1/pictures/status"), {"available": True, "reason": making.READY})
        self.config["pictures"] = False
        self.assertEqual(self.call("GET", "/v1/pictures/status"), {"available": False, "reason": making.SWITCHED_OFF})

    def test_deleting_the_conversation_deletes_its_pictures(self):
        self.finished()
        waiting = self.asked_for("draw a tree")
        self.assertEqual(self.call("DELETE", f"/v1/conversations/{CHAT}")["pictures_removed"], 2)
        self.assertEqual((self.pictures(), picture_store.get(waiting["id"]), list(picture_store.folder().iterdir())), ([], None, []))

    def test_a_private_turn_keeps_its_picture_out_of_the_archive(self):
        self.chat(BOAT, private=True)
        self.assertTrue(self.pictures()[0]["private"])
        with picture_store.store.connect() as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM pictures").fetchone()[0], 0)

    def test_an_app_with_its_own_tools_keeps_its_own_way_to_draw_unless_it_shows_pictures(self):
        for shows_pictures in (False, True):
            limits = SHOWS._replace(shows_pictures=shows_pictures)
            with self.subTest(shows_pictures=shows_pictures), archive.in_chat(archive.chat_key(CHAT)), \
                    making.turn_limits.for_turn(limits), \
                    unittest.mock.patch.object(brain.picture_making, "reply_to", return_value=("Starting.", {})) as asked, \
                    unittest.mock.patch.object(brain.quick, "unclear_request", return_value="stop here"):
                tools = [{"type": "function", "function": {"name": "make_image"}}]
                brain.reply_to_turn([], [], [{"role": "user", "content": BOAT}], client_tools=tools)
            self.assertEqual(asked.called, shows_pictures)


tearDownModule = isolated_state.clear

if __name__ == "__main__":
    unittest.main()
