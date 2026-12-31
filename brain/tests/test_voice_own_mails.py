import json
import os
import sys
import tempfile
import time
import types
import unittest
import unittest.mock
from email.utils import formatdate
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear
_scratch = tempfile.mkdtemp(prefix="arty-voice-own-mails-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("APP_ACTIONS_STATE", "app-actions.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import agent_loop  # noqa: E402
import app_actions  # noqa: E402
import brain  # noqa: E402
import given_writing  # noqa: E402
import memory_facts  # noqa: E402
import policy  # noqa: E402
import style  # noqa: E402
import writing_voice  # noqa: E402
from fake_app_servers import FakeImap  # noqa: E402
from made_up_writers import WRITERS  # noqa: E402
from test_app_actions import SAM, answer, call  # noqa: E402
from test_voice_turns import VoiceTurns  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401

BY_ARTY = ("Hi Sam,\n\nFurthermore, I regret to inform you that the meeting on Thursday cannot take place as planned, and I would "
           "suggest that we find another day in the following week.\n\nKind regards,\nMorgan")
BY_MORGAN = "Hi Sam!\n\nThe boiler man came at last, so I'm warm again. Fancy a walk by the river on Sunday, if the rain stays off?\n\nMorgan"
DAY = 24 * 3600


def mail(body: str, subject: str = "Hi", to: str = SAM, at: float | None = None) -> tuple[bytes, str]:
    date = f"Date: {formatdate(at)}\r\n" if at else ""
    head = f"From: Morgan <drew@example.org>\r\nTo: {to}\r\nSubject: {subject}\r\n{date}Content-Type: text/plain; charset=utf-8\r\n\r\n"
    return (head + body.replace("\n", "\r\n") + "\r\n").encode(), ""


class RecordedHere(VoiceTurns):
    def setUp(self):
        super().setUp()
        patch = unittest.mock.patch.object(app_actions, "STATE_FILE", self.folder / "actions-of-this-test.json")
        patch.start()
        self.addCleanup(patch.stop)


class OwnMails(RecordedHere):
    records = ()

    def sent_folder(self, *mails):
        self.imap.stop()
        imap = self.serve(FakeImap(dict(enumerate(mails, start=1))))
        settings = given_writing.mail_box.load_settings()
        self.settings = settings.__class__(**{**settings.__dict__, "imap_port": imap.port})

    def read(self) -> list[str]:
        with unittest.mock.patch.object(given_writing.mail_box, "load_settings", return_value=self.settings):
            return [text.split("\n")[2][:12] for text in given_writing.in_sent_mail(self.records)]

    def test_a_mail_arty_sent_is_left_out_and_the_owners_own_stay(self):
        conversation = [{"role": "user", "content": f"send {SAM} this: {BY_ARTY}"}]
        send = call("email_send", to=SAM, subject="Thursday", body=BY_ARTY)
        card = self.turn(conversation, send)
        self.assertIn("exactly this text", card)
        self.turn([*conversation, {"role": "assistant", "content": card}, {"role": "user", "content": "yes"}], send, answer("Sent."))
        self.assertEqual(1, len(self.smtp.messages))
        self.sent_folder(mail(BY_MORGAN), mail(BY_ARTY + "\n\nSent from my phone", "Another subject"))
        self.assertEqual(["The boiler m"], self.read())

    def test_a_mail_sent_through_gmail_is_left_out(self):
        with unittest.mock.patch.object(app_actions.browser_apps, "send_email", return_value="ok"):
            app_actions._send_with_gmail_and_record([SAM], [], "Thursday", BY_ARTY, "to nobody")
        self.sent_folder(mail(BY_ARTY), mail(BY_MORGAN))
        self.assertEqual(["The boiler m"], self.read())

    def test_a_saved_draft_the_owner_sent_after_a_small_change_is_left_out(self):
        app_actions.run("email_draft", {"to": SAM, "subject": "Late", "body": BY_ARTY}, {})
        self.sent_folder(mail(BY_ARTY.replace("Thursday", "Friday")), mail(BY_MORGAN))
        self.assertEqual(["The boiler m"], self.read())

    def test_a_draft_behind_a_gmail_link_is_left_out(self):
        turn = types.SimpleNamespace(run=types.SimpleNamespace(background=False, task=None, agent=None), context={}, config={}, rules={},
                                     requested=set(), recent_tools=(), allowed_sends=[], approvals=[], chat_approved=None, messages=[], is_unproven=False,
                                     agreed_addresses=[], memory_changes=memory_facts.ModelChanges())
        with unittest.mock.patch.object(brain.connections.hub, "call", return_value="Draft ready (not sent)."), \
                unittest.mock.patch.object(policy, "approval_reason", return_value=None):
            agent_loop.run_hub_call(turn, {}, [], "workspace__email_draft_link", {"to": SAM, "subject": "Late", "body": BY_ARTY})
        self.sent_folder(mail(BY_ARTY), mail(BY_MORGAN))
        self.assertEqual(["The boiler m"], self.read())

    def test_drafts_written_with_any_writing_tool_are_known_again(self):
        for tools, known in ((["mastodon__toot"], 1), (["mail__compose"], 1), (["web_search"], 0), (["read_draft"], 0)):
            with self.subTest(tools):
                self.assertEqual(known, len(given_writing.drafts_in([{"user": "hello", "assistant": BY_ARTY, "tools": tools}])))

    def test_a_link_that_failed_is_not_noted(self):
        turn = types.SimpleNamespace(run=types.SimpleNamespace(background=False, task=None, agent=None), context={}, config={}, rules={},
                                     requested=set(), recent_tools=(), allowed_sends=[], approvals=[], chat_approved=None, messages=[], is_unproven=False,
                                     agreed_addresses=[], memory_changes=memory_facts.ModelChanges())
        for result, noted in ((f"{brain.connections.TOOL_ERROR}500: no", 0), ("Draft ready (not sent).", 1)):
            with unittest.mock.patch.object(brain.connections.hub, "call", return_value=result), \
                    unittest.mock.patch.object(policy, "approval_reason", return_value=None):
                agent_loop.run_hub_call(turn, {}, [], "workspace__email_draft_link", {"to": SAM, "subject": "Late", "body": BY_ARTY})
            self.assertEqual(noted, len(app_actions.sent_and_written()[1]))

    def test_drafts_given_in_earlier_chats_are_left_out(self):
        quoted = "\n".join(f"> {line}".rstrip() for line in BY_ARTY.split("\n"))
        for record in ({"user": "write an email to Sam", "assistant": f"Here's a draft email in your style:\n\n{quoted}", "tools": ["draft"]},
                       {"user": "Help me reply to Sam's message", "assistant": BY_ARTY, "tools": []},
                       {"user": "go on", "assistant": f'I\'m sending exactly this text: "{BY_ARTY}". Shall I?', "tools": []}):
            with self.subTest(record["user"]):
                self.records = [record]
                self.sent_folder(mail(BY_ARTY), mail(BY_MORGAN))
                self.assertEqual(["The boiler m"], self.read())

    def test_a_mail_the_older_send_log_names_is_left_out_by_its_address_subject_and_time(self):
        now = time.time()
        for kind, subject in (("to", "Thursday"), ("reply to", "Re: Dinner?")):
            with self.subTest(kind):
                app_actions.record("email", f'{kind} {SAM}, "{subject}"')
                self.sent_folder(mail(BY_ARTY, subject, at=now), mail(BY_MORGAN, subject, at=now - DAY))
                self.assertEqual(["The boiler m"], self.read())

    def test_an_own_answer_above_a_quoted_mail_of_arty_stays(self):
        app_actions.note_written(BY_ARTY)
        quoted = "\n".join(f"> {line}" for line in BY_ARTY.split("\n"))
        self.sent_folder(mail(f"{BY_MORGAN}\n\nOn Thu, 19 Nov 2026 at 09:00, Morgan <drew@example.org> wrote:\n{quoted}"))
        self.assertEqual(["The boiler m"], self.read())

    def test_the_chat_reads_the_archive_and_learns_only_from_the_owner(self):
        self.file.unlink()
        letters = [mail(text) for text in WRITERS["Margaret"]]
        self.sent_folder(*letters, mail(BY_ARTY))
        asked = [{"role": "user", "content": "learn my writing voice from my sent emails"},
                 {"role": "assistant", "content": writing_voice.MAIL_QUESTION}, {"role": "user", "content": "yes"}]
        record = {"user": "write an email to Sam", "assistant": BY_ARTY, "tools": ["draft"]}
        with unittest.mock.patch.object(given_writing.mail_box, "load_settings", return_value=self.settings), \
                unittest.mock.patch.object(brain, "archive_records", return_value=[record]), \
                unittest.mock.patch.object(writing_voice, "learned_from", return_value="Done.") as learned:
            self.turn(asked)
        self.assertEqual(len(letters), len(learned.call_args.args[0]))
        self.assertNotIn("Furthermore", " ".join(learned.call_args.args[0]))

    def test_nothing_is_learned_while_the_record_cannot_be_read(self):
        app_actions.STATE_FILE.write_text("{broken")
        self.sent_folder(mail(BY_MORGAN))
        with self.assertRaises(writing_voice.CantReadMail):
            self.read()


class TheRecord(RecordedHere):
    def test_it_holds_no_words_and_survives_other_entries(self):
        app_actions.note_written(BY_ARTY)
        app_actions.record("calendar_add", "tea")
        app_actions.spend_approval("a-key")
        stored = json.loads(app_actions.STATE_FILE.read_text())
        self.assertEqual(1, len(stored["written"]))
        self.assertNotIn("Furthermore", json.dumps(stored))
        self.assertEqual(["tea"], [action["label"] for action in stored["actions"]])

    def test_the_marks_go_with_the_voice_and_other_entries_stay(self):
        for said in ("delete my writing voice", "forget how I write"):
            with self.subTest(said):
                app_actions.record("calendar_add", "tea")
                app_actions.spend_approval(f"a key for {said}")
                app_actions.note_written(BY_ARTY)
                asked = [{"role": "user", "content": said}]
                question = self.turn(asked)
                self.assertTrue(json.loads(app_actions.STATE_FILE.read_text())["written"])
                self.turn([*asked, {"role": "assistant", "content": question}, {"role": "user", "content": "yes"}])
                stored = json.loads(app_actions.STATE_FILE.read_text())
                self.assertEqual([], stored["written"])
                self.assertEqual("tea", stored["actions"][-1]["label"])
                self.assertEqual(f"a key for {said}", stored["spent"][-1]["key"])

    def test_the_marks_are_gone_after_the_yes_to_the_older_notes_as_well(self):
        with unittest.mock.patch.object(style, "STYLE_FILE", self.folder / "notes.json"):
            style.write({"profile": "- Dry", "updated": 1})
            asked = [{"role": "user", "content": "delete my writing voice"}]
            reply = self.turn(asked)
            app_actions.note_written(BY_ARTY)
            self.turn([*asked, {"role": "assistant", "content": reply}, {"role": "user", "content": "yes"}])
        self.assertEqual([], app_actions.sent_and_written()[1])

    def test_a_record_that_cannot_be_written_never_makes_a_sent_mail_look_failed(self):
        with unittest.mock.patch.object(app_actions, "_write_file", side_effect=PermissionError("read-only")):
            self.assertIn("not sent", app_actions.run("email_draft", {"to": SAM, "subject": "Late", "body": BY_ARTY}, {}))
        self.assertEqual(1, len(self.imap.appended))


if __name__ == "__main__":
    unittest.main()
