import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import picture_programs  # noqa: E402
from picture_programs import COUSIN, DISKS, MADE, SEVEN, SIX  # noqa: E402

import image_text  # noqa: E402
import media  # noqa: E402
import missing_parts  # noqa: E402
import pdf_reader  # noqa: E402
import picture_command  # noqa: E402
import setup_parts  # noqa: E402
import setup_state  # noqa: E402
import sharing  # noqa: E402

PHOTOS = setup_parts.named("pictures")
ONE_PIXEL = b"\x89PNG\r\n\x1a\n" + bytes(64)
HOSTILE_NAMES = ("-write x.png", "msl:evil.msl", "@list.txt", "|touch hacked", "a.png|b.png", "ephemeral:data.png")
REAL = picture_command.find()


def stored(name: str, content: bytes = ONE_PIXEL) -> dict:
    return media.save_bytes(content, name, "image/png", "test")


class WhichProgram(unittest.TestCase):
    def test_the_newer_name_is_used_when_it_is_there(self):
        with picture_programs.only(magick=SEVEN, convert=SIX) as programs:
            self.assertEqual(picture_command.find(), str(programs.folder / "magick"))
            self.assertEqual(programs.calls("convert"), [])

    def test_version_6_is_found_under_its_only_name(self):
        with picture_programs.only(convert=SIX) as programs:
            self.assertEqual(picture_command.words("a", "b"), [str(programs.folder / "convert"), "a", "b"])

    def test_without_either_there_is_none(self):
        with picture_programs.only():
            self.assertIsNone(picture_command.find())

    def test_another_program_called_convert_is_never_used(self):
        for version in (DISKS, COUSIN, "", "about ImageMagick 6\nVersion: ImageMagick 6"):
            with self.subTest(version=version), picture_programs.only(convert=version):
                self.assertIsNone(picture_command.find())

    def test_a_convert_that_fails_or_hangs_is_none(self):
        with picture_programs.only() as programs:
            programs.put("convert", SIX, ends=1)
            self.assertIsNone(picture_command.find())
            stuck = programs.put("convert", SIX)
            stuck.write_text("#!/bin/sh\nwhile :; do :; done\n")
            with unittest.mock.patch.object(picture_command, "SECONDS_TO_ANSWER", 0.2):
                self.assertIsNone(picture_command.find())

    def test_on_windows_convert_is_never_started(self):
        with picture_programs.only(convert=SIX) as programs, unittest.mock.patch.object(picture_command, "sys", unittest.mock.Mock(platform="win32")):
            self.assertIsNone(picture_command.find())
            self.assertEqual(programs.calls("convert"), [])

    def test_it_is_asked_for_its_version_once(self):
        with picture_programs.only(convert=SIX) as programs:
            for _ in range(3):
                picture_command.find()
            self.assertEqual(programs.calls("convert"), [["-version"]])

    def test_a_package_that_comes_while_arty_runs_is_noticed(self):
        with picture_programs.only(convert=COUSIN) as programs:
            self.assertIsNone(picture_command.find())
            (programs.folder / "convert").rename(programs.folder / "earlier")
            programs.put("convert", SIX)
            self.assertIsNotNone(picture_command.find())


class TheSetupPage(unittest.TestCase):
    def test_the_part_photos_is_here_with_either_program_and_only_then(self):
        for versions, missing in (({"magick": SEVEN}, []), ({"convert": SIX}, []), ({}, ["magick"]), ({"convert": DISKS}, ["magick"])):
            with self.subTest(versions=versions), picture_programs.only(**versions):
                self.assertEqual(setup_parts.missing_programs(PHOTOS), missing)

    def test_the_installer_looks_only_where_the_service_looks(self):
        sys.path.append(str(Path(__file__).resolve().parents[2] / "install"))
        self.addCleanup(sys.path.pop)
        import arty_install
        with picture_programs.only(convert=SIX) as programs:
            with unittest.mock.patch.object(arty_install, "SERVICE_PATH", "/nonexistent"):
                self.assertEqual(arty_install.missing_programs(PHOTOS), ["magick"])
            self.assertEqual(programs.calls("convert"), [])
            with unittest.mock.patch.object(arty_install, "SERVICE_PATH", str(programs.folder)):
                self.assertEqual(arty_install.missing_programs(PHOTOS), [])


class EveryCaller(unittest.TestCase):
    BOTH = (("magick", SEVEN), ("convert", SIX))

    def last_call(self, programs, name: str) -> list[str]:
        return programs.calls(name)[-1]

    def test_a_preview(self):
        for name, version in self.BOTH:
            with self.subTest(name), picture_programs.only(**{name: version}) as programs:
                meta = stored("a.png")
                self.assertEqual(media.image_preview(meta["path"], 640), MADE)
                self.assertEqual(self.last_call(programs, name)[:-1], [f"{meta['path']}[0]", "-auto-orient", "-resize", "640x640>", "-quality", "85"])

    def test_text_in_a_picture(self):
        for name, version in self.BOTH:
            with self.subTest(name), picture_programs.only(**{name: version}) as programs:
                programs.put("tesseract", "").write_text("#!/bin/sh\necho read\n")
                meta = stored("a.png")
                self.assertEqual(image_text.read_with_tesseract(meta["path"]), "read")
                self.assertEqual(self.last_call(programs, name)[:-1], [f"{meta['path']}[0]", "-auto-orient", "-resize", "1600x1600>"])

    def test_a_picture_that_is_a_script_is_never_read_for_its_text(self):
        for name, version in self.BOTH:
            with self.subTest(name), picture_programs.only(**{name: version}) as programs:
                programs.put("tesseract", "")
                script = media.save_bytes(b'<?xml version="1.0"?><image><read filename="x"/></image>', "a.png", "image/png", "test")
                with self.assertRaises(media.MediaError):
                    image_text.read_with_tesseract(script["path"])
                self.assertEqual(programs.calls(name), [])

    def test_a_conversion(self):
        for name, version in self.BOTH:
            with self.subTest(name), picture_programs.only(**{name: version}) as programs:
                meta = stored("a.png")
                self.assertEqual(media.convert(meta["id"], "jpg", width=20, quality=70)["name"], "a.jpg")
                self.assertEqual(self.last_call(programs, name)[:-1], [f"{meta['path']}[0]", "-auto-orient", "-resize", "20x", "-quality", "70"])

    def test_a_picture_from_the_web(self):
        for name, version in self.BOTH:
            with self.subTest(name), picture_programs.only(**{name: version}) as programs:
                big = ONE_PIXEL + bytes(sharing.MAX_PICTURE_BYTES)
                self.assertEqual(sharing.phone_sized(big, "image/png", "big.png"), (MADE, "image/jpeg", "big.jpg"))
                self.assertEqual(self.last_call(programs, name)[1:-1], ["-auto-orient", "-resize", f"{sharing.PICTURE_EDGE}x{sharing.PICTURE_EDGE}>", "-quality", "85"])

    def test_a_scanned_page_is_shrunk_under_the_same_limits(self):
        for name, version in self.BOTH:
            with self.subTest(name), picture_programs.only(**{name: version, "pdftoppm": ""}) as programs, \
                    unittest.mock.patch.object(pdf_reader, "limited", side_effect=lambda command: command) as limited:
                (programs.folder / "pdftoppm").write_text('#!/bin/sh\nfor last; do :; done\nprintf page > "$last.jpg"\n')
                with pdf_reader.rendered_page("/unused.pdf", 1) as page:
                    self.assertEqual(Path(page).read_bytes(), MADE)
                self.assertEqual(limited.call_args.args[0], [str(programs.folder / name), page, "-resize", "1024x1024>", page])

    def test_a_hostile_name_never_reaches_either_program(self):
        for name, version in self.BOTH:
            for hostile in HOSTILE_NAMES:
                with self.subTest(program=name, hostile=hostile), picture_programs.only(**{name: version}) as programs:
                    meta = stored(hostile)
                    media.image_preview(meta["path"])
                    media.convert(meta["id"], "png")
                    for source, *options, target in [call for call in programs.calls(name) if call != ["-version"]]:
                        self.assertEqual(source, f"{media.FILES_DIR / meta['id'] / 'data'}[0]")
                        self.assertTrue(source.startswith("/") and target.startswith("/"))
                        self.assertLessEqual({word for word in options if word.startswith("-")}, {"-auto-orient", "-resize", "-quality"})
                        self.assertIn(Path(target).name, ("preview.jpg", "out.png"))

    def test_a_format_that_names_a_way_in_is_refused_with_either_program(self):
        for name, version in self.BOTH:
            for hostile in ("msl", "msl:x", "-write", "|sh", "@x", "../x.png"):
                with self.subTest(program=name, hostile=hostile), picture_programs.only(**{name: version}) as programs:
                    with self.assertRaises(media.MediaError):
                        media.convert(stored("a.png")["id"], hostile)
                    self.assertEqual(programs.calls(name), [])


@unittest.skipUnless(REAL, "no ImageMagick here")
class TheRealProgram(unittest.TestCase):
    def names(self) -> list[str]:
        older = shutil.which(picture_command.OLDER)
        return [REAL, *([older] if older and picture_command.is_imagemagick(older) else [])]

    def size_and_format(self, path) -> str:
        return subprocess.run([REAL, str(path), "-format", "%m %wx%h %n\n", "info:"], capture_output=True, text=True, check=True).stdout.splitlines()[0]

    def test_every_option_means_the_same_under_each_name(self):
        for program in self.names():
            with self.subTest(program), tempfile.TemporaryDirectory() as scratch, \
                    unittest.mock.patch.object(picture_command, "find", return_value=program):
                sideways, moving = Path(scratch) / "sideways.miff", Path(scratch) / "moving.gif"
                subprocess.run([program, "-size", "400x200", "xc:red", "-orient", "RightTop", str(sideways)], check=True)
                subprocess.run([program, "-size", "40x20", "xc:red", "xc:blue", str(moving)], check=True)
                shown, small, first = (Path(scratch) / name for name in ("shown.jpg", "small.jpg", "first.jpg"))
                shown.write_bytes(media.image_preview(str(sideways), 100))
                small.write_bytes(media.image_preview(str(sideways), 1000))
                first.write_bytes(media.image_preview(str(moving)))
                self.assertEqual([self.size_and_format(path) for path in (shown, small, first)], ["JPEG 50x100 1", "JPEG 200x400 1", "JPEG 40x20 1"])
                meta = media.save_bytes(moving.read_bytes(), "moving.gif", "image/gif", "test")
                self.assertTrue(self.size_and_format(media.convert(meta["id"], "gif", width=20)["path"]).startswith("GIF 20x10 2"))


class WhatIsMissing(unittest.TestCase):
    def reason(self) -> str:
        with picture_programs.only(), self.assertRaises(media.MediaError) as caught:
            media.image_preview(stored("a.png")["path"])
        return str(caught.exception)

    def test_the_part_and_the_command_that_adds_it_are_named(self):
        reason = self.reason()
        for words in ('the part "Photos" isn\'t installed on the machine Arty runs on', "sudo arty-install parts pictures", "imagemagick"):
            self.assertIn(words, reason)

    def test_the_command_of_this_install_is_named(self):
        with unittest.mock.patch.dict(os.environ, {setup_state.COMMAND_SETTING: "sudo /Library/Arty/arty-install"}):
            self.assertIn("sudo /Library/Arty/arty-install parts pictures", self.reason())

    def test_in_a_container_the_line_for_docker_is_named(self):
        with unittest.mock.patch.dict(os.environ, {setup_state.CONTAINER_SETTING: "1"}):
            self.assertIn("ARTY_PARTS=pictures", self.reason())
            self.assertNotIn("arty-install", self.reason())

    def test_on_windows_no_command_that_is_not_there_is_named(self):
        with unittest.mock.patch.object(missing_parts, "sys", unittest.mock.Mock(platform="win32")):
            self.assertIn("install imagemagick there", self.reason())
            self.assertNotIn("arty-install", self.reason())

    def test_a_program_of_another_part_and_one_of_no_part(self):
        self.assertIn('the part "Sound and video"', missing_parts.in_words("ffprobe"))
        self.assertIn('the part "Documents"', missing_parts.in_words("gs"))
        self.assertIn("whisper isn't installed", missing_parts.in_words("whisper"))

    def test_the_package_that_brings_the_program_is_named_as_this_system_calls_it(self):
        for platform, installer, packages in (("linux", None, {"gs": "ghostscript", "tesseract": "tesseract-ocr", "pdftoppm": "poppler-utils", "magick": "imagemagick", "ffprobe": "ffmpeg"}),
                                              ("linux", "dnf", {"gs": "ghostscript", "tesseract": "tesseract", "pdfinfo": "poppler-utils", "magick": "ImageMagick", "ffmpeg": "ffmpeg-free"}),
                                              ("darwin", None, {"pdftotext": "poppler", "gs": "ghostscript"})):
            for program, package in packages.items():
                with self.subTest(platform=platform, program=program), picture_programs.only(**({installer: ""} if installer else {})), \
                        unittest.mock.patch.object(missing_parts, "sys", unittest.mock.Mock(platform=platform)):
                    self.assertIn(f"install the package {package},", missing_parts.in_words(program))


if __name__ == "__main__":
    unittest.main()
