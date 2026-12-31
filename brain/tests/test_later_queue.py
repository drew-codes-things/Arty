import json
import os
import sys
import threading
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

from test_app_actions import call  # noqa: E402
from test_review_brain import Server  # noqa: E402
from test_round_timings import TimedEngine, answer, offline_turns  # noqa: E402

import agent_loop  # noqa: E402
import archive  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import engine_guard  # noqa: E402
import gpu_wait  # noqa: E402
import later_queue  # noqa: E402
import models  # noqa: E402
import notify  # noqa: E402
import only_talks  # noqa: E402
import passed_on  # noqa: E402
import person_memory  # noqa: E402
import reply_wait  # noqa: E402
import store  # noqa: E402

API_DOCS = Path(__file__).resolve().parents[2] / "docs" / "API.md"
QUESTION = "what were the main causes of the first world war"
CHAT_SECONDS = 5
TRAINING = gpu_wait.Busy(gpu_wait.TRAINING, 1796310000.0)


class FixedBusy:
    def __init__(self, busy):
        self.busy = busy

    def known(self):
        return self.busy

    def refresh(self, config):
        return self.busy


class WithAQueue(unittest.TestCase):
    def setUp(self):
        store.init()
        later_queue.init()
        with store.write_lock, store.connect() as connection:
            connection.execute("DELETE FROM later")
        self.busy = FixedBusy(TRAINING)
        self.told = []
        for target, name, value in ((gpu_wait, "busy_check", self.busy), (gpu_wait, "reply_times", gpu_wait.ReplyTimes()),
                                    (notify, "listeners", [lambda title, message, *_: self.told.append((title, message))])):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def items(self, status=""):
        return later_queue.listed({"status": [status]} if status else {})["items"]


class ChatCase(WithAQueue):
    def setUp(self):
        super().setUp()
        offline_turns(self)

    def turn(self, conversation, *replies, **options):
        engine = TimedEngine(*replies)
        with unittest.mock.patch.object(connections, "http_json", side_effect=engine):
            reply = brain.run_turn(list(conversation), **options)
        return reply[0], reply[1], engine

    def offered(self, question=QUESTION):
        conversation = [{"role": "user", "content": question}]
        reply, tools, engine = self.turn(conversation)
        return conversation + [{"role": "assistant", "content": reply}], reply, tools, engine


class InAChat(ChatCase):
    def test_a_busy_gpu_gets_an_offer_instead_of_a_slow_answer(self):
        _, reply, tools, engine = self.offered()
        self.assertTrue(reply.startswith("The GPU is training my own model, so a reply would be slow."), reply)
        self.assertIn(later_queue.OFFER_QUESTION, reply)
        self.assertEqual((tools, engine.bodies, self.items()), ([later_queue.OFFER_TOOL], [], []))

    def test_the_offer_gives_the_estimate_when_there_is_one(self):
        for seconds in (200, 200, 200):
            gpu_wait.reply_times.record(seconds, TRAINING, {"eval_count": 9})
        self.assertIn("slow (about 3 minutes right now).", self.offered()[1])

    def test_yes_queues_the_question_and_the_model_is_not_asked(self):
        conversation, *_ = self.offered()
        reply, tools, engine = self.turn(conversation + [{"role": "user", "content": "yes please"}])
        self.assertEqual((reply, tools, engine.bodies), (later_queue.QUEUED, [later_queue.QUEUED_TOOL], []))
        self.assertEqual([item["message"] for item in self.items(later_queue.WAITING)], [QUESTION])

    def test_a_yes_that_comes_again_after_the_answer_does_not_ask_the_question_again(self):
        def yes_to(asked):
            return [{"role": "user", "content": QUESTION, "time": asked}, *self.offered()[0][1:], {"role": "user", "content": "yes please", "time": asked + 60}]

        asked = 1796310000.5
        self.turn(yes_to(asked))
        self.finish_the_answer()
        reply, tools, engine = self.turn(yes_to(asked))
        self.assertEqual((reply, tools, engine.bodies), (later_queue.ALREADY_ANSWERED, [later_queue.QUEUED_TOOL], []))
        self.assertEqual([item["status"] for item in self.items()], [later_queue.DONE])
        self.assertEqual(self.turn(yes_to(asked + 3600))[0], later_queue.QUEUED)

    def finish_the_answer(self):
        self.busy.busy, busy = None, self.busy.busy
        self.assertEqual(later_queue.step({}, lambda *_, **__: ("Alliances.", [], {}, None), lambda: False), later_queue.DONE)
        self.busy.busy = busy

    def test_an_answer_that_ends_while_the_yes_comes_again_is_not_asked_a_second_time(self):
        asked = 1796310000.5
        again = [{"role": "user", "content": QUESTION, "time": asked}, *self.offered()[0][1:], {"role": "user", "content": "yes please"}]
        self.turn(again)

        def context_while_the_answer_ends(messages):
            self.finish_the_answer()
            return []

        with unittest.mock.patch.object(later_queue, "conversation_context", side_effect=context_while_the_answer_ends):
            self.assertEqual(self.turn(again)[0], later_queue.ALREADY_ANSWERED)
        self.assertEqual([item["status"] for item in self.items()], [later_queue.DONE])

    def test_only_the_same_words_in_the_same_chat_count_as_answered(self):
        asked = 1796310000.5

        def ask(message, chat):
            token = archive.current_chat.set(chat)
            try:
                return later_queue.add({}, message, [], "android", asked, only_once=True)[1]
            finally:
                archive.current_chat.reset(token)

        self.assertTrue(ask(QUESTION, "one"))
        self.finish_the_answer()
        with self.assertRaises(later_queue.AnsweredAlready):
            ask(QUESTION, "one")
        self.assertTrue(ask(ACTIONS[0], "one"))
        self.assertTrue(ask(QUESTION, "two"))

    def test_a_queued_question_keeps_the_chat_s_confidence_setting(self):
        conversation, *_ = self.offered()
        self.turn(conversation + [{"role": "user", "content": "yes please"}], confidence=85)
        self.turn([{"role": "user", "content": "no rush, what caused the fall of Rome"}], confidence=60)
        with store.connect() as connection:
            stored = [row[0] for row in connection.execute(f"SELECT {later_queue.CONFIDENCE_COLUMN} FROM later ORDER BY id")]
        self.assertEqual(stored, [85, 60])

    def test_now_answers_the_first_question_without_offering_again(self):
        conversation, *_ = self.offered()
        reply, _, engine = self.turn(conversation + [{"role": "user", "content": "no, answer now"}], answer("Alliances and nationalism."))
        self.assertEqual(reply, "Alliances and nationalism.")
        sent = [message["content"] for message in engine.bodies[0]["messages"] if message["role"] in ("user", "assistant")]
        self.assertTrue(sent[-1].endswith(QUESTION), sent[-1])
        self.assertFalse(any(later_queue.OFFER_QUESTION in text or "answer now" in text for text in sent))
        self.assertEqual(self.items(), [])

    def test_something_else_after_the_offer_is_answered_and_not_offered_again(self):
        conversation, *_ = self.offered()
        reply, _, _ = self.turn(conversation + [{"role": "user", "content": "what is the capital city of Peru"}], answer("Lima."))
        self.assertEqual(reply, "Lima.")

    def test_a_background_ask_is_queued_at_once(self):
        reply, tools, engine = self.turn([{"role": "user", "content": f"no rush, {QUESTION}"}])
        self.assertTrue(reply.startswith("The GPU is training my own model, so I'll get back to you"), reply)
        self.assertEqual((tools, engine.bodies, len(self.items())), ([later_queue.QUEUED_TOOL], [], 1))

    def test_a_forwarded_yes_takes_up_no_offer(self):
        note = {"role": "system", "content": person_memory.OTHER_PERSON_NOTE}
        self.turn([note, *self.offered()[0], {"role": "user", "content": "yes please"}], answer("Whose yes is that?"))
        self.assertEqual(self.items(), [])

    def test_a_passed_on_question_waits_marked_as_someone_elses(self):
        note = {"role": "system", "content": person_memory.OTHER_PERSON_NOTE}
        self.turn([note, {"role": "user", "content": f"no rush, {QUESTION}"}])
        self.assertEqual(later_queue.claim_next()["message"], passed_on.quoted(f"no rush, {QUESTION}"))
        self.assertEqual([item["message"] for item in self.items()], [f"Someone's message you passed on: no rush, {QUESTION}"])

    def test_a_question_from_a_shared_chat_is_still_shared_when_it_is_answered_later(self):
        note = {"role": "system", "content": person_memory.SHARED_PLACE_NOTE}
        at_once = [{"role": "user", "content": f"no rush, {QUESTION}"}]
        for is_shared in (True, False):
            notes = [note] if is_shared else []
            offered = self.offered()[0]
            for conversation in (at_once, [*offered, {"role": "user", "content": "yes please"}]):
                with self.subTest(shared=is_shared, turns=len(conversation)):
                    self.turn([*notes, *conversation])
                    run_turn = unittest.mock.Mock(return_value=("Alliances.", [], {}, None))
                    later_queue.answer_one(later_queue.claim_next(), run_turn)
                    self.assertEqual(person_memory.is_shared_place(run_turn.call_args.args[0]), is_shared)

    def test_the_same_question_asked_in_a_shared_chat_too_waits_as_shared(self):
        for shared in (False, True, False):
            later_queue.add({}, QUESTION, [], "android", shared=shared)
        self.assertEqual(later_queue.claim_next()[later_queue.SHARED_COLUMN], 1)

    def test_a_free_gpu_answers_as_usual(self):
        self.busy.busy = None
        self.assertEqual(self.turn([{"role": "user", "content": f"no rush, {QUESTION}"}], answer("Alliances."))[0], "Alliances.")
        self.assertEqual(self.items(), [])

    def test_requests_that_need_the_user_there_are_answered_now(self):
        for said in ("remind me to call the dentist at 3", "send Robin an email about the trip tomorrow",
                     "what is on my screen right now", "delete the note about the shopping list", "thanks"):
            with self.subTest(said=said):
                self.assertNotIn(later_queue.OFFER_QUESTION, self.turn([{"role": "user", "content": said}], answer("Done."))[0])
        voice = [{"role": "system", "content": "(voice mode)"}, {"role": "user", "content": QUESTION}]
        self.assertNotIn(later_queue.OFFER_QUESTION, self.turn(voice, answer("War."))[0])
        picture = [{"role": "user", "content": [{"type": "text", "text": QUESTION}, {"type": "image_url", "image_url": {"url": "x"}}]}]
        self.assertIsNotNone(later_queue.why_not_queued(QUESTION, picture[0], ""))
        self.assertEqual(self.items(), [])

    def test_a_full_queue_answers_now(self):
        conversation, *_ = self.offered()
        with unittest.mock.patch.object(later_queue, "most_waiting", return_value=1):
            later_queue.add({}, "first question here", [], "")
            self.assertEqual(self.turn(conversation + [{"role": "user", "content": "yes"}], answer("Alliances."))[0], "Alliances.")
            self.assertEqual(self.turn([{"role": "user", "content": QUESTION}], answer("Empires."))[0], "Empires.")
            self.assertEqual(self.turn([{"role": "user", "content": f"no rush, {QUESTION}"}], answer("Empires."))[0], "Empires.")
        self.assertEqual(len(self.items()), 1)

    def test_the_switch(self):
        with unittest.mock.patch.object(later_queue, "is_switched_on", return_value=False):
            self.assertNotIn(later_queue.OFFER_QUESTION, self.turn([{"role": "user", "content": QUESTION}], answer("War."))[0])


class Settings(unittest.TestCase):
    def test_brain_json_settings(self):
        for config, on in (({}, True), ({"later_queue": False}, False), ({"later_queue": {"enabled": False}}, False),
                           ({"later_queue": {"most": 3}}, True)):
            with self.subTest(config=config):
                self.assertEqual(later_queue.is_switched_on(config), on)
        self.assertEqual([later_queue.most_waiting(config) for config in ({}, {"later_queue": {"most": 3}}, {"later_queue": {"most": 999}})],
                         [10, 3, 10])
        self.assertEqual(later_queue.expiry_seconds({"later_queue": {"expire_hours": 2}}), 7200)
        self.assertEqual(later_queue.expiry_seconds({"later_queue": {"expire_hours": "soon"}}), 12 * 3600)

    def test_yes_and_now(self):
        for said in ("yes", "Yes please", "ok, thanks", "sure", "later", "get back to me"):
            with self.subTest(said=said):
                self.assertTrue(later_queue.YES.match(said))
                self.assertFalse(later_queue.NOW.match(said))
        for said in ("no", "now", "No, answer now", "just answer it", "I'll wait"):
            with self.subTest(said=said):
                self.assertTrue(later_queue.NOW.match(said))
                self.assertFalse(later_queue.YES.match(said))
        for said in ("yes and also tell me about ww2", "what about the second one"):
            with self.subTest(said=said):
                self.assertFalse(later_queue.YES.match(said) or later_queue.NOW.match(said))


ACTIONS = ("No rush, but delete the note about the dentist and clear my shopping list",
           "When you're free, could you look up pasta recipes and add the ingredients to my shopping list",
           "I'd like you to cancel the meeting with Robin on Friday",
           "whenever you can, remember that Robin likes tea",
           "no hurry, could you book a table for two at the pizza place")


class ActionsAreNeverQueued(ChatCase):
    def test_a_change_or_send_anywhere_in_the_message_is_answered_now(self):
        for said in ACTIONS:
            with self.subTest(said=said):
                self.assertIsNotNone(later_queue.why_not_queued(said, None, ""))
                reply = self.turn([{"role": "user", "content": said}], answer("Done."))[0]
                self.assertNotIn(later_queue.OFFER_QUESTION, reply)
        self.assertEqual(self.items(), [])

    def test_questions_still_are(self):
        for said in (QUESTION, "no rush, what is a good recipe for pasta with mushrooms", "how far is the moon from the earth"):
            with self.subTest(said=said):
                self.assertIsNone(later_queue.why_not_queued(said, None, ""))


QUICK_CHANGES = ("No more weekly recaps please", "Mute the server alerts please",
                 "No rush, decorate your desktop however you like", "When you get a chance, study how I write")
OFFERABLE = ("Can you tell me about the history of Rome, no rush", "What's the best way to make sourdough bread?",
             "How do I change a tyre on my car?", "What should I order at a Thai restaurant?",
             "Explain how compound interest works for savings", "Why did the Roman empire fall apart in the west?",
             "What is the difference between a virus and bacteria?", "Give me a summary of the plot of Hamlet",
             "How does a heat pump actually work in winter?", "Which films won best picture in the nineties?",
             "What's a good set of exercises for back pain?", "How long should I run each week for a 10k?",
             "What time does the sun set in Cardiff today?", "Write me a short poem about autumn leaves",
             "how to order at a Thai restaurant")
STILL_BLOCKED = ("No rush, get rid of the dentist note please", "Whenever you're free, wipe my shopping list",
                 "No rush, let Sam know I'm running late", "When you get a chance, book a table for two at Luigi's",
                 "No hurry, cancel my Friday meeting with Robin", "No rush, bin the note about the dentist",
                 "Whenever you can, drop the dentist appointment from my calendar", "No rush, ditch everything on my shopping list",
                 "No hurry, pop eggs on my shopping list", "No rush, fire off a quick reply to Robin's email saying yes",
                 "No rush, ping Robin that I'm late", "Could you make a note that the boiler was serviced",
                 "please change my dentist appointment to Friday", "set an alarm for seven",
                 "When you get a chance, restart Plex on the server", "No rush, please reboot the media server",
                 "No hurry, kill the stuck download job", "Whenever, could you forward Robin's email to Sam",
                 "Whenever you can, unload the coding model", "No rush, could you tidy my memory",
                 "No rush, could you clean up my notes from last week", "When you're free, sort out my calendar for tomorrow",
                 "No rush, shut down the homelab-host when the backup is done")


class TheActionDetector(unittest.TestCase):
    def test_ordinary_questions_can_be_offered(self):
        for said in OFFERABLE:
            with self.subTest(said=said):
                self.assertIsNone(later_queue.why_not_queued(said, None, ""))

    def test_requests_to_change_or_send_are_not(self):
        for said in STILL_BLOCKED + QUICK_CHANGES:
            with self.subTest(said=said):
                self.assertIsNotNone(later_queue.why_not_queued(said, None, ""))


class LaterSkipsQuickChanges(ChatCase):
    def test_a_later_answer_never_takes_a_quick_path_that_changes_things(self):
        changes = {name: unittest.mock.Mock(return_value="changed") for name in ("weekly", "alerts", "desktop", "style")}
        with unittest.mock.patch.object(brain.weekly_recap, "switch_reply", changes["weekly"]), \
                unittest.mock.patch.object(brain.server_alerts, "switch_reply", changes["alerts"]), \
                unittest.mock.patch.object(brain.desktop_look, "customise", changes["desktop"]), \
                unittest.mock.patch.object(brain.style, "refresh", changes["style"]):
            for said in QUICK_CHANGES:
                with self.subTest(said=said):
                    engine = TimedEngine(answer("I'd do that; say yes in chat and I will."))
                    with unittest.mock.patch.object(connections, "http_json", side_effect=engine):
                        reply = brain.run_turn([{"role": "user", "content": said}], client=later_queue.LATER_CLIENT)[0]
                    self.assertEqual(reply, "I'd do that; say yes in chat and I will.")
        for name, change in changes.items():
            with self.subTest(change=name):
                change.assert_not_called()


class AnsweredLaterReadOnly(ChatCase):
    def test_a_queued_action_is_not_run_and_the_answer_says_so(self):
        later_queue.add({}, ACTIONS[0], [], "android")
        self.busy.busy = None
        run_turn = unittest.mock.Mock()
        self.assertEqual(later_queue.step({}, run_turn, lambda: False), later_queue.DONE)
        run_turn.assert_not_called()
        self.assertEqual(self.items(later_queue.DONE)[0]["answer"], later_queue.NEEDS_DOING)

    def test_the_later_answer_gets_only_read_tools_and_a_write_is_refused(self):
        later_queue.add({}, QUESTION, [], "android")
        self.busy.busy = None
        tools = [{"type": "function", "function": {"name": name, "parameters": {}}}
                 for name in ("research__web_search", "workspace__gmail_send", "memory__create_entities")]
        engine = TimedEngine(call("list_add", list="shopping", items=["pasta"]), answer("Alliances and empires."))
        with unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
                unittest.mock.patch.object(connections.hub, "tools", tools), \
                unittest.mock.patch.object(agent_loop, "run_native_safely") as native:
            self.assertEqual(later_queue.step({}, brain.run_turn, lambda: False), later_queue.DONE)
        native.assert_not_called()
        offered = {tool["function"]["name"] for tool in engine.bodies[0].get("tools") or []}
        self.assertTrue(offered and offered <= later_queue.LATER_READ_TOOLS | {"use_tools"}, offered)
        self.assertIn("research__web_search", offered)
        self.assertIn(later_queue.LATER_NOTE, json.dumps(engine.bodies[0]["messages"]))
        results = [message["content"] for message in engine.bodies[1]["messages"] if message["role"] == "tool"]
        self.assertTrue(any(later_queue.NOT_RUN_LATER in text for text in results), results)
        self.assertEqual(self.items(later_queue.DONE)[0]["answer"], "Alliances and empires.")


class GivesWayToAChat(ChatCase):
    def setUp(self):
        super().setUp()
        self.busy.busy = None
        self.order, self.live_chat = [], threading.Event()
        for target, name, value in ((reply_wait, "busy_checks", [brain.owner_activity.is_chatting_live]),
                                    (reply_wait.time, "sleep", self.chat_ends), (engine_guard, "manual_rpc_busy", lambda: False)):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def chat_ends(self, seconds):
        self.order.append("paused")
        self.live_chat.set()
        self.chat.join(CHAT_SECONDS)

    def chat_starts(self):
        started = threading.Event()

        def chatting():
            with brain.owner_activity.chatting():
                started.set()
                self.live_chat.wait(CHAT_SECONDS)
        self.chat = threading.Thread(target=chatting, daemon=True)
        self.chat.start()
        self.assertTrue(started.wait(CHAT_SECONDS))

    def answered(self, during_the_first_call):
        later_queue.add({}, QUESTION, [], "android")
        engine = TimedEngine(call("list_add", list="shopping", items=["pasta"]), answer("Alliances and empires."))

        def plain_json(url, body=None, headers=None, timeout=600):
            if url.endswith("/api/chat"):
                self.order.append("model call")
                if len(self.order) == 1:
                    during_the_first_call()
            return engine(url, body)

        with unittest.mock.patch.object(connections, "plain_json", plain_json):
            self.assertEqual(later_queue.step({}, brain.run_turn, brain.owner_activity.is_chatting), later_queue.DONE)
        self.assertEqual(self.items(later_queue.DONE)[0]["answer"], "Alliances and empires.")

    def test_it_pauses_between_model_calls_while_the_owner_chats_and_goes_on_after(self):
        self.answered(self.chat_starts)
        self.assertEqual(self.order, ["model call", "paused", "model call"])
        self.assertEqual((brain.owner_activity.chats, brain.owner_activity.is_chatting_live()), (0, False))

    def test_it_does_not_wait_for_itself(self):
        self.answered(lambda: self.assertTrue(brain.owner_activity.is_chatting()))
        self.assertEqual(self.order, ["model call", "model call"])

    def test_its_pauses_are_not_counted_as_the_time_a_chat_reply_takes(self):
        self.answered(lambda: None)
        self.assertEqual(list(gpu_wait.reply_times.samples), [])


class AQuestionIsNotALongJob(ChatCase):
    def setUp(self):
        super().setUp()
        self.check, self.replies = gpu_wait.BusyCheck(), []
        for target, name, value in ((gpu_wait, "busy_check", self.check), (models, "manual_rpc_in_use", lambda *_: False),
                                    (gpu_wait, "lock_is_known_held", lambda path: False), (reply_wait, "busy_checks", [])):
            patcher = unittest.mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def chat_during_the_call(self, said):
        engine = TimedEngine(answer("Alliances."), answer("Lima."))

        def plain_json(url, body=None, headers=None, timeout=600):
            if url.endswith("/api/chat") and not engine.bodies:
                reply = engine(url, body)
                self.assertIsNone(self.check.refresh({}))
                chat = threading.Thread(target=lambda: self.replies.append(brain.run_turn([{"role": "user", "content": said}])[0]), daemon=True)
                chat.start()
                chat.join(CHAT_SECONDS)
                return reply
            return engine(url, body)

        with unittest.mock.patch.object(connections, "plain_json", plain_json):
            self.assertEqual(later_queue.step({}, brain.run_turn, lambda: False), later_queue.DONE)

    def test_a_chat_during_its_model_call_is_answered_at_once(self):
        for said in ("what is the capital city of Peru", "no rush, what is the capital city of Peru"):
            with self.subTest(said=said):
                self.replies.clear()
                later_queue.add({}, QUESTION, [], "android")
                self.chat_during_the_call(said)
                self.assertEqual((self.replies, self.items(later_queue.WAITING)), (["Lima."], []))


class TheWorker(WithAQueue):
    def run_turn(self, messages, client="", confidence=None):
        self.asked.append((messages, client, later_queue._offers_off.get()))
        return "Alliances, empire and nationalism.", ["web_search"], {}, None

    def setUp(self):
        super().setUp()
        self.asked = []

    def step(self, chatting=False, config=None):
        return later_queue.step(config or {}, self.run_turn, lambda: chatting)

    def test_nothing_runs_while_the_gpu_is_busy_or_the_owner_is_chatting(self):
        later_queue.add({}, QUESTION, [], "android")
        self.assertIsNone(self.step())
        self.busy.busy = None
        self.assertIsNone(self.step(chatting=True))
        self.assertEqual(self.asked, [])

    def test_a_free_gpu_answers_the_oldest_and_tells_the_user(self):
        later_queue.add({}, QUESTION, [{"role": "user", "content": "we were talking about history"}], "android")
        later_queue.add({}, "and the second world war, what caused it", [], "android")
        self.busy.busy = None
        self.assertEqual(self.step(), later_queue.DONE)
        messages, client, offers_off = self.asked[0]
        self.assertEqual(messages[0], {"role": "system", "content": later_queue.LATER_NOTE})
        self.assertEqual((messages[-1]["content"], messages[1]["content"], client, offers_off),
                         (QUESTION, "we were talking about history", later_queue.LATER_CLIENT, True))
        done = self.items(later_queue.DONE)[0]
        self.assertEqual((done["answer"], done["tools_used"]), ("Alliances, empire and nationalism.", ["web_search"]))
        self.assertEqual(self.told[0][0], later_queue.ANSWERED_TITLE)
        self.assertIn(f"You asked: {QUESTION}", self.told[0][1])
        self.assertEqual(len(self.items(later_queue.WAITING)), 1)

    def test_a_push_and_the_kept_answer_hold_no_line_of_a_chat_only_model(self):
        self.busy.busy = None
        for line in (only_talks.LINE, only_talks.LINE_BESIDE_A_DEED):
            with self.subTest(line=line):
                later_queue.add({}, QUESTION, [], "android")
                later_queue.step({}, unittest.mock.Mock(return_value=(f"Email sent.\n\n{line}", [], {}, None)), lambda: False)
                self.assertTrue(self.told[-1][1].endswith("\n\nEmail sent."), self.told[-1][1])
                self.assertEqual({item["answer"] for item in self.items(later_queue.DONE)}, {"Email sent."})

    def test_the_notice_about_a_passed_on_question_is_worded_plainly(self):
        self.busy.busy = None
        failing = unittest.mock.Mock(side_effect=OSError("engine gone"))
        for run_turn in (self.run_turn, failing):
            later_queue.add({}, passed_on.quoted(f"no rush\n{QUESTION}"), [], "telegram")
            with self.assertLogs("brain"):
                later_queue.step({}, run_turn, lambda: False)
        self.assertEqual(len(self.told), 2)
        for notice in self.told:
            self.assertTrue(notice[1].startswith(f"Someone's message you passed on: no rush {QUESTION}\n\n"), notice[1])

    def test_a_failure_is_kept_and_told(self):
        later_queue.add({}, QUESTION, [], "")
        self.busy.busy = None
        with self.assertLogs("brain", level="ERROR"):
            self.assertEqual(later_queue.step({}, unittest.mock.Mock(side_effect=OSError("engine gone")), lambda: False),
                             later_queue.FAILED)
        self.assertEqual(self.items(later_queue.FAILED)[0]["answer"], "OSError: engine gone")
        self.assertEqual(self.told[0][0], later_queue.FAILED_TITLE)

    def test_an_answer_or_error_with_half_a_character_is_kept_and_told_once(self):
        self.busy.busy = None
        half, whole = "half \ud83d", "whole \ud83d\ude00"
        for run_turn, status in ((unittest.mock.Mock(return_value=(f"{half} {whole}", [], {}, None)), later_queue.DONE),
                                 (unittest.mock.Mock(side_effect=RuntimeError(f"{half} {whole}")), later_queue.FAILED)):
            with self.subTest(status=status), self.assertLogs("brain"):
                self.told.clear()
                later_queue.add({}, QUESTION, [], "")
                self.assertEqual(later_queue.step({}, run_turn, lambda: False), status)
                self.assertEqual((later_queue.put_back_unanswered(), len(self.told)), (0, 1))
                self.assertIn("half \ufffd whole \U0001f600", self.items(status)[0]["answer"])
                self.told[0][1].encode()

    def test_old_items_expire_with_a_notice(self):
        later_queue.add({}, QUESTION, [], "")
        later_queue.expire_old({"later_queue": {"expire_hours": 1}}, now=later_queue.time.time() + 2 * later_queue.HOUR)
        self.assertEqual(len(self.items(later_queue.EXPIRED)), 1)
        self.assertEqual(self.told[0][0], later_queue.EXPIRED_TITLE)
        self.assertIn(QUESTION, self.told[0][1])

    def test_the_expiry_notice_about_a_passed_on_question_is_worded_plainly(self):
        later_queue.add({}, passed_on.quoted(f"no rush\n{QUESTION}"), [], "telegram")
        later_queue.expire_old({"later_queue": {"expire_hours": 1}}, now=later_queue.time.time() + 2 * later_queue.HOUR)
        self.assertIn(f"\n- Someone's message you passed on: no rush {QUESTION}", self.told[0][1])

    def test_one_being_answered_at_a_restart_waits_again(self):
        later_queue.add({}, QUESTION, [], "")
        later_queue.claim_next()
        self.assertEqual(later_queue.put_back_unanswered(), 1)
        self.assertEqual(len(self.items(later_queue.WAITING)), 1)

    def test_the_switch_stops_the_worker(self):
        later_queue.add({}, QUESTION, [], "")
        self.busy.busy = None
        self.assertIsNone(self.step(config={"later_queue": {"enabled": False}}))


class Routes(Server, WithAQueue):
    def setUp(self):
        WithAQueue.setUp(self)
        Server.setUp(self)
        self.config = {}
        patcher = unittest.mock.patch.object(connections, "load_config", side_effect=lambda: self.config)
        patcher.start()
        self.addCleanup(patcher.stop)

    def call(self, method, path, body=None):
        status, reply = self.request(method, path, body=body)
        return status, json.loads(reply)

    def test_queue_list_and_cancel(self):
        status, item = self.call("POST", "/v1/later", {"message": QUESTION, "client": "ios",
                                                        "context": [{"role": "user", "content": "history chat"}]})
        self.assertEqual((status, item["status"], item["client"]), (201, "waiting", "ios"))
        self.assertEqual(self.call("GET", "/v1/later")[1]["waiting"], 1)
        self.assertEqual(self.call("DELETE", f"/v1/later/{item['id']}")[1]["status"], "cancelled")
        self.assertEqual(self.call("GET", "/v1/later?status=cancelled")[1]["items"][0]["id"], item["id"])
        self.assertEqual(self.call("DELETE", "/v1/later/999999")[0], 404)

    def test_the_same_message_twice_is_kept_once(self):
        first = self.call("POST", "/v1/later", {"message": QUESTION})
        again = self.call("POST", "/v1/later", {"message": QUESTION})
        self.assertEqual((first[0], again[0], again[1]["id"]), (201, 200, first[1]["id"]))
        self.assertEqual(self.call("GET", "/v1/later")[1]["waiting"], 1)

    def test_refusals(self):
        cases = [({"message": "remind me to call Robin at 3"}, 400), ({"message": 5}, 400), ({"message": QUESTION, "context": "x"}, 400),
                 ({"message": "why is that"}, 400), ({"message": "please undo that last one"}, 400),
                 ({"message": "stop it right away please"}, 400)] + [({"message": said}, 400) for said in QUICK_CHANGES]
        for body, status in cases:
            with self.subTest(body=body):
                self.assertEqual(self.call("POST", "/v1/later", body)[0], status)
        self.config = {"later_queue": {"most": 1}}
        self.call("POST", "/v1/later", {"message": QUESTION})
        self.assertEqual(self.call("POST", "/v1/later", {"message": "how far away is the moon from us"})[0], 409)
        self.config = {"later_queue": False}
        self.assertEqual(self.call("POST", "/v1/later", {"message": QUESTION})[0], 403)
        self.assertEqual(self.call("GET", "/v1/later?status=sideways")[0], 400)

    def test_an_answered_item_can_not_be_cancelled(self):
        item, _ = later_queue.add({}, QUESTION, [], "")
        later_queue.finish(item["id"], later_queue.DONE, "War.")
        self.assertEqual(self.call("DELETE", f"/v1/later/{item['id']}")[0], 409)

    def test_the_docs_describe_the_queue(self):
        docs = API_DOCS.read_text()
        for needle in ("GET /v1/later", "POST /v1/later", "DELETE /v1/later/{id}", "later_queue", "later_offer"):
            self.assertIn(needle, docs)


if __name__ == "__main__":
    unittest.main()
