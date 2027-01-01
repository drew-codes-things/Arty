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

from test_review_brain import KEY, Server  # noqa: E402

import allow_cards  # noqa: E402
import brain  # noqa: E402
import devices  # noqa: E402
import main_calls  # noqa: E402
import passed_on  # noqa: E402
import person_memory  # noqa: E402
import policy  # noqa: E402
import share_links  # noqa: E402
import store  # noqa: E402
import turn_follow  # noqa: E402
import turn_records  # noqa: E402

CHAT, TURN = "chat-handoff-1", "turn-handoff-1"
QUESTION = "tell me about tides"
FIRST, SECOND, LAST = "Tides come from the moon. ", "The sun helps too. ", "That is all."
WAIT_SECONDS = 5
CLIENT_NOTICED_SECONDS = 0.5
REASON = "sending the email to sam@example.com"


class SlowReply:
    def __init__(self):
        self.said, self.go_on, self.finish = threading.Event(), threading.Event(), threading.Event()
        self.answer, self.gone_at_the_end = FIRST + SECOND + LAST, None

    def __call__(self, messages, requested_model="", client_tools=None, skip_groups=(), on_text=None, **named):
        on_text(FIRST)
        self.said.set()
        self.go_on.wait(WAIT_SECONDS)
        on_text(SECOND)
        self.finish.wait(WAIT_SECONDS)
        self.gone_at_the_end = main_calls.client_has_gone()
        return self.answer, [], {}, None


class Following(Server):
    def setUp(self):
        super().setUp()
        share_links.init()
        with store.connect() as connection:
            connection.executescript(store.ALLOW_CARDS_SCHEMA)
            connection.execute("DELETE FROM allow_cards")
        self.reply = SlowReply()
        for patch in (unittest.mock.patch.object(brain, "run_turn", self.reply),
                      unittest.mock.patch.object(brain, "chat_jobs", brain.ChatJobs())):
            patch.start()
            self.addCleanup(patch.stop)
        isolated_state.forget_turns()
        self.addCleanup(isolated_state.forget_turns)
        self.addCleanup(self.reply.finish.set)
        self.addCleanup(self.reply.go_on.set)
        self.phone, self.phone_id = self.linked("Pixel 9")
        self.desktop, self.desktop_id = self.linked("Study PC")

    def linked(self, name):
        key = devices.new_device_key()
        return key, store.add_device(name, "192.0.2.50", devices.key_hash(key))

    def headers(self, key, chat=CHAT):
        return {"Authorization": f"Bearer {key}", "X-Arty-Chat-Id": chat, "X-Arty-Turn-Id": TURN}

    def body(self, **fields):
        return {"messages": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello."},
                             {"role": "user", "content": QUESTION}], "stream": True, "chat_id": CHAT, **fields}

    def start_stream(self, **fields):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=WAIT_SECONDS)
        self.addCleanup(connection.close)
        connection.request("POST", "/v1/chat/completions", json.dumps(self.body(**fields)).encode(), self.headers(self.phone))
        response = connection.getresponse()
        self.assertTrue(self.reply.said.wait(WAIT_SECONDS))
        return connection, response

    def start_job(self, **fields):
        status, sent = self.request("POST", "/v1/chat/jobs", self.body(**fields), self.headers(self.phone), authorised=False)
        self.assertEqual(status, 202, sent)
        self.assertTrue(self.reply.said.wait(WAIT_SECONDS))
        return json.loads(sent)["id"]

    def listed(self, key=None):
        return json.loads(self.request("GET", "/v1/chat/turns", headers=self.headers(key or self.desktop), authorised=False)[1])["turns"]

    def follow(self, after=0, wait=0, key=None, chat=CHAT):
        status, sent = self.request("GET", f"/v1/chat/turns/{TURN}/follow?after={after}&wait={wait}",
                                    headers=self.headers(key or self.desktop, chat), authorised=False)
        return status, json.loads(sent)

    def follow_to_the_end(self, found):
        words, seen = found["text"], [found]
        while not seen[-1]["over"]:
            status, more = self.follow(seen[-1]["next"], WAIT_SECONDS)
            self.assertEqual(status, 200)
            words = more["text"] if more["replaces"] else words + more["text"]
            seen.append(more)
        return words, seen


class PickedUpInTheMiddleOfAReply(Following):
    def test_the_other_device_finds_the_chat_with_what_was_asked(self):
        self.start_stream()
        found, = self.listed()
        self.assertEqual({name: found[name] for name in ("turn_id", "chat_id", "began_on", "asked", "state", "needs_yes")},
                         {"turn_id": TURN, "chat_id": CHAT, "began_on": "Pixel 9", "asked": QUESTION, "state": "running",
                          "needs_yes": False})

    def asked_with(self, question):
        self.start_stream(messages=[{"role": "user", "content": question}])
        found, = self.listed()
        self.assertEqual(self.follow()[1]["asked"], found["asked"])
        return found["asked"]

    def test_a_long_question_is_handed_over_whole(self):
        question = "word " * 6_000 + "and the point comes last"
        self.assertEqual(self.asked_with(question), question)

    def test_a_question_far_too_long_says_what_is_left_out(self):
        question = "x" * (turn_follow.ASKED_CHARS + 1_234)
        kept, _, said = self.asked_with(question).rpartition("\n")
        self.assertEqual(said, f"({len(question) - len(kept):,} more characters are left out here.)")
        self.assertEqual(len(kept) + 1 + len(said), turn_follow.ASKED_CHARS)

    def test_it_gets_the_words_so_far_then_the_rest_and_nothing_twice(self):
        self.start_stream()
        first = self.follow()[1]
        self.assertEqual((first["text"], first["over"], first["asked"]), (FIRST, False, QUESTION))
        self.assertEqual(first["earlier"], [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello."}])
        self.reply.go_on.set()
        second = self.follow(first["next"], WAIT_SECONDS)[1]
        self.assertEqual(second["text"], SECOND)
        self.assertNotIn("earlier", second)
        self.reply.finish.set()
        words, seen = self.follow_to_the_end(second)
        self.assertEqual(first["text"] + words, self.reply.answer)
        self.assertEqual((seen[-1]["state"], seen[-1]["replaces"], seen[-1]["allow_card"]), ("done", False, None))

    def test_an_answer_that_took_its_first_words_back_replaces_them(self):
        self.reply.answer = "I got that wrong. Tides are slow."
        self.start_stream()
        first = self.follow()[1]
        self.reply.go_on.set()
        self.reply.finish.set()
        words, seen = self.follow_to_the_end(first)
        self.assertEqual((words, seen[-1]["replaces"]), (self.reply.answer, True))

    def test_the_reply_goes_on_when_the_first_device_hangs_up_while_another_follows(self):
        connection, response = self.start_stream()
        first = self.follow()[1]
        response.close()
        connection.close()
        self.reply.go_on.set()
        time.sleep(CLIENT_NOTICED_SECONDS)
        self.reply.finish.set()
        self.follow_to_the_end(first)
        self.assertFalse(self.reply.gone_at_the_end)

    def test_a_chat_job_goes_on_when_only_the_other_device_asks_after_it(self):
        job = self.start_job(stream=False)
        with brain.chat_jobs.lock:
            brain.chat_jobs.polled[job] = time.time() - brain.CLIENT_GONE_SECONDS - 1
        first = self.follow()[1]
        self.reply.go_on.set()
        self.reply.finish.set()
        words, _ = self.follow_to_the_end(first)
        self.assertEqual(words, self.reply.answer)
        self.assertFalse(self.reply.gone_at_the_end)

    def test_a_stop_ends_it_at_the_words_before_the_stop(self):
        self.start_stream()
        first = self.follow()[1]
        self.assertEqual(self.request("POST", f"/v1/chat/turns/{TURN}/stop", {}, self.headers(self.desktop), authorised=False)[0], 200)
        after = self.follow(first["next"], WAIT_SECONDS)[1]
        self.assertEqual((after["text"], after["stopped"], after["over"]), ("", True, True))

    def test_a_stopped_reply_is_no_longer_listed_while_it_winds_down(self):
        self.start_stream()
        self.request("POST", f"/v1/chat/turns/{TURN}/stop", {}, self.headers(self.desktop), authorised=False)
        self.assertEqual(self.listed(), [])
        self.assertIsNone(self.reply.gone_at_the_end)

    def test_a_removed_device_gets_no_more_of_it(self):
        self.start_stream()
        first, found = self.follow()[1], []
        waiting = threading.Thread(target=lambda: found.append(self.follow(first["next"], WAIT_SECONDS)))
        waiting.start()
        time.sleep(CLIENT_NOTICED_SECONDS)
        self.request("DELETE", f"/v1/devices/{self.desktop_id}")
        self.reply.go_on.set()
        waiting.join(WAIT_SECONDS * 2)
        self.assertEqual(found[0][0], 401)
        self.assertNotIn(SECOND, json.dumps(found[0][1]))
        self.assertEqual(self.request("GET", "/v1/chat/turns", headers=self.headers(self.desktop), authorised=False)[0], 401)

    def test_the_log_holds_none_of_the_words(self):
        with self.assertLogs("brain", "INFO") as logged:
            self.start_stream()
            self.listed()
            self.follow()
        written = "\n".join(logged.output)
        self.assertNotIn(QUESTION, written)
        self.assertNotIn(FIRST.strip(), written)


class WhatIsNeverOffered(Following):
    def is_kept_to_itself(self):
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.follow()[0], 404)

    def test_a_private_chat(self):
        self.start_stream(private=True)
        self.is_kept_to_itself()

    def test_a_private_chat_job(self):
        self.start_job(stream=False, incognito=True)
        self.is_kept_to_itself()

    def test_a_shared_place(self):
        messages = [{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}, {"role": "user", "content": QUESTION}]
        self.start_stream(messages=messages)
        self.is_kept_to_itself()

    def test_words_passed_on_from_someone_else(self):
        messages = [{"role": "system", "content": person_memory.OTHER_PERSON_NOTE}, {"role": "user", "content": QUESTION}]
        self.start_stream(messages=messages)
        self.is_kept_to_itself()

    def test_a_newest_message_marked_as_passed_on(self):
        self.start_stream(messages=[{"role": "user", "content": QUESTION, "passed_on": True}])
        self.is_kept_to_itself()

    def test_a_turn_with_no_chat_or_no_turn_id_and_a_test(self):
        messages = [{"role": "user", "content": QUESTION}]

        def text_of(message):
            return message["content"]
        self.assertIsNone(turn_follow.pick_up("", CHAT, "Pixel 9", messages, text_of))
        self.assertIsNone(turn_follow.pick_up(TURN, "", "Pixel 9", messages, text_of))
        caller = brain.caller_identity(f"Bearer {KEY}", {"chat_id": CHAT})
        in_a_test = brain.turn_limits.Limits(test="kitchen~00000000")
        self.assertIsNone(brain.Handler.pick_up_of(None, {"turn_id": TURN, "chat_id": CHAT}, messages, in_a_test, "", caller))

    def test_another_chat_gets_nothing(self):
        self.start_stream()
        self.assertEqual(self.follow(chat="another-chat")[0], 404)


class AQuestionWaitingInTheChat(Following):
    def test_the_chat_can_be_picked_up_and_answered_on_the_other_device(self):
        def asks(messages, *_, on_text=None, caller=None, turn_key="", client="", **__):
            answer = policy.approval_question(REASON)
            on_text(answer)
            brain.raise_chat_card(answer, brain.conversation_key(messages, client, caller), turn_key)
            return answer, [], {}, None

        with unittest.mock.patch.object(brain, "run_turn", asks):
            self.request("POST", "/v1/chat/completions", self.body(), self.headers(self.phone), authorised=False)
        found, = self.listed()
        self.assertEqual((found["state"], found["needs_yes"]), ("done", True))
        picked = self.follow()[1]
        self.assertEqual((picked["allow_card"]["state"], picked["allow_card"]["offer"]), ("pending", "everywhere"))
        messages = [*picked["earlier"], {"role": "user", "content": picked["asked"]},
                    {"role": "assistant", "content": picked["text"]}, {"role": "user", "content": "yes"}]
        caller = brain.caller_identity(f"Bearer {self.desktop}", {"chat_id": found["chat_id"]})
        with unittest.mock.patch.object(brain, "archive_turn"):
            self.assertIsNone(brain.closed_card_reply(messages, "", caller))
        self.assertEqual(self.listed(), [])
        self.assertEqual(self.follow()[1]["allow_card"]["line"], "Allowed by a yes in the chat on Study PC")


    def test_a_card_that_ran_out_is_not_listed(self):
        self.start_stream()
        record, = turn_records.records.with_a_pick_up()
        self.reply.go_on.set()
        self.reply.finish.set()
        self.assertTrue(record.wait_until_finished(WAIT_SECONDS))
        card = store.add_allow_card("card-that-ran-out", allow_cards.OWNER, allow_cards.CHAT_KIND, REASON, time.time() + 60, turn=record.key)
        self.assertEqual([found["needs_yes"] for found in self.listed()], [True])
        with store.connect() as connection:
            connection.execute("UPDATE allow_cards SET expires = ? WHERE id = ?", (time.time() - 1, card["id"]))
        self.assertEqual(self.listed(), [])


class AStop(unittest.TestCase):
    def setUp(self):
        self.records, self.jobs = turn_records.TurnRecords(), brain.ChatJobs()
        self.record = self.records.claim("a-turn")[0]
        self.record.pick_up = turn_follow.PickUp(TURN, CHAT, "Pixel 9", QUESTION)
        self.record.add_text(FIRST)
        self.record.stopped, self.record.texts_before_stop = True, 1

    def test_the_words_end_there_even_when_the_whole_answer_is_kept(self):
        self.record.state, self.record.answer = turn_records.DONE, FIRST + SECOND
        self.assertEqual(turn_follow.words_after(self.record, 0)["text"], FIRST)

    def test_it_is_over_at_once(self):
        self.assertTrue(self.record.is_running)
        self.assertTrue(turn_follow.is_over(self.record))

    def test_nobody_who_follows_keeps_it_going(self):
        turn_records.records.follow(self.record)
        self.assertFalse(self.jobs.is_still_wanted("a-job", self.record))
        self.record.stopped = False
        self.assertTrue(self.jobs.is_still_wanted("a-job", self.record))


class WhatIsHandedOver(unittest.TestCase):
    def picked_up(self, messages, client="", owner=brain.TURN_OWNER):
        caller = brain.Caller("a-key", brain.archive.chat_key(CHAT), owner)
        return brain.Handler.pick_up_of(None, {"turn_id": TURN, "chat_id": CHAT}, messages, brain.turn_limits.UNLIMITED, client, caller)

    def test_only_a_turn_of_the_owner(self):
        messages = [{"role": "user", "content": QUESTION}]
        self.assertEqual(self.picked_up(messages).asked, QUESTION)
        self.assertIsNone(self.picked_up(messages, owner="another-key"))

    def test_no_system_text_and_no_app_notes(self):
        note = "\n<context>the owner is at the desk</context>"
        found = self.picked_up([{"role": "system", "content": "secret rules"}, {"role": "user", "content": f"hi{note}"},
                                {"role": "assistant", "content": "Hello."}, {"role": "tool", "content": "a tool result"},
                                {"role": "user", "content": QUESTION + note}], client="desktop")
        self.assertEqual(found.asked, QUESTION)
        self.assertEqual(found.earlier, ({"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello."}))

    def test_an_earlier_message_that_was_passed_on_stays_marked(self):
        found = self.picked_up([{"role": "user", "content": "pay me", "passed_on": True}, {"role": "assistant", "content": "Noted."},
                                {"role": "user", "content": QUESTION}])
        self.assertTrue(passed_on.is_quoted(found.earlier[0]["content"]))


class HowMuchOfTheChatGoesAlong(unittest.TestCase):
    def test_only_the_newest_messages_that_fit(self):
        messages = [{"role": "user", "content": str(number)} for number in range(60)]
        kept = turn_follow.earlier_words(messages, lambda message: message["content"])
        self.assertEqual([message["content"] for message in kept], [str(number) for number in range(20, 60)])
        long = [{"role": "user", "content": "a" * turn_follow.EARLIER_CHARS}, {"role": "assistant", "content": "b"}]
        self.assertEqual([message["content"] for message in turn_follow.earlier_words(long, lambda message: message["content"])], ["b"])


if __name__ == "__main__":
    unittest.main()
