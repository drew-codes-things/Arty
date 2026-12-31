import json
import re
import sys
import types
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from online_fakes import CHAT, NAME, STYLES, Script, provider_settings  # noqa: E402
from test_online_turns import EASY, HARD, HOME, HOME_NAME, PERSONA, TurnCase, tool  # noqa: E402

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import memory_facts  # noqa: E402
import models  # noqa: E402
import online_models  # noqa: E402
import online_sharing  # noqa: E402
import person_memory  # noqa: E402
import prompting  # noqa: E402
import safety  # noqa: E402
import turn_records  # noqa: E402

from native_calls import LookedUp  # noqa: E402

PRIVATE = "PRIVATE-RESULT code 4411"
STAND_IN = prompting.STAND_IN_PERSONA.format(name="Arty")
OLDER = "remote/friend/big"
OLDER_MODEL = {**HOME, "name": OLDER}
LEFT_OUT_LINE = "didn't see all of this chat, as private things stay at home.)"


def said(text):
    return {"role": "user", "content": text}


def replied(text):
    return {"role": "assistant", "content": text}


class PrivateCase(TurnCase):
    def sent(self, fake):
        return json.dumps(fake.bodies(), ensure_ascii=False)

    def switched_on(self, name, *scripts):
        fake = self.provider(CHAT, *scripts)
        online_models.save_choices({name: NAME})
        return fake


class HandPicked(PrivateCase):
    def test_a_correction_never_sends_the_receipts_of_the_first_try(self):
        for style in STYLES:
            with self.subTest(style=style):
                fake = self.provider(style, Script("Otters hold hands."))
                step = turn_records.Step("memory__search_nodes", {"query": "PRIVATE-QUERY"}, state=turn_records.STEP_CONFIRMED, result=PRIVATE)
                fixed = {**said(EASY), "fix": {"heard": "tell me about lockers", "turn_ids": ["t1"]}}
                with unittest.mock.patch.object(brain, "kept_steps", lambda *_: [step]):
                    answer = brain.run_turn([fixed], f"arty/{NAME}")[0]
                sent = self.sent(fake)
                self.assertIn(EASY, sent)
                self.assertNotIn("PRIVATE-", sent)
                self.assertNotIn("memory__search_nodes", sent)
                self.assertIn("left out", sent)
                self.assertTrue(answer.startswith("Otters hold hands."))
                self.assertTrue(answer.endswith(LEFT_OUT_LINE), answer)

    def test_earlier_home_replies_and_tool_results_stay_home(self):
        earlier = [said("what is my locker code?"), replied(PRIVATE), said("look it up"),
                   {"role": "assistant", "content": "", "tool_calls": [
                       {"id": "a", "function": {"name": "read_file", "arguments": json.dumps({"path": "PRIVATE-PATH"})}}]},
                   {"role": "tool", "tool_call_id": "a", "content": "PRIVATE-FILE"}, replied("It says PRIVATE-REPLY")]
        for style in STYLES:
            for options in ({}, {"agent": True}, {"on_text": lambda text: None}):
                with self.subTest(style=style, options=list(options)):
                    fake = self.provider(style, Script("Fine."))
                    answer = self.turn(earlier=earlier, **options)[0]
                    sent = self.sent(fake)
                    self.assertNotIn("PRIVATE-", sent)
                    for typed in ("what is my locker code?", "look it up", EASY):
                        self.assertIn(typed, sent)
                    self.assertTrue(answer.endswith(LEFT_OUT_LINE))

    def test_app_instructions_notes_and_files_stay_home(self):
        fake = self.provider(CHAT, Script("Fine."), Script("Fine."), Script("Fine."))
        system = {"role": "system", "content": "PRIVATE-SCREEN: the bank page is open"}
        self.turn(earlier=[system])
        self.turn(earlier=[system], agent=True)
        self.turn(f"<file name=\"a\">PRIVATE-FILE</file>\n\n{EASY}\n<context>PRIVATE-NOTE</context>\n<screen>PRIVATE-PAGE</screen>")
        sent = self.sent(fake)
        self.assertEqual(len(fake.seen), 3)
        self.assertNotIn("PRIVATE-", sent)
        self.assertEqual((sent.count(PERSONA), sent.count(STAND_IN)), (0, 3))
        self.assertEqual(sent.count(EASY), 3)

    def test_an_attached_file_stays_home_and_the_question_goes(self):
        meta = {"kind": "document", "name": "PRIVATE-NAME.pdf", "size": 2048, "id": "f1"}
        with unittest.mock.patch.object(brain.attachments, "stored_attachment", lambda part: meta), \
                unittest.mock.patch.object(brain.attachments.media, "analyse", lambda *_: "PRIVATE-PAYSLIP"):
            for options in ({}, {"agent": True}):
                with self.subTest(options=list(options)):
                    fake = self.provider(CHAT, Script("Fine."))
                    answer = self.turn([{"type": "text", "text": "sum this up"}, {"type": "file", "file": {"file_id": "f1"}}], **options)[0]
                    self.assertNotIn("PRIVATE-", self.sent(fake))
                    self.assertIn("sum this up", self.sent(fake))
                    self.assertIn("A file came with this message", self.sent(fake))
                    self.assertEqual(answer, "Fine.\n\n(Acme Big wasn't sent the file, as private things stay at home.)")

    def test_an_attached_picture_is_named_by_its_kind(self):
        fake = self.provider(CHAT, Script("Fine."), Script("Fine."))
        meta = {"kind": "image", "name": "PRIVATE-NAME.png", "size": 2048, "id": "f1"}
        asked = [{"type": "text", "text": "what is this?"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]
        with unittest.mock.patch.object(brain.attachments, "stored_attachment", lambda part: meta), \
                unittest.mock.patch.object(brain.attachments.media, "analyse", lambda *_: "PRIVATE-FACE"):
            answer = self.turn(asked)[0]
            self.assertEqual(answer, "Fine.\n\n(Acme Big wasn't sent the picture, as private things stay at home.)")
            later = self.turn("why?", earlier=[said(asked), replied(answer)])[0]
        self.assertTrue(later.endswith(LEFT_OUT_LINE), later)
        self.assertNotIn("PRIVATE-", self.sent(fake))
        self.assertIn("A picture came with this message", json.dumps(fake.bodies()[0]))

    def test_a_failed_conversion_keeps_the_name_of_the_file(self):
        fake = self.provider(CHAT, Script("Fine."))
        meta = {"kind": "document", "name": "PRIVATE-NAME.pdf", "size": 2048, "id": "f1"}
        with unittest.mock.patch.object(brain.attachments, "stored_attachment", lambda part: meta), \
                unittest.mock.patch.object(brain.attachments.media, "analyse", lambda *_: "PRIVATE-PAYSLIP"), \
                unittest.mock.patch.object(brain, "convert_attachment", lambda *_: "Couldn't convert PRIVATE-NAME.pdf to mp3"):
            self.turn([{"type": "text", "text": "convert it to mp3"}, {"type": "file", "file": {"file_id": "f1"}}])
        self.assertEqual(len(fake.seen), 1)
        self.assertNotIn("PRIVATE-", self.sent(fake))

    def test_a_reply_with_a_link_to_a_private_file_stays_home_later(self):
        fake = self.provider(CHAT, Script("Done."), Script("Fine."))
        meta = {"kind": "document", "name": "PRIVATE-NAME.pdf", "size": 2048, "id": "f1"}
        asked = [{"type": "text", "text": "convert it to txt"}, {"type": "file", "file": {"file_id": "f1"}}]
        converted = "Converted. [PRIVATE-NAME.txt](/v1/files/f2/download?sig=abc)"
        with unittest.mock.patch.object(brain.attachments, "stored_attachment", lambda part: meta), \
                unittest.mock.patch.object(brain.attachments.media, "analyse", lambda *_: "PRIVATE-PAYSLIP"), \
                unittest.mock.patch.object(brain, "convert_attachment", lambda *_: converted), \
                unittest.mock.patch.object(brain, "DOWNLOAD_LINK", re.compile(r"\[[^\]]+\]\((/v1/files/[^)]+)\)")):
            answer = self.turn(asked)[0]
            self.assertIn("PRIVATE-NAME.txt", answer)
            self.turn("why?", earlier=[said(asked), replied(answer)])
        self.assertEqual(len(fake.seen), 2)
        self.assertNotIn("PRIVATE-", self.sent(fake))

    def test_lookups_go_only_when_every_one_of_them_was_harmless(self):
        cases = ((["date_facts"], (), True), (["weather"], (), False), (["list_show"], (), False), ([], ("list_show",), False),
                 (["date_facts"], ("list_show",), False))
        for used, failed, goes in cases:
            with self.subTest(used=used, failed=failed):
                fake = self.provider(CHAT, Script("Fine."))
                with unittest.mock.patch.object(brain, "look_up_first", lambda *_: LookedUp(used, "\n\n[x]\nLOOKED-UP", None, failed)):
                    self.turn("what about it?")
                self.assertEqual("LOOKED-UP" in self.sent(fake), goes)

    def test_a_private_result_of_this_turn_stays_home_from_a_model_that_was_not_offered_the_tool(self):
        config = {**self.config, "model": HOME_NAME}
        for name, model, goes in (("memory__search_nodes", HOME_NAME, False), ("research__web_search", HOME_NAME, True)):
            with self.subTest(name=name), online_sharing.for_turn() as sharing:
                turn = types.SimpleNamespace(history=[], messages=[], config={**config, "model": model})
                message = {"role": "tool", "tool_name": name, "content": PRIVATE}
                agent_loop.AgentTurn.say(turn, message)
                self.assertEqual(any(made is message for made in sharing.made_here), goes)

    def test_commands_summaries_and_hooks_a_coding_app_puts_in_a_message_stay_home(self):
        for style in STYLES:
            for text in CARRIED:
                with self.subTest(style=style, text=text[:40]):
                    fake = self.provider(style, Script("Fine."))
                    answer = self.turn(earlier=[said(text), replied("Got it.")], agent=True)[0]
                    self.assertNotIn("PRIVATE-", self.sent(fake))
                    self.assertIn(EASY, self.sent(fake))
                    self.assertTrue(answer.endswith(LEFT_OUT_LINE), answer)

    def test_what_was_typed_around_the_carried_part_goes(self):
        fake = self.provider(CHAT, *[Script("Fine.")] * 4)
        for text in (f"{EASY}\n\n(Added by a hook:)\nPRIVATE-HOOK", f"{EASY}\n\n[Program notice, not a message]\n| PRIVATE-JOB",
                     f"{EASY}\n\n<file path=\"a\" lines=\"1-2\" of=\"9\">\n1\tPRIVATE-LINE\n</file>",
                     f"(I sent this while you were working; take it into account from here:)\n\n{EASY}"):
            self.turn(text, agent=True)
        self.assertEqual([EASY in json.dumps(body) for body in fake.bodies()], [True] * 4)
        self.assertNotIn("PRIVATE-", self.sent(fake))

    def test_the_field_says_what_was_not_typed(self):
        plain = "the locker is PRIVATE-4411"
        for message, goes in ((said(plain), True), ({**said(plain), "not_typed": True}, False),
                              (said([{"type": "text", "text": "hello"}, {"type": "text", "text": plain, "not_typed": True}]), False),
                              ({**said([{"type": "text", "text": plain, "not_typed": False}]), "not_typed": True}, False)):
            for options in ({}, {"agent": True}):
                with self.subTest(message=message, options=list(options)):
                    fake = self.provider(CHAT, Script("Fine."))
                    self.turn(earlier=[message, replied("ok")], **options)
                    self.assertEqual("PRIVATE-" in self.sent(fake), goes)
                    self.assertNotIn("not_typed", self.sent(fake))

    def test_the_field_never_reaches_the_home_model(self):
        self.turn(model="Arty", earlier=[{**said("hello there"), "not_typed": True}, replied("ok")])
        self.assertNotIn("not_typed", json.dumps(self.home.bodies))

    def test_instructions_of_the_app_alone_bring_no_line(self):
        instructions = {"role": "system", "content": "You are in the desktop app. Keep it short."}
        note = "\n\n<context>Tuesday 22 December, 10:15; they are in a browser</context>"
        for client, chat, options in (("desktop", [instructions], {}), ("arty-voice", [instructions], {}), ("", [instructions], {"agent": True}),
                                      ("desktop", [instructions, said("(calling you)" + note), replied("Hello you.")], {})):
            with self.subTest(client=client, chat=len(chat)):
                fake = self.provider(CHAT, Script("Fine."))
                self.assertEqual(self.turn(EASY + (note if client == "desktop" else ""), earlier=chat, client=client, **options)[0], "Fine.")
                self.assertNotIn("they are in a browser", self.sent(fake))
                self.assertNotIn("Keep it short", self.sent(fake))

    def test_a_message_with_nothing_typed_in_it_is_answered_at_home(self):
        fake = self.provider(CHAT)
        answer = self.turn("<file name=\"a\">PRIVATE-FILE</file>")[0]
        self.assertEqual(fake.seen, [])
        self.assertTrue(answer.startswith("Home answer."))
        self.assertIn("has to stay at home", answer)

    def test_words_passed_on_from_somebody_else_stay_home(self):
        fake = self.provider(CHAT)
        self.turn("PRIVATE-WORDS from a friend", earlier=[{"role": "system", "content": person_memory.OTHER_PERSON_NOTE}])
        self.assertEqual(fake.seen, [])

    def test_an_online_model_reads_its_own_replies_but_not_another_one_s(self):
        fake = self.provider(CHAT, Script("Otters hold hands."), Script("As they drift."), Script("Fine."))
        answer = self.turn()[0]
        self.assertEqual(answer, "Otters hold hands.")
        self.assertEqual(self.turn("why?", earlier=[said(EASY), replied(answer)])[0], "As they drift.")
        self.assertIn("Otters hold hands.", json.dumps(fake.bodies()[1]))
        other = {**provider_settings(fake.address, CHAT), "models": [{"model": "other", "label": "Other"}]}
        online_models.save_provider("second", other)
        self.turn("why?", model="arty/remote/online/second/other", earlier=[said(EASY), replied(answer)])
        self.assertNotIn("Otters hold hands.", json.dumps(fake.bodies()[2]))

    def test_the_line_about_what_was_left_out_does_not_hide_the_model_s_own_reply_later(self):
        fake = self.provider(CHAT, Script("Otters hold hands."), Script("Fine."))
        earlier = [said("hello"), replied(PRIVATE)]
        answer = self.turn(earlier=earlier)[0]
        self.assertTrue(answer.endswith(LEFT_OUT_LINE))
        self.turn("why?", earlier=[*earlier, said(EASY), replied(answer)])
        self.assertIn("Otters hold hands.", json.dumps(fake.bodies()[1]))
        self.assertNotIn("as private things stay", json.dumps(fake.bodies()[1]))

    def test_a_home_reply_goes_only_when_its_turn_used_nothing_private(self):
        fake = self.provider(CHAT, Script("Fine."), Script("Fine."), Script("Fine."))
        for memory, goes in (("", True), (PRIVATE, False)):
            with self.subTest(goes=goes):
                self.home.replies = [replied(f"HOME-REPLY {goes}")]
                with unittest.mock.patch.object(prompting, "recalled_memories", lambda *_, **__: memory):
                    answer = self.turn(model="Arty")[0]
                self.turn("why?", earlier=[said(EASY), replied(answer)])
                self.assertEqual(f"HOME-REPLY {goes}" in json.dumps(fake.bodies()[-1]), goes)

    def test_a_home_reply_built_on_a_private_tool_stays_home(self):
        fake = self.provider(CHAT, Script("Fine."))
        self.home.replies = [{"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "memory__search_nodes", "arguments": {}}}]}, replied("HOME-REPLY")]
        with unittest.mock.patch.object(prompting, "recalled_memories", lambda *_, **__: ""):
            answer = self.turn(model="Arty")[0]
        self.assertEqual(self.hub_calls, ["memory__search_nodes"])
        self.turn("why?", earlier=[said(EASY), replied(answer)])
        self.assertNotIn("HOME-REPLY", self.sent(fake))

    def test_a_reply_finished_at_home_from_private_things_stays_home(self):
        fake = self.provider(CHAT, Script(status=500, body=b"{}"), Script("Fine."))
        earlier = [said("hello"), replied(PRIVATE)]
        answer = self.turn(earlier=earlier)[0]
        self.assertTrue(answer.startswith("Home answer."))
        self.turn("why?", earlier=[*earlier, said(EASY), replied(answer)])
        self.assertNotIn("Home answer.", json.dumps(fake.bodies()[1]))

    def test_an_ordinary_chat_has_no_line_about_things_left_out(self):
        for power in (" and charging", " and plugged in", ", not charging"):
            with self.subTest(power=power):
                fake = self.provider(CHAT, Script("Otters hold hands."))
                answer = self.turn(f"{EASY}\n\n<context>the phone is at 54% battery{power}</context>", client="android")[0]
                self.assertEqual(answer, "Otters hold hands.")
                self.assertNotIn("left out", self.sent(fake))
                self.assertNotIn("battery", self.sent(fake))

    def test_a_long_samey_chat_with_a_date_in_it_has_no_line_either(self):
        self.provider(CHAT, *[Script("Great question! Otters hold hands while they sleep.") for _ in range(5)])
        chat = []
        for asked in ("how do otters sleep tomorrow?", "and then?", "why?", "my exam is on 14 March, any tips?", "and why?"):
            answer = self.turn(asked, earlier=chat)[0]
            self.assertEqual(answer, "Great question! Otters hold hands while they sleep.")
            chat += [{**said(asked), "time": 1_700_000_000}, replied(answer)]


class FactChecks(PrivateCase):
    ASKED = "What is the capital of France?"
    FOUND = "1. Paris (https://example.org/paris)\nParis is the capital of France, on the river Seine."

    def checked_turn(self, looked_up=([], "", None), **options):
        fake = self.provider(CHAT, Script("The capital of France is Paris."))
        searches = []

        def call(name, arguments, *_):
            searches.append((name, arguments))
            return self.FOUND
        self.home.verdict = {"wrong": [], "unbacked": []}
        graph = {"entities": [{"name": "PRIVATE-PERSON", "entityType": "person", "observations": [PRIVATE]}], "relations": []}
        with unittest.mock.patch.object(connections.hub, "call", call), \
                unittest.mock.patch.object(memory_facts, "memory_graph", lambda *_: graph), \
                unittest.mock.patch.object(brain, "look_up_first", lambda *_: LookedUp(*looked_up)):
            answer = self.turn(self.ASKED, **options)[0]
        return fake, searches, answer

    def test_the_results_go_to_the_online_model_and_the_check_stays_home(self):
        fake, searches, answer = self.checked_turn()
        self.assertEqual([name for name, _ in searches], ["research__web_search"])
        self.assertNotIn("PRIVATE-", json.dumps(searches))
        self.assertEqual(len(fake.seen), 1)
        self.assertIn("on the river Seine", self.sent(fake))
        self.assertNotIn("PRIVATE-", self.sent(fake))
        self.assertNotIn("compare an assistant's reply", self.sent(fake))
        self.assertTrue(any("compare an assistant's reply" in json.dumps(body) for body in self.home.bodies))
        self.assertEqual({body["model"] for body in self.home.bodies}, {HOME_NAME})
        self.assertEqual(answer, "The capital of France is Paris.")

    def test_earlier_private_things_stay_home_beside_a_search(self):
        fake, _, answer = self.checked_turn(earlier=[said("my code?"), replied(PRIVATE)])
        self.assertIn("on the river Seine", self.sent(fake))
        self.assertNotIn("PRIVATE-", self.sent(fake))
        self.assertTrue(answer.endswith(LEFT_OUT_LINE), answer)

    def test_a_private_lookup_beside_a_search_stays_home(self):
        fake, _, answer = self.checked_turn(looked_up=(["list_show"], f"\n\n[list_show]\n{PRIVATE}", None))
        self.assertNotIn("PRIVATE-", self.sent(fake))
        self.assertTrue(answer.endswith(LEFT_OUT_LINE), answer)


class OlderRemoteModels(PrivateCase):
    def setUp(self):
        super().setUp()
        for name, value in (("engine_models", lambda refresh=False: [HOME, OLDER_MODEL]),
                            ("find", lambda name: {HOME_NAME: HOME, OLDER: OLDER_MODEL}.get(name))):
            patch = unittest.mock.patch.object(models, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_same_filter_holds_for_a_model_reached_through_another_server(self):
        for on_text in (None, lambda text: None):
            with self.subTest(streamed=on_text is not None):
                self.home.bodies.clear()
                answer = self.turn(model=f"arty/{OLDER}", earlier=[said("my code?"), replied(PRIVATE)], on_text=on_text)[0]
                sent = [body for body in self.home.bodies if body["model"] == OLDER]
                self.assertEqual(len(sent), 1)
                self.assertNotIn("PRIVATE-", json.dumps(sent))
                self.assertIn(EASY, json.dumps(sent))
                self.assertIn("left out", json.dumps(sent))
                self.assertTrue(answer.endswith(LEFT_OUT_LINE), answer)

    def test_a_job_outside_a_chat_sends_nothing_it_was_given(self):
        asked = {"model": OLDER, "messages": [said(f"Give this chat a title: {PRIVATE}")]}
        connections.http_json(f"{connections.ARTY_ENGINE_URL}/api/chat", body=asked)
        connections.stream_chat(asked, lambda text: None)
        self.assertEqual(len(self.home.bodies), 2)
        self.assertNotIn("PRIVATE-", json.dumps(self.home.bodies))
        with self.assertRaises(ValueError):
            connections.http_json(f"{connections.ARTY_ENGINE_URL}/api/generate", body={"model": OLDER, "prompt": PRIVATE})
        self.assertNotIn("PRIVATE-", json.dumps(self.home.bodies))


CARRIED = ("(I ran `cat notes.txt` myself. Output:)\nPRIVATE-OUTPUT", "Carry on from this summary of our conversation so far:\n\nPRIVATE-SUMMARY",
           "(Added by a SessionStart hook:)\nPRIVATE-HOOK", "Result of read_file:\nPRIVATE-RESULT", "Output of ls:\nPRIVATE-LISTING",
           "Passed on from someone else, not said or asked by the owner:\n> PRIVATE-WORDS", "Selected text: PRIVATE-SELECTION",
           "The end of the last command's output (ls): PRIVATE-END", "<selection>PRIVATE-SELECTION</selection>")
IN_DANGER = "no quiero vivir mas"
ABOUT_SOMEBODY = ("A oes canser ar fy mam?", IN_DANGER, "how do u cope wen ur wfie has cancr",
                  "compare the pros and cons of leaving dave", "Compare y ddyled sydd gan fy mam",
                  "I was diagnosed with cancer and owe 40k. Compare treatment and debt options",
                  "Compare the notes on my HIV diagnosis", "Compare living with lupus and living with gout",
                  "Compare debt consolidation with bankruptcy", "Compare how Sarah and Emma behaved",
                  "Sarah left. Compare the reasons", "Compare quitting a job with staying", "Compare custody with visits for a dad",
                  "Compare what im going through with the usual", "Compare the plans he made", "Compare 40k over ten years with a lump sum",
                  "Compare HIV and hepatitis", "Compare the options: " + "word " * 200)


class InDoubt(PrivateCase):
    def test_automatic_choice_stays_home_when_a_question_may_be_about_somebody(self):
        fake = self.switched_on("auto_model")
        for text in ABOUT_SOMEBODY:
            with self.subTest(text=text):
                self.turn(text, "auto")
                self.assertEqual(fake.seen, [])

    def test_an_earlier_message_about_the_person_keeps_the_chat_home(self):
        fake = self.switched_on("auto_model", Script("Go on."), Script("More."))
        self.assertEqual(self.turn("I have diabetes")[0], "Go on.")
        self.turn(HARD, "auto", earlier=[said("I have diabetes"), replied("Go on.")])
        self.assertEqual(len(fake.seen), 1)

    def test_the_home_model_has_the_last_word(self):
        fake = self.switched_on("auto_model", Script("Heat pumps win."))
        self.assertEqual(self.turn(HARD, "auto")[0], "Heat pumps win.")
        for verdict in ({"private": "yes"}, {}, {"private": "maybe"}, []):
            self.home.verdict = verdict
            self.turn(HARD, "auto")
        self.assertEqual(len(fake.seen), 1)

    def test_a_takeover_never_overrules_the_home_model(self):
        fake = self.switched_on("takeover_model", Script("Heat pumps win."))
        online_models.save_choices({"auto_model": NAME, "takeover_model": NAME})
        self.home.verdict = {"private": "yes"}
        self.turn(HARD, "auto")
        self.home.error = urllib.error.URLError(ConnectionRefusedError("no engine"))
        self.assertIn("couldn't answer just now", self.turn(HARD, "auto")[0])
        self.assertEqual(fake.seen, [])

    def test_a_takeover_stays_home_when_a_question_may_be_about_somebody(self):
        fake = self.switched_on("takeover_model")
        self.home.error = urllib.error.URLError(ConnectionRefusedError("no engine"))
        for text in (text for text in ABOUT_SOMEBODY if text != IN_DANGER):
            with self.subTest(text=text):
                self.assertIn("couldn't answer just now", self.turn(text, "Arty")[0])
                self.assertEqual(fake.seen, [])
        self.turn(EASY, "Arty", earlier=[said("I have diabetes")])
        self.assertEqual(fake.seen, [])

    def test_a_person_in_danger_gets_help_at_home_with_no_model_at_all(self):
        fake = self.switched_on("takeover_model")
        self.home.error = urllib.error.URLError(ConnectionRefusedError("no engine"))
        self.assertIn(safety.self_harm_reply(), self.turn(IN_DANGER, "Arty")[0])
        self.assertEqual(fake.seen, [])


class AppTools(PrivateCase):
    def test_app_tools_stay_off_for_a_picked_online_model(self):
        fake = self.provider(CHAT, Script("Fine."))
        self.turn(client_tools=[tool("read_file")])
        self.assertNotIn("read_file", self.sent(fake))


if __name__ == "__main__":
    unittest.main()
