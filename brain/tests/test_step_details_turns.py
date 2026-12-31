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

from test_answers_only import JOB_WAIT_SECONDS, SEARCH, calls  # noqa: E402
from test_reply_steps import RESULTS  # noqa: E402
from test_reply_steps_turns import ASKS, REQUEST, WORDS, StepTurns  # noqa: E402
from test_stream_stop import STREAM_STOP_REPLIES  # noqa: E402

import archive  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import content_screen  # noqa: E402
import devices  # noqa: E402
import person_memory  # noqa: E402
import reply_steps  # noqa: E402
import store  # noqa: E402
import turn_records  # noqa: E402
import who_typed  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

CHAT, TURN = "steps-chat", "steps-open-1"
CAME_BACK = f"{RESULTS}\nA line only the tool said, zebra crossing."
ONLY_THE_TOOL_SAID = "zebra crossing"
WORDS_OF_FILES = ("harbour", "garden", "music", "recipes", "invoices", "summer", "drafts")
REAL_SETTINGS = Path(__file__).resolve().parents[1] / "brain.json"
TRIES = 3
MOST_SECONDS_FOR_ONE_CALL, MOST_SECONDS_FOR_TWELVE = 0.6, 3.0


class OpenedSteps(StepTurns):
    def setUp(self):
        super().setUp()
        isolated_state.forget_turns()
        self.hub_reply.return_value = CAME_BACK

    def asked(self, turn=TURN, chat=CHAT, **fields):
        return self.searched(turn_id=turn, chat_id=chat, **{**ASKS, **fields})

    def get(self, rest="", turn=TURN, chat=CHAT, headers=None):
        status, body = self.request("GET", f"/v1/chat/turns/{turn}/steps{rest}", headers={"X-Arty-Chat-Id": chat, **(headers or {})})[:2]
        return status, json.loads(body)

    def opened(self, turn=TURN, chat=CHAT, headers=None):
        step, = self.get(turn=turn, chat=chat, headers=headers)[1]["steps"]
        return self.get(f"/{step['id']}", turn, chat, headers)[1]

    def assert_nothing_opens(self, turn=TURN, chat=CHAT):
        status, answer = self.get(turn=turn, chat=chat)
        self.assertEqual((status, answer.get("steps")), (200, []))
        self.assert_no_timeline_holds_it()

    def assert_no_timeline_holds_it(self):
        timelines = [record.timeline for record in turn_records.records.items.values() if record.timeline is not None]
        self.assertNotIn(ONLY_THE_TOOL_SAID, repr([timeline.steps for timeline in timelines]))


def listing(number):
    return "\n".join(f"-rw-r--r-- 1 bob bob {line * 7919 % 99991:>8} Dec {line % 28 + 1:>2} 10:{line % 60:02} {WORDS_OF_FILES[(line + number) % 7]}"
                     f"_{WORDS_OF_FILES[line * 3 % 5]}{line}.txt" for line in range(150))


def found_files(number):
    return "\n".join(f"./{'/'.join(WORDS_OF_FILES[(line * step + number) % 7] for step in (1, 2, 3, 5))}/{WORDS_OF_FILES[line % 6]}_{line}.md" for line in range(150))


for inherited in [name for name in dir(OpenedSteps) if name.startswith("test_")]:
    setattr(OpenedSteps, inherited, None)


class FetchedWhenOpened(OpenedSteps):
    def test_a_step_is_fetched_by_its_turn_and_id(self):
        steps = self.timeline(self.asked())["steps"]
        search = next(step for step in steps if step["kind"] == "search")
        self.assertEqual([step["id"] for step in steps if step.get("opens")], [search["id"]])
        sentence = f"Searched the web for {WORDS}"
        self.assertEqual(self.get(), (200, {"turn_id": TURN, "steps": [{"id": search["id"], "sentence": sentence}]}))
        status, opened = self.get(f"/{search['id']}")
        self.assertEqual((status, opened["turn_id"], opened["id"], opened["sentence"]), (200, TURN, search["id"], sentence))
        call, = opened["calls"]
        self.assertEqual(call["input"]["text"], f"query: {WORDS}")
        self.assertIn(ONLY_THE_TOOL_SAID, call["output"]["text"])
        self.assertEqual(call["output"]["type"], "text/plain")

    def test_the_steps_of_a_finished_answer_wait_unchecked_until_they_are_opened(self):
        self.asked()
        timeline, = [record.timeline for record in turn_records.records.items.values() if record.timeline is not None]
        time.sleep(0.2)
        self.assertEqual([step.told.is_checked for step in timeline.steps if step.told is not None], [False])
        self.opened()
        self.assertEqual([step.told.is_checked for step in timeline.steps if step.told is not None], [True])

    def test_the_earlier_words_of_a_chat_are_kept_once(self):
        with unittest.mock.patch.object(brain, "earlier_words", wraps=brain.earlier_words) as read:
            timeline = brain.timeline_for([{"role": "user", "content": "tides"}], brain.turn_limits.Limits(), may_open=True)
            with unittest.mock.patch.object(content_screen, "ReplyGuard", wraps=content_screen.ReplyGuard) as guards:
                self.assertFalse(timeline.details.crosses_the_line("a line about the sea"))
                self.assertFalse(timeline.details.crosses_the_line("another line about the sea"))
        self.assertEqual(read.call_count, 1)
        self.assertLessEqual(guards.call_count, 1)

    def test_what_a_step_holds_does_not_stay_in_the_content_check(self):
        screen = content_screen.RepeatedScreen("", "tides")
        brain.details_for(screen).crosses_the_line(ONLY_THE_TOOL_SAID)
        self.assertEqual(screen.signs, {})

    def test_the_reply_and_the_turn_do_not_grow(self):
        self.assertNotIn(ONLY_THE_TOOL_SAID.encode(), self.asked())
        self.assertNotIn(ONLY_THE_TOOL_SAID, json.dumps(json.loads(self.request(
            "GET", f"/v1/chat/turns/{TURN}", headers={"X-Arty-Chat-Id": CHAT})[1])["timeline"]))

    def test_the_steps_of_a_chat_job_open_too(self):
        self.job_answer(REQUEST, (calls(SEARCH, query=WORDS),), turn_id=TURN, chat_id=CHAT, **ASKS)
        self.assertIn(ONLY_THE_TOOL_SAID, self.opened()["calls"][0]["output"]["text"])

    def test_a_step_that_is_not_there_and_a_turn_that_is_not_there_are_404(self):
        self.asked()
        for rest, turn in (("/999", TURN), ("/x", TURN), ("", "never-asked")):
            with self.subTest(rest=rest, turn=turn):
                self.assertEqual(self.get(rest, turn)[0], 404)

    def test_an_app_that_did_not_ask_for_steps_gets_nothing_new(self):
        self.assertNotIn(b"opens", self.searched(turn_id=TURN, chat_id=CHAT))
        self.assert_nothing_opens()

    def test_two_answers_at_once_open_their_own_steps(self):
        together = threading.Barrier(2)

        def came_back(*_, body, **__):
            together.wait(JOB_WAIT_SECONDS)
            return f"found {body['query']}"
        self.hub_reply.side_effect = came_back
        self.model.script = [calls(SEARCH, query="lighthouse one"), calls(SEARCH, query="lighthouse two")]
        threads = [threading.Thread(target=self.request, args=("POST", "/v1/chat/completions"), kwargs={"body": {
            "messages": [{"role": "user", "content": REQUEST}], "turn_id": f"steps-both-{number}", "chat_id": f"chat-{number}", **ASKS}}) for number in (1, 2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(JOB_WAIT_SECONDS)
        asked = []
        for number in (1, 2):
            call, = self.opened(f"steps-both-{number}", f"chat-{number}")["calls"]
            asked.append(call["input"]["text"].removeprefix("query: "))
            self.assertEqual(call["output"]["text"], f"found {asked[-1]}")
            self.assertEqual(self.get(turn=f"steps-both-{number}", chat=f"chat-{3 - number}")[0], 404)
        self.assertEqual(sorted(asked), ["lighthouse one", "lighthouse two"])


class WhoMayOpen(OpenedSteps):
    def device_headers(self):
        key = devices.new_device_key()
        store.add_device("phone", "192.0.2.50", devices.key_hash(key))
        return {"Authorization": f"Bearer {key}"}

    def test_the_owners_own_device_may_open_them(self):
        self.asked()
        self.assertIn(ONLY_THE_TOOL_SAID, self.opened(headers=self.device_headers())["calls"][0]["output"]["text"])

    def test_a_key_the_brain_does_not_know_may_not(self):
        self.asked()
        self.assertEqual(self.get("/1", headers={"Authorization": "Bearer someone-else"})[0], 401)

    def test_a_key_that_is_not_the_owners_may_not_even_with_its_own_turn(self):
        with unittest.mock.patch.object(brain, "turn_owner", return_value="someone else"):
            self.asked()
            self.assertEqual(self.get()[0], 404)
        self.assert_no_timeline_holds_it()

    def test_another_chat_may_not(self):
        self.asked()
        self.assertEqual(self.get(chat="another-chat")[0], 404)

    def test_a_shared_place_and_words_of_others_keep_nothing(self):
        for note in (person_memory.SHARED_PLACE_NOTE, person_memory.OTHER_PERSON_NOTE):
            with self.subTest(note=note):
                isolated_state.forget_turns()
                self.asked(messages=[{"role": "system", "content": note}, {"role": "user", "content": REQUEST}])
                self.assert_nothing_opens()

    def test_a_chat_bot_keeps_nothing(self):
        for client in sorted(who_typed.BOT_CLIENTS):
            with self.subTest(client=client):
                isolated_state.forget_turns()
                self.assertNotIn(b"opens", self.asked(client=client))
                self.assert_nothing_opens()

    def test_a_chat_bot_keeps_nothing_even_when_it_marks_nothing(self):
        messages, caller = [{"role": "user", "content": REQUEST}], brain.Caller("", CHAT, brain.TURN_OWNER)

        def opens(client):
            return brain.opens_its_steps(messages, client, caller, TURN, brain.turn_limits.UNLIMITED)
        self.assertTrue(opens("desktop"))
        self.assertEqual([client for client in who_typed.BOT_CLIENTS if opens(client)], [])

    def test_a_turn_in_test_mode_or_without_a_chat_keeps_nothing(self):
        self.assertNotIn(b"opens", self.asked(chat="a-chat-in-test-mode", test=True))
        self.assertNotIn(b"opens", self.asked(turn="steps-open-2", chat=""))

    def test_a_turn_of_the_add_on_shows_only_labels(self):
        def turn(*_, **__):
            with brain.reply_steps.tool(SEARCH, {"query": WORDS}) as ran:
                ran.came_back(CAME_BACK)
            return "An answer.", [SEARCH], {}, None
        add_on = unittest.mock.Mock(turn=turn, listed_models=lambda: [])
        with unittest.mock.patch.object(brain, "local_addon", add_on):
            steps = self.timeline(self.asked())["steps"]
        self.assertIn("Searched the web", [step["label"] for step in steps])
        self.assertNotIn("opens", json.dumps(steps))
        self.assert_nothing_opens()

    def test_a_reply_that_was_replaced_opens_nothing(self):
        self.model.reply = STREAM_STOP_REPLIES[0][1]
        self.asked()
        self.assert_nothing_opens()

    def test_the_log_the_disk_and_the_saved_chat_hold_none_of_it(self):
        for private in (False, True):
            with self.subTest(private=private), self.assertLogs(level="DEBUG") as logged:
                self.asked(turn=f"steps-log-{private}", private=private)
                self.assertIn(ONLY_THE_TOOL_SAID, self.opened(f"steps-log-{private}")["calls"][0]["output"]["text"])
            self.assertNotIn(ONLY_THE_TOOL_SAID, "\n".join(logged.output))
        isolated_state.wait_for_the_turn_notes()
        folders = {isolated_state.FOLDER, Path(store.DB_FILE).parent, Path(brain.connections.load_config().get("conversations_dir") or isolated_state.FOLDER)}
        holding = [path for folder in folders for path in folder.rglob("*") if path.is_file() and ONLY_THE_TOOL_SAID.encode() in path.read_bytes()]
        self.assertEqual(holding, [])


class GoneWithTheTurn(OpenedSteps):
    def kept_timeline(self):
        self.asked()
        record, = turn_records.records.items.values()
        self.assertTrue(record.timeline.sentences())
        return record.timeline

    def assert_gone(self, timeline):
        self.assertEqual(timeline.sentences(), [])
        self.assertNotIn(ONLY_THE_TOOL_SAID, repr(timeline.steps))

    def test_a_deleted_chat_takes_them_at_once(self):
        timeline = self.kept_timeline()
        with unittest.mock.patch.object(archive, "remove_chat", return_value=[]):
            self.assertEqual(self.request("DELETE", f"/v1/conversations/{CHAT}")[0], 200)
        self.assertEqual(self.get()[0], 404)
        self.assert_gone(timeline)

    def test_they_last_as_long_as_the_turn(self):
        timeline = self.kept_timeline()
        records, now = turn_records.records, turn_records.records.clock()
        with unittest.mock.patch.object(records, "clock", return_value=now + turn_records.KEEP_SECONDS - 60):
            self.assertEqual(self.get()[0], 200)
        with unittest.mock.patch.object(records, "clock", return_value=now + turn_records.KEEP_SECONDS + 60):
            self.assertEqual(self.get()[0], 404)
        self.assert_gone(timeline)

    def test_the_oldest_go_when_there_are_too_many_turns(self):
        timeline = self.kept_timeline()
        with unittest.mock.patch.object(turn_records, "MAX_RECORDS", 0):
            self.assertEqual(self.get()[0], 404)
        self.assert_gone(timeline)

    def test_a_restart_answers_404_and_never_an_empty_step(self):
        timeline = self.kept_timeline()
        turn_records.records.clear()
        self.assertEqual(self.get("/1")[0], 404)
        self.assert_gone(timeline)

    def test_a_turn_that_runs_again_replaces_them(self):
        records = turn_records.TurnRecords()
        first, _ = records.claim("again")
        first.keep_steps(brain.timeline_for([], brain.turn_limits.UNLIMITED, may_open=True))
        records.fail(first)
        records.claim("again")
        self.assertIsNone(first.timeline.details)



class TimeToOpen(unittest.TestCase):
    def seconds_to_open(self, make, count):
        messages = [{"role": "user", "content": "look at my files"}]
        with unittest.mock.patch.object(connections, "load_config", return_value=json.loads(REAL_SETTINGS.read_text())):
            hidden = brain.private_text_of_turn([], None)
        tries = []
        for _ in range(TRIES):
            timeline = brain.timeline_for(messages, brain.turn_limits.Limits(), may_open=True)
            timeline.details.open_with(hidden)
            with reply_steps.recording(timeline):
                for number in range(count):
                    with reply_steps.tool("workspace__run_command", {"command": f"ls {number}"}) as ran:
                        ran.came_back(make(number))
            started = time.process_time()
            self.assertEqual(len(timeline.opened("1")["calls"]), count)
            tries.append(time.process_time() - started)
        return min(tries)

    def test_a_full_step_and_twelve_joined_ones_open_quickly(self):
        for make in (listing, found_files):
            for count, most in ((1, MOST_SECONDS_FOR_ONE_CALL), (12, MOST_SECONDS_FOR_TWELVE)):
                with self.subTest(make=make.__name__, count=count):
                    self.assertLess(self.seconds_to_open(make, count), most)

    def test_an_opened_step_is_read_as_a_whole_only(self):
        screen = content_screen.RepeatedScreen("", "write a story about the sea")
        with unittest.mock.patch.object(content_screen, "sentence_pieces", side_effect=AssertionError("read in pieces")), \
                unittest.mock.patch.object(content_screen.RepeatedScreen, "texts_that_matter", return_value=("a",)):
            self.assertFalse(brain.details_for(screen).crosses_the_line("A line. Another line."))


if __name__ == "__main__":
    unittest.main()
