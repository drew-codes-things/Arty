import json
import os
import re
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_brain import Server  # noqa: E402

import agent_loop  # noqa: E402
import allow_cards  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import policy  # noqa: E402
import result_cards  # noqa: E402
import store  # noqa: E402
import turn_records  # noqa: E402

DIFF = ("diff --git a/app.py b/app.py\nindex 1234567..89abcde 100644\n--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,2 @@\n"
        "-print('hi')\n+print('hello')\n")
TEST_RUN = ("test_add (test_maths.Maths) ... ok\ntest_sub (test_maths.Maths) ... FAIL\n\n"
            "----------------------------------------------------------------------\nRan 2 tests in 0.004s\n\nFAILED (failures=1)\n")
FILE_LIST = " M brain/app.py\n M brain/tests/test_app.py\n?? notes.txt\n"
PLAIN = "The server has been up for three days and nothing looks wrong."
SECRET = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"
GIT_TOOL = "research__git"
RESTART_TOOL = "homelab__restart_guest"
CALL_ID = "call_git0001"
SPOKEN_ANSWER = "Two lines changed in app.py: the greeting now says hello."
TURN = "turn-cards-0001"
CHAT = "chat-cards-0001"
WAIT_SECONDS = 5
POLL_SECONDS = 0.02
DEPLOYED_WINDOW = json.loads((Path(__file__).resolve().parents[1] / "brain.json").read_text())["options"]["num_ctx"]
SINGLE_MODEL = {"model": "m", "options": {"num_ctx": DEPLOYED_WINDOW}}
MANY_MODELS = {"model": "coder:9b", "coding_model": "coder:9b", "vision_model": "vl:7b", "options": {"num_ctx": DEPLOYED_WINDOW}}
VOICE_SYSTEM = {"role": "system", "content": "Speak briefly. (voice mode)"}
GIT_DEFINITION = {"type": "function", "function": {"name": GIT_TOOL, "description": "Read a git repository.",
                                                   "parameters": {"type": "object", "properties": {"repo": {"type": "string"}}}}}
RESTART_DEFINITION = {"type": "function", "function": {"name": RESTART_TOOL, "description": "Restart a guest.",
                                                       "parameters": {"type": "object", "properties": {"vmid": {"type": "integer"}}}}}


def tool_call(name, arguments, call_id=CALL_ID):
    return {"message": {"role": "assistant", "content": "",
                        "tool_calls": [{"id": call_id, "function": {"name": name, "arguments": arguments}}]},
            "done": True, "eval_count": 20}


def said(text):
    return {"message": {"role": "assistant", "content": text}, "done": True, "eval_count": 9}


class FakeEngine:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.bodies = []

    def __call__(self, url, body=None, **kwargs):
        if body.get("_debug_render_only"):
            return {"_debug_info": {"rendered_template": "<|im_start|>assistant\n"}}
        self.bodies.append(body)
        return next(self.replies)


class FakeHub:
    def __init__(self, tools, result):
        self.tools = list(tools)
        self.routes = {tool["function"]["name"]: "x" for tool in self.tools}
        self.result = result
        self.calls = []

    def refresh(self):
        pass

    def call(self, name, arguments):
        self.calls.append((name, arguments))
        return self.result


def run_agent(config, engine, hub, request="what changed in my project?", client="voice"):
    state = {"messages": [{"role": "user", "content": request}], "context": {}}
    with unittest.mock.patch.object(connections, "hub", hub), \
            unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
            unittest.mock.patch.object(brain.models, "budget_for", return_value=0), \
            unittest.mock.patch.object(brain.models, "find", return_value=None), \
            unittest.mock.patch.object(agent_loop, "system_prompt", return_value=""), \
            unittest.mock.patch.object(agent_loop, "current_context", return_value=""):
        return brain.run_agent(config, state, run=brain.AgentRun(client=client))


def tool_messages(body):
    return [message for message in body["messages"] if message.get("role") == "tool"]


class ManyCardsInOneTurn(unittest.TestCase):
    def test_a_record_keeps_the_newest_cards_and_one_card_counting_the_rest(self):
        record = turn_records.TurnRecord("turn", 0.0)
        for number in range(turn_records.MAX_RESULT_CARDS):
            record.add_result_card({"id": f"card{number}", "kind": result_cards.OUTPUT})
        self.assertEqual(len(record.shown_result_cards()), turn_records.MAX_RESULT_CARDS)
        record.add_result_card({"id": "newest", "kind": result_cards.OUTPUT})
        more, *kept = record.shown_result_cards()
        self.assertEqual((more["text"], more["count"], more["title"]), ("1 more result not shown", 1, "More results"))
        self.assertEqual(kept[0]["id"], "card1")
        self.assertEqual(kept[-1]["id"], "newest")
        self.assertEqual(len(kept), turn_records.MAX_RESULT_CARDS)


class CardsReadably(unittest.TestCase):
    def shown(self, text, tool=GIT_TOOL, step=None):
        cards = []
        with result_cards.collecting(cards.append):
            result_cards.show_result(CALL_ID, tool, text, step)
        return cards

    def test_a_diff_is_a_changes_card_tied_to_its_call(self):
        card, = self.shown(DIFF, step=2)
        self.assertEqual((card["kind"], card["title"], card["call_id"], card["tool"], card["step"]),
                         (result_cards.DIFF, "Changes", CALL_ID, GIT_TOOL, 2))
        self.assertIn("+print('hello')", card["text"])
        self.assertFalse(card["cut"])

    def test_test_output_is_a_test_results_card_with_its_summary(self):
        card, = self.shown(TEST_RUN)
        self.assertEqual(card["kind"], result_cards.TESTS)
        self.assertEqual(card["summary"], "Ran 2 tests in 0.004s FAILED (failures=1)")

    def test_a_file_list_is_a_files_card_with_one_item_a_line(self):
        card, = self.shown(FILE_LIST)
        self.assertEqual(card["kind"], result_cards.FILES)
        self.assertEqual(card["items"], ["M brain/app.py", "M brain/tests/test_app.py", "?? notes.txt"])

    def test_a_bare_ok_or_a_few_plain_words_are_not_taken_for_tests_or_files(self):
        for text in ("OK", "hello\nworld", "Saved note groceries"):
            with self.subTest(text=text):
                self.assertEqual(result_cards.kind_of(text), result_cards.OUTPUT)

    def test_anything_else_is_a_plain_result_card(self):
        card, = self.shown(PLAIN)
        self.assertEqual((card["kind"], card["text"]), (result_cards.OUTPUT, PLAIN))

    def test_secrets_are_scrubbed_from_the_card(self):
        card, = self.shown(f"{DIFF}+OPENAI_API_KEY={SECRET}\n")
        self.assertNotIn(SECRET, card["text"])
        self.assertIn("[hidden]", card["text"])

    def test_a_long_result_is_cut_and_says_so(self):
        card, = self.shown("\n".join(f"line {number}" for number in range(result_cards.MAX_CARD_LINES + 50)))
        self.assertTrue(card["cut"])
        self.assertTrue(card["text"].endswith("(50 more lines not shown)"))

    def test_nothing_is_shown_outside_a_spoken_turn_or_for_unlocking_tools(self):
        self.assertIsNone(result_cards.show_result(CALL_ID, GIT_TOOL, DIFF))
        self.assertEqual(self.shown("unlocked the git tools", tool="use_tools"), [])
        self.assertEqual(self.shown("The question is on their screen. Wait for the answer.", tool="ask_user"), [])
        self.assertEqual(self.shown("   "), [])

    def test_a_spoken_turn_is_a_voice_client_a_voice_mode_note_or_the_spoken_flag(self):
        self.assertTrue(result_cards.is_spoken_turn("voice", "", {}))
        self.assertTrue(result_cards.is_spoken_turn("android", "Speak briefly. (voice mode)", {}))
        self.assertTrue(result_cards.is_spoken_turn("desktop", "", {"arty_spoken": True}))
        self.assertFalse(result_cards.is_spoken_turn("desktop", "", {"arty_spoken": "yes"}))
        self.assertFalse(result_cards.is_spoken_turn("ios", "", {}))


class SpokenToolTurns(unittest.TestCase):
    def setUp(self):
        store.init()

    def test_a_spoken_turn_shows_the_tool_output_and_asks_for_a_short_reply_on_one_or_many_models(self):
        for name, config in (("one model", SINGLE_MODEL), ("many models", MANY_MODELS)):
            with self.subTest(name):
                engine = FakeEngine([tool_call(GIT_TOOL, {"repo": "app"}), said(SPOKEN_ANSWER)])
                cards = []
                with result_cards.collecting(cards.append):
                    outcome = run_agent(config, engine, FakeHub([GIT_DEFINITION], DIFF))
                self.assertEqual(outcome["answer"], SPOKEN_ANSWER)
                card, = cards
                self.assertEqual((card["call_id"], card["tool"], card["kind"]), (CALL_ID, GIT_TOOL, result_cards.DIFF))
                seen, = tool_messages(engine.bodies[-1])
                self.assertTrue(seen["content"].startswith(DIFF.strip("\n")))
                self.assertTrue(seen["content"].endswith(result_cards.ON_SCREEN_NOTE))

    def test_a_typed_turn_shows_no_card_and_the_model_sees_the_plain_result(self):
        for name, config in (("one model", SINGLE_MODEL), ("many models", MANY_MODELS)):
            with self.subTest(name):
                engine = FakeEngine([tool_call(GIT_TOOL, {"repo": "app"}), said(SPOKEN_ANSWER)])
                run_agent(config, engine, FakeHub([GIT_DEFINITION], DIFF), client="ios")
                seen, = tool_messages(engine.bodies[-1])
                self.assertNotIn(result_cards.ON_SCREEN_NOTE, seen["content"])

    def test_a_call_without_an_id_still_gets_one_on_its_card(self):
        engine = FakeEngine([tool_call(GIT_TOOL, {"repo": "app"}, call_id=""), said(SPOKEN_ANSWER)])
        cards = []
        with result_cards.collecting(cards.append):
            run_agent(SINGLE_MODEL, engine, FakeHub([GIT_DEFINITION], DIFF))
        self.assertTrue(cards[0]["call_id"].startswith(result_cards.CALL_ID_PREFIX))

    def test_a_lasting_change_asked_by_voice_shows_the_exact_change_and_waits_for_the_existing_ok(self):
        for name, config in (("one model", SINGLE_MODEL), ("many models", MANY_MODELS)):
            with self.subTest(name):
                hub = FakeHub([RESTART_DEFINITION], "restarted")
                engine = FakeEngine([tool_call(RESTART_TOOL, {"vmid": 104}, call_id="call_restart1")])
                cards = []
                with result_cards.collecting(cards.append):
                    outcome = run_agent({**config, "approval": {"always": [RESTART_TOOL]}}, engine, hub,
                                        request="restart the web server")
                self.assertEqual(hub.calls, [])
                self.assertTrue(outcome.get("asks_approval"))
                reason = policy.asked_reason(outcome["answer"])
                card, = cards
                self.assertEqual((card["kind"], card["call_id"], card["tool"]), (result_cards.PROPOSED, "call_restart1", RESTART_TOOL))
                self.assertEqual(card["reason"], reason)
                self.assertEqual(card["text"], f"{reason}\n\nvmid: 104")

    def test_a_proposed_edit_is_shown_as_the_exact_diff(self):
        text = result_cards.proposed_text("editing app.py", {"path": "app.py", "old_text": "print('hi')", "new_text": "print('hello')"})
        self.assertIn("--- a/app.py\n+++ b/app.py", text)
        self.assertIn("-print('hi')\n+print('hello')", text)


REPO = Path(__file__).resolve().parents[2]
CLIENT_VIA_FILES = {
    "iphone app": ("apps/ios/js/api.js", r'export const ANSWERED_VIA = "([^"]+)"'),
    "android app": ("apps/android/core/src/main/kotlin/app/arty/core/TaskNotifications.kt", r'const val ANSWERED_VIA = "([^"]+)"'),
    "arty desktop": ("apps/desktop/server/process/brain.py", r'^ANSWERED_VIA = "([^"]+)"'),
    "telegram bot": ("chat-bots/telegram/arty_telegram.py", r'^VIA = "([^"]+)"'),
    "discord bot": ("chat-bots/discord/arty_discord.py", r'^VIA = "([^"]+)"'),
}
MISSING = object()
SENSED_OR_UNNAMED = ("camera", "gesture", "nod", "Head Nod", "webcam gesture", "eyes", "look", "glance", "blink", "smile",
                     "hand-tracking", "cam", ["camera"], None, 7, "", "Desktop", " desktop", MISSING)


def clients_via() -> dict:
    found = {}
    for client, (path, pattern) in CLIENT_VIA_FILES.items():
        match = re.search(pattern, (REPO / path).read_text(encoding="utf-8"), re.M)
        if match:
            found[client] = match.group(1)
    return found


class CameraAndGesturesNeverApprove(Server):
    def setUp(self):
        super().setUp()
        self.made_tasks = []
        self.addCleanup(self.forget_made_tasks)

    def forget_made_tasks(self):
        with store.write_lock, store.connect() as connection:
            for task_id in self.made_tasks:
                connection.execute("DELETE FROM allow_cards WHERE task_id = ?", (task_id,))
                connection.execute("DELETE FROM tasks WHERE id = ?", (task_id,))

    def waiting_task(self):
        task = store.create_task("Fix: web is down", "web went down.", "self-heal")
        self.made_tasks.append(task["id"])
        card = allow_cards.hold_task_on_card(task["id"], {
            "kind": "approval", "message": "restart the web server",
            "call": {"name": RESTART_TOOL, "arguments": {"vmid": 1}}}, status="waiting")
        return task["id"], card

    def answer(self, card_id, body):
        return self.request("POST", f"/v1/allow-cards/{card_id}/allow", body=body)

    def test_an_answer_from_a_camera_a_gesture_or_an_unnamed_source_is_refused_and_nothing_changes(self):
        for via in SENSED_OR_UNNAMED:
            with self.subTest(via=via):
                task_id, card_id = self.waiting_task()
                status, body = self.answer(card_id, {} if via is MISSING else {"via": via})
                self.assertEqual(status, 403)
                self.assertEqual(json.loads(body)["error"]["message"], allow_cards.NOT_AN_ANSWER_SOURCE)
                self.assertEqual(store.get_allow_card(card_id)["state"], allow_cards.PENDING)
                self.assertEqual(store.get_task(task_id)["status"], "waiting")

    def test_a_task_answer_from_a_camera_a_gesture_or_an_unnamed_source_is_refused(self):
        for action in ("approve", "deny", "done", "cancel"):
            for body in ({"via": "gesture"}, {"via": "look"}, {}):
                with self.subTest(action=action, body=body):
                    task_id, card_id = self.waiting_task()
                    status, _ = self.request("POST", f"/v1/tasks/{task_id}/{action}", body=body)
                    self.assertEqual(status, 403)
                    self.assertEqual(store.get_allow_card(card_id)["state"], allow_cards.PENDING)
                    self.assertEqual(store.get_task(task_id)["status"], "waiting")

    def test_every_app_and_bot_still_answers_with_the_via_it_really_sends(self):
        sent = clients_via()
        self.assertEqual(sorted(sent), sorted(CLIENT_VIA_FILES))
        for client, via in sent.items():
            with self.subTest(client=client, via=via):
                task_id, card_id = self.waiting_task()
                status, _ = self.answer(card_id, {"via": via})
                self.assertEqual(status, 200)
                self.assertEqual(store.get_allow_card(card_id)["state"], allow_cards.ALLOWED)
                task_id, card_id = self.waiting_task()
                status, _ = self.request("POST", f"/v1/tasks/{task_id}/deny", body={"via": via})
                self.assertEqual(status, 200)

    def test_a_camera_result_or_picture_after_the_question_is_not_a_spoken_yes(self):
        question = {"role": "assistant", "content": policy.approval_question("restart guest 104")}
        asked = {"role": "user", "content": "restart the web server"}
        for last in ({"role": "tool", "tool_name": "computer_camera", "content": "The person nods: yes."},
                     {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAAA"}}]}):
            with self.subTest(last=last["role"]):
                self.assertIsNone(policy.approved_reason([asked, question, last], brain.message_text))
        self.assertEqual(policy.approved_reason([asked, question, {"role": "user", "content": "yes"}], brain.message_text),
                         "restart guest 104")


class FakeSpokenTurn:
    def __init__(self, cards=((CALL_ID, GIT_TOOL, DIFF),)):
        self.cards = cards
        self.messages = None
        self.shown = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def __call__(self, messages, requested_model="", client_tools=None, skip_groups=(), on_text=None, **kwargs):
        self.messages = messages
        for call_id, tool, result in self.cards:
            result_cards.show_result(call_id, tool, result)
        self.shown.set()
        self.release.wait(WAIT_SECONDS)
        if on_text:
            on_text("Two lines changed. ")
        return "Two lines changed. The greeting now says hello.", [GIT_TOOL], {}, None


def chunks_of(body: bytes) -> list[dict]:
    return [json.loads(line[len("data: "):]) for line in body.decode().splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"]


class CardsReachTheApps(Server):
    def setUp(self):
        super().setUp()
        self.turn = FakeSpokenTurn()
        for patch in (unittest.mock.patch.object(brain, "run_turn", self.turn),
                      unittest.mock.patch.object(brain, "chat_jobs", brain.ChatJobs()),
                      unittest.mock.patch.object(connections, "load_config", return_value=dict(MANY_MODELS))):
            patch.start()
            self.addCleanup(patch.stop)
        isolated_state.forget_turns()
        self.addCleanup(isolated_state.forget_turns)

    def headers(self):
        return {"X-Arty-Turn-Id": TURN, "X-Arty-Chat-Id": CHAT}

    def chat(self, client="voice", stream=True, messages=None, **extra):
        body = {"messages": messages or [{"role": "user", "content": "what changed in my project?"}], "stream": stream,
                "client": client, **extra}
        return self.request("POST", "/v1/chat/completions", body, self.headers())

    def turn_view(self):
        status, body = self.request("GET", f"/v1/chat/turns/{TURN}", headers=self.headers())
        self.assertEqual(status, 200)
        return json.loads(body)

    def test_a_spoken_stream_sends_the_card_before_the_answer_and_again_at_the_end(self):
        status, body = self.chat()
        self.assertEqual(status, 200)
        chunks = chunks_of(body)
        first_text = next(index for index, chunk in enumerate(chunks) if chunk["choices"][0]["delta"].get("content"))
        card_at = next(index for index, chunk in enumerate(chunks) if "arty_result_card" in chunk)
        self.assertLess(card_at, first_text)
        card = chunks[card_at]["arty_result_card"]
        self.assertEqual((card["call_id"], card["kind"]), (CALL_ID, result_cards.DIFF))
        self.assertEqual(chunks[-1]["result_cards"], [card])
        self.assertEqual(self.turn_view()["result_cards"], [card])

    def test_an_unstreamed_spoken_answer_carries_its_cards(self):
        status, body = self.chat(stream=False)
        self.assertEqual(status, 200)
        self.assertEqual([card["call_id"] for card in json.loads(body)["result_cards"]], [CALL_ID])

    def test_the_desktop_asks_for_cards_with_the_spoken_flag(self):
        status, body = self.chat(client="desktop", stream=False, arty_spoken=True)
        self.assertEqual(len(json.loads(body)["result_cards"]), 1)

    def test_a_typed_turn_carries_no_cards(self):
        for client in ("desktop", "ios", "web"):
            with self.subTest(client=client):
                isolated_state.forget_turns()
                status, body = self.chat(client=client, stream=False)
                self.assertNotIn("result_cards", json.loads(body))
                self.assertEqual(self.turn_view()["result_cards"], [])

    def test_the_card_stays_after_the_speech_is_interrupted(self):
        self.turn.release.clear()
        answered = {}
        chatting = threading.Thread(target=lambda: answered.update(zip(("status", "body"), self.chat())))
        chatting.start()
        self.assertTrue(self.turn.shown.wait(WAIT_SECONDS))
        status, body = self.request("POST", f"/v1/chat/turns/{TURN}/stop", {}, self.headers())
        self.assertEqual((status, json.loads(body)["stopped"]), (200, True))
        self.turn.release.set()
        chatting.join(WAIT_SECONDS)
        view = self.turn_view()
        self.assertTrue(view["stopped"])
        self.assertEqual([card["call_id"] for card in view["result_cards"]], [CALL_ID])
        self.assertEqual([card["call_id"] for card in chunks_of(answered["body"])[-1]["result_cards"]], [CALL_ID])
        status, replayed = self.chat(stream=False)
        self.assertEqual(json.loads(replayed)["arty"].get("stopped"), True)
        self.assertEqual([card["call_id"] for card in json.loads(replayed)["result_cards"]], [CALL_ID])

    def test_a_client_tool_result_sent_back_is_shown_under_its_call_id(self):
        self.turn.cards = ()
        messages = [{"role": "user", "content": "what changed in my project?"},
                    {"role": "assistant", "content": "", "tool_calls": [
                        {"id": "call_client1", "type": "function",
                         "function": {"name": "computer_run_command", "arguments": "{\"command\": \"git diff\"}"}}]},
                    {"role": "tool", "tool_call_id": "call_client1", "content": DIFF}]
        status, body = self.chat(client="desktop", stream=False, messages=messages, arty_spoken=True)
        card, = json.loads(body)["result_cards"]
        self.assertEqual((card["call_id"], card["tool"], card["kind"]), ("call_client1", "computer_run_command", result_cards.DIFF))
        self.assertTrue(self.turn.messages[-1]["content"].endswith(result_cards.ON_SCREEN_NOTE))

    def test_a_turn_with_many_results_keeps_the_newest_and_says_how_many_more(self):
        self.turn.cards = tuple((f"call_{number:03d}", GIT_TOOL, f"result {number}") for number in range(30))
        status, body = self.chat(stream=False)
        cards = json.loads(body)["result_cards"]
        self.assertEqual(len(cards), turn_records.MAX_RESULT_CARDS + 1)
        more, *kept = cards
        self.assertEqual((more["kind"], more["text"], more["count"]), (turn_records.MORE_KIND, "6 more results not shown", 6))
        self.assertEqual([card["call_id"] for card in kept], [f"call_{number:03d}" for number in range(6, 30)])
        self.assertEqual(self.turn_view()["result_cards"], cards)

    def test_a_spoken_chat_job_carries_its_cards(self):
        body = {"messages": [VOICE_SYSTEM, {"role": "user", "content": "what changed in my project?"}], "client": "android"}
        status, started = self.request("POST", "/v1/chat/jobs", body, self.headers())
        self.assertEqual(status, 202)
        job_id = json.loads(started)["id"]
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            job = json.loads(self.request("GET", f"/v1/chat/jobs/{job_id}")[1])
            if job["status"] != "running":
                break
            time.sleep(POLL_SECONDS)
        self.assertEqual(job["status"], "done")
        self.assertEqual([card["call_id"] for card in job["result_cards"]], [CALL_ID])


if __name__ == "__main__":
    unittest.main()
