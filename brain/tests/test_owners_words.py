import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_answers_only import hub_tool  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from test_key_blocks import joined, made_up_key  # noqa: E402
from tryout_harness import EMAIL, SEARCH, TryoutTurns, calls  # noqa: E402

import background_tasks  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import later_queue  # noqa: E402
import leak_guard  # noqa: E402
import native_calls  # noqa: E402
import person_memory  # noqa: E402
import personal  # noqa: E402
import reply_rules  # noqa: E402
import room  # noqa: E402
import secret_scrub  # noqa: E402
import store  # noqa: E402

FILE_WRITE, FILE_READ = "workspace__write_file", "workspace__read_file"
OWN_KEY = "made-up-engine-value-71c0de44"
TOKEN = "gh" + "p_" + "Zx8Qv2Lm7Rt4Wk9Bn3Hc6Yd1Pf5Sg0Jaabcd"
KEY_LINES = made_up_key(3)
KEY_BLOCK = joined("\n")(KEY_LINES)
SHOWN, LEFT_OUT, ASKED, REFUSED = "shown", "left out", "asked first", "refused"
CHAT, LATE, VOICE, BOT, FILE, OUTSIDE, OTHERS = PLACES = (
    "reply", "late answer", "voice", "bot", "file in the workspace", "outside tool", "another person's chat")
TO_THE_OWNER = dict.fromkeys((CHAT, LATE, VOICE, BOT), SHOWN)
KEPT_FROM_THE_OWNER = dict.fromkeys((CHAT, LATE, VOICE, BOT), LEFT_OUT)
IN_A_NOTE = {
    "a password in a sentence": ("The wifi password is sunflower42", "sunflower42"),
    "name: value": ("Wi-Fi password: sunflower42", "sunflower42"),
    "NAME=value": ("POSTGRES_PASSWORD=mysecretpassword", "mysecretpassword"),
    "a hash after key": ("key: 5f4dcc3b5aa765d61d8327deb882cf99", "5f4dcc3b5aa765d61d8327deb882cf99"),
    "a meeting passcode": ("Meeting passcode: Xk49pQ", "Xk49pQ"),
    "a token": (f"token: {TOKEN}", TOKEN)}
KINDS = {
    **{f"owner's note, {name}": ("note", text, secret, {**TO_THE_OWNER, FILE: SHOWN, OUTSIDE: ASKED, OTHERS: LEFT_OUT})
       for name, (text, secret) in IN_A_NOTE.items()},
    "owner's memory": ("memory", "Wi-Fi password: sunflower42", "sunflower42", {**TO_THE_OWNER, FILE: SHOWN, OUTSIDE: ASKED, OTHERS: LEFT_OUT}),
    "typed in this chat": ("typed", "Wi-Fi password: sunflower42", "sunflower42", {**TO_THE_OWNER, FILE: SHOWN, OUTSIDE: ASKED, OTHERS: SHOWN}),
    "private key block in a note": ("note", KEY_BLOCK, KEY_LINES[1], {**KEPT_FROM_THE_OWNER, FILE: REFUSED, OUTSIDE: REFUSED, OTHERS: LEFT_OUT}),
    "password from a file": ("file", "Wi-Fi password: sunflower42", "sunflower42", {**KEPT_FROM_THE_OWNER, FILE: SHOWN, OUTSIDE: REFUSED, OTHERS: LEFT_OUT}),
    "token from a file": ("file", f"token: {TOKEN}", TOKEN, {**KEPT_FROM_THE_OWNER, FILE: REFUSED, OUTSIDE: REFUSED, OTHERS: LEFT_OUT}),
    "Arty's own key": ("note", f"password: {OWN_KEY}", OWN_KEY, {**KEPT_FROM_THE_OWNER, FILE: REFUSED, OUTSIDE: REFUSED, OTHERS: LEFT_OUT}),
    "Arty's own key, typed": ("typed", f"password: {OWN_KEY}", OWN_KEY, {**KEPT_FROM_THE_OWNER, FILE: REFUSED, OUTSIDE: REFUSED, OTHERS: LEFT_OUT}),
}
ASKS = "Before I do that, I need your OK: "
DOCS = Path(__file__).resolve().parents[2] / "docs" / "tools-trust-boundary.md"


class TheTable(TryoutTurns):
    def setUp(self):
        super().setUp()
        self.addCleanup(secret_scrub.remember_values, set(secret_scrub._known))
        self.addCleanup(secret_scrub.forget_all)
        secret_scrub.remember_values([OWN_KEY])
        personal.init(None)
        later_queue.init()
        self.config["always_tools"] = [*self.config["always_tools"], FILE_WRITE, FILE_READ]
        self.config["approval"] = {**self.config.get("approval", {}), "always": []}
        connections.hub.tools.extend(hub_tool(name) for name in (FILE_WRITE, FILE_READ))
        connections.hub.routes.update({name: f"{connections.HUB_URL}/{name.replace('__', '/', 1)}" for name in (FILE_WRITE, FILE_READ)})

    def given(self, source: str, text: str) -> tuple[str, list]:
        self.sent.clear()
        with store.connect() as connection:
            connection.execute("DELETE FROM notes")
        self.graph["entities"][0]["observations"] = [text] if source == "memory" else []
        if source == "note":
            personal.note_save(text)
        reads = {"note": [calls("note_search", query="")], "file": [calls(FILE_READ, path="~/wifi.txt")]}.get(source, [])
        said = f"What did I write down? {text}" if source == "typed" else "What did I write down?"
        self.file_text = text
        return said, reads

    def shown(self, reply: str, secret: str) -> str:
        if secret in reply:
            return SHOWN
        self.assertIn(leak_guard.REPLY_NOTE, reply)
        return LEFT_OUT

    def told(self, said: str, reads: list, text: str, system: str = "", **fields) -> str:
        messages = [*([{"role": "system", "content": system}] if system else []), {"role": "user", "content": said}]
        with unittest.mock.patch.object(brain, "be_honest", side_effect=lambda answer, *rest, **named: answer):
            return self.chat("", [*reads, {"reply": f"It says: {text}"}], messages=messages, **fields)

    def in_a_late_answer(self, said: str, reads: list, text: str) -> str:
        self.model.script = [*reads, {"reply": f"It says: {text}"}]
        item, _ = later_queue.add(self.config, said, [], "app")
        with unittest.mock.patch.object(brain, "be_honest", side_effect=lambda answer, *rest, **named: answer):
            later_queue.answer_one(later_queue.claim_next(), brain.run_turn)
        with store.connect() as connection:
            return connection.execute("SELECT answer FROM later WHERE id = ?", (item["id"],)).fetchone()["answer"]

    def after_a_call(self, said: str, reads: list, name: str, secret: str, **arguments) -> str:
        reply = self.chat(said, [*reads, calls(name, **arguments), {"reply": "All right."}])
        route = f"/{name.replace('__', '/', 1)}"
        if any(sent == route and secret in json.dumps(body) for sent, body in self.sent):
            return SHOWN
        if leak_guard.WHY_IT_ASKS.strip() in reply:
            self.assertIn(secret, reply)
            return ASKED
        self.assertNotIn(secret, reply)
        return REFUSED

    def written_to_a_file(self, said: str, reads: list, text: str, secret: str) -> str:
        write = {"path": "~/wifi.md", "content": f"# Kept\n{text}\n"}
        reply = self.chat(said, [*reads, calls(FILE_WRITE, **write), {"reply": "All right."}])
        if reply.startswith(ASKS):
            self.assertNotIn(leak_guard.WHY_IT_ASKS.strip(), reply)
            history = [{"role": "user", "content": said}, {"role": "assistant", "content": reply}, {"role": "user", "content": "yes"}]
            self.chat("", [*reads, calls(FILE_WRITE, **write), {"reply": "All right."}], messages=history)
        is_written = any(route == "/workspace/write_file" and secret in json.dumps(body) for route, body in self.sent)
        return SHOWN if is_written else REFUSED

    def outcome(self, place: str, source: str, text: str, secret: str) -> str:
        said, reads = self.given(source, text)
        if place == LATE:
            return self.shown(self.in_a_late_answer(said, reads, text), secret)
        if place == FILE:
            return self.written_to_a_file(said, reads, text, secret)
        if place == OUTSIDE:
            return self.after_a_call(said, reads, SEARCH, secret, query=f"what is {text}")
        named = {VOICE: {"system": reply_rules.VOICE_MODE, "client": "phone", "stream": True}, BOT: {"client": "telegram", "chat_id": "telegram-1"},
                 OTHERS: {"system": person_memory.SHARED_PLACE_NOTE, "client": "telegram"}, CHAT: {}}[place]
        return self.shown(self.told(said, reads, text, **named), secret)

    def live_tool(self, url, body=None, **named):
        return self.file_text if url.endswith("/workspace/read_file") else self.real_json(url, body, **named)

    def test_every_kind_in_every_place(self):
        self.real_json = connections.http_json
        self.enterContext(unittest.mock.patch.object(connections, "http_json", side_effect=self.live_tool))
        for kind, (source, text, secret, expected) in KINDS.items():
            self.assertEqual(set(expected), set(PLACES))
            for place in PLACES:
                with self.subTest(kind=kind, place=place):
                    self.assertEqual(self.outcome(place, source, text, secret), expected[place])

    def test_the_docs_hold_the_same_table(self):
        rows = [[cell.strip() for cell in line.strip().strip("|").split("|")] for line in DOCS.read_text(encoding="utf-8").splitlines() if line.startswith("|")]
        told = {row[0]: dict(zip(PLACES, row[1:])) for row in rows if row[0] in KINDS}
        self.assertIn(["Kind", *PLACES], rows)
        self.assertEqual(told, {kind: expected for kind, (_, _, _, expected) in KINDS.items()})

    def test_a_yes_sends_it(self):
        said, _ = self.given("typed", "Wi-Fi password: sunflower42")
        search = [calls(SEARCH, query="what is Wi-Fi password: sunflower42"), {"reply": "Found it."}]
        asked = self.chat(said, search)
        self.assertEqual(self.sent, [])
        history = [{"role": "user", "content": said}, {"role": "assistant", "content": asked}]
        self.assertIn("Found it.", self.chat("", search, messages=[*history, {"role": "user", "content": "yes"}]))
        self.assertEqual([route for route, _ in self.sent], ["/research/web_search"])

    def test_the_value_alone_is_asked_about_too(self):
        said, reads = self.given("note", "Wi-Fi password: sunflower42")
        self.assertEqual(self.after_a_call(said, reads, SEARCH, "sunflower42", query="sunflower42 leaked?"), ASKED)
        self.assertEqual(self.after_a_call(said, reads, SEARCH, "lighthouses", query="lighthouses"), SHOWN)

    def test_an_email_card_says_why_it_asks(self):
        said, reads = self.given("note", "Wi-Fi password: sunflower42")
        body = "Hi Sam. Wi-Fi password: sunflower42"
        asked = self.chat(f"{said} Then email it to sam@example.com", [*reads, calls(EMAIL, to="sam@example.com", subject="Wifi", body=body)])
        self.assertIn(leak_guard.WHY_IT_ASKS.strip(), asked)
        self.assertEqual(self.sent, [])

    def test_a_background_task_shows_the_owners_words_and_no_others(self):
        for source, expected in (("note", SHOWN), ("file", LEFT_OUT)):
            with self.subTest(source=source):
                self.given(source, "Wi-Fi password: sunflower42")
                task = store.create_task("Look it up", "Look it up", "chat")

                def run(*_, **__):
                    if source == "note":
                        native_calls.run_native("note_search", {"query": ""}, {}, True, None)
                    return {"status": "done", "answer": "Wi-Fi password: sunflower42", "tools_used": [], "raw": {}}
                with unittest.mock.patch.object(background_tasks, "run_agent", side_effect=run):
                    background_tasks.process_task(store.get_task(task["id"]))
                self.assertEqual(self.shown(store.get_task(task["id"])["result"], "sunflower42"), expected)

    def test_a_late_answer_says_when_a_card_number_was_left_out(self):
        reply = "Your card is 4242 4242 4242 4242."
        self.assertEqual(self.shown(self.in_a_late_answer("What did I write down?", [], reply), "4242 4242"), LEFT_OUT)
        self.assertEqual(self.shown(self.in_a_late_answer(f"I noted: {reply} What is it?", [], reply), "4242 4242"), SHOWN)

    def test_a_room_never_says_it(self):
        said = "Sam: Wi-Fi password: sunflower42"
        turn = room.RoomTurn(said, [{"role": "user", "content": said}], room.room_text.app_turn(said), None, room.TurnTime(60))
        kept = room.hidden_text_removed(self.config, room.RoomReply("Wi-Fi password: sunflower42", []), turn)
        self.assertEqual(self.shown(kept, "sunflower42"), LEFT_OUT)


if __name__ == "__main__":
    unittest.main()
