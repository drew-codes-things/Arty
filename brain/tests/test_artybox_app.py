import errno
import hashlib
import http.client
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-artybox-app-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import api_keys  # noqa: E402
import artybox_addons  # noqa: E402
import artybox_app  # noqa: E402
import brain  # noqa: E402

API_KEY = brain.BRAIN_KEY
AVATAR_BYTES = b"glTF" + bytes(range(256)) * 8
AUTH = {"Authorization": f"Bearer {API_KEY}"}
CHARACTER = "/v1/artybox/character"
CHARACTERS = "/v1/artybox/characters"
CLIP_BYTES = b"glTF starter wave"
DEFAULT_BYTES = b"glTF bundled default character"
DISTINCT_KEY = "artybox-distinct-key-7f3c9e1a5b"
CHUNK_PLUS_SOME = (1 << 20) + 4096
HUNDRED_MB = 100 * 1024 * 1024
MOST_SECONDS_HELD, MOST_SECONDS_FOR_THE_OTHERS = 10, 2
WARDROBE_MANIFEST = {
    "format": "artybox-addons",
    "version": 2,
    "avatars": [{"id": "first", "name": "First", "file": "First-Look.vrm", "defaultOutfit": "casual"}],
    "outfits": [{"id": "casual", "name": "Casual", "avatar": "first", "hideMeshes": ["goth.Body"]}],
}


def make_site_folder() -> Path:
    root = Path(tempfile.mkdtemp(prefix="arty-artybox-site-"))
    (root / "index.html").write_text("<!doctype html><title>ArtyBox</title>")
    (root / "assets").mkdir()
    (root / "assets" / "index-abc.js").write_text("export const ready = true;")
    (root / "assets" / "index-abc.css").write_text("body{margin:0}")
    (root / "portrait.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (root / "secret.vrm").write_bytes(b"not served as a site file")
    (root / "animations").mkdir()
    (root / "animations" / "wave.vrma").write_bytes(CLIP_BYTES)
    (root / "animations" / "linked.vrma").symlink_to(root / "secret.vrm")
    (root / "animations" / "owner.vrm").write_bytes(b"a character in the wrong folder")
    (root / "loose.vrma").write_bytes(b"a motion in the wrong folder")
    (root.parent / "outside.html").write_text("outside")
    return root


def make_avatar_folder() -> tuple[Path, Path, Path]:
    folder = Path(tempfile.mkdtemp(prefix="arty-artybox-avatar-"))
    avatar = folder / "owner.vrm"
    avatar.write_bytes(AVATAR_BYTES)
    other = folder / "other.vrm"
    other.write_bytes(b"another character")
    (folder / "notes.txt").write_text("not a character")
    return folder, avatar, other


def make_characters_folder() -> Path:
    folder = Path(tempfile.mkdtemp(prefix="arty-artybox-characters-"))
    (folder / "First-Look.vrm").write_bytes(b"glTF first character")
    (folder / "second_look.VRM").write_bytes(b"glTF second character")
    (folder / ".hidden.vrm").write_bytes(b"glTF hidden character")
    (folder / "notes.txt").write_text("not a character")
    (folder / "empty.vrm").write_bytes(b"")
    (folder / "folder.vrm").mkdir()
    outside = Path(tempfile.mkdtemp(prefix="arty-artybox-outside-")) / "outside.vrm"
    outside.write_bytes(b"glTF outside character")
    (folder / "linked.vrm").symlink_to(outside)
    return folder


def id_for(file_name: str) -> str:
    return hashlib.sha256(file_name.encode()).hexdigest()[:artybox_app.CHARACTER_ID_LENGTH]


class FindingSiteFiles(unittest.TestCase):
    def setUp(self):
        self.root = make_site_folder()

    def test_the_bare_prefix_is_the_index_page(self):
        self.assertEqual(artybox_app.find(["artybox"], self.root), (self.root / "index.html").resolve())

    def test_built_assets_are_found(self):
        self.assertEqual(artybox_app.find(["artybox", "assets", "index-abc.js"], self.root), (self.root / "assets" / "index-abc.js").resolve())
        self.assertEqual(artybox_app.find(["artybox", "portrait.svg"], self.root), (self.root / "portrait.svg").resolve())

    def test_only_a_starter_animation_in_its_own_folder_is_found(self):
        found = artybox_app.find(["artybox", "animations", "wave.vrma"], self.root)
        self.assertEqual((found.read_bytes(), artybox_app.content_type(found)), (CLIP_BYTES, artybox_app.AVATAR_CONTENT_TYPE))
        for segments in (["animations", "linked.vrma"], ["animations", "owner.vrm"], ["loose.vrma"], ["animations", "gone.vrma"],
                         ["animations", "..", "loose.vrma"], ["animations", "../loose.vrma"], ["animations", "wave.vrma", "x"]):
            self.assertIsNone(artybox_app.find(["artybox", *segments], self.root), segments)

    def test_nothing_outside_the_folder_and_no_character_file_is_served(self):
        for segments in (["artybox", "..", "outside.html"], ["artybox", "secret.vrm"], ["artybox", "missing.js"], ["artybox", "assets"]):
            with self.subTest(segments=segments):
                self.assertIsNone(artybox_app.find(segments, self.root))


class ChoosingTheCharacter(unittest.TestCase):
    def setUp(self):
        self.folder, self.avatar, self.other = make_avatar_folder()

    def configured(self, value):
        patch = unittest.mock.patch.dict(os.environ, {artybox_app.AVATAR_ENV: value})
        patch.start()
        self.addCleanup(patch.stop)

    def site_with_default(self) -> Path:
        site = make_site_folder()
        (site / "avatars").mkdir()
        (site / "avatars" / "default.vrm").write_bytes(DEFAULT_BYTES)
        patch = unittest.mock.patch.object(artybox_app, "ROOT", site)
        patch.start()
        self.addCleanup(patch.stop)
        return site

    def test_nothing_is_set_up_without_a_setting_or_a_bundled_default(self):
        patch = unittest.mock.patch.object(artybox_app, "ROOT", make_site_folder())
        patch.start()
        self.addCleanup(patch.stop)
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(artybox_app.AVATAR_ENV, None)
            self.assertIsNone(artybox_app.avatar_file())

    def test_the_bundled_default_is_used_when_nothing_is_set(self):
        site = self.site_with_default()
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(artybox_app.AVATAR_ENV, None)
            self.assertEqual(artybox_app.avatar_file(), site / "avatars" / "default.vrm")

    def test_a_set_but_broken_file_never_falls_back_to_the_default(self):
        self.site_with_default()
        self.configured(str(self.folder / "gone.vrm"))
        self.assertIsNone(artybox_app.avatar_file())

    def test_a_linked_bundled_default_is_not_used(self):
        site = self.site_with_default()
        (site / "avatars" / "default.vrm").unlink()
        (site / "avatars" / "default.vrm").symlink_to(self.avatar)
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(artybox_app.AVATAR_ENV, None)
            self.assertIsNone(artybox_app.avatar_file())

    def test_blank_means_not_set_up(self):
        patch = unittest.mock.patch.object(artybox_app, "ROOT", make_site_folder())
        patch.start()
        self.addCleanup(patch.stop)
        self.configured("   ")
        self.assertIsNone(artybox_app.avatar_file())

    def test_blank_falls_back_to_the_bundled_default_like_no_setting(self):
        site = self.site_with_default()
        self.configured("   ")
        self.assertEqual(artybox_app.avatar_file(), site / "avatars" / "default.vrm")

    def test_the_configured_file_is_found(self):
        self.configured(str(self.avatar))
        self.assertEqual(artybox_app.avatar_file(), self.avatar.resolve())

    def test_a_missing_file_a_folder_and_a_non_vrm_file_are_refused(self):
        for value in (str(self.folder / "gone.vrm"), str(self.folder), str(self.folder / "notes.txt")):
            with self.subTest(value=value):
                self.configured(value)
                self.assertIsNone(artybox_app.avatar_file())

    def test_a_file_over_the_size_limit_is_refused(self):
        self.configured(str(self.avatar))
        with unittest.mock.patch.object(artybox_app, "MAX_AVATAR_BYTES", len(AVATAR_BYTES) - 1):
            self.assertIsNone(artybox_app.avatar_file())

    def test_only_the_character_route_is_the_character(self):
        self.assertTrue(artybox_app.is_character_route(["v1", "artybox", "character"]))
        for segments in (["artybox", "avatar.vrm"], ["v1", "artybox"], ["v1", "artybox", "character", "x"], ["artybox", "character"],
                         ["v1", "artybox", "..", "character"], ["ios", "character"]):
            with self.subTest(segments=segments):
                self.assertFalse(artybox_app.is_character_route(segments))

    def test_the_character_lives_under_the_api_not_the_page(self):
        self.assertEqual(artybox_app.CHARACTER_SEGMENTS, ["v1", "artybox", "character"])
        self.assertNotEqual(artybox_app.CHARACTER_SEGMENTS[0], artybox_app.PREFIX)


class ListingTheCharactersFolder(unittest.TestCase):
    def setUp(self):
        self.folder = make_characters_folder()

    def configured(self, value):
        patch = unittest.mock.patch.dict(os.environ, {artybox_app.AVATAR_DIR_ENV: value})
        patch.start()
        self.addCleanup(patch.stop)

    def test_no_folder_set_lists_nothing(self):
        with unittest.mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(artybox_app.AVATAR_DIR_ENV, None)
            self.assertEqual(artybox_app.list_characters(), ())

    def test_a_missing_folder_lists_nothing(self):
        self.configured(str(self.folder / "gone"))
        self.assertEqual(artybox_app.list_characters(), ())

    def test_an_empty_folder_lists_nothing(self):
        self.configured(tempfile.mkdtemp(prefix="arty-artybox-empty-"))
        self.assertEqual(artybox_app.list_characters(), ())

    def test_a_file_named_as_the_folder_lists_nothing(self):
        self.configured(str(self.folder / "notes.txt"))
        self.assertEqual(artybox_app.list_characters(), ())

    def test_only_plain_visible_vrm_files_are_listed(self):
        self.configured(str(self.folder))
        listed = artybox_app.list_characters()
        self.assertEqual([(character.name, character.size) for character in listed],
                         [("First Look", len(b"glTF first character")), ("second look", len(b"glTF second character"))])
        self.assertEqual([character.id for character in listed], [id_for("First-Look.vrm"), id_for("second_look.VRM")])

    def test_ids_are_short_hex_and_never_the_path(self):
        self.configured(str(self.folder))
        for character in artybox_app.list_characters():
            with self.subTest(name=character.name):
                self.assertRegex(character.id, r"^[0-9a-f]{16}$")
                self.assertNotIn(str(self.folder), json.dumps(artybox_app.public_listing(artybox_app.Scan((character,), (), None))))

    def test_a_file_over_the_size_cap_is_not_listed_but_named_as_skipped_and_logged(self):
        self.configured(str(self.folder))
        with unittest.mock.patch.object(artybox_app, "MAX_FOLDER_AVATAR_BYTES", len(b"glTF first character")), \
                self.assertLogs(brain.log, "WARNING") as captured:
            self.assertEqual([character.name for character in artybox_app.list_characters()], ["First Look"])
            self.assertEqual(artybox_app.current_scan().skipped, (artybox_app.Skipped("second look", len(b"glTF second character")),))
        self.assertIn("second_look.VRM", "\n".join(captured.output))
        self.assertIn(str(len(b"glTF second character")), "\n".join(captured.output))
        self.assertNotIn(str(self.folder), "\n".join(captured.output))

    def test_an_unchanged_folder_is_not_scanned_again(self):
        self.configured(str(self.folder))
        artybox_app.list_characters()
        with unittest.mock.patch.object(artybox_app, "scan_characters", side_effect=AssertionError("scanned again")):
            self.assertEqual(len(artybox_app.list_characters()), 2)

    def test_a_changed_folder_is_scanned_again(self):
        self.configured(str(self.folder))
        self.assertEqual(len(artybox_app.list_characters()), 2)
        (self.folder / "third.vrm").write_bytes(b"glTF third character")
        later = self.folder.stat().st_mtime_ns + 1_000_000_000
        os.utime(self.folder, ns=(later, later))
        self.assertEqual(len(artybox_app.list_characters()), 3)

    def write_manifest(self, content):
        (self.folder / artybox_app.MANIFEST_NAME).write_text(content)

    def test_the_folder_manifest_comes_with_the_listing(self):
        self.configured(str(self.folder))
        self.write_manifest(json.dumps(WARDROBE_MANIFEST))
        self.assertEqual(artybox_app.current_scan().manifest, WARDROBE_MANIFEST)
        self.assertEqual(artybox_app.public_listing(artybox_app.current_scan())["manifest"], WARDROBE_MANIFEST)

    def test_a_folder_without_a_manifest_lists_none(self):
        self.configured(str(self.folder))
        self.assertIsNone(artybox_app.current_scan().manifest)
        self.assertIsNone(artybox_app.public_listing(artybox_app.current_scan())["manifest"])

    def test_a_manifest_that_is_not_a_plain_small_json_object_is_left_out_and_logged(self):
        self.configured(str(self.folder))
        elsewhere = Path(tempfile.mkdtemp(prefix="arty-artybox-manifest-")) / "manifest.json"
        elsewhere.write_text(json.dumps(WARDROBE_MANIFEST))
        cases = {
            "not json": lambda: self.write_manifest("{not json"),
            "a list": lambda: self.write_manifest("[1, 2]"),
            "too big": lambda: self.write_manifest(json.dumps({**WARDROBE_MANIFEST, "pad": "x" * artybox_app.MAX_MANIFEST_BYTES})),
            "not utf-8": lambda: (self.folder / artybox_app.MANIFEST_NAME).write_bytes(b'{"format": "' + bytes([255]) + b'"}'),
            "a link": lambda: (self.folder / artybox_app.MANIFEST_NAME).symlink_to(elsewhere),
            "a folder": lambda: (self.folder / artybox_app.MANIFEST_NAME).mkdir(),
        }
        for label, make in cases.items():
            with self.subTest(label=label):
                target = self.folder / artybox_app.MANIFEST_NAME
                if target.is_dir() and not target.is_symlink():
                    target.rmdir()
                else:
                    target.unlink(missing_ok=True)
                make()
                later = self.folder.stat().st_mtime_ns + 1_000_000_000
                os.utime(self.folder, ns=(later, later))
                with self.assertLogs(brain.log, "WARNING") as captured:
                    self.assertIsNone(artybox_app.current_scan().manifest)
                self.assertIn(artybox_app.MANIFEST_NAME, "\n".join(captured.output))
                self.assertNotIn(str(self.folder), "\n".join(captured.output))
                self.assertEqual(len(artybox_app.list_characters()), 2)

    def touch_folder(self):
        later = self.folder.stat().st_mtime_ns + 1_000_000_000
        os.utime(self.folder, ns=(later, later))

    def test_a_manifest_nested_too_deeply_is_left_out_and_logged(self):
        self.configured(str(self.folder))
        self.write_manifest('{"a":' * 100_000 + "1" + "}" * 100_000)
        with self.assertLogs(brain.log, "WARNING") as captured:
            self.assertIsNone(artybox_app.current_scan().manifest)
        self.assertIn("is nested too deeply", "\n".join(captured.output))

    def test_a_manifest_with_text_that_cannot_be_sent_as_utf_8_is_left_out_and_logged(self):
        self.configured(str(self.folder))
        self.write_manifest('{"format": "artybox-addons", "name": "\\ud800"}')
        with self.assertLogs(brain.log, "WARNING") as captured:
            self.assertIsNone(artybox_app.current_scan().manifest)
        self.assertIn("not valid UTF-8", "\n".join(captured.output))
        json.dumps(artybox_app.public_listing(artybox_app.current_scan()), ensure_ascii=False).encode()

    def test_a_hard_linked_character_or_manifest_is_left_out_and_logged(self):
        self.configured(str(self.folder))
        outside = Path(tempfile.mkdtemp(prefix="arty-artybox-outside-"))
        (outside / "secret.vrm").write_bytes(b"glTF secret elsewhere")
        os.link(outside / "secret.vrm", self.folder / "linked-hard.vrm")
        (outside / "manifest.json").write_text(json.dumps(WARDROBE_MANIFEST))
        os.link(outside / "manifest.json", self.folder / artybox_app.MANIFEST_NAME)
        self.touch_folder()
        with self.assertLogs(brain.log, "WARNING") as captured:
            scanned = artybox_app.current_scan()
        self.assertEqual([character.name for character in scanned.characters], ["First Look", "second look"])
        self.assertIsNone(scanned.manifest)
        self.assertIn("linked-hard.vrm", "\n".join(captured.output))
        self.assertIn(artybox_app.MANIFEST_NAME, "\n".join(captured.output))

    def test_a_character_swapped_for_a_hard_link_after_listing_is_not_opened(self):
        self.configured(str(self.folder))
        listed = artybox_app.character_by_id(id_for("First-Look.vrm"))
        outside = Path(tempfile.mkdtemp(prefix="arty-artybox-outside-")) / "secret.vrm"
        outside.write_bytes(b"glTF secret elsewhere")
        (self.folder / "First-Look.vrm").unlink()
        os.link(outside, self.folder / "First-Look.vrm")
        with self.assertLogs(brain.log, "WARNING") as captured:
            self.assertIsNone(artybox_app.open_character(listed))
        self.assertIn("First-Look.vrm", "\n".join(captured.output))

    def test_a_character_hard_linked_after_it_was_listed_drops_out_of_the_cached_listing(self):
        self.configured(str(self.folder))
        self.assertIn("First Look", [character.name for character in artybox_app.current_scan().characters])
        outside = Path(tempfile.mkdtemp(prefix="arty-artybox-outside-"))
        os.link(self.folder / "First-Look.vrm", outside / "copy.vrm")
        with self.assertLogs(brain.log, "WARNING") as captured:
            listed = [character.name for character in artybox_app.current_scan().characters]
        self.assertEqual(listed, ["second look"])
        self.assertIn("First-Look.vrm", "\n".join(captured.output))
        (outside / "copy.vrm").unlink()
        self.assertEqual([character.name for character in artybox_app.current_scan().characters], ["First Look", "second look"])

    def test_a_file_name_with_ordinary_non_ascii_spaces_or_letters_is_sent(self):
        self.configured(str(self.folder))
        names = ("Nbsp\u00a0Look.vrm", "Wide\u3000Space.vrm", "Caf\u00e9 Look.vrm")
        for name in names:
            (self.folder / name).write_bytes(b"glTF spaced name")
        self.touch_folder()
        files = {character.file for character in artybox_app.list_characters()}
        self.assertTrue(set(names) <= files)

    def test_a_file_name_with_control_or_direction_characters_is_not_sent(self):
        self.configured(str(self.folder))
        for name in ("evil\u202ename.vrm", "new\nline.vrm", "tab\tname.vrm", "zero\u200bwidth.vrm"):
            (self.folder / name).write_bytes(b"glTF odd name")
        self.touch_folder()
        files = {character.name: character.file for character in artybox_app.list_characters()}
        self.assertEqual(files["First Look"], "First-Look.vrm")
        odd = [character for character in artybox_app.list_characters() if character.size == len(b"glTF odd name")]
        self.assertEqual(len(odd), 4)
        self.assertTrue(all(character.file is None for character in odd))

    def test_a_manifest_edited_in_place_is_read_again(self):
        self.configured(str(self.folder))
        self.write_manifest(json.dumps(WARDROBE_MANIFEST))
        self.assertEqual(artybox_app.current_scan().manifest, WARDROBE_MANIFEST)
        folder_time = self.folder.stat().st_mtime_ns
        changed = {**WARDROBE_MANIFEST, "outfits": []}
        self.write_manifest(json.dumps(changed))
        later = (self.folder / artybox_app.MANIFEST_NAME).stat().st_mtime_ns + 1_000_000_000
        os.utime(self.folder / artybox_app.MANIFEST_NAME, ns=(later, later))
        os.utime(self.folder, ns=(folder_time, folder_time))
        self.assertEqual(artybox_app.current_scan().manifest, changed)

    def test_a_manifest_that_could_not_be_opened_is_tried_again_after_a_short_wait_and_logged_once(self):
        self.configured(str(self.folder))
        self.write_manifest(json.dumps(WARDROBE_MANIFEST))
        really_open, now, reasons, opened = os.open, [1000.0], [errno.EMFILE], []

        def refusing(path, *rest, **named):
            if Path(path).name != artybox_app.MANIFEST_NAME:
                return really_open(path, *rest, **named)
            opened.append(now[0])
            if reasons[0]:
                raise OSError(reasons[0], os.strerror(reasons[0]))
            return really_open(path, *rest, **named)

        def scanned_after(seconds):
            now[0] += seconds
            scanned = artybox_app.current_scan()
            self.assertEqual(len(scanned.characters), 2)
            return scanned.manifest

        with unittest.mock.patch("time.monotonic", lambda: now[0]), unittest.mock.patch.object(artybox_app.os, "open", refusing), \
                self.assertLogs(brain.log, "WARNING") as captured:
            self.assertEqual([scanned_after(0) for _ in range(3)], [None] * 3)
            self.assertEqual(len(opened), 1)
            self.assertIsNone(scanned_after(60))
            self.assertEqual((len(opened), len(captured.output)), (2, 1))
            for reason in (errno.EACCES, errno.EMFILE, errno.EACCES):
                reasons[0] = reason
                self.assertIsNone(scanned_after(60))
            self.touch_folder()
            self.assertIsNone(scanned_after(0))
            self.assertEqual((len(opened), len(captured.output)), (6, 2))
            reasons[0] = 0
            self.assertEqual(scanned_after(60), WARDROBE_MANIFEST)
            self.assertEqual(scanned_after(60), WARDROBE_MANIFEST)
        self.assertEqual((len(opened), len(captured.output)), (7, 2))

    def held_manifest(self, folder):
        is_opening, may_go_on = threading.Event(), threading.Event()
        self.addCleanup(may_go_on.set)
        really_open = os.open

        def slow_and_failing(path, *rest, **named):
            if Path(path) != folder / artybox_app.MANIFEST_NAME:
                return really_open(path, *rest, **named)
            is_opening.set()
            may_go_on.wait(MOST_SECONDS_HELD)
            raise OSError(errno.EIO, os.strerror(errno.EIO))
        return is_opening, may_go_on, unittest.mock.patch.object(artybox_app.os, "open", slow_and_failing)

    def test_while_one_tries_a_slow_manifest_again_the_others_get_the_last_list_at_once(self):
        self.configured(str(self.folder))
        self.write_manifest(json.dumps(WARDROBE_MANIFEST))
        is_opening, may_go_on, held = self.held_manifest(self.folder)
        with unittest.mock.patch.object(artybox_app, "MANIFEST_RETRY_SECONDS", 0), held, self.assertLogs(brain.log, "WARNING"), \
                ThreadPoolExecutor(5) as pool:
            may_go_on.set()
            artybox_app.current_scan()
            may_go_on.clear()
            is_opening.clear()
            reader = pool.submit(artybox_app.current_scan)
            self.assertTrue(is_opening.wait(MOST_SECONDS_HELD))
            others = [pool.submit(artybox_app.character_by_id, id_for("First-Look.vrm")) for _ in range(4)]
            try:
                self.assertEqual([other.result(MOST_SECONDS_FOR_THE_OTHERS).name for other in others], ["First Look"] * 4)
                self.assertFalse(reader.done())
            finally:
                may_go_on.set()
            self.assertEqual(len(reader.result(MOST_SECONDS_HELD).characters), 2)

    def test_with_no_list_yet_the_others_soon_hear_that_it_is_not_ready(self):
        self.configured(str(self.folder))
        is_opening, may_go_on, held = self.held_manifest(self.folder)
        with unittest.mock.patch.object(artybox_app, "MOST_SECONDS_WITHOUT_A_LIST", 0.05, create=True), held, \
                self.assertLogs(brain.log, "WARNING"), ThreadPoolExecutor(2) as pool:
            reader = pool.submit(artybox_app.current_scan)
            self.assertTrue(is_opening.wait(MOST_SECONDS_HELD))
            other = pool.submit(artybox_app.current_scan)
            try:
                self.assertIsInstance(other.exception(MOST_SECONDS_FOR_THE_OTHERS), artybox_app.StillBeingRead)
            finally:
                may_go_on.set()
            self.assertEqual(len(reader.result(MOST_SECONDS_HELD).characters), 2)

    def test_with_no_list_yet_the_others_wait_2_seconds_and_no_longer(self):
        self.configured(str(self.folder))
        is_opening, may_go_on, held = self.held_manifest(self.folder)
        with held, self.assertLogs(brain.log, "WARNING"), ThreadPoolExecutor(2) as pool:
            pool.submit(artybox_app.current_scan)
            self.assertTrue(is_opening.wait(MOST_SECONDS_HELD))
            asked_at = time.monotonic()
            other = pool.submit(artybox_app.current_scan)
            try:
                self.assertIsInstance(other.exception(MOST_SECONDS_HELD / 2), artybox_app.StillBeingRead)
                self.assertGreaterEqual(time.monotonic() - asked_at, 1.9)
            finally:
                may_go_on.set()

    def test_a_manifest_that_could_not_be_opened_is_tried_again_after_2_seconds(self):
        self.configured(str(self.folder))
        self.write_manifest(json.dumps(WARDROBE_MANIFEST))
        with unittest.mock.patch("time.monotonic", return_value=1000.0) as now:
            with unittest.mock.patch.object(artybox_app, "manifest_in", side_effect=artybox_app.ManifestNotOpened(errno.EMFILE, "busy")), \
                    self.assertLogs(brain.log, "WARNING"):
                self.assertIsNone(artybox_app.current_scan().manifest)
            for seconds, manifest in ((1.9, None), (2.0, WARDROBE_MANIFEST)):
                now.return_value = 1000.0 + seconds
                self.assertEqual(artybox_app.current_scan().manifest, manifest)

    def test_a_folder_that_hangs_holds_up_no_other_folder(self):
        self.configured(str(self.folder))
        is_opening, may_go_on, held = self.held_manifest(self.folder)
        with held, self.assertLogs(brain.log, "WARNING"), ThreadPoolExecutor(2) as pool:
            reader = pool.submit(artybox_app.current_scan)
            self.assertTrue(is_opening.wait(MOST_SECONDS_HELD))
            self.configured(str(make_characters_folder()))
            other = pool.submit(artybox_app.current_scan)
            try:
                self.assertEqual(len(other.result(MOST_SECONDS_FOR_THE_OTHERS).characters), 2)
            finally:
                may_go_on.set()
            reader.result(MOST_SECONDS_HELD)
            self.assertEqual(len(artybox_app.current_scan().characters), 2)

    def test_only_an_id_from_the_listing_finds_a_character(self):
        self.configured(str(self.folder))
        self.assertEqual(artybox_app.character_by_id(id_for("First-Look.vrm")).name, "First Look")
        for wanted in (id_for("linked.vrm"), id_for(".hidden.vrm"), id_for("notes.txt"), "First-Look.vrm", "../First-Look.vrm",
                       id_for("First-Look.vrm").upper(), id_for("First-Look.vrm") + "0", ""):
            with self.subTest(wanted=wanted):
                self.assertIsNone(artybox_app.character_by_id(wanted))

    def test_only_the_characters_routes_match(self):
        self.assertTrue(artybox_app.is_characters_route(["v1", "artybox", "characters"]))
        self.assertEqual(artybox_app.character_route_id(["v1", "artybox", "characters", "abc"]), "abc")
        for segments in (["v1", "artybox", "characters", "abc", "x"], ["artybox", "characters"], ["v1", "artybox", "character"]):
            with self.subTest(segments=segments):
                self.assertFalse(artybox_app.is_characters_route(segments))
                self.assertIsNone(artybox_app.character_route_id(segments))


class ServingOverHttp(unittest.TestCase):
    def setUp(self):
        self.root = make_site_folder()
        self.folder, self.avatar, self.other = make_avatar_folder()
        patch = unittest.mock.patch.object(artybox_app, "ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), brain.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def configure_avatar(self, value):
        patch = unittest.mock.patch.dict(os.environ, {artybox_app.AVATAR_ENV: value})
        patch.start()
        self.addCleanup(patch.stop)

    def use_distinct_key(self) -> dict:
        patch = unittest.mock.patch.object(api_keys, "BRAIN_KEY", DISTINCT_KEY)
        patch.start()
        self.addCleanup(patch.stop)
        return {"Authorization": f"Bearer {DISTINCT_KEY}"}

    def get(self, path, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("GET", path, headers=headers or {})
        response = connection.getresponse()
        return response, response.read()

    def test_the_page_is_served_without_a_key_and_locked_down(self):
        response, body = self.get("/artybox/")
        self.assertEqual(response.status, 200)
        self.assertEqual(body, b"<!doctype html><title>ArtyBox</title>")
        self.assertEqual(response.getheader("Content-Type"), "text/html; charset=utf-8")
        policy = response.getheader("Content-Security-Policy")
        self.assertIn("connect-src 'self' blob:", policy)
        self.assertIn("script-src 'self'", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")

    def test_assets_are_served_with_their_types(self):
        response, body = self.get("/artybox/assets/index-abc.js")
        self.assertEqual((response.status, body), (200, b"export const ready = true;"))
        self.assertEqual(response.getheader("Content-Type"), "text/javascript; charset=utf-8")
        response, _ = self.get("/artybox/assets/index-abc.css")
        self.assertEqual(response.getheader("Content-Type"), "text/css; charset=utf-8")

    def test_the_prefix_without_a_slash_redirects(self):
        response, _ = self.get("/artybox")
        self.assertEqual((response.status, response.getheader("Location")), (301, "/artybox/"))

    def test_escaping_the_site_folder_is_not_found(self):
        for path in ("/artybox/../outside.html", "/artybox/%2e%2e/outside.html", "/artybox/assets/../../outside.html"):
            with self.subTest(path=path):
                response, body = self.get(path)
                self.assertEqual(response.status, 400)
                self.assertNotIn(b"outside", body)

    def test_the_start_page_is_still_served_from_its_own_folder(self):
        response, _ = self.get("/start")
        self.assertEqual(response.status, 200)
        self.assertIn("connect-src 'self';", response.getheader("Content-Security-Policy"))

    def test_the_site_without_a_slash_redirects_so_relative_links_work(self):
        response, _ = self.get("/artybox")
        self.assertEqual((response.status, response.getheader("Location")), (301, "/artybox/"))

    def test_the_character_needs_the_key(self):
        self.configure_avatar(str(self.avatar))
        response, body = self.get(CHARACTER)
        self.assertEqual(response.status, 401)
        self.assertNotIn(b"glTF", body)
        response, _ = self.get(CHARACTER, {"Authorization": "Bearer wrong"})
        self.assertEqual(response.status, 401)

    def test_a_key_in_the_address_is_not_a_key(self):
        self.configure_avatar(str(self.avatar))
        for path in (f"{CHARACTER}?key={API_KEY}", f"{CHARACTER}?access_token={API_KEY}", f"{CHARACTER}?Authorization=Bearer%20{API_KEY}"):
            with self.subTest(path=path):
                response, body = self.get(path)
                self.assertEqual(response.status, 401)
                self.assertNotIn(b"glTF", body)

    def test_the_configured_character_is_served_with_the_key(self):
        self.configure_avatar(str(self.avatar))
        response, body = self.get(CHARACTER, AUTH)
        self.assertEqual(response.status, 200)
        self.assertEqual(body, AVATAR_BYTES)
        self.assertEqual(response.getheader("Content-Type"), "model/gltf-binary")
        self.assertEqual(response.getheader("Content-Length"), str(len(AVATAR_BYTES)))
        self.assertEqual(response.getheader("Cache-Control"), "private, no-store")

    def test_the_old_page_address_never_serves_the_character(self):
        self.configure_avatar(str(self.avatar))
        for headers in ({}, AUTH):
            with self.subTest(keyed=bool(headers)):
                response, body = self.get("/artybox/avatar.vrm", headers)
                self.assertEqual(response.status, 404)
                self.assertNotIn(b"glTF", body)

    def test_nothing_under_the_page_prefix_serves_the_character(self):
        self.configure_avatar(str(self.avatar))
        for path in ("/artybox/avatar.vrm", "/artybox/character", "/artybox/v1/artybox/character", "/artybox/../v1/artybox/character",
                     "/artybox/%2e%2e/v1/artybox/character", "/artybox/owner.vrm"):
            with self.subTest(path=path):
                response, body = self.get(path, AUTH)
                self.assertNotIn(b"glTF", body)

    def test_no_character_configured_is_a_clear_not_found(self):
        os.environ.pop(artybox_app.AVATAR_ENV, None)
        response, body = self.get(CHARACTER, AUTH)
        self.assertEqual(response.status, 404)
        self.assertIn(b"no character is set up", body)

    def test_only_the_configured_file_can_ever_be_served(self):
        self.configure_avatar(str(self.avatar))
        attempts = (
            f"{CHARACTER}?file=" + str(self.other), f"{CHARACTER}?path=../other.vrm",
            f"{CHARACTER}/../other.vrm", f"{CHARACTER}/../../etc/passwd", "/v1/artybox/%2e%2e/other.vrm",
            f"{CHARACTER}/other.vrm", "/v1/artybox/other.vrm", "/v1/artybox/owner.vrm", "/v1/artybox//etc/passwd",
        )
        for path in attempts:
            with self.subTest(path=path):
                response, body = self.get(path, AUTH)
                self.assertNotIn(b"another character", body)
                self.assertNotIn(b"root:", body)
                if response.status == 200:
                    self.assertEqual(body, AVATAR_BYTES)
                else:
                    self.assertIn(response.status, (400, 404))

    def test_a_symlink_to_a_non_vrm_file_is_not_served(self):
        link = self.folder / "link.vrm"
        link.symlink_to(self.folder / "notes.txt")
        self.configure_avatar(str(link))
        response, _ = self.get(CHARACTER, AUTH)
        self.assertEqual(response.status, 404)

    def test_a_read_failure_part_way_ends_the_answer_without_a_second_one(self):
        large = self.folder / "large.vrm"
        large.write_bytes(b"glTF" + bytes(CHUNK_PLUS_SOME))

        class FailingAfterFirstChunk(io.FileIO):
            reads = 0

            def read(self, size=-1):
                self.reads += 1
                if self.reads > 1:
                    raise OSError(5, "Input/output error")
                return super().read(size)

        found = unittest.mock.MagicMock()
        found.open.return_value = FailingAfterFirstChunk(large)
        with unittest.mock.patch.object(artybox_app, "avatar_file", return_value=found), self.assertLogs(brain.log, "ERROR"):
            connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
            self.addCleanup(connection.close)
            connection.request("GET", CHARACTER, headers=AUTH)
            response = connection.getresponse()
            self.assertEqual(response.status, 200)
            with self.assertRaises(http.client.IncompleteRead) as caught:
                response.read()
        self.assertFalse(b"HTTP/1" in caught.exception.partial, "a second answer followed the partial character")
        self.assertFalse(b'"error"' in caught.exception.partial, "an error body followed the partial character")

    def test_the_addon_library_addresses_need_the_key(self):
        for path in ("/v1/artybox/addons", "/v1/artybox/addons/files/outfits/hat.glb", "/v1/artybox/addons/files/artybox-addons.json"):
            with self.subTest(path=path):
                response, _ = self.get(path)
                self.assertEqual(response.status, 401)
                response, _ = self.get(path, {"Authorization": "Bearer wrong"})
                self.assertEqual(response.status, 401)

    def test_the_page_shell_carries_no_secret(self):
        self.configure_avatar(str(self.avatar))
        keyed = self.use_distinct_key()
        for path in ("/artybox/", "/artybox/assets/index-abc.js", "/artybox/assets/index-abc.css", "/artybox/portrait.svg"):
            for headers in ({}, keyed):
                with self.subTest(path=path, keyed=bool(headers)):
                    response, body = self.get(path, headers)
                    self.assertEqual(response.status, 200)
                    self.assertNotIn(DISTINCT_KEY.encode(), body)
                    self.assertNotIn(b"glTF", body)
                    self.assertNotIn(DISTINCT_KEY, "".join(f"{name}: {value}" for name, value in response.getheaders()))

    def test_no_secret_reaches_the_log(self):
        self.configure_avatar(str(self.avatar))
        keyed = self.use_distinct_key()
        with self.assertLogs(brain.log, level="DEBUG") as captured:
            brain.log.info("log capture started")
            response, _ = self.get(CHARACTER, keyed)
            self.assertEqual(response.status, 200)
            self.get(CHARACTER, {"Authorization": "Bearer wrong-secret-value"})
            self.get("/artybox/", keyed)
        written = "\n".join(captured.output)
        self.assertIn("/v1/artybox/character", written)
        self.assertNotIn(DISTINCT_KEY, written)
        self.assertNotIn("wrong-secret-value", written)

    def configure_folder(self, folder):
        patch = unittest.mock.patch.dict(os.environ, {artybox_app.AVATAR_DIR_ENV: str(folder)})
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_bundled_default_is_served_when_nothing_is_set(self):
        os.environ.pop(artybox_app.AVATAR_ENV, None)
        (self.root / "avatars").mkdir()
        (self.root / "avatars" / "default.vrm").write_bytes(DEFAULT_BYTES)
        response, body = self.get(CHARACTER, AUTH)
        self.assertEqual((response.status, body), (200, DEFAULT_BYTES))
        response, body = self.get("/artybox/avatars/default.vrm", AUTH)
        self.assertEqual(response.status, 404)
        self.assertNotIn(DEFAULT_BYTES, body)

    def test_the_characters_folder_needs_the_key(self):
        self.configure_folder(make_characters_folder())
        for path in (CHARACTERS, f"{CHARACTERS}/{id_for('First-Look.vrm')}"):
            for headers in ({}, {"Authorization": "Bearer wrong"}):
                with self.subTest(path=path, headers=headers):
                    response, body = self.get(path, headers)
                    self.assertEqual(response.status, 401)
                    self.assertNotIn(b"glTF", body)
                    self.assertNotIn(b"First", body)

    def test_the_listing_holds_only_ids_names_sizes_and_plain_file_names(self):
        folder = make_characters_folder()
        self.configure_folder(folder)
        response, body = self.get(CHARACTERS, AUTH)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.getheader("Cache-Control"), "private, no-store")
        listing = json.loads(body)
        self.assertEqual(listing, {"characters": [
            {"id": id_for("First-Look.vrm"), "name": "First Look", "size": len(b"glTF first character"), "file": "First-Look.vrm"},
            {"id": id_for("second_look.VRM"), "name": "second look", "size": len(b"glTF second character"), "file": "second_look.VRM"},
        ], "skipped": [], "manifest": None})
        self.assertNotIn(str(folder).encode(), body)
        self.assertNotIn(b"/", body)

    def test_the_listing_carries_the_folder_wardrobe_manifest(self):
        folder = make_characters_folder()
        (folder / artybox_app.MANIFEST_NAME).write_text(json.dumps(WARDROBE_MANIFEST))
        self.configure_folder(folder)
        response, body = self.get(CHARACTERS, AUTH)
        self.assertEqual(response.status, 200)
        self.assertEqual(json.loads(body)["manifest"], WARDROBE_MANIFEST)
        response, body = self.get(f"{CHARACTERS}/{id_for(artybox_app.MANIFEST_NAME)}", AUTH)
        self.assertEqual(response.status, 404)

    def test_a_listed_character_is_served_by_its_id(self):
        self.configure_folder(make_characters_folder())
        response, body = self.get(f"{CHARACTERS}/{id_for('second_look.VRM')}", AUTH)
        self.assertEqual((response.status, body), (200, b"glTF second character"))
        self.assertEqual(response.getheader("Content-Type"), "model/gltf-binary")
        self.assertEqual(response.getheader("Cache-Control"), "private, no-store")

    def test_only_the_character_that_was_checked_is_served_when_opening_it_takes_long(self):
        folder = make_characters_folder()
        self.configure_folder(folder)
        first, address, really_open = folder / "First-Look.vrm", f"{CHARACTERS}/{id_for('First-Look.vrm')}", os.open

        def replace_it():
            (folder / "new").write_bytes(b"glTF another character")
            (folder / "new").replace(first)

        for change in (replace_it, lambda: first.write_bytes(b"glTF written over it")):
            changes = [change]

            def changed_first(path, *rest, **named):
                if Path(path) == first and changes:
                    changes.pop()()
                return really_open(path, *rest, **named)
            with self.subTest(change=change), unittest.mock.patch.object(artybox_app.os, "open", changed_first):
                response, body = self.get(address, AUTH)
                self.assertEqual((response.status, changes), (404, []))
                self.assertNotIn(b"glTF", body)
                response, body = self.get(address, AUTH)
                self.assertEqual((response.status, body), (200, first.read_bytes()))

    def test_an_empty_or_missing_folder_lists_no_characters(self):
        for folder in (Path(tempfile.mkdtemp(prefix="arty-artybox-empty-")), Path(tempfile.mkdtemp()) / "gone"):
            with self.subTest(folder=folder):
                self.configure_folder(folder)
                response, body = self.get(CHARACTERS, AUTH)
                self.assertEqual((response.status, json.loads(body)), (200, {"characters": [], "skipped": [], "manifest": None}))

    def test_a_folder_that_is_still_being_read_is_a_plain_503_without_an_alarm(self):
        for path, module, reads in (("characters", artybox_app, "current_scan"), (f"characters/{id_for('First-Look.vrm')}", artybox_app, "current_scan"),
                                    ("addons", artybox_addons, "current_reading"), (f"addons/{id_for('hat.glb')}", artybox_addons, "current_reading")):
            self.configure_folder(make_characters_folder())
            with self.subTest(path=path), self.assertNoLogs(brain.log, "ERROR"), \
                    unittest.mock.patch.object(module, reads, side_effect=artybox_app.StillBeingRead(artybox_app.NOT_READY)):
                response, body = self.get(f"/v1/artybox/{path}", self.use_distinct_key())
                self.assertEqual((response.status, json.loads(body)), (503, {"error": {"message": artybox_app.NOT_READY}}))

    def test_traversal_never_reaches_another_file(self):
        folder = make_characters_folder()
        self.configure_folder(folder)
        self.configure_avatar(str(self.avatar))
        attempts = (
            f"{CHARACTERS}/../character", f"{CHARACTERS}/%2e%2e/character", f"{CHARACTERS}/First-Look.vrm",
            f"{CHARACTERS}/..%2fFirst-Look.vrm", f"{CHARACTERS}/{id_for('First-Look.vrm')}/x", f"{CHARACTERS}//etc/passwd",
            f"{CHARACTERS}?path=First-Look.vrm", f"{CHARACTERS}/{id_for('../outside.vrm')}", f"{CHARACTERS}/{id_for('linked.vrm')}",
            f"{CHARACTERS}/{id_for('.hidden.vrm')}", f"{CHARACTERS}/{id_for('notes.txt')}", f"{CHARACTERS}/%2fetc%2fpasswd",
            f"{CHARACTERS}/{id_for('First-Look.vrm').upper()}",
        )
        for path in attempts:
            with self.subTest(path=path):
                response, body = self.get(path, AUTH)
                for secret in (b"outside character", b"hidden character", b"not a character", b"root:", b"first character", AVATAR_BYTES):
                    self.assertNotIn(secret, body)
                if response.status == 200:
                    self.assertEqual(path, f"{CHARACTERS}?path=First-Look.vrm")
                else:
                    self.assertIn(response.status, (400, 404))

    def test_the_folder_may_hold_characters_up_to_256_mib_and_lists_their_size(self):
        folder = Path(tempfile.mkdtemp(prefix="arty-artybox-large-"))
        large = folder / "Large.vrm"
        with large.open("wb") as handle:
            handle.write(b"glTF")
            handle.truncate(HUNDRED_MB)
        with (folder / "Too-Large.vrm").open("wb") as handle:
            handle.truncate(artybox_app.MAX_FOLDER_AVATAR_BYTES + 1)
        self.configure_folder(folder)
        self.assertEqual(artybox_app.MAX_FOLDER_AVATAR_BYTES, 256 * 1024 * 1024)
        self.assertEqual(artybox_app.MAX_AVATAR_BYTES, 64 * 1024 * 1024)
        _, body = self.get(CHARACTERS, AUTH)
        self.assertEqual(json.loads(body), {
            "characters": [{"id": id_for("Large.vrm"), "name": "Large", "size": HUNDRED_MB, "file": "Large.vrm"}],
            "skipped": [{"name": "Too Large", "reason": "too big", "size": artybox_app.MAX_FOLDER_AVATAR_BYTES + 1}],
            "manifest": None,
        })
        response, body = self.get(f"{CHARACTERS}/{id_for('Large.vrm')}", AUTH)
        self.assertEqual((response.status, response.getheader("Content-Length"), len(body)), (200, str(HUNDRED_MB), HUNDRED_MB))
        self.assertEqual(body[:4], b"glTF")

    def test_a_symlink_in_the_folder_is_neither_listed_nor_served(self):
        self.configure_folder(make_characters_folder())
        _, body = self.get(CHARACTERS, AUTH)
        self.assertNotIn(id_for("linked.vrm").encode(), body)
        response, body = self.get(f"{CHARACTERS}/{id_for('linked.vrm')}", AUTH)
        self.assertEqual(response.status, 404)
        self.assertNotIn(b"outside character", body)

    def test_a_file_swapped_for_a_symlink_after_listing_is_not_served(self):
        folder = make_characters_folder()
        self.configure_folder(folder)
        self.get(CHARACTERS, AUTH)
        before = folder.stat().st_mtime_ns
        (folder / "First-Look.vrm").unlink()
        (folder / "First-Look.vrm").symlink_to(self.other)
        os.utime(folder, ns=(before, before))
        response, body = self.get(f"{CHARACTERS}/{id_for('First-Look.vrm')}", AUTH)
        self.assertEqual(response.status, 404)
        self.assertNotIn(b"another character", body)

    def test_an_oversized_file_is_neither_listed_nor_served(self):
        folder = make_characters_folder()
        self.configure_folder(folder)
        self.get(CHARACTERS, AUTH)
        with unittest.mock.patch.object(artybox_app, "MAX_FOLDER_AVATAR_BYTES", len(b"glTF first character") - 1):
            response, body = self.get(f"{CHARACTERS}/{id_for('First-Look.vrm')}", AUTH)
            self.assertEqual(response.status, 404)
            self.assertNotIn(b"first character", body)
            later = folder.stat().st_mtime_ns + 1_000_000_000
            os.utime(folder, ns=(later, later))
            _, body = self.get(CHARACTERS, AUTH)
            self.assertNotIn(id_for("First-Look.vrm").encode(), body)
            self.assertNotIn(b"first character", body)
            self.assertIn({"name": "First Look", "reason": "too big", "size": len(b"glTF first character")}, json.loads(body)["skipped"])

    def test_no_secret_reaches_the_log_from_the_characters_folder(self):
        self.configure_folder(make_characters_folder())
        keyed = self.use_distinct_key()
        with self.assertLogs(brain.log, level="DEBUG") as captured:
            brain.log.info("log capture started")
            self.assertEqual(self.get(CHARACTERS, keyed)[0].status, 200)
            self.assertEqual(self.get(f"{CHARACTERS}/{id_for('First-Look.vrm')}", keyed)[0].status, 200)
            self.get(CHARACTERS, {"Authorization": "Bearer wrong-secret-value"})
        written = "\n".join(captured.output)
        self.assertIn(CHARACTERS, written)
        self.assertNotIn(DISTINCT_KEY, written)
        self.assertNotIn("wrong-secret-value", written)

    def test_the_api_still_needs_the_key(self):
        response, _ = self.get("/v1/models")
        self.assertEqual(response.status, 401)


if __name__ == "__main__":
    unittest.main()
