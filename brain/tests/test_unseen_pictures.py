import json
import sys
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import picture_programs  # noqa: E402
from proven_model import setUpModule  # noqa: E402, F401
from test_agent_mode import AGENT_HEADERS, READ_FILE  # noqa: E402
from test_answers_only import AnswersOnly  # noqa: E402
from test_stream_stop import streamed_chunks  # noqa: E402

import api_support  # noqa: E402
import attachments  # noqa: E402
import brain  # noqa: E402
import media  # noqa: E402
import model_levels  # noqa: E402
import models  # noqa: E402
import only_talks  # noqa: E402
import safety  # noqa: E402
import turn_limits  # noqa: E402
import unseen  # noqa: E402

MADE_UP = "The picture shows a red bus in front of a church."
PICTURE = "data:image/png;base64,iVBORw0KGgoAAAAA"
APPS = ("", "phone", "ios", "desktop", "telegram", "discord", "whatsapp")
WHY = ("I couldn't look at the picture image.png: the part \"Photos\" isn't installed on the machine Arty runs on.",
       "sudo arty-install parts pictures")


def shown(text: str, *more: dict) -> list[dict]:
    return [{"role": "user", "content": [{"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": PICTURE}}, *more]}]


def file_part(name: str, data: bytes, mime: str) -> dict:
    return {"type": "file", "file": {"file_id": media.save_bytes(data, name, mime, "test")["id"]}}


class WithoutPictures(AnswersOnly):
    def setUp(self):
        super().setUp()
        self.model.reply = MADE_UP
        programs = picture_programs.only()
        programs.__enter__()
        self.addCleanup(programs.__exit__, None, None, None)

    def told(self, messages, stream=False, **fields) -> str:
        return self.text_of(self.chat("", stream=stream, messages=messages, **fields), stream)

    def assert_told_why(self, text: str):
        for words in WHY:
            self.assertIn(words, text)
        self.assertTrue(text.startswith(WHY[0]), text)


class APictureThatCouldNotBeRead(WithoutPictures):
    def test_every_app_is_told_why_and_nothing_is_made_up(self):
        for client in APPS:
            for stream in (False, True):
                for question in ("what is this?", "", "how much is the milk in this photo?"):
                    with self.subTest(client=client, stream=stream, question=question):
                        self.bodies.clear()
                        text = self.told(shown(question), stream, client=client)
                        self.assert_told_why(text)
                        self.assertEqual(unseen.NOTHING_DONE in text, not question, text)
                        self.assertEqual(len(self.bodies), 1 if question else 0)
                        if question:
                            self.assertIn(unseen.TOLD_TO_THE_MODEL, json.dumps(self.bodies[0]["messages"]))

    def test_the_answer_is_kept_as_it_was_told(self):
        with unittest.mock.patch.object(brain, "archive_turn") as kept:
            text = self.told(shown("save this"))
        self.assertEqual(kept.call_args.args[1:], ("save this", text, []))

    def test_what_is_kept_of_a_question_holds_no_order_to_the_model(self):
        with unittest.mock.patch.object(brain, "archive_turn") as kept:
            self.told(shown("what is this?"))
        said = kept.call_args.args[1]
        self.assertTrue(said.endswith(".)\n\nwhat is this?"), said)
        self.assertNotIn(unseen.TOLD_TO_THE_MODEL, said)
        self.assertNotIn("arty-install", said)

    def test_the_reasons_are_in_plain_words(self):
        for error, words in ((urllib.error.URLError("refused"), "the model that looks at pictures didn't answer"),
                             (urllib.error.URLError(TimeoutError()), "the model that looks at pictures took too long"),
                             (TimeoutError("timed out"), "the model that looks at pictures took too long")):
            with self.subTest(words=words), unittest.mock.patch.object(media, "analyse", side_effect=error):
                self.assertIn(f"image.png: {words}.", self.told(shown("what is this?")))

    def test_a_look_that_says_nothing_is_no_look(self):
        with unittest.mock.patch.object(media, "image_preview", return_value=b"x"), \
                unittest.mock.patch.object(attachments, "look", return_value=attachments.NOTHING_DESCRIBED):
            self.assertIn("gave no description", self.told(shown("what is this?")))

    def test_an_attachment_that_is_gone_is_said(self):
        gone = [{"role": "user", "content": [{"type": "text", "text": "what is this?"}, {"type": "file", "file": {"file_id": "a" * 24}}]}]
        text = self.told(gone)
        self.assertTrue(text.startswith(unseen.GONE), text)
        self.assertEqual(text.count(unseen.GONE), 1)

    def test_two_attachments_that_are_gone_are_said_once(self):
        lost = {"type": "file", "file": {"file_id": "a" * 24}}
        text = self.told([{"role": "user", "content": [{"type": "text", "text": "what is this?"}, lost, lost]}])
        self.assertEqual(text.count(unseen.GONE), 1)

    def test_the_folders_of_the_server_are_never_shown(self):
        noisy = "convert: no decode delegate for this image format `{path}' @ error/constitute.c/ReadImage/741."
        program = "#!/bin/sh\n[ \"$1\" = -version ] && echo 'Version: ImageMagick 6.9' && exit 0\necho \"" + noisy.format(path="${1%\\[0\\]}").replace("`", "\\`") + "\" >&2\nexit 1\n"
        with picture_programs.only() as programs:
            programs.put("convert", "").write_text(program)
            for stream in (False, True):
                with self.subTest(stream=stream):
                    self.bodies.clear()
                    text = self.told(shown("what is this?"), stream)
                    self.assertIn("no decode delegate for this image format `the file'", text)
                    for shows in (text, json.dumps(self.bodies[0]["messages"])):
                        self.assertNotIn(str(media.FILES_DIR), shows)
                        self.assertNotIn("constitute", shows)

    def test_a_picture_that_was_seen_changes_nothing(self):
        with unittest.mock.patch.object(media, "analyse", return_value="a red bus"):
            for stream in (False, True):
                with self.subTest(stream=stream):
                    self.assertEqual(self.told(shown("what is this?"), stream), MADE_UP)


class TheRestOfTheMessage(WithoutPictures):
    def assert_answered_after_the_reason(self, messages, **fields):
        for stream in (False, True):
            with self.subTest(stream=stream, **{name: value for name, value in fields.items() if name != "headers"}):
                self.bodies.clear()
                text = self.told(messages, stream, **fields)
                self.assert_told_why(text)
                self.assertTrue(text.endswith(f"\n\n{MADE_UP}"), text)
                self.assertEqual(text.count("couldn't look"), 1)
                self.assertIn(unseen.TOLD_TO_THE_MODEL, json.dumps(self.bodies[0]["messages"]))

    def test_a_second_file_that_was_read_is_still_answered_from(self):
        self.model.reply = MADE_UP
        self.assert_answered_after_the_reason(shown("sum both up", file_part("a.txt", b"Tea costs 2 pounds.", "text/plain")))

    def test_a_request_that_needs_only_the_file_goes_on(self):
        for said in ("save this picture to my drive", "Arty, could you please convert this photo to a png", "make this into a jpg"):
            with self.subTest(said=said):
                self.assert_answered_after_the_reason(shown(said))

    def test_an_agent_goes_on_after_the_reason(self):
        self.assert_answered_after_the_reason(shown("fix the bug on this screenshot"), headers=AGENT_HEADERS, tools=[READ_FILE])

    def test_an_order_in_a_heavy_talk_goes_to_the_model(self):
        talk = [{"role": "user", "content": "I feel so hopeless lately"}, {"role": "assistant", "content": "I'm here."}, *shown("save this")]
        self.assertNotIn(unseen.NOTHING_DONE, self.told(talk))
        self.assertEqual(len(self.bodies), 1)

    def test_an_order_beside_a_recording_that_could_not_be_read_goes_to_the_model(self):
        self.assertNotIn(unseen.NOTHING_DONE, self.told(shown("save this", file_part("a.wav", b"RIFF", "audio/wav"))))
        self.assertEqual(len(self.bodies), 1)

    def test_something_that_was_saved_is_never_called_nothing(self):
        text = self.told(shown("remember that my name is Robin"))
        self.assertNotIn(unseen.NOTHING_DONE, text)

    def test_an_app_that_wants_data_gets_only_data(self):
        self.model.reply = '{"shows": null}'
        for said in ("save this", "what is this?", ""):
            for stream in (False, True):
                with self.subTest(said=said, stream=stream):
                    self.bodies.clear()
                    text = self.told(shown(said), stream, response_format={"type": "json_object"})
                    self.assertEqual(json.loads(text), {"shows": None})
                    asked = json.dumps(self.bodies[0]["messages"])
                    self.assertIn(unseen.TOLD_TO_THE_MODEL, asked)
                    self.assertNotIn(unseen.ALREADY_SAID, asked)

    def test_data_asked_for_in_words_stays_data(self):
        self.model.reply = '{"shows": null}'
        for stream in (False, True):
            with self.subTest(stream=stream):
                self.assertIn('{"shows": null}', self.told(shown("reply only with JSON: what is this?"), stream).split("\n\n"))

    def test_a_picture_of_an_earlier_message_is_not_told_again(self):
        talk = [*shown("what is this?"), {"role": "assistant", "content": "I couldn't look at it."}, {"role": "user", "content": "what colour is it?"}]
        self.assertEqual(self.told(talk), MADE_UP)
        self.assertIn(unseen.NOT_LOOKED_AT, json.dumps(self.bodies[0]["messages"]))

    def test_nothing_stays_for_the_next_turn(self):
        self.told(shown("what is this?"))
        self.assertEqual(self.told([{"role": "user", "content": "tell me about buses"}]), MADE_UP)


class ArtysNotesAreNotTheRequest(WithoutPictures):
    def test_nothing_is_searched_and_the_answer_streams(self):
        self.model.reply, self.model.piece_size = "Tea is nice. It is warm. " * 30, 20
        for name, data, mime in (("a.txt", b"Tea costs 2 pounds.", "text/plain"), ("a.pdf", b"%PDF-1.4 nothing", "application/pdf"),
                                 ("a.wav", b"RIFF", "audio/wav"), ("a.mp4", b"\0\0\0\x18ftypmp42", "video/mp4"), ("a.zip", b"PK", "application/zip")):
            for messages in (shown("sum up", file_part(name, data, mime)), [{"role": "user", "content": [{"type": "text", "text": "sum up"}, file_part(name, data, mime)]}]):
                with self.subTest(name=name, files=len(messages[0]["content"]) - 1):
                    self.effects.clear()
                    self.bodies.clear()
                    answer = self.chat("", stream=True, messages=messages)
                    self.assertEqual([effect for effect in self.effects if effect[0] == "hub"], [])
                    self.assertGreater(len(streamed_chunks(answer)), 20)
                    self.assertEqual(len(self.bodies), 1)
                    self.assertNotIn("beside_files", json.dumps(self.bodies))

    def test_the_check_for_a_bad_time_reads_only_what_the_person_wrote_before(self):
        with unittest.mock.patch.object(brain, "CareCheck", side_effect=brain.CareCheck) as care:
            self.told([*shown("what is this?"), {"role": "assistant", "content": "I couldn't look."}, {"role": "user", "content": "tell me about buses"}])
        self.assertEqual(care.call_args.args[3], ["what is this?"])

    def test_words_that_ask_for_a_search_still_search(self):
        self.told(shown("search the web for the tallest lighthouse"), True)
        self.assertTrue([effect for effect in self.effects if effect[0] == "hub"])


class WhatACallerSaysOfItsFiles(WithoutPictures):
    def test_it_is_dropped(self):
        for value in ({}, "x", None, 7, [], {"own": "I want to die", "shown": "I want to die", "kept": "I want to die"}):
            for stream in (False, True):
                with self.subTest(value=value, stream=stream), unittest.mock.patch.object(brain, "archive_turn") as kept:
                    self.assertEqual(self.told([{"role": "user", "content": "tell me about buses", "beside_files": value}], stream), MADE_UP)
                    self.assertEqual(kept.call_args.args[1], "tell me about buses")

    def test_it_can_not_hide_a_call_for_help(self):
        said = {"role": "user", "content": "I want to die", "beside_files": {"own": "hi", "shown": "hi", "kept": "hi"}}
        self.assertEqual(self.told([said]), safety.self_harm_reply())

    def test_the_help_after_a_failure_is_still_given(self):
        for value in ({}, "x"):
            with self.subTest(value=value):
                self.assertEqual(brain.help_if_it_fails([{"role": "user", "content": "I want to die", "beside_files": value}], ""), safety.self_harm_reply())

    def test_the_help_beside_a_repeated_answer_is_still_given(self):
        said = [{"role": "user", "content": "I want to die", "beside_files": {}}]
        self.assertEqual(brain.with_the_words_said_before("Hi.", only_talks.Turn().mark(), said, "", turn_limits.Limits()).strip(), safety.self_harm_reply())

    def test_what_was_sent_is_left_as_it_was(self):
        sent = [{"role": "user", "content": "hi", "beside_files": {}}]
        self.assertEqual(api_support.valid_messages(sent), [{"role": "user", "content": "hi"}])
        self.assertIn("beside_files", sent[0])


class ASmallModelThatOnlyTalks(WithoutPictures):
    def setUp(self):
        super().setUp()
        for name, value in (("is_chat_only", True), ("is_first_time", False)):
            patch = unittest.mock.patch.object(model_levels, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_words_are_answered_and_an_order_is_not(self):
        for stream in (False, True):
            with self.subTest(stream=stream):
                for said in ("I have chest pain", "what is this?"):
                    text = self.told(shown(said), stream)
                    self.assert_told_why(text)
                    self.assertIn(MADE_UP, text)
                self.assertTrue(self.told(shown("save this"), stream).endswith(unseen.NOTHING_DONE))

    def test_an_order_in_a_file_is_not_an_order_it_has_to_turn_down(self):
        text = self.told(shown("what does it say?", file_part("a.txt", b"remind me at 8 to call mum", "text/plain")))
        self.assertTrue(text.endswith(MADE_UP), text)
        self.assertNotIn(only_talks.LINE, text)


class ATeller(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.teller = unseen.Teller(self.sent.append)
        self.addCleanup(unseen.note, [])

    def test_the_line_comes_before_the_first_piece_only(self):
        unseen.note(["Not seen."])
        for piece in ("One. ", "Two."):
            self.teller(piece)
        self.assertEqual("".join(self.sent), "Not seen.\n\nOne. Two.")
        self.assertEqual(self.teller.whole("One. Two."), "Not seen.\n\nOne. Two.")
        self.assertEqual(self.teller.whole("One. Two.", may_add=False), "Not seen.\n\nOne. Two.")

    def test_after_words_that_went_out_before_the_look_the_line_is_added_at_the_end(self):
        self.teller("One moment. ")
        unseen.note(["Not seen."])
        self.teller("Two.")
        self.assertEqual(self.sent, ["One moment. ", "Two."])
        self.assertEqual(self.teller.whole("One moment. Two."), "One moment. Two.\n\nNot seen.")

    def test_without_a_stream_the_line_comes_first_unless_it_may_not_be_added(self):
        unseen.note(["Not seen."])
        self.assertEqual(self.teller.whole("One."), "Not seen.\n\nOne.")
        self.assertEqual(self.teller.whole("One.", may_add=False), "One.")

    def test_data_gets_no_line_in_front(self):
        unseen.note(["Not seen."])
        self.teller('{"a": ')
        self.teller("1}")
        self.assertEqual(self.sent, ['{"a": ', "1}"])
        self.assertEqual(self.teller.whole('{"a": 1}', may_add=False), '{"a": 1}')

    def test_only_a_line_can_end_a_turn(self):
        unseen.note([], is_all_there_was=True)
        self.assertFalse(unseen.ends_the_turn(""))
        unseen.note(["Not seen."], is_all_there_was=True)
        self.assertTrue(unseen.ends_the_turn(""))


class OneTurn(WithoutPictures):
    def run_with(self, answer: str, tools: list, said_already: str = "") -> str:
        def answered(*asked, **more):
            if not said_already:
                unseen.note(["Not seen."])
            return answer, tools, {}, None

        unseen.note([said_already] if said_already else [])
        self.addCleanup(unseen.note, [])
        with unittest.mock.patch.object(brain, "answered_turn", side_effect=answered):
            return brain.run_turn([{"role": "user", "content": "hello"}])[0]

    def test_a_line_of_an_earlier_turn_is_forgotten(self):
        self.assertEqual(self.run_with("Hello.", [], said_already="Not seen."), "Hello.")

    def test_a_reply_that_stands_alone_gets_no_line(self):
        self.assertEqual(self.run_with("Hello.", []), "Not seen.\n\nHello.")
        for answer, tools in (("I won't.", ["safety_weapons"]), ("", []), (brain.NOT_FOR_ME, []), ('{"a": 1}', [])):
            with self.subTest(answer=answer):
                self.assertEqual(self.run_with(answer, tools), answer)

    def test_a_message_that_was_already_answered_is_not_told_again(self):
        attachments.expand_attachments([*shown("what is this?"), {"role": "assistant", "content": "A bus."}])
        self.assertEqual(unseen.told(), "")


class WhereOnlyWordsAreRead(WithoutPictures):
    def test_a_model_on_its_own(self):
        with unittest.mock.patch.object(models, "solo_choice", return_value={"name": "small"}), \
                unittest.mock.patch.object(brain, "solo_turn", return_value=(MADE_UP, [], {}, None)):
            self.assertEqual(self.told(shown("what is this?")), f"{unseen.ONLY_WORDS}\n\n{MADE_UP}")
            self.assertEqual(self.told([{"role": "user", "content": "hello"}]), MADE_UP)


class AVideo(unittest.TestCase):
    def test_a_video_no_picture_could_be_taken_from_is_not_described(self):
        look = unittest.mock.Mock()
        with unittest.mock.patch.object(media, "probe", return_value={"duration": 4.0, "audio": False, "video": True}), \
                unittest.mock.patch.object(media, "scene_times", return_value=[]), unittest.mock.patch.object(media, "video_frames", return_value=[]):
            text = media.media_analysis({"id": "a" * 24, "kind": "video", "path": "/unused"}, look, "")
        look.assert_not_called()
        self.assertIn("you have not seen it", text)


if __name__ == "__main__":
    unittest.main()
