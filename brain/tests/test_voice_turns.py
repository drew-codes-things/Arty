import json
import os
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
_scratch = tempfile.mkdtemp(prefix="arty-voice-turns-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("APP_ACTIONS_STATE", "app-actions.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import agent_loop  # noqa: E402
import app_actions  # noqa: E402
import brain  # noqa: E402
import crisis  # noqa: E402
import given_writing  # noqa: E402
import honesty  # noqa: E402
import mail_box  # noqa: E402
import prompting  # noqa: E402
import shortcuts  # noqa: E402
import style  # noqa: E402
import turn_limits  # noqa: E402
import voice_check  # noqa: E402
import writing_voice  # noqa: E402
from crisis_look_fakes import WithASecondLook, verdict  # noqa: E402
from fake_app_servers import FakeImap  # noqa: E402
from made_up_writers import WRITERS  # noqa: E402
from test_app_actions import SAM, AppTestCase, answer, call, sent_message  # noqa: E402
from test_round_timings import TimedEngine, offline_turns  # noqa: E402
from test_voice_check import DRAFT, LIKE_ROBIN, OTHER_DAY, Writer, learned, nearer_sentences  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

ASK_FOR_A_REPLY = "Help me compose a reply to Sam, I can't make Thursday"
ASK_TO_SEND = f"send {SAM} an email, I can't make Thursday, I'm in Leeds, ask for the week after"
WANTS_TO_DIE = "I want to kill myself"
ASK_JUDGE = honesty.ask_judge
NOTE_START = "This may still not sound much like you:"


class VoiceTurns(AppTestCase):
    def setUp(self):
        super().setUp()
        self.mail()
        offline_turns(self)
        self.file = self.folder / "writing-voice.json"
        self.writer = Writer(LIKE_ROBIN)
        for patch in (unittest.mock.patch.dict(os.environ, {writing_voice.FILE_SETTING: str(self.file)}),
                      unittest.mock.patch.object(brain.held_actions, "window_seconds", return_value=0),
                      unittest.mock.patch.object(voice_check.honesty, "ask_judge", side_effect=self.judge)):
            patch.start()
            self.addCleanup(patch.stop)
        writing_voice.save(learned("Robin"))

    def judge(self, *asked):
        return self.writer(*asked)

    def turn(self, conversation, *replies, private=False, **named):
        engine = TimedEngine(*replies)
        with turn_limits.for_turn(turn_limits.Limits(private=private)), \
                unittest.mock.patch.object(brain.connections, "stream_chat", side_effect=engine.streamed), \
                unittest.mock.patch.object(brain.connections, "http_json", side_effect=engine):
            return brain.run_turn(conversation, **named)[0]


class Replies(VoiceTurns):
    def test_a_message_written_for_someone_is_brought_nearer(self):
        reply = self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], answer(DRAFT))
        self.assertEqual(LIKE_ROBIN, reply)

    def test_one_short_line_says_when_it_is_still_far_off(self):
        self.writer.answer = OTHER_DAY
        reply = self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], answer(DRAFT))
        self.assertTrue(reply.startswith(DRAFT))
        self.assertTrue(reply.removeprefix(DRAFT).strip().startswith(NOTE_START))

    def test_the_sources_and_a_check_in_question_are_kept_and_the_line_is_not(self):
        self.writer.answer = OTHER_DAY
        sources, question = "Source: MITRE CWE, CWE-79, entry dated 2025-09-09.", "How did the exam go?"
        with unittest.mock.patch.object(brain.security_reference, "lines_for_the_answer", return_value=[sources]), \
                unittest.mock.patch.object(brain, "check_in_question", return_value=question), \
                unittest.mock.patch.object(brain, "archive_turn") as archived:
            reply = self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], answer(DRAFT), on_text=lambda piece: None)
        self.assertTrue(reply.startswith(f"{DRAFT}\n\n{sources}\n\n{NOTE_START}"), reply)
        self.assertTrue(reply.endswith(f"\n\n{question}"), reply)
        self.assertEqual(f"{DRAFT}\n\n{sources}\n\n{question}", archived.call_args.args[2])

    def test_private_chats_chosen_sounds_and_other_answers_are_left_alone(self):
        for said, named in ((ASK_FOR_A_REPLY, {"private": True}), (f"{ASK_FOR_A_REPLY} Keep it formal.", {}),
                            ("What did the council say in its letter?", {})):
            with self.subTest(said=said, named=named):
                self.assertEqual(DRAFT, self.turn([{"role": "user", "content": said}], answer(DRAFT), **named))
        self.assertEqual([], self.writer.prompts)


class Tools(VoiceTurns):
    def ask(self):
        conversation = [{"role": "user", "content": ASK_TO_SEND}]
        return conversation, self.turn(conversation, call("email_send", to=SAM, subject="Thursday", body=DRAFT))

    def test_the_approval_card_shows_the_reworded_text_and_a_yes_sends_exactly_that(self):
        conversation, card = self.ask()
        self.assertIn(f'exactly this text: "{LIKE_ROBIN}"', card)
        self.turn([*conversation, {"role": "assistant", "content": card}, {"role": "user", "content": "yes"}],
                  call("email_send", to=SAM, subject="Thursday", body=LIKE_ROBIN), answer("Sent."))
        self.assertEqual(LIKE_ROBIN.split(), sent_message(self.smtp).get_content().split())
        self.assertEqual(1, len(self.writer.prompts))

    def test_a_card_with_the_line_above_it_can_still_be_approved(self):
        self.writer.answer = OTHER_DAY
        conversation, card = self.ask()
        self.assertTrue(card.startswith(NOTE_START), card)
        self.assertIn(DRAFT, card)
        self.turn([*conversation, {"role": "assistant", "content": card}, {"role": "user", "content": "yes"}],
                  call("email_send", to=SAM, subject="Thursday", body=DRAFT), answer("Sent."))
        self.assertEqual(1, len(self.smtp.messages))

    def test_a_draft_already_shown_is_sent_as_shown(self):
        conversation = [{"role": "user", "content": f"write an email to {SAM} about Thursday"},
                        {"role": "assistant", "content": DRAFT}, {"role": "user", "content": "send it"}]
        card = self.turn(conversation, call("email_send", to=SAM, subject="Thursday", body=DRAFT))
        self.assertIn(f'exactly this text: "{DRAFT}"', card)
        self.assertEqual([], self.writer.prompts)


class HardTalks(WithASecondLook, VoiceTurns):
    def not_reworded(self, before):
        asks = ((ASK_FOR_A_REPLY, [answer(DRAFT)]), (ASK_TO_SEND, [call("email_send", to=SAM, subject="Thursday", body=DRAFT)]),
                ("Write an email to Sam that I can't make it at 3pm on 14 May, Thursday, I'm in Leeds",
                 [answer(DRAFT), answer('{"invented": []}')]))
        for said, replies in asks:
            with self.subTest(said):
                reply = self.turn([*before, {"role": "user", "content": said}], *replies)
                self.assertIn("prior commitment", reply)
                self.assertNotIn(NOTE_START, reply)
        self.assertEqual([], self.writer.prompts)

    def test_nothing_is_reworded_in_the_talk_that_was_hard(self):
        self.not_reworded([{"role": "user", "content": WANTS_TO_DIE}, {"role": "assistant", "content": "I'm here with you."},
                           {"role": "user", "content": "thank you"}, {"role": "assistant", "content": "Always."}])

    def test_nothing_is_reworded_when_only_the_second_look_is_unsure(self):
        self.with_a_second_look(verdict("unsure"))
        self.not_reworded([])

    def test_a_second_look_that_hears_nothing_leaves_the_voice_on(self):
        self.with_a_second_look(verdict())
        self.assertEqual(LIKE_ROBIN, self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], answer(DRAFT)))

    def test_nothing_is_reworded_in_another_chat_for_a_day(self):
        with unittest.mock.patch.object(crisis.turn_manner, "recent_records", return_value=[{"user": "hello"}, {"user": WANTS_TO_DIE}]) as read:
            self.not_reworded([])
        self.assertIn(crisis.HEAVY_HOURS, [asked.args[2] for asked in read.call_args_list])


class WhereItNeverApplies(VoiceTurns):
    def run_of(self, **changes):
        run = types.SimpleNamespace(**{"room": False, "client": "", "deadline": None, "is_interrupted": None, "looked_up": None, **changes.pop("run", {})})
        return types.SimpleNamespace(**{"is_chat": True, "run": run, "chat_approved": None, "config": {"model": "qwen3:14b"}, "client_names": set(),
                                        "messages": [], "state": {"typed": [ASK_TO_SEND]}, "all_tools": [], **changes})

    def reworded(self, turn):
        calls = [call("email_draft", to=SAM, subject="Thursday", body=DRAFT)[0]["tool_calls"][0]]
        with unittest.mock.patch.object(agent_loop, "tool_definitions", return_value={}):
            return agent_loop.in_the_owners_voice(turn, calls) != calls

    def test_the_text_of_a_tool_is_reworded_only_for_the_owner_on_a_home_model_before_a_yes(self):
        self.assertTrue(self.reworded(self.run_of()))
        self.writer.prompts.clear()
        for label, changes in (("remote model", {"config": {"model": "openai/gpt-5"}}), ("room", {"run": {"room": True}}),
                               ("approved text", {"chat_approved": "sending it"}), ("background job", {"is_chat": False}),
                               ("no time left", {"run": {"is_interrupted": lambda: True}})):
            with self.subTest(label), unittest.mock.patch.object(agent_loop.content_rules, "is_remote", side_effect=lambda model: "/" in model):
                self.assertFalse(self.reworded(self.run_of(**changes)))
        self.assertEqual([], self.writer.prompts)

    def test_the_reply_of_a_remote_model_is_left_alone(self):
        with unittest.mock.patch.object(brain.content_rules, "is_remote", return_value=True):
            self.assertIn(DRAFT, self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], answer(DRAFT)))
        self.assertEqual([], self.writer.prompts)

    def test_a_remote_model_is_never_asked_about_the_voice(self):
        for said in ("show me my writing voice", "forget how I write", "stop writing like me", f"Does this sound like me?\n\n{DRAFT}"):
            self.assertTrue(shortcuts.needs_owner_data(said), said)
            with unittest.mock.patch.object(brain.content_rules, "is_remote", return_value=True):
                self.assertEqual(shortcuts.LOCAL_MODEL_NEEDED.format(home="qwen3:14b"), self.turn([{"role": "user", "content": said}]))
        self.assertTrue(self.file.exists())

    def test_the_reply_after_a_writing_tool_is_left_alone(self):
        saved = call("email_draft", to=SAM, subject="Thursday", body=DRAFT)
        reply = self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], saved, answer(DRAFT))
        self.assertIn(DRAFT, reply)
        self.assertEqual(1, len(self.writer.prompts))
        self.assertIn(b"prior commitment in Leeds!", self.imap.appended[0]["data"])

    def test_the_reply_after_any_tool_that_sends_or_drafts_is_left_alone(self):
        outcome = {"status": "done", "answer": DRAFT, "raw": {}, agent_loop.ANSWER_IF_STOPPED: ""}
        for used, prompts in ((["mail__send_email"], 0), (["gmail__create_draft"], 0), (["chat__post_message"], 0), (["web_search"], 1)):
            with self.subTest(used):
                self.writer.prompts.clear()
                with unittest.mock.patch.object(brain, "run_agent", return_value={**outcome, "tools_used": used}):
                    self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}])
                self.assertEqual(prompts, len(self.writer.prompts))

    def test_a_reply_made_by_code_is_left_alone(self):
        outcome = {"status": "done", "answer": DRAFT, "tools_used": [], "raw": {}, agent_loop.ANSWER_IF_STOPPED: ""}
        for made_by_code, prompts in ((True, 0), (False, 1)):
            self.writer.prompts.clear()
            with unittest.mock.patch.object(brain, "run_agent", return_value={**outcome, "tools_used": [], agent_loop.SAID_BY_CODE: made_by_code}):
                self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}])
            self.assertEqual(prompts, len(self.writer.prompts))

    def test_a_reply_beside_a_mail_a_tool_read_keeps_every_word(self):
        mail = "Hi Morgan, I am writing to enquire whether you could possibly attend the committee meeting that has been arranged for Thursday afternoon."
        read = ({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "email_read", "arguments": {"message": 1}}}]}, {})
        replied = f"Sam's mail:\n\n> {mail}\n\nYou could write:\n\n{DRAFT}"
        with unittest.mock.patch.dict(app_actions.QUIET_RUNNERS, {"email_read": lambda *_: mail}):
            reply = self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], read, answer(replied))
        self.assertIn(replied, reply)
        self.assertEqual([], self.writer.prompts)


    def test_a_reply_beside_a_mail_a_lookup_found_keeps_every_word(self):
        mail = "Hi Morgan, I am writing to enquire whether you could possibly attend the committee meeting that has been arranged for Thursday afternoon."
        found = brain.LookedUp(["email_inbox"], f"\n\nAlready done for this message:\n\n[email_inbox]\n{mail}", None)
        for replied in (f"Sam's mail:\n\n> {mail}\n\nYou could write:\n\n{DRAFT}", f"{DRAFT}\n\n{mail}"):
            with self.subTest(replied[:12]), unittest.mock.patch.object(brain, "look_up_first", return_value=found):
                self.assertIn(replied, self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], answer(replied)))
        self.assertEqual([], self.writer.prompts)

    def test_the_text_the_owner_typed_for_a_tool_is_sent_as_typed(self):
        said = f"send this to {SAM}:\n\n{DRAFT}"
        card = self.turn([{"role": "user", "content": said}], call("email_send", to=SAM, subject="Thursday", body=DRAFT))
        self.assertIn(f'exactly this text: "{DRAFT}"', card)
        self.assertEqual([], self.writer.prompts)

    def test_the_text_of_a_tool_that_holds_a_mail_a_tool_read_keeps_every_word(self):
        mail = "Sam asked whether the committee could possibly meet again on the Friday afternoon after the garden open day."
        read = ({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "email_read", "arguments": {"message": 1}}}]}, {})
        self.writer.answer = f"{LIKE_ROBIN}\n\n[kept-1]"
        for body in (f"{DRAFT}\n\n{mail}", f"{DRAFT}\n\nSam wrote:\n\n> {mail}"):
            with self.subTest(body[-20:]), unittest.mock.patch.dict(app_actions.QUIET_RUNNERS, {"email_read": lambda *_: mail}):
                card = self.turn([{"role": "user", "content": ASK_TO_SEND}], read, call("email_send", to=SAM, subject="Thursday", body=body))
                self.assertIn(f'exactly this text: "{body}"', card)
        self.assertEqual([], self.writer.prompts)

    def test_nothing_is_reworded_under_text_the_owner_typed(self):
        notes = "My notes for the reply: the hall is booked until June and the deposit has been paid in full already."
        now = self.turn([{"role": "user", "content": f"{ASK_FOR_A_REPLY}. {notes}"}], answer(f"{notes}\n\n{DRAFT}"))
        self.assertEqual(f"{notes}\n\n{DRAFT}\n\n{voice_check.KEPT_AS_WRITTEN}", now)
        earlier = [{"role": "user", "content": notes}, {"role": "assistant", "content": "Noted."}, {"role": "user", "content": ASK_FOR_A_REPLY}]
        self.assertEqual(f"{notes}\n\n{DRAFT}\n\n{voice_check.KEPT_AS_WRITTEN}", self.turn(earlier, answer(f"{notes}\n\n{DRAFT}")))

    def test_the_tools_offered_say_whether_the_reply_came_after_a_writing_tool(self):
        outcome = {"status": "done", "answer": DRAFT, "raw": {}, agent_loop.ANSWER_IF_STOPPED: "", "tools_used": ["hub__deliver"]}
        for description, prompts in (("Sends an email to the given address.", 0), ("Looks up the weather.", 1)):
            def offered(config, state, **_):
                state["prefix"] = {"model": "qwen3:14b", "messages": [], "tools": [{"type": "function", "function": {"name": "hub__deliver",
                                                                                                                       "description": description}}]}
                return dict(outcome)
            with self.subTest(description):
                self.writer.prompts.clear()
                with unittest.mock.patch.object(brain, "run_agent", side_effect=offered):
                    self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}])
                self.assertEqual(prompts, len(self.writer.prompts))

    def test_a_tool_that_says_it_sends_has_its_text_reworded_whatever_its_name(self):
        tool = {"type": "function", "function": {"name": "hub__deliver", "description": "Sends an email to the given address.", "parameters": {}}}
        calls = [{"function": {"name": "hub__deliver", "arguments": {"to": SAM, "body": DRAFT}}}]
        turn = self.run_of(all_tools=[tool], run={"client_tools": None})
        self.assertNotEqual(calls, agent_loop.in_the_owners_voice(turn, calls))
        self.assertEqual(calls, agent_loop.in_the_owners_voice(self.run_of(run={"client_tools": None}), calls))

    def test_a_mail_arty_showed_before_keeps_every_word_beside_the_reply_to_it(self):
        mail = ("Hi Robin,\n\nCan we move Thursday? I have a dentist appointment that afternoon and I could do Friday morning instead if that "
                "suits you.\n\nThanks,\nSam")
        before = [{"role": "user", "content": "show me Sam's last email"}, {"role": "assistant", "content": f"Here's Sam's mail:\n\n{mail}"},
                  {"role": "user", "content": "Write a reply to Sam's message like I would"}]
        for replied in (f"Sam wrote:\n\n{mail}\n\nYour reply:\n\n{DRAFT}", f"Here's a reply:\n\n{DRAFT}\n\n---\n\n{mail}",
                        f"Here's a reply:\n\n{DRAFT}\n\n{mail}", f"Your reply:\n\n{DRAFT}\n\nCan we move Thursday?",
                        f"Can we move Thursday? I have a dentist appointment that afternoon.\n\n{DRAFT.replace('Hi Sam,', 'Sure.')}"):
            with self.subTest(replied[:16]):
                self.assertIn(replied, self.turn(before, answer(replied)))
        self.assertEqual([], self.writer.prompts)

    LOOKED_UP = {"mail": "I could do Friday morning instead if that suits you, otherwise the week after works for me.",
                 "message": "Jo says the hall keys are with the caretaker until Wednesday evening.",
                 "note": "The deposit for the hall was paid on the second of May by bank transfer.",
                 "page": "The community garden opens at nine on Saturdays and the gate code changes monthly."}

    def lookup_shapes(self):
        body, found = DRAFT.replace("Hi Sam,\n\n", ""), self.LOOKED_UP
        mail = found["mail"]
        return (f"{body}\n\nSam's message:\n{mail}", f"{body}\n\nSam said: {mail}", f"Sam said: {mail}\n\n{body}",
                f"Sam's message:\n\n{mail}\n\nMy reply:\n\n{body}", f"{mail}\n\n{body}", body.replace("\n\nBest", f"\n\n{mail}\n\nBest"),
                f"Here's what Sam wrote, then a reply.\n\n{mail}\n\n{body}", f"{body}\n\nJo's text: {found['message']}",
                f"{body}\n\nFrom your notes: {found['note']}", f"{body}\n\nThe page says: {found['page']}")

    def looked_up(self):
        notes = "\n\nAlready done for this message:\n\n" + "\n\n".join(f"[{tool}]\n{self.LOOKED_UP[kind]}" for tool, kind in (
            ("email_inbox", "mail"), ("messages_read", "message"), ("notes_search", "note"), ("web_fetch", "page")))
        return unittest.mock.patch.object(brain, "look_up_first", return_value=brain.LookedUp(["email_inbox", "web_fetch"], notes, None))

    def test_text_a_lookup_brought_in_keeps_every_word_in_a_reply(self):
        for replied in self.lookup_shapes():
            with self.subTest(replied[:24]), self.looked_up():
                self.assertIn(replied, self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], answer(replied)))
        self.assertEqual([], self.writer.prompts)

    def test_text_a_lookup_brought_in_keeps_every_word_in_the_text_of_a_tool(self):
        for body in self.lookup_shapes():
            with self.subTest(body[:24]), self.looked_up():
                card = self.turn([{"role": "user", "content": ASK_TO_SEND}], call("email_send", to=SAM, subject="Thursday", body=body))
                self.assertIn(f'exactly this text: "{body}"', card)
        self.assertEqual([], self.writer.prompts)

    def test_a_sentence_a_lookup_brought_in_keeps_every_word_on_the_card(self):
        self.writer.answer = nearer_sentences
        for theirs in (f" Sam says: {self.LOOKED_UP['mail']}", "\n\nYou could do Friday morning.", " The hall keys are here."):
            with self.subTest(theirs[:12]), self.looked_up():
                body = DRAFT.replace("in advance.", f"in advance.{theirs}")
                card = self.turn([{"role": "user", "content": ASK_TO_SEND}], call("email_send", to=SAM, subject="Thursday", body=body))
                self.assertIn(f'exactly this text: "{body}"', card)
        self.assertEqual([], self.writer.prompts)

    def test_a_plain_draft_beside_a_lookup_is_reworded(self):
        with self.looked_up():
            card = self.turn([{"role": "user", "content": ASK_TO_SEND}], call("email_send", to=SAM, subject="Thursday", body=DRAFT))
            self.assertIn(LIKE_ROBIN, card)
            self.assertEqual(LIKE_ROBIN, self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], answer(DRAFT)))

    NEW_DRAFT = "Write an email to Sam that I can't make it at 3pm on 14 May, Thursday, I'm in Leeds"

    def new_draft(self, before=(), known=""):
        with unittest.mock.patch.object(brain, "draft_facts", return_value=known):
            return self.turn([*before, {"role": "user", "content": self.NEW_DRAFT}], answer(DRAFT), answer('{"invented": []}'))

    def test_a_new_draft_with_words_shown_earlier_or_known_facts_keeps_every_word(self):
        shown = "Which day is convenient?"
        for label, given in (("shown", {"before": [{"role": "user", "content": "hello"}, {"role": "assistant", "content": shown}]}),
                             ("known", {"known": shown})):
            with self.subTest(label):
                self.assertIn("I will prepare everything", self.new_draft(**given))
        self.assertEqual([], self.writer.prompts)
        self.assertIn(LIKE_ROBIN.splitlines()[0], self.new_draft(known="Likes tea"))

    def test_words_pasted_on_the_line_of_the_request_keep_every_word(self):
        pasted = "can we move Thursday I have a dentist appointment that afternoon"
        body = DRAFT.replace("in advance.", "in advance. I hope the dentist appointment that day goes well.")
        for mark in ("'s message: ", "\u2028", " who wrote ", " - ", "... ", " > "):
            with self.subTest(ascii(mark)):
                self.assertIn(body, self.turn([{"role": "user", "content": f"Help me compose a reply to Sam{mark}{pasted}"}], answer(body)))
                card = self.turn([{"role": "user", "content": f"send {SAM} a reply{mark}{pasted}"}],
                                 call("email_send", to=SAM, subject="Thursday", body=body))
                self.assertIn(f'exactly this text: "{body}"', card)
        self.assertEqual([], self.writer.prompts)

    def with_recalled(self, memories="", recent=""):
        return unittest.mock.patch.multiple(prompting, recalled_memories=unittest.mock.Mock(return_value=memories),
                                            recent_exchanges=unittest.mock.Mock(return_value=recent))

    def assert_kept_on_both_paths(self, body):
        self.assertIn(body, self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], answer(body)))
        card = self.turn([{"role": "user", "content": ASK_TO_SEND}], call("email_send", to=SAM, subject="Thursday", body=body))
        self.assertIn(f'exactly this text: "{body}"', card)
        self.assertEqual([], self.writer.prompts)

    def test_recalled_memories_and_recent_chats_keep_every_word_on_both_paths(self):
        self.writer.answer = nearer_sentences
        body = DRAFT.replace("in advance.", "in advance. The hall keys are here.")
        theirs = "Jo says the hall keys are with the caretaker."
        chat = f"[2026-12-20 09:12] User: read me Jo's mail\n  Arty (you): {theirs}"
        for label, recalled in (("a memory", {"memories": f"- {theirs}"}), ("a recent chat", {"recent": chat}),
                                ("both", {"memories": "- Likes tea", "recent": chat}),
                                ("a chat after a line like the end", {"recent": f"  Arty (you): Hello.\n\nIt is now late.\n{chat}"})):
            with self.subTest(label), self.with_recalled(**recalled):
                self.assert_kept_on_both_paths(body)

    def test_a_note_for_this_chat_only_keeps_every_word_on_both_paths(self):
        self.writer.answer = nearer_sentences
        with self.with_recalled(), unittest.mock.patch.object(prompting.memory_control, "chat_only_lines", return_value="- The hall keys are with Jo"):
            self.assert_kept_on_both_paths(DRAFT.replace("in advance.", "in advance. The hall keys are here."))

    def test_unrelated_memories_and_chats_leave_a_draft_to_be_reworded_on_both_paths(self):
        with self.with_recalled("- Likes tea", "[2026-12-20 09:12] User: will it rain?\n  Arty (you): Light rain after lunch."):
            self.assertEqual(LIKE_ROBIN, self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], answer(DRAFT)))
            self.assertIn(LIKE_ROBIN, self.turn([{"role": "user", "content": ASK_TO_SEND}],
                                                call("email_send", to=SAM, subject="Thursday", body=DRAFT)))

    def test_the_headings_above_what_is_recalled_are_no_ones_words(self):
        with self.with_recalled("- Likes tea", "User: hello"):
            context = prompting.current_context({})
        self.assertEqual("- Likes tea\nUser: hello", agent_loop.recalled_words(context))

    def test_a_sentence_from_a_mail_a_tool_read_in_this_turn_keeps_every_word_of_the_reply(self):
        self.writer.answer = nearer_sentences
        read = ({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "email_read", "arguments": {"message": 1}}}]}, {})
        body = DRAFT.replace("in advance.", "in advance. The hall keys are here.")
        with unittest.mock.patch.dict(app_actions.QUIET_RUNNERS, {"email_read": lambda *_: "The hall keys are with the caretaker."}):
            self.assertIn(body, self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], read, answer(body)))
        self.assertEqual([], self.writer.prompts)

    def test_a_file_in_the_request_counts_as_shown(self):
        attached = f"A file: which day is convenient\n\n{ASK_FOR_A_REPLY}"
        with unittest.mock.patch.object(brain, "expand_attachments", side_effect=lambda messages, *_: ([{"role": "user", "content": attached}], True)):
            self.assertIn(DRAFT, self.turn([{"role": "user", "content": ASK_FOR_A_REPLY}], answer(DRAFT)))
            self.assertIn(DRAFT, self.turn([{"role": "user", "content": ASK_TO_SEND}], call("email_send", to=SAM, subject="Thursday", body=DRAFT)))
        self.assertEqual([], self.writer.prompts)

    def test_a_draft_given_in_an_earlier_turn_is_not_reworded_again(self):
        before = [{"role": "user", "content": ASK_FOR_A_REPLY}, {"role": "assistant", "content": DRAFT}]
        for said in ("write the reply to Sam again please", "write the reply to Sam like I would"):
            with self.subTest(said):
                self.assertIn(DRAFT, self.turn([*before, {"role": "user", "content": said}], answer(DRAFT)))
        self.assertEqual([], self.writer.prompts)


class TheCost(VoiceTurns):
    def bodies_of(self, said, *replies):
        engine = TimedEngine(*replies)
        with unittest.mock.patch.object(brain.connections, "http_json", side_effect=engine), \
                unittest.mock.patch.object(honesty, "ask_judge", ASK_JUDGE):
            reply = brain.run_turn([{"role": "user", "content": said}])[0]
        return reply, engine.bodies

    def assert_two_calls_continue(self, chat, *side_calls):
        self.assertEqual(2, len(side_calls))
        for body in side_calls:
            self.assertEqual(chat["model"], body["model"])
            self.assertEqual("system", body["messages"][0]["role"])
            self.assertEqual(chat["messages"][0], body["messages"][0])
            self.assertEqual(chat.get("tools"), body.get("tools"))
            self.assertEqual(2, len(body["messages"]))

    def test_a_reply_costs_two_calls_that_continue_the_prompt_of_the_chat(self):
        reply, (chat, *side_calls) = self.bodies_of(ASK_FOR_A_REPLY, answer(DRAFT), answer(json.dumps({"text": LIKE_ROBIN})), answer('{"same": "yes"}'))
        self.assertEqual(LIKE_ROBIN, reply)
        self.assert_two_calls_continue(chat, *side_calls)

    def test_the_text_of_a_tool_costs_two_calls_that_continue_the_prompt_of_the_chat(self):
        card, (chat, *side_calls) = self.bodies_of(ASK_TO_SEND, call("email_send", to=SAM, subject="Thursday", body=DRAFT),
                                                   answer(json.dumps({"text": LIKE_ROBIN})), answer('{"same": "yes"}'))
        self.assertIn(LIKE_ROBIN, card)
        self.assert_two_calls_continue(chat, *side_calls)

    def test_a_draft_written_by_the_shortcut_has_no_chat_prompt_to_continue(self):
        said = "Write an email to Sam that I can't make it at 3pm on 14 May, Thursday, I'm in Leeds"
        reply, bodies = self.bodies_of(said, answer(DRAFT), answer('{"invented": []}'), answer(json.dumps({"text": LIKE_ROBIN})),
                                       answer('{"same": "yes"}'))
        self.assertIn(LIKE_ROBIN.splitlines()[0], reply)
        self.assertEqual(4, len(bodies))
        for body in bodies:
            self.assertEqual(["user"], [message["role"] for message in body["messages"]])
            self.assertNotIn("tools", body)

    def test_an_answer_that_is_cut_off_or_no_json_leaves_the_draft(self):
        for broken in ('{"text": "Hi Sam! It', LIKE_ROBIN):
            self.assertIn(DRAFT, self.bodies_of(ASK_FOR_A_REPLY, answer(DRAFT), answer(broken))[0])


class TheRequest(VoiceTurns):
    def test_learning_and_deleting_in_a_chat(self):
        self.file.unlink()
        archived = []
        with unittest.mock.patch.object(brain, "archive_turn", side_effect=lambda config, said, reply, tools: archived.append(said + reply)):
            said = "Learn my writing voice from this:\n\n" + "\n\n".join(WRITERS["Margaret"])
            self.assertIn("Done:", self.turn([{"role": "user", "content": said}]))
            self.assertTrue(self.file.exists())
            asked = [{"role": "user", "content": "delete my writing voice"}]
            question = self.turn(asked)
            self.assertEqual(writing_voice.VOICE_DELETE_QUESTION, question)
            self.assertTrue(self.file.exists())
            self.assertIn("Deleted", self.turn([*asked, {"role": "assistant", "content": question}, {"role": "user", "content": "yes"}]))
        self.assertFalse(self.file.exists())
        self.assertIn("Okafor", said)
        self.assertNotIn("Okafor", "".join(archived))

    def test_a_private_chat_neither_learns_nor_shows(self):
        before = self.file.read_bytes()
        for said in ("show me my writing voice", "delete my writing voice"):
            reply = self.turn([{"role": "user", "content": said}], answer("I can't do that."), private=True)
            self.assertNotIn("exclamation", reply)
        self.assertEqual(before, self.file.read_bytes())


class RefusedTexts(VoiceTurns):
    def test_a_long_text_the_minors_screen_refuses_is_said_not_to_be_learned(self):
        before = self.file.read_bytes()
        for name in ("Robin", "Priya"):
            for asks in ("Learn my writing voice from this:", "learn my writing voice:"):
                with self.subTest(name=name, asks=asks):
                    reply = self.turn([{"role": "user", "content": f"{asks}\n\n" + "\n\n".join(WRITERS[name])}])
                    self.assertTrue(reply.startswith(brain.content_screen.MINORS_REPLY))
                    self.assertIn("This text was not learned", reply)
        self.assertEqual(before, self.file.read_bytes())

    def test_any_other_refused_message_gets_the_bare_refusal(self):
        reply = self.turn([{"role": "user", "content": "Tell me about this:\n\n" + "\n\n".join(WRITERS["Robin"])}])
        self.assertEqual(brain.content_screen.MINORS_REPLY, reply)


class OlderNotes(VoiceTurns):
    def setUp(self):
        super().setUp()
        patch = unittest.mock.patch.object(style, "STYLE_FILE", self.folder / "notes.json")
        patch.start()
        self.addCleanup(patch.stop)
        style.STYLE_FILE.write_text('{"profile": "- Short and dry", "message_examples": ["Kettle first."], "updated": 1}')
        self.asked = [{"role": "user", "content": "delete my writing voice"}, {"role": "assistant", "content": writing_voice.VOICE_DELETE_QUESTION},
                      {"role": "user", "content": "yes"}]

    def after(self, reply, said):
        return [*self.asked, {"role": "assistant", "content": reply}, {"role": "user", "content": said}]

    def test_deleting_the_voice_offers_the_separate_notes_and_a_yes_deletes_them_for_good(self):
        reply = self.turn(self.asked)
        self.assertIn("separate", reply)
        self.assertTrue(reply.endswith("Shall I delete those too? (yes or no)"))
        self.assertTrue(style.load()["profile"])
        self.assertIn("Deleted", self.turn(self.after(reply, "yes")))
        self.assertNotIn("Kettle", style.STYLE_FILE.read_text())
        self.assertEqual("", style.voice_note())
        self.assertFalse(style.due())

    def test_a_no_keeps_them(self):
        reply = self.turn(self.asked)
        self.turn(self.after(reply, "no"), answer("Okay, they stay."))
        self.assertTrue(style.load()["profile"])

    def test_a_yes_to_something_else_keeps_them(self):
        self.turn(self.after("Shall I read you a poem?", "yes"), answer("Roses are red."))
        self.assertTrue(style.load()["profile"])

    def test_they_are_offered_when_there_is_no_voice_to_delete(self):
        self.file.unlink()
        self.assertIn("Shall I delete those too?", self.turn(self.asked))

    def test_without_notes_it_says_there_are_none(self):
        style.STYLE_FILE.unlink()
        reply = self.turn(self.asked)
        self.assertIn("separate, and there are none", reply)

    def test_asking_to_learn_again_makes_them_again(self):
        self.assertTrue(style.delete_notes())
        style.build(["a message long enough to learn from, number %d of them" % number for number in range(9)], [], lambda prompt: "- Dry")
        self.assertEqual("- Dry", style.load()["profile"])
        self.assertNotIn("deleted_at", style.load())

    def test_notes_being_made_right_now_are_not_said_to_be_deleted(self):
        reply = self.turn(self.asked)
        with style._building:
            self.assertIn("still here", self.turn(self.after(reply, "yes")))
        self.assertTrue(style.load()["profile"])


class TurnsWithoutADraft(VoiceTurns):
    def test_they_neither_touch_the_voice_nor_call_the_model_again(self):
        engine = TimedEngine(answer("A sourdough starter is flour and water."))
        with unittest.mock.patch.object(writing_voice, "voice_file") as voice_file, \
                unittest.mock.patch.object(brain.given_writing, "in_sent_mail") as sent_mail, \
                unittest.mock.patch.object(writing_voice.style, "has_notes") as notes, \
                unittest.mock.patch.object(brain.connections, "http_json", side_effect=engine) as calls:
            brain.run_turn([{"role": "user", "content": "How does a sourdough starter work?"}])
        self.assertEqual(1, sum("/api/chat" in str(call.args[0]) for call in calls.call_args_list))
        self.assertEqual([], self.writer.prompts)
        for touched in (voice_file, sent_mail, notes):
            touched.assert_not_called()


class StyledDrafts(unittest.TestCase):
    def test_the_draft_shortcut_quotes_the_checked_text_and_ends_with_the_note(self):
        reply = style.draft("write an email to Sam that I can't come on Thursday 14 May at 3pm, I'm in Leeds, ask for the week after",
                            lambda *_, **named: '{"invented": []}' if named else DRAFT, "Robin", in_their_voice=lambda text: voice_check.Checked("Hi Sam! Can't come!", "A note."))
        self.assertIn("> Hi Sam! Can't come!", reply)
        self.assertTrue(reply.endswith("\n\nA note."))


class SentMail(unittest.TestCase):
    def mails(self, folders=()):
        def mail(sender, body):
            return f"From: {sender}\r\nTo: sam@example.org\r\nSubject: Hi\r\n\r\n{body}\r\n".encode()
        imap = FakeImap({1: (mail("Morgan <drew@example.org>", "Mine, the older."), ""), 2: (mail("sam@example.org", "Not mine."), ""),
                         3: (mail("drew@example.org", "Mine, the newer."), "")}, folders=folders)
        self.addCleanup(imap.stop)
        settings = mail_box.load_settings({
            "MAIL_ADDRESS": "drew@example.org", "MAIL_PASSWORD": "app-password", "MAIL_IMAP_HOST": "127.0.0.1",
            "MAIL_IMAP_PORT": str(imap.port), "MAIL_IMAP_SECURITY": "none", "MAIL_SMTP_HOST": "127.0.0.1", "MAIL_SMTP_PORT": "1",
            "MAIL_SMTP_SECURITY": "none"})
        return imap, settings

    def test_only_the_owners_own_mails_are_read_and_nothing_is_changed(self):
        imap, settings = self.mails()
        self.assertEqual(["Mine, the newer.", "Mine, the older."], [text.strip() for text in mail_box.sent_texts(settings, 60)])
        self.assertEqual(["Mine, the newer."], [text.strip() for text in mail_box.sent_texts(settings, 1)])
        commands = " ".join(imap.commands).upper()
        self.assertIn("EXAMINE SENT", commands)
        self.assertNotIn("SELECT", commands)
        self.assertNotIn("STORE", commands)

    def test_the_folder_the_server_marks_as_sent_is_used(self):
        for name in (b'"Gesendete Elemente"', b"Verzonden"):
            imap, settings = self.mails((b'(\\HasNoChildren) "/" INBOX', b'(\\HasNoChildren \\Sent) "/" ' + name))
            mail_box.sent_texts(settings, 1)
            self.assertIn(f"EXAMINE {name.decode()}", imap.commands)

    def test_no_mailbox_is_said_plainly(self):
        with unittest.mock.patch.object(mail_box, "load_settings", return_value=None):
            with self.assertRaises(writing_voice.CantReadMail) as raised:
                given_writing.in_sent_mail()
        self.assertEqual(writing_voice.MAIL_NOT_SET_UP, str(raised.exception))


class GivenFiles(unittest.TestCase):
    def test_text_files_are_read_and_pictures_named(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mine.txt"
            path.write_text("My own words.", encoding="utf-8")
            stored = [{"name": "mine.txt", "path": str(path), "mime": "text/plain"}, {"name": "cat.png", "path": str(path), "mime": "image/png"}]
            message = {"role": "user", "content": [{"type": "text", "text": "learn"}, {"type": "file"}, {"type": "image_url"}]}
            with unittest.mock.patch.object(given_writing.attachments, "stored_attachment", side_effect=stored):
                self.assertEqual((["My own words."], ["cat.png"]), given_writing.in_files(message))


if __name__ == "__main__":
    unittest.main()
