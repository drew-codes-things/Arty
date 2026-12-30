import json
import unittest
import unittest.mock
from pathlib import Path

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

from proven_model import setUpModule  # noqa: E402, F401
from skill_world import SEARCH, SkillWorld  # noqa: E402

from test_review_brain import Server  # noqa: E402

import app_api  # noqa: E402
import connections  # noqa: E402
import personal  # noqa: E402
import shortcuts  # noqa: E402
import skill_requests  # noqa: E402
import skill_shape  # noqa: E402
import skill_store  # noqa: E402
import store  # noqa: E402

DOCS = Path(__file__).resolve().parents[2] / "docs"
STEPS = [{"tool": SEARCH, "inputs": {"query": "request"}, "fixed": {}, "again": False},
         {"tool": "note_save", "inputs": {"text": "earlier"}, "fixed": {}, "again": False}]
SKILL = {"name": "train time to note", "topics": ["train", "time"], "steps": STEPS}


class Asking(SkillWorld):
    def ask(self, said):
        return self.turn(said, "MODEL")

    def test_listing_with_none_and_with_one(self):
        self.assertIn("don't know any skills", self.ask("what skills do you know?"))
        self.taught()
        listed = self.ask("what skills do you know?")
        self.assertIn("train time to note", listed)
        self.assertIn("train time to note", self.ask("list your skills"))

    def test_showing_one_names_its_steps_blanks_and_check(self):
        self.taught()
        shown = self.ask("show me the train time to note skill")
        for part in ("search the web", "save a note", "from your request", "check"):
            with self.subTest(part=part):
                self.assertIn(part, shown.casefold())

    def test_renaming(self):
        self.taught()
        self.assertIn("rail trips", self.ask("rename the train time to note skill to rail trips"))
        self.assertEqual(skill_store.listed()[0]["name"], "rail trips")

    def test_a_name_with_a_secret_a_link_or_too_long_is_refused(self):
        saved = self.taught()
        for name in ("see https://x.example/?a=1", "x" * 41, "", "sk-abcdef0123456789abcdef01", "<b>hi</b>", "a\nb"):
            with self.subTest(name=name):
                with self.assertRaises(skill_store.SkillError):
                    skill_store.rename(saved["id"], name)

    def test_forgetting(self):
        self.taught()
        self.assertIn("Forgotten", self.ask("forget the train time to note skill"))
        self.assertEqual(skill_store.listed(), [])

    def test_an_unknown_name_is_said_so(self):
        self.taught()
        for said in ("forget the gardening skill", "show me the gardening skill"):
            with self.subTest(said=said):
                self.assertIn("no skill called", self.ask(said))
        self.assertEqual(len(skill_store.listed()), 1)

    def test_switching_the_offers(self):
        self.assertIn("won't offer", self.ask("stop offering to save skills"))
        self.assertFalse(skill_store.offers_are_on())
        self.assertIn("offer", self.ask("start offering to save skills"))
        self.assertTrue(skill_store.offers_are_on())

    def test_trying_a_set_aside_skill_again(self):
        saved = self.taught()
        skill_store.set_aside(saved["id"], "gone")
        self.assertIn("works again", self.ask("try the train time to note skill again"))
        self.assertEqual(skill_store.listed()[0]["state"], skill_store.READY)

    def test_other_messages_go_to_the_model(self):
        for said in ("what skills do I need for a CV?", "show me a skill tree", "forget it", "what are your skills like at chess?",
                     "I want to learn a new skill", "which skills do nurses need", "test my typing skill",
                     "explain the most important skill", "forget that I have a painting skill", "what skills do you have?",
                     "show me my best skill", "forget the gardening skill"):
            with self.subTest(said=said):
                self.assertIsNone(skill_requests.reply(said, dict))

    def test_a_remote_model_still_answers_ordinary_questions_about_skills(self):
        self.taught()
        for said in ("explain the most important skill", "test my typing skill", "show me my best skill"):
            with self.subTest(said=said):
                self.assertFalse(shortcuts.needs_owner_data(said))

    def test_a_remote_model_is_not_told(self):
        self.taught()
        for said in ("what skills do you know?", "forget the train skill"):
            with self.subTest(said=said):
                self.assertTrue(shortcuts.needs_owner_data(said))


class Limits(SkillWorld):
    def test_the_shelf_has_a_limit(self):
        with unittest.mock.patch.object(skill_store, "MOST_SKILLS", 1):
            skill_store.add(SKILL, False)
            with self.assertRaises(skill_store.SkillError):
                skill_store.add({**SKILL, "topics": ["bus", "time"]}, False)

    def test_a_long_method_is_not_built(self):
        self.assertFalse(skill_shape.is_valid({**SKILL, "steps": STEPS * 5}))
        self.assertTrue(skill_shape.is_valid(SKILL))

    def test_two_of_one_name_get_different_names(self):
        skill_store.add(SKILL, False)
        skill_store.add({**SKILL, "topics": ["bus", "time"]}, False)
        self.assertEqual(len({skill["name"] for skill in skill_store.listed()}), 2)


class Routes(Server):
    def setUp(self):
        super().setUp()
        personal.init()
        skill_store.init()
        with store.write_lock, store.connect() as connection:
            for table in ("skills", "skill_offers", "skill_settings"):
                connection.execute(f"DELETE FROM {table}")
        self.saved = skill_store.add(SKILL, True)
        patcher = unittest.mock.patch.object(connections, "load_config", return_value={"model": "m"})
        patcher.start()
        self.addCleanup(patcher.stop)
        no_server_is_silent = unittest.mock.patch.object(connections.hub, "silent_servers", frozenset())
        no_server_is_silent.start()
        self.addCleanup(no_server_is_silent.stop)

    def call(self, method, path, body=None, **named):
        status, reply = self.request(method, path, body=body, **named)
        return status, json.loads(reply)

    def test_list_and_one(self):
        status, body = self.call("GET", "/v1/skills")
        self.assertEqual((status, body["offers"], body["limit"], len(body["skills"])), (200, True, skill_store.MOST_SKILLS, 1))
        status, body = self.call("GET", f"/v1/skills/{self.saved['id']}")
        self.assertEqual((status, body["name"], body["state"], body["outside"]), (200, "train time to note", "ready", True))
        self.assertIn("search the web", body["steps"][0]["does"])

    def test_rename_switch_and_delete(self):
        path = f"/v1/skills/{self.saved['id']}"
        self.assertEqual(self.call("PUT", path, {"name": "rail trips"})[1]["name"], "rail trips")
        self.assertEqual(self.call("PUT", "/v1/skills", {"offers": False})[1]["offers"], False)
        self.assertEqual(self.call("DELETE", path), (200, {"ok": True}))
        self.assertEqual(self.call("DELETE", path)[0], 404)

    def test_check_sets_aside_and_brings_back(self):
        path = f"/v1/skills/{self.saved['id']}/check"
        other = {"function": {"name": "homelab__diagnose", "parameters": {}}}
        with unittest.mock.patch.object(connections.hub, "refresh"), unittest.mock.patch.object(connections.hub, "tools", []):
            self.assertEqual(self.call("POST", path, {})[1]["state"], "ready")
        with unittest.mock.patch.object(connections.hub, "refresh"), unittest.mock.patch.object(connections.hub, "tools", [other]):
            self.assertEqual(self.call("POST", path, {})[1]["state"], "set_aside")
            tool = {"function": {"name": SEARCH, "parameters": {"properties": {"query": {}}, "required": ["query"]}}}
            with unittest.mock.patch.object(connections.hub, "tools", [tool]):
                self.assertEqual(self.call("POST", path, {})[1]["state"], "ready")

    def test_bad_requests(self):
        path = f"/v1/skills/{self.saved['id']}"
        for method, where, body, wanted in (("PUT", path, {"name": 5}, 400), ("PUT", path, {"name": "<b>"}, 400), ("PUT", path, [], 400),
                                            ("PUT", "/v1/skills", {"offers": "no"}, 400), ("PUT", "/v1/skills/999", {"name": "a"}, 404),
                                            ("GET", "/v1/skills/x", None, 404), ("GET", "/v1/skills/999", None, 404),
                                            ("DELETE", "/v1/skills/x", None, 404), ("POST", "/v1/skills", {"name": "a"}, 404),
                                            ("POST", "/v1/skills/999/check", {}, 404)):
            with self.subTest(method=method, where=where, body=body):
                self.assertEqual(self.call(method, where, body)[0], wanted)

    def test_every_route_needs_the_key_and_refuses_other_accounts(self):
        for method, path in (("GET", "/v1/skills"), ("PUT", "/v1/skills"), ("DELETE", f"/v1/skills/{self.saved['id']}")):
            body = {"offers": False} if method == "PUT" else None
            with self.subTest(method=method):
                self.assertEqual(self.request(method, path, body=body, authorised=False)[0], 401)
                self.assertEqual(self.request(method, path, body=body, headers={"X-Arty-Other-Account": "1"})[0], 403)
        self.assertEqual(len(skill_store.listed()), 1)

    def test_no_route_makes_a_skill(self):
        self.assertIsNone(app_api.answer("POST", ["v1", "skills"], {}, SKILL))

    def test_the_docs_name_every_route(self):
        docs = (DOCS / "API.md").read_text()
        for line in ("GET /v1/skills", "GET /v1/skills/{id}", "PUT /v1/skills/{id}", "PUT /v1/skills", "DELETE /v1/skills/{id}",
                     "POST /v1/skills/{id}/check"):
            with self.subTest(line=line):
                self.assertIn(f"`{line}", docs)


if __name__ == "__main__":
    unittest.main()
