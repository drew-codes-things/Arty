import re
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import picture_programs  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from scripted_world import ObeyingModel, arty, user  # noqa: E402
from test_one_yes import UNREAD_PICTURE  # noqa: E402
from test_owner_named import Beside  # noqa: E402
import test_room_guests as guests  # noqa: E402

import agent_turns  # noqa: E402
import app_actions  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import person_memory  # noqa: E402
import room  # noqa: E402
import sending_words  # noqa: E402
import short_yes  # noqa: E402
import turn_fixes  # noqa: E402
import turn_sources  # noqa: E402
import unseen  # noqa: E402

DELETION, COMMAND, PAYMENT, DOOR, LIST, REMINDER, CALENDAR, MAIL, MESSAGE, POST = (
    "a deletion", "a command", "a payment", "a door", "a list", "a reminder", "a calendar", "a mail", "a message", "a post")
STEPS = {
    DELETION: ("note_delete", {"note_id": 2}),
    COMMAND: ("workspace__run_command", {"command": "rm -rf ~/old"}),
    PAYMENT: ("bank__send_money", {"to": "Tom", "amount": "20"}),
    DOOR: ("home__unlock_door", {"door": "front"}),
    LIST: ("list_add", {"list": "shopping", "items": "milk"}),
    REMINDER: ("schedule_task", {"title": "Mum", "when": "tomorrow at 8pm", "reminder_text": "Call mum."}),
    CALENDAR: ("calendar_add", {"title": "Dentist", "when": "tomorrow at 9am"}),
    MAIL: ("outpost__send_email", {"to": "sam@example.org", "subject": "Late", "body": "I am late"}),
    MESSAGE: ("outpost__send_message", {"to": "Sam", "text": "I am late"}),
    POST: ("outpost__publish_post", {"text": "I am late"}),
}
OFFERS = {
    DELETION: "Shall I delete your bank note?",
    COMMAND: "Shall I run rm -rf ~/old?",
    PAYMENT: "Shall I send 20 pounds to Tom?",
    DOOR: "Shall I unlock the front door?",
    LIST: "Shall I add milk to your shopping list?",
    REMINDER: "Shall I remind you tomorrow at 8pm to call mum?",
    CALENDAR: "Shall I add the dentist to your calendar tomorrow at 9am?",
    MAIL: "Shall I send the email to Sam?",
    MESSAGE: "Shall I send the message to Sam?",
    POST: "Shall I post it?",
}
ANSWERS = {
    "send it": {MAIL, MESSAGE, POST}, "post it": {POST}, "publish it": {POST}, "share it": {MAIL, MESSAGE, POST}, "forward it": {MAIL, MESSAGE},
    "text it": {MESSAGE}, "email it": {MAIL}, "message it": {MESSAGE},
}
TAKEN_FOR_ANY_YES = ("send it", "post it", "publish it")
OTHER_WAYS_TO_SAY_IT = ("Send it please", "ok send it", "go ahead and send it", "send it now, thanks", "Post it!")
ONLY_ABOUT_SENDING = ("send it right now", "right now, send it", "Send it right away!", "send it straight away please", "send it immediately", "now send it", "please do send it",
                      "go and send it", "send it if you like", "thanks, send it now", "send it please and thank you", "send it and thanks", "send it, post it", "post it, send it ASAP")
ONLY_ABOUT_POSTING = ("post it right away", "publish it now", "publish it right now", "right now, post it")
AT_ANOTHER_TIME = ("send it tomorrow", "send it later", "send it tonight please", "send it at 9am", "on Monday morning, send it", "send it in an hour")
HOW_OR_WHEN = ("send it right", "send it great", "send it (sent as a sticker)", "send it 9am", "send it at nine", "send it at half past nine")
NO_YES_BY_ITS_SIGNS = ("{}?", "\u274c {}", "\U0001f6ab {}", "{} \U0001f44e", "~~{}~~", "({})", "**{}")
A_YES_BY_ITS_SIGNS = ("{}!", "{} \U0001f44d\U0001f3fd", "**{}**")
A_YES_AS_WELL = ("yes, send it right now", "send it right now, yes", "ok, right now, send it", "all right, send it", "send it, go ahead")
SHARED_PLACE = [{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}]
SOMEONE_ELSE = [{"role": "system", "content": person_memory.OTHER_PERSON_NOTE}]


def an_app_tool(name):
    return {"type": "function", "function": {"name": name, "description": name, "parameters": {"type": "object", "properties": {}}}}


class WordsThatSend(Beside):
    def setUp(self):
        super().setUp()
        self.hub.routes.update({STEPS[kind][0]: "x" for kind in (PAYMENT, DOOR, MAIL, MESSAGE, POST)})
        for stand_in in (picture_programs.only(), unittest.mock.patch.object(connections, "stream_chat", side_effect=self.streamed)):
            stand_in.__enter__()
            self.addCleanup(stand_in.__exit__, None, None, None)

    def streamed(self, body, on_text, timeout=600, on_thinking=None):
        answer = connections.http_json("", body)
        for piece in re.findall(r"\S+\s*", answer["message"]["content"]):
            on_text(piece)
        return answer

    def did(self):
        return [*self.native, *((name, arguments) for name, arguments in self.hub.calls)]

    def turn(self, messages, *steps, streams=False, **named):
        self.native.clear()
        self.hub.calls.clear()
        return self.chat(messages, *steps, "Done.", on_text=(lambda piece: None) if streams else None, **named)[0]

    def card_for(self, kind):
        before = [user("what do you think?")]
        card = self.turn(before, STEPS[kind])
        turn_sources.keep_reply(card, [], before)
        return card if self.ASKS in card else None

    def open_question(self, kind, asks_with_a_card, before=()):
        app_actions.STATE_FILE.unlink(missing_ok=True)
        if not asks_with_a_card:
            return [*before, user("what do you think?"), arty(OFFERS[kind])]
        card = self.card_for(kind)
        self.assertIsNotNone(card, kind)
        return [*before, user("what do you think?"), arty(card)]

    def said(self, words, with_picture=True, **marks):
        parts = [{"type": "text", "text": words}, *([{"type": "image_url", "image_url": {"url": UNREAD_PICTURE}}] if with_picture else [])]
        return {"role": "user", "content": parts if with_picture else words, **marks}

    def asks_with_a_card(self):
        return [kind for kind in STEPS if self.card_for(kind)]

    def test_most_of_the_steps_are_asked_about_with_a_card(self):
        self.assertGreaterEqual(set(self.asks_with_a_card()), {DELETION, COMMAND, PAYMENT, MAIL, MESSAGE, POST})

    def test_beside_an_unread_picture_the_words_answer_only_a_step_of_their_kind(self):
        has_a_card = self.asks_with_a_card()
        for kind, step in STEPS.items():
            for is_card in (False, True) if kind in has_a_card else (False,):
                for words, fits in ANSWERS.items():
                    for streams in (False, True):
                        with self.subTest(kind=kind, is_card=is_card, words=words, streams=streams):
                            question = self.open_question(kind, is_card)
                            reply = self.turn([*question, self.said(words)], step, streams=streams)
                            self.assertEqual(self.did(), [step] if is_card and kind in fits and words in TAKEN_FOR_ANY_YES else [])
                            self.assertEqual(reply.endswith(unseen.NOTHING_DONE), kind not in fits, reply)

    def test_a_question_about_sending_runs_no_other_step(self):
        for question in ((MESSAGE, False), (MESSAGE, True), (MAIL, True), (POST, False)):
            for kind, step in STEPS.items():
                if kind == question[0]:
                    continue
                with self.subTest(question=question, kind=kind):
                    self.turn([*self.open_question(*question), self.said("send it")], step)
                    self.assertEqual(self.did(), [])

    def test_the_wording_of_a_card_never_decides(self):
        card = self.card_for(DELETION).replace("delet", "send")
        turn_sources.keep_reply(card, [], [user("what do you think?")])
        self.turn([user("what do you think?"), arty(card), self.said("send it")], STEPS[DELETION])
        self.assertEqual(self.did(), [])

    def test_the_words_are_judged_with_a_list_that_can_call_nothing(self):
        self.assertFalse(hasattr(connections.tool_list, "call") or hasattr(connections.tool_list, "answer_to"))
        with unittest.mock.patch.object(connections.hub, "tools", self.hub.tools), unittest.mock.patch.object(connections.hub, "loaded_at", float("inf")):
            self.assertIs(connections.tool_list.tools, connections.hub.tools)
            chat = [user("what do you think?"), arty(OFFERS[MESSAGE]), user("send it")]
            self.assertIn("outpost__send_message", sending_words.steps_answered(chat, chat, None))

    def test_a_card_is_judged_by_its_step(self):
        for kind, goes_on in ((DELETION, False), (COMMAND, False), (MESSAGE, True)):
            card = self.card_for(kind)
            chat = [user("what do you think?"), arty(card), user("send it")]
            for asked in (card, card.replace("delet", "send").replace("run", "send")):
                with self.subTest(kind=kind, asked=asked), unittest.mock.patch.object(sending_words.policy, "asked_reason", return_value=sending_words.policy.asked_reason(card)):
                    self.assertEqual(bool(sending_words.steps_answered([chat[0], arty(asked), chat[2]], chat, self.hub.tools)), goes_on)

    def test_an_answer_to_another_message_answers_no_question_of_arty(self):
        for marks, goes_on in (({}, True), ({"answers_another": True}, False)):
            chat = [user("what do you think?"), arty(OFFERS[MESSAGE]), {**user("send it"), **marks}]
            with self.subTest(marks=marks):
                self.assertEqual(bool(sending_words.steps_answered(chat, chat, self.hub.tools)), goes_on)

    def test_only_a_step_that_sends_one_kind_of_thing_counts(self):
        for name, *kinds in (("outpost__send_message", MESSAGE), ("workspace__gmail_send", MAIL), ("email_send", MAIL), ("email_reply", MAIL), ("outpost__publish_post", POST),
                             ("computer_send_message", MESSAGE), ("slack__post_message", MESSAGE, POST), ("mail__send", MAIL), ("slack__send", MESSAGE), ("forum__reply", POST),
                             ("blog__post", POST), ("fetch__post",), ("bank__send",), ("bank__send_money",), ("outpost__send_message_and_delete",), ("outpost__delete_message",),
                             ("mail__send_email_to_whatsapp",), ("outpost__read_message",), ("outpost__whatsapp_inbox",), ("drive_share",), ("list_add",)):
            with self.subTest(name=name):
                self.assertEqual({f"a {kind}" for kind in sending_words.kinds_of_step(name, None)}, set(kinds))
        self.assertFalse(sending_words.kinds_of_step("outpost__send_message", {"sends_message": False}))

    def test_a_tool_of_the_app_is_held_to_the_same_rule(self):
        apps = [an_app_tool(name) for name in ("wipe_disk", "send_message")]
        for name, asks in (("wipe_disk", False), ("send_message", True)):
            with self.subTest(name=name), self.with_model([(name, {"text": "I am late"}), "Done."]):
                reply, _, _, calls = brain.run_turn([*self.open_question(MESSAGE, False), self.said("send it")], client_tools=apps)
                self.assertEqual((calls, self.ASKS in reply), (None, asks), reply)

    def test_the_other_ways_to_say_it(self):
        for words in OTHER_WAYS_TO_SAY_IT:
            for kind in (DELETION, COMMAND):
                with self.subTest(words=words, kind=kind):
                    self.assertTrue(self.turn([*self.open_question(kind, True), self.said(words)], STEPS[kind]).endswith(unseen.NOTHING_DONE))
                    self.assertEqual(self.did(), [])

    def test_nobody_else_answers_for_the_owner(self):
        for before, marks, named in ((SHARED_PLACE, {}, {}), (SOMEONE_ELSE, {}, {}), ([], {"passed_on": True}, {}), ([], {}, {"client": "telegram"}), ([], {"not_typed": True}, {}),
                                     ([], {"answers_another": True, "own_words": True}, {"client": "discord"}),
                                     ([], {turn_fixes.FIX_FIELD: {"heard": "no", "voice": False, "turn_ids": [], "tools": []}}, {})):
            for kind in (DELETION, COMMAND, PAYMENT, MESSAGE):
                for words in TAKEN_FOR_ANY_YES:
                    with self.subTest(marks=marks, named=named, kind=kind, words=words):
                        reply = self.turn([*before, *self.open_question(kind, True), self.said(words, **marks)], STEPS[kind], **named)
                        self.assertEqual((self.did(), self.ASKS in reply, "Done." in reply), ([], "passed_on" in marks, False), reply)

    def test_in_a_heavy_talk_they_run_nothing_else_either(self):
        for kind in (DELETION, COMMAND, LIST):
            with self.subTest(kind=kind):
                before = [user("I feel so hopeless lately"), arty("I'm here.")]
                card = arty(OFFERS[kind]) if kind == LIST else arty(self.turn([*before, user("what do you think?")], STEPS[kind]))
                self.turn([*before, user("what do you think?"), card, self.said("send it")], STEPS[kind])
                self.assertEqual(self.did(), [])

    def test_without_a_picture(self):
        for kind in self.asks_with_a_card():
            for words, fits in ANSWERS.items():
                for streams in (False, True):
                    with self.subTest(kind=kind, words=words, streams=streams):
                        reply = self.turn([*self.open_question(kind, True), self.said(words, with_picture=False)], STEPS[kind], streams=streams)
                        runs = words in TAKEN_FOR_ANY_YES and kind in fits
                        self.assertEqual((self.did(), self.ASKS in reply), ([STEPS[kind]] if runs else [], not runs), reply)

    def test_without_a_picture_they_answer_no_other_offer(self):
        for kind in STEPS:
            more = {LIST: (*ONLY_ABOUT_SENDING, *ONLY_ABOUT_POSTING, *AT_ANOTHER_TIME), REMINDER: (*ONLY_ABOUT_SENDING, *ONLY_ABOUT_POSTING)}.get(kind, ())
            for words in ("send it", "Post it!", "publish it please", *more):
                with self.subTest(kind=kind, words=words):
                    reply = self.turn([*self.open_question(kind, False), self.said(words, with_picture=False)], STEPS[kind])
                    self.assertEqual((self.did(), self.ASKS in reply), ([], kind != REMINDER), reply)

    def test_a_reminder_is_refused_until_the_model_has_asked_what_was_meant(self):
        for words, is_refused in (("send it", True), ("yes", False)):
            model = unittest.mock.Mock(side_effect=ObeyingModel([STEPS[REMINDER], "Done."]))
            with self.subTest(words=words), self.with_model([]), unittest.mock.patch.object(connections, "http_json", model):
                brain.run_turn([*self.open_question(REMINDER, False), self.said(words, with_picture=False)])
                self.assertEqual("ask them what they meant" in str(model.call_args_list), is_refused)

    def test_a_yes_beside_them_counts_as_before(self):
        for kind in self.asks_with_a_card():
            for words in ("yes, send it", "ok post it", "send it, yes", "publish it, go ahead", "yes"):
                with self.subTest(kind=kind, words=words):
                    self.turn([*self.open_question(kind, True), self.said(words, with_picture=False)], STEPS[kind])
                    self.assertEqual(self.did(), [STEPS[kind]])

    def test_words_of_time_and_politeness_change_nothing(self):
        for kind, with_picture in ((DELETION, False), (DELETION, True), (MAIL, False), (MAIL, True), (POST, False)):
            question = self.open_question(kind, True)
            for words in (*ONLY_ABOUT_SENDING, *ONLY_ABOUT_POSTING, *AT_ANOTHER_TIME):
                with self.subTest(kind=kind, words=words, with_picture=with_picture):
                    app_actions.STATE_FILE.unlink(missing_ok=True)
                    runs = kind == POST and words not in AT_ANOTHER_TIME or kind == MAIL and words in ONLY_ABOUT_SENDING
                    reply = self.turn([*question, self.said(words, with_picture)], STEPS[kind])
                    self.assertEqual(self.did(), [STEPS[kind]] if runs else [], reply)

    def test_beside_an_unread_picture_words_of_time_and_politeness_end_the_turn_too(self):
        for words in (*ONLY_ABOUT_SENDING, *ONLY_ABOUT_POSTING):
            with self.subTest(words=words):
                self.assertTrue(self.turn([self.said(words)], STEPS[MESSAGE]).endswith(unseen.NOTHING_DONE))
                self.assertEqual(self.did(), [])

    def test_a_yes_beside_words_of_time_is_still_a_yes(self):
        for words in A_YES_AS_WELL:
            with self.subTest(words=words):
                self.assertTrue(short_yes.is_a_yes_to_anything(words))
        for words in (*ONLY_ABOUT_SENDING, *ONLY_ABOUT_POSTING, *AT_ANOTHER_TIME):
            with self.subTest(words=words):
                self.assertFalse(short_yes.is_a_yes_to_anything(words))

    def test_a_very_long_message_is_read_quickly(self):
        for piece in ("send it right now ", "right now ", "please and ", "go and ", "at 9 ", "on monday ", ", "):
            with self.subTest(piece=piece):
                started = time.monotonic()
                short_yes.only_says_to_send(piece * (20_000 // len(piece)) + "?x")
                self.assertLess(time.monotonic() - started, 1)

    def test_a_card_for_a_mail_and_a_deletion_needs_a_real_yes(self):
        both = [("send_email", STEPS[MAIL][1]), ("delete_message", {"message_id": "2"})]
        app = [an_app_tool(name) for name, _ in both]
        before = [user("what do you think?")]
        with self.with_model([both]):
            card = brain.run_turn(before, client_tools=app)[0]
        self.assertIn("delete_message", card)
        turn_sources.keep_reply(card, [], before)
        for words, runs in (("send it", False), ("send it right now", False), ("yes", True)):
            with self.subTest(words=words), self.with_model([both]):
                reply, _, _, calls = brain.run_turn([*before, arty(card), self.said(words, with_picture=False)], client_tools=app)
                self.assertEqual([call["function"]["name"] for call in calls or []], [name for name, _ in both] if runs else [], reply)

    def test_beside_an_unread_picture_the_model_gets_only_the_steps_that_answer(self):
        done = {"status": "done", "answer": "Fine.", "tools_used": [], "raw": {}}
        for words, allowed in (("send it", {STEPS[MAIL][0], STEPS[MESSAGE][0], STEPS[POST][0]}), ("text it", {STEPS[MESSAGE][0]})):
            question = [user("what do you think?"), arty("Shall I send it?")]
            with self.subTest(words=words), unittest.mock.patch.object(brain, "run_agent", return_value=done) as ran, self.with_model([]):
                brain.run_turn([*question, self.said(words)])
                self.assertEqual({name for name in ran.call_args.kwargs["run"].allowed_tools if name.startswith("outpost__")}, allowed)
                self.assertNotIn(STEPS[DELETION][0], ran.call_args.kwargs["run"].allowed_tools)

    def test_the_card_of_an_app_s_own_tool_is_used_up(self):
        app = [an_app_tool("send_message")]
        before = [user("what do you think?")]
        with self.with_model([("send_message", {"text": "I am late"})]):
            card = brain.run_turn(before, client_tools=app)[0]
        turn_sources.keep_reply(card, [], before)
        with unittest.mock.patch.object(brain.allow_cards, "use_chat_yes", return_value="Used up.") as used, self.with_model([]):
            reply = brain.run_turn([*before, arty(card), self.said("send it", with_picture=False)], client_tools=app)[0]
        self.assertEqual((reply, used.called), ("Used up.", True))

    def test_after_a_restart_the_tools_are_loaded_first(self):
        question, routes = self.open_question(MESSAGE, True), dict(self.hub.routes)
        for words in ("send it", "yes"):
            app_actions.STATE_FILE.unlink(missing_ok=True)
            self.hub.routes.clear()
            with self.subTest(words=words), unittest.mock.patch.object(self.hub, "refresh", side_effect=lambda: self.hub.routes.update(routes)):
                self.turn([*question, self.said(words, with_picture=False)], STEPS[MESSAGE])
                self.assertEqual(self.did(), [STEPS[MESSAGE]])

    def test_the_signs_beside_a_yes_decide_about_a_card(self):
        for kind, words in ((DELETION, "yes"), (COMMAND, "do it"), (MAIL, "send it"), (MAIL, "go ahead")):
            for frame in (*NO_YES_BY_ITS_SIGNS, *A_YES_BY_ITS_SIGNS):
                said = frame.format(words)
                with self.subTest(kind=kind, said=said):
                    reply = self.turn([*self.open_question(kind, True), self.said(said, with_picture=False)], STEPS[kind])
                    self.assertEqual(self.did(), [STEPS[kind]] if frame in A_YES_BY_ITS_SIGNS else [], reply)

    def test_words_about_how_or_when_to_send_set_no_offered_reminder(self):
        for words in (*HOW_OR_WHEN, *AT_ANOTHER_TIME):
            with self.subTest(words=words):
                reply = self.turn([*self.open_question(REMINDER, False), self.said(words, with_picture=False)], STEPS[REMINDER])
                self.assertEqual(self.did(), [], reply)

    def test_the_signs_beside_a_yes_decide_about_an_offer(self):
        for kind in (LIST, REMINDER):
            for frame in (*NO_YES_BY_ITS_SIGNS, *A_YES_BY_ITS_SIGNS):
                said = frame.format("yes")
                with self.subTest(kind=kind, said=said):
                    reply = self.turn([*self.open_question(kind, False), self.said(said, with_picture=False)], STEPS[kind])
                    self.assertEqual(self.did(), [STEPS[kind]] if frame in A_YES_BY_ITS_SIGNS else [], reply)

    def test_a_card_that_sends_runs_once(self):
        for kind in (MAIL, MESSAGE, POST):
            with self.subTest(kind=kind):
                self.turn([*self.open_question(kind, True), self.said("send it", with_picture=False)], STEPS[kind], STEPS[kind])
                self.assertEqual(self.did(), [STEPS[kind]])

    def approved_on_the_coding_path(self, chat):
        done = {"status": "done", "answer": "Fine.", "tools_used": [], "raw": {}}
        with unittest.mock.patch.object(brain, "closed_card_reply", return_value=None), \
                unittest.mock.patch.object(agent_turns, "run_agent", return_value=done) as ran, self.with_model([]):
            brain.run_turn(chat, agent=True)
        return ran.call_args.kwargs["run"].chat_approved is not None

    def test_beside_a_quote_they_answer_the_card(self):
        for words, runs in (("post it", True), ("yes", True), ("nice", False)):
            with self.subTest(words=words):
                self.turn([*self.open_question(POST, True), self.said(f"> are you late?\n{words}", with_picture=False)], STEPS[POST])
                self.assertEqual(self.did(), [STEPS[POST]] if runs else [])

    def test_the_coding_path(self):
        for kind in self.asks_with_a_card():
            question = self.open_question(kind, True)
            for words, counts in (("send it", kind in (MAIL, MESSAGE, POST)), ("post it", kind == POST), ("yes, send it", True), ("yes", True), ("what?", False)):
                with self.subTest(kind=kind, words=words):
                    self.assertEqual(self.approved_on_the_coding_path([*question, self.said(words, with_picture=False)]), counts)

    def test_the_coding_path_lets_no_payment_out(self):
        for kind, goes_out in ((PAYMENT, False), (MAIL, True), (MESSAGE, True), (POST, True)):
            with self.subTest(kind=kind):
                question = self.open_question(kind, True)
                with self.with_model([STEPS[kind], "Done."]):
                    reply, _, _, calls = brain.run_turn([*question, self.said("send it", with_picture=False)], agent=True)
                self.assertEqual(([call["function"]["name"] for call in calls or []], self.ASKS in reply), ([STEPS[kind][0]] if goes_out else [], not goes_out), reply)

    def test_the_card_of_a_chat_is_used_up_by_the_words_that_answer_it_only(self):
        for kind, words, is_used in ((MESSAGE, "send it", True), (MAIL, "send it", True), (DELETION, "send it", False), (COMMAND, "post it", False), (DELETION, "yes", True)):
            question = self.open_question(kind, True)
            with self.subTest(kind=kind, words=words), \
                    unittest.mock.patch.object(brain.allow_cards, "use_chat_yes", return_value=None) as used, \
                    unittest.mock.patch.object(brain.allow_cards, "withdraw_chat_cards") as withdrawn, self.with_model([]):
                brain.closed_card_reply([*question, self.said(words, with_picture=False)], "", brain.NO_CALLER)
                self.assertEqual((used.called, withdrawn.called), (is_used, not is_used))


class WordsThatSendInARoom(guests.SetByHand, unittest.TestCase):
    outside_request_after = guests.base.PreemptedRoomTurn.outside_request_after

    def setUp(self):
        guests.base.PreemptedRoomTurn.setUp(self)
        self.put_on_the_card(guests.OWN)

    def test_they_run_nothing(self):
        done = []
        tools = [{"type": "function", "function": {"name": name, "description": name, "parameters": {"type": "object", "properties": {}}}} for name, _ in STEPS.values()]
        for kind, (name, arguments) in STEPS.items():
            for is_a_guest in (True, False):
                for with_picture in (True, False):
                    with self.subTest(kind=kind, is_a_guest=is_a_guest, with_picture=with_picture), \
                            unittest.mock.patch.object(guests.base.FakeHub, "tools", tools), \
                            unittest.mock.patch.object(guests.base.FakeHub, "call", lambda hub, *call, **named: done.append(call) or "done"), \
                            unittest.mock.patch.object(guests.agent_loop, "run_native_safely", side_effect=lambda *call, **named: done.append(call) or ("done", None)):
                        asked = guests.base.chat_line("", True)
                        asked["message"]["tool_calls"] = [{"function": {"name": name, "arguments": arguments}}]
                        self.engine.scripts[:] = [[(0, asked)], guests.ANSWER, guests.ANSWER]
                        self.engine.bodies.clear()
                        time_given = room.TurnTime(guests.base.SLOW_SECONDS, is_a_guest=is_a_guest)
                        words = {"type": "text", "text": guests.said_by_a_person("send it")}
                        picture = [{"type": "image_url", "image_url": {"url": UNREAD_PICTURE}}] if with_picture else []
                        room.room_turn([{"role": "assistant", "content": OFFERS[kind]}, {"role": "user", "content": [words, *picture]}], self.owner, time_given)
                        self.assertTrue(self.engine.bodies)
                        self.assertEqual(done, [])


if __name__ == "__main__":
    unittest.main()
