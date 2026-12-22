import json
import sys
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_review_brain import KEY, Server  # noqa: E402

import agent_loop  # noqa: E402
import allow_cards  # noqa: E402
import background_tasks  # noqa: E402
import brain  # noqa: E402
import policy  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402

REASON = "sending the email to sam@example.com"
RACES = 20


def chat(first, *rest):
    return [{"role": "user", "content": first}, *rest]


def asked_then(answer, first="email Sam the plan"):
    return chat(first, {"role": "assistant", "content": policy.approval_question(REASON)}, {"role": "user", "content": answer})


def owner_of(messages, caller):
    return brain.conversation_key(messages, "", caller)


def caller_for(chat_id=""):
    return brain.caller_identity(f"Bearer {KEY}", {"chat_id": chat_id} if chat_id else {})


def ask_in_a_turn(turn_id, first="email Sam the plan", chat_id=""):
    caller = caller_for(chat_id)
    messages = chat(first)
    turn = brain.turn_key_for(caller, {"turn_id": turn_id})
    brain.raise_chat_card(policy.approval_question(REASON), owner_of(messages, caller), turn)
    return caller, turn


def card_of(caller, first="email Sam the plan"):
    return store.newest_card_for(owner_of(chat(first), caller), allow_cards.CHAT_KIND, REASON)


class ChatCards(unittest.TestCase):
    def setUp(self):
        store.init()
        for name, value in (("archive_turn", lambda *details: None), ("connections", unittest.mock.Mock())):
            patcher = unittest.mock.patch.object(brain, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_yes_after_the_turn_was_stopped_is_refused_as_withdrawn(self):
        caller, turn = ask_in_a_turn("turn-stopped-1")
        self.assertEqual(allow_cards.withdraw_turn(turn), 1)
        reply = brain.closed_card_reply(asked_then("yes go ahead"), "", caller)
        self.assertEqual(reply, allow_cards.WITHDRAWN_REPLY)
        self.assertIn("withdrawn", reply)
        self.assertEqual(card_of(caller)["state"], allow_cards.WITHDRAWN)

    def test_a_yes_to_a_card_nobody_stopped_is_taken_once_and_its_retry_still_goes_through(self):
        caller, _ = ask_in_a_turn("turn-kept-1", first="email Sam the kept plan")
        messages = asked_then("yes", first="email Sam the kept plan")
        self.assertIsNone(brain.closed_card_reply(messages, "", caller))
        card = card_of(caller, "email Sam the kept plan")
        self.assertEqual((card["state"], card["answered_by"]), (allow_cards.ALLOWED, allow_cards.CHAT_YES_LABEL))
        self.assertIsNone(brain.closed_card_reply(messages, "", caller))

    def test_a_new_message_that_is_not_a_yes_withdraws_the_open_card(self):
        caller, _ = ask_in_a_turn("turn-moved-on", first="email Sam the other plan")
        brain.closed_card_reply(asked_then("wait, which Sam?", first="email Sam the other plan"), "", caller)
        self.assertEqual(card_of(caller, "email Sam the other plan")["state"], allow_cards.WITHDRAWN)

    def test_a_stop_that_comes_before_the_card_is_raised_still_withdraws_it(self):
        caller = caller_for()
        turn = brain.turn_key_for(caller, {"turn_id": "turn-early-stop"})
        allow_cards.withdraw_turn(turn)
        brain.raise_chat_card(policy.approval_question(REASON), owner_of(chat("early stop plan"), caller), turn)
        self.assertEqual(card_of(caller, "early stop plan")["state"], allow_cards.WITHDRAWN)

    def test_stopping_one_turn_leaves_another_conversations_card_answerable(self):
        first, first_turn = ask_in_a_turn("turn-a", first="plan A", chat_id="chat-a")
        second, _ = ask_in_a_turn("turn-b", first="plan B", chat_id="chat-b")
        allow_cards.withdraw_turn(first_turn)
        self.assertEqual(card_of(first, "plan A")["state"], allow_cards.WITHDRAWN)
        self.assertIsNone(brain.closed_card_reply(asked_then("yes", first="plan B"), "", second))
        self.assertEqual(card_of(second, "plan B")["state"], allow_cards.ALLOWED)

    def test_a_private_chat_s_card_never_writes_down_what_it_asks_and_its_yes_still_counts(self):
        first = "email Sam the private plan"
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            caller, turn = ask_in_a_turn("turn-private", first=first)
        cards = store.allow_cards_after(0, owner_of(chat(first), caller))
        self.assertEqual([card["text"] for card in cards], [allow_cards.PRIVATE_CARD_TEXT])
        with store._cards_connection() as connection:
            self.assertNotIn(REASON, [row["text"] for row in connection.execute(
                "SELECT text FROM allow_cards WHERE turn = ?", (turn,))])
        with unittest.mock.patch.object(allow_cards, "_private_cards", {}):
            self.assertEqual(brain.closed_card_reply(asked_then("yes", first=first), "", caller), allow_cards.NO_OPEN_CARD_REPLY)
        self.assertEqual(brain.closed_card_reply(asked_then("yes", first="another chat"), "", caller), allow_cards.NO_OPEN_CARD_REPLY)
        self.assertIsNone(brain.closed_card_reply(asked_then("yes", first=first), "", caller))
        self.assertEqual(store.get_allow_card(cards[0]["id"])["state"], allow_cards.ALLOWED)

    def test_a_yes_to_a_private_card_that_was_withdrawn_does_nothing(self):
        first = "email Sam the stopped private plan"
        with turn_limits.for_turn(turn_limits.Limits(private=True)):
            caller, turn = ask_in_a_turn("turn-private-stopped", first=first)
        allow_cards.withdraw_turn(turn)
        self.assertEqual(brain.closed_card_reply(asked_then("yes", first=first), "", caller), allow_cards.WITHDRAWN_REPLY)

    def test_an_answer_that_is_not_text_raises_no_card_and_does_not_break_the_turn(self):
        caller = caller_for()
        owner = owner_of(chat("odd answer plan"), caller)
        for answer in (None, 429, ["list"]):
            brain.raise_chat_card(answer, owner, "turn-odd")
        self.assertIsNone(store.newest_card_for(owner, allow_cards.CHAT_KIND, REASON))

    def test_a_yes_with_no_open_card_never_falls_back_to_the_question_in_the_history(self):
        reply = brain.closed_card_reply(asked_then("yes", first="a question nobody raised"), "", caller_for())
        self.assertEqual(reply, allow_cards.NO_OPEN_CARD_REPLY)

    def test_a_trimmed_history_in_the_same_chat_still_finds_its_expired_card(self):
        caller, _ = ask_in_a_turn("turn-trim", first="plan before the trim", chat_id="telegram-5")
        with store._cards_connection() as connection:
            connection.execute("UPDATE allow_cards SET expires = ? WHERE id = ?",
                               (time.time() - 1, card_of(caller, "plan before the trim")["id"]))
        reply = brain.closed_card_reply(asked_then("yes", first="a later message after trimming"), "", caller)
        self.assertEqual(reply, allow_cards.EXPIRED_REPLY)

    def test_a_turn_without_an_id_never_withdraws_anything(self):
        caller, _ = ask_in_a_turn("", first="no id plan")
        self.assertEqual(allow_cards.withdraw_turn(""), 0)
        self.assertEqual(card_of(caller, "no id plan")["state"], allow_cards.PENDING)

    def test_a_yes_racing_a_stop_on_threads_is_either_taken_or_withdrawn_never_both(self):
        for attempt in range(RACES):
            first = f"race plan {attempt}"
            caller, turn = ask_in_a_turn(f"race-{attempt}", first=first)
            start = threading.Barrier(2)
            replies = []
            threads = [threading.Thread(target=lambda: (start.wait(), replies.append(
                           brain.closed_card_reply(asked_then("yes", first=first), "", caller)))),
                       threading.Thread(target=lambda: (start.wait(), allow_cards.withdraw_turn(turn)))]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
            state = card_of(caller, first)["state"]
            if replies == [None]:
                self.assertEqual(state, allow_cards.ALLOWED)
            else:
                self.assertEqual((replies, state), ([allow_cards.WITHDRAWN_REPLY], allow_cards.WITHDRAWN))


class StopOverHttp(Server):
    def test_stopping_a_turn_withdraws_its_card_even_after_the_answer_was_sent(self):
        caller, _ = ask_in_a_turn("turn-http-stop", first="http plan")
        status, body = self.request("POST", "/v1/chat/turns/turn-http-stop/stop", body={})
        self.assertEqual((status, json.loads(body)["withdrawn"]), (200, 1))
        self.assertEqual(card_of(caller, "http plan")["state"], allow_cards.WITHDRAWN)

    def test_stopping_an_unknown_turn_is_still_not_found(self):
        self.assertEqual(self.request("POST", "/v1/chat/turns/never-seen/stop", body={})[0], 404)


class CancelledTasks(unittest.TestCase):
    def setUp(self):
        store.init()

    def test_cancelling_a_waiting_task_withdraws_its_card_and_marks_the_step_not_run(self):
        task = store.create_task("Send the report", "send it", "api")
        card = allow_cards.hold_task_on_card(task["id"], {"kind": "approval", "message": REASON,
                                                          "call": {"name": "email_send", "arguments": {}}},
                                             status="waiting", history={"messages": [{"role": "user", "content": "send it"}]})
        self.assertEqual(background_tasks.decide_task(task["id"], "cancel")[0], 200)
        self.assertEqual(store.get_allow_card(card)["state"], allow_cards.WITHDRAWN)
        last = store.get_task(task["id"])["history"]["messages"][-1]
        self.assertEqual((last["tool_name"], last["content"]), ("email_send", allow_cards.WITHDRAWN_RESULT))
        self.assertFalse(agent_loop.acted(last))
        status, message = background_tasks.decide_task(task["id"], "approve", by="Telegram", card_id=card)
        self.assertEqual(status, 409)
        self.assertIn("withdrawn", message)

    def test_the_answered_feed_tells_every_surface_it_was_withdrawn(self):
        task = store.create_task("Tidy", "tidy", "api")
        allow_cards.hold_task_on_card(task["id"], {"kind": "approval", "message": "archive 3 emails", "call": {"name": "x"}},
                                      status="waiting")
        before = store.latest_announcement_id()
        background_tasks.decide_task(task["id"], "cancel")
        answered = [item for item in store.list_announcements(before) if item["kind"] == "answered"]
        self.assertEqual([item["message"] for item in answered], ["Withdrawn: archive 3 emails"])


if __name__ == "__main__":
    unittest.main()
