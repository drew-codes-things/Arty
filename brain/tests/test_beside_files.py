import os
import subprocess
import sys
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

import picture_programs  # noqa: E402

import agent_loop  # noqa: E402
import attachments  # noqa: E402
import beside_files  # noqa: E402
import crisis  # noqa: E402
import media  # noqa: E402
import pdf_reader  # noqa: E402
import program_errors  # noqa: E402
import reply_rules  # noqa: E402
import turn_limits  # noqa: E402
import unseen  # noqa: E402

ASKED = "sum up"
GONE = {"type": "file", "file": {"file_id": "a" * 24}}
BROKEN = {"type": "image_url", "image_url": {"url": "data:image/png;base64,x"}}
RULES = (reply_rules.ACTION_REQUEST, reply_rules.DO_REQUEST, reply_rules.REMIND_REQUEST, agent_loop.SEARCH_REQUEST, agent_loop.SCHEDULE_REQUEST)


def part(name: str, data: bytes = b"", mime: str = "") -> dict:
    return {"type": "file", "file": {"file_id": media.save_bytes(data or name.encode(), name, mime, "test")["id"]}}


def expanded(*parts: dict, asked: str = ASKED, more: tuple = ()) -> dict:
    return attachments.expand_attachments([{"role": "user", "content": [{"type": "text", "text": asked}, *parts]}, *more])[0][0]


class ArtysNotes(unittest.TestCase):
    def setUp(self):
        programs = picture_programs.only()
        programs.__enter__()
        self.addCleanup(programs.__exit__, None, None, None)
        self.addCleanup(unseen.note, [])

    def seen_with(self, *parts: dict, probed: dict | None = None, frames: list | None = None, spoken: str = "", **more) -> dict:
        with unittest.mock.patch.object(media, "image_preview", return_value=b"x"), unittest.mock.patch.object(attachments, "look", return_value="a red bus"), \
                unittest.mock.patch.object(media, "probe", return_value=probed), unittest.mock.patch.object(media, "scene_times", return_value=[]), \
                unittest.mock.patch.object(media, "video_frames", return_value=frames or []), \
                unittest.mock.patch.object(media, "transcript_of", side_effect=lambda meta: media._update(meta["id"], transcript=spoken) or spoken):
            return expanded(*parts, **more)

    def every_message(self):
        sound, film = {"duration": 4.0, "audio": True, "video": False}, {"duration": 4.0, "audio": False, "video": True}
        yield "a picture that can't be read", expanded(part("search.png")), ASKED
        yield "a video that can't be read", expanded(part("remind me.mp4")), ASKED
        yield "a recording that can't be read", expanded(part("look it up.wav")), ASKED
        yield "a document that can't be read", expanded(part("schedule.pdf")), ASKED
        yield "a file that is gone", expanded(GONE), ASKED
        yield "a file that is broken", expanded(BROKEN), ASKED
        yield "a file of an unknown kind", expanded(part("research.zip")), ASKED
        yield "a picture nobody looked at yet", expanded(part("search.png"), more=({"role": "user", "content": "and now?"},)), ASKED
        yield "a picture that was seen", self.seen_with(part("search.png", b"seen")), f"{ASKED}\n\na red bus"
        yield "a video without pictures", self.seen_with(part("search.mp4", b"dark"), probed=film), f"{ASKED}\n\nLength 4s.\n\nIt has no sound."
        yield "a recording without speech", self.seen_with(part("search.wav", b"hum"), probed=sound), \
            f"{ASKED}\n\nLength 4s.\nNo speech in the audio (music or other sound only)."
        yield "a recording", self.seen_with(part("search.wav", b"talk"), probed=sound, spoken="Tea is nice."), f"Tea is nice.\n{ASKED}"
        yield "a text", expanded(part("search.txt", b"Tea costs 2 pounds.", "text/plain")), f"{ASKED}\n\nContents:\nTea costs 2 pounds."

    def test_no_note_counts_as_words_of_the_person(self):
        for name, message, shown in self.every_message():
            with self.subTest(name):
                own = f"Tea is nice.\n{ASKED}" if name == "a recording" else ASKED
                self.assertIn("file" if "gone" not in name and "broken" not in name else "attachment", message["content"])
                self.assertEqual(beside_files.own_words(message), own)
                self.assertEqual(beside_files.said_or_shown(message).split(), shown.split())
                self.assertFalse([rule.pattern[:40] for rule in RULES if rule.search(beside_files.request_in(message))])
                self.assertEqual(agent_loop.newest_request([message]), own)
                self.assertEqual(crisis.newest_words([message]), beside_files.said_or_shown(message))
                self.assertFalse(crisis.is_a_heavy_talk([message]))

    def test_nothing_the_model_is_told_about_a_file_is_kept_as_said(self):
        for name, message, _ in self.every_message():
            with self.subTest(name):
                for note in (unseen.TOLD_TO_THE_MODEL, unseen.ALREADY_SAID, unseen.NOT_LOOKED_AT, "arty-install"):
                    self.assertNotIn(note, beside_files.to_keep(message))
                self.assertTrue(beside_files.to_keep(message).endswith(ASKED))

    def test_a_heavy_name_of_a_file_is_not_a_heavy_message_and_heavy_words_are(self):
        self.assertFalse(crisis.is_a_heavy_talk([expanded(part("I want to die.png"))]))
        self.assertTrue(crisis.is_a_heavy_talk([expanded(part("a.png"), asked="I want to die")]))
        self.assertTrue(crisis.is_a_heavy_talk([expanded(part("a.txt", b"I want to die", "text/plain"))]))

    def test_the_words_apart_never_reach_a_model(self):
        message = attachments.to_engine_messages([expanded(part("a.png"))])[0]
        self.assertIn(reply_rules.BESIDE_FILES, message)
        self.assertNotIn(reply_rules.BESIDE_FILES, reply_rules.without_the_mark(message))

    def test_a_message_without_files_is_read_as_before(self):
        plain = {"role": "user", "content": "hello <context>x</context>"}
        self.assertEqual([read(plain) for read in (beside_files.own_words, beside_files.said_or_shown, beside_files.to_keep)], [plain["content"]] * 3)
        self.assertEqual(beside_files.request_in(plain), "hello")

    def test_an_app_that_wants_data_is_not_said_to_have_been_told(self):
        with turn_limits.for_turn(turn_limits.Limits(wants_data=True)):
            self.assertNotIn(unseen.ALREADY_SAID, expanded(part("a.png"))["content"])
        self.assertIn(unseen.ALREADY_SAID, expanded(part("a.png"))["content"])


class ErrorsOfPrograms(unittest.TestCase):
    def test_no_folder_is_shown(self):
        for told, command, shown in (
                ("convert: unable to open image `/srv/ai/my files/ab/data': gone @ error/blob.c/OpenBlob/2924.", ["convert", "/srv/ai/my files/ab/data[0]"],
                 "convert: unable to open image `the file': gone"),
                ("one\nmagick: /etc/ImageMagick-7/policy.xml says no", ["magick"], "magick: the file says no"),
                (r"magick: C:\Users\x\data is damaged", ["magick"], "magick: the file is damaged"),
                ("width/height is wrong, 3/4", ["magick"], "width/height is wrong, 3/4"),
                ("magick: /home/Robin Smith/My Files/data: gone", ["magick"], "magick: the file: gone"),
                ("magick: /home/Robin Smith/My Files/last trip.png: gone", ["magick"], "magick: the file: gone"),
                ("magick: '/home/Robin Smith/last trip' is gone", ["magick"], "magick: 'the file' is gone"),
                ("magick: /home/Robin's Files/a b/data is gone", ["magick"], "magick: the file is gone"),
                (r"magick: C:\Users\Robin Smith\My Files\data is gone", ["magick"], "magick: the file is gone"),
                (r"magick: \\server\Robin Smith\data is gone", ["magick"], "magick: the file is gone"),
                ("magick: ~/Robin Smith/data is gone", ["magick"], "magick: the file is gone"),
                ("", ["magick"], "unknown error")):
            with self.subTest(told=told):
                self.assertEqual(program_errors.last_line(told, command, 300), shown)

    def test_the_reason_stays_readable(self):
        for told, shown in (
                ("/srv/a/b is not a PNG/JPEG file", "the file is not a PNG/JPEG file"),
                ("jpegoptim: /srv/My Files/b.jpg  [ERROR] not a jpeg/jfif", "jpegoptim: the file  [ERROR] not a jpeg/jfif"),
                ("identify: no decode delegate for this image format `/srv/My Files/b' @ error/constitute.c/ReadImage/741.",
                 "identify: no decode delegate for this image format `the file'"),
                ("convert: Not a JPEG file: starts with 0x89 0x50 `/srv/a/b' @ error/jpeg.c/JPEGErrorHandler/346.", "convert: Not a JPEG file: starts with 0x89 0x50 `the file'"),
                ("/srv/My Files/b.mp4: Invalid data found when processing input", "the file: Invalid data found when processing input"),
                ("Output file /srv/My Files/out.mp4 does not contain any audio/video stream", "Output file the file does not contain any audio/video stream"),
                ("File '/srv/My Files/out.mp4' already exists. Exiting.", "File 'the file' already exists. Exiting."),
                ("Unable to choose an output format for '/srv/a/out'; use a standard extension", "Unable to choose an output format for 'the file'; use a standard extension"),
                ("fatal: '/srv/My Files/repo' does not appear to be a git repository", "fatal: 'the file' does not appear to be a git repository"),
                ("fatal: /srv/a/b: '/srv/a/b' is outside repository at '/srv/a'", "fatal: the file: 'the file' is outside repository at 'the file'"),
                ("error: /srv/My Files/b cannot be read: fix the owner/group", "error: the file cannot be read: fix the owner/group"),
                ("I/O Error: Couldn't open file '/srv/My Files/b.pdf': No such file or directory.", "I/O Error: Couldn't open file 'the file': No such file or directory."),
                ("qpdf: /srv/My Files/b.pdf: not a PDF file", "qpdf: the file: not a PDF file"),
                ("/srv/a/b.pdf has no xref/trailer", "the file has no xref/trailer"),
                ("Binary files /srv/a/b and /srv/c/d differ", "Binary files the file and the file differ"),
                ("/srv/a/b reads 'bad'", "the file reads 'bad'"),
                ("magick: /srv/this is mine/My Files/b: gone", "magick: the file: gone")):
            with self.subTest(told=told):
                self.assertEqual(program_errors.last_line(told, ["magick"], 300), shown)

    def test_a_long_line_without_an_end_is_read_quickly(self):
        for piece in ("/a b", "/ ", "/a'b ", "a/", "C:\\", "/a is ", "/a/b" + " " * 40):
            with self.subTest(piece=piece):
                started = time.monotonic()
                program_errors.last_line(piece * 5000, ["magick"], 300)
                self.assertLess(time.monotonic() - started, 5)
        started = time.monotonic()
        program_errors.last_line("/a/b" + " " * 20000 + "x", ["magick"], 300)
        self.assertLess(time.monotonic() - started, 5)

    def test_a_sound_that_fails_names_no_folder(self):
        for told, shown in ((b"[in#0] Error\n/srv/My Files/ab/data: Invalid data found", "the file: Invalid data found"),
                            (b"x" * 280 + b" /srv/Robin Smith/other/a b/data: gone", "x" * 280 + " the file: gone")):
            failed = subprocess.CompletedProcess(["ffmpeg"], 1, b"", told)
            with self.subTest(told=told), unittest.mock.patch.dict(sys.modules, numpy=unittest.mock.MagicMock()):
                sys.modules.pop("sound_features", None)
                import sound_features
                with unittest.mock.patch.object(sound_features.subprocess, "run", return_value=failed), self.assertRaises(RuntimeError) as raised:
                    sound_features.decode("/srv/My Files/ab/data", 0.0)
                self.assertEqual(str(raised.exception), shown)
                del sys.modules["sound_features"]

    def test_a_document_that_fails_names_no_folder(self):
        failed = subprocess.CompletedProcess(["pdftotext", "/srv/ai/a/data"], 1, b"", b"Error: Couldn't open file '/srv/ai/a/data'")
        self.assertEqual(str(pdf_reader.failure(failed, "Reading the PDF")), "Reading the PDF failed: Error: Couldn't open file 'the file'")


if __name__ == "__main__":
    unittest.main()
