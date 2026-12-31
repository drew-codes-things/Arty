import contextlib
import errno
import hashlib
import http.client
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
import unittest.mock
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import isolated_state  # noqa: E402

isolated_state.isolate()

from test_review_brain import Server  # noqa: E402

import api_keys  # noqa: E402
import artybox_addons  # noqa: E402
import artybox_app  # noqa: E402
import brain  # noqa: E402

tearDownModule = isolated_state.clear
ADDONS = "/v1/artybox/addons"
OWN_PAGE = {"X-ArtyBox-Own-Page": "1"}
GLB = b"glTF" + (2).to_bytes(4, "little")
HAT, WAVE, LOOSE = GLB + b"a made-up hat", GLB + b"a made-up wave", GLB + b"no licence"
PAST_A_CLOCK_TICK = 0.05
MOST_SECONDS_TO_WAIT = 10
OUTSIDE = GLB + b"outside the folder"
MANIFEST = {
    "format": "artybox-addons",
    "version": 2,
    "avatars": [{"id": "first", "name": "First", "file": "First.vrm", "defaultOutfit": "hat"}],
    "outfits": [{"id": "hat", "name": "Hat", "avatar": "first", "file": "Red-Hat.glb", "licence": "CC-BY-4.0", "author": "Sam Example"}],
    "animations": [{"id": "wave", "name": "Wave", "file": "big_wave.VRMA", "licence": "CC0-1.0"}],
}


def id_for(file_name: str) -> str:
    return hashlib.sha256(file_name.encode()).hexdigest()[:16]


def new_folder() -> Path:
    return Path(tempfile.mkdtemp(prefix="arty-artybox-addons-"))


def shown(file_name: str, name: str, kind: str, data: bytes, licence: str, author: str | None) -> dict:
    return {"id": id_for(file_name), "name": name, "kind": kind, "size": len(data), "file": file_name, "licence": licence, "author": author}


HAT_SHOWN = shown("Red-Hat.glb", "Red Hat", "item", HAT, "CC-BY-4.0", "Sam Example")
WAVE_SHOWN = shown("big_wave.VRMA", "big wave", "animation", WAVE, "CC0-1.0", None)
LOOSE_SHOWN = shown("loose.glb", "loose", "item", LOOSE, "licence unknown", None)
LOOSE_HELD_BACK = {"name": "loose", "reason": "licence unknown", "size": len(LOOSE)}


NON_ANSWERS = (
    "n.a.", "N.A", "n/a.", "n a", "(n/a)", "--", "---", "...", "??", "???", "_", "none.", "None!", "[none]", "none given", "not specified",
    "Not-specified.", "not_specified", "unspecified", "not provided", "not stated", "not known", "Unknown?", "\uff4e\uff4f\uff4e\uff45", "nil", "null",
    "undefined", "TBD", "to be determined", "No licence.", "no-license", "Licence: none", "License not specified", "licence", "unlicensed",
    "No licence given", "don't know", "not sure", "missing", "no",
    "NoLicense", "NOLICENCE", "no_license_yet", "NOASSERTION", "NoAssertion", "no assertion", "pending", "Pending...", "licence pending", "PENDING REVIEW",
    "none yet", "None, yet", "not yet decided", "to follow", "coming soon", "still unknown", "undetermined", "LicenseRef-None", "LicenseRef-NOASSERTION",
    "\uff50\uff45\uff4e\uff44\uff49\uff4e\uff47", "p\u200bending", "T.B.D.", "N / A", "not licensed", "Licensed", "placeholder",
)
ALLOWS_NOTHING = (
    "\u00a9", "(c)", "(C)", "\u24d2", "\u24b8", "\u00a9\ufe0f", "Copyright", "copyrighted", "\u00a9 2024", "Copyright (c) 2020-2024", "\u00a9 \u00a9", "\u2117",
    "All rights reserved", "\u00a9 2024. All Rights Reserved.",
)
SIGNS_THAT_ALLOW_SOMETHING = ("\U0001f16d", "CC", "\U0001f16d BY", "\U0001f16e", "\U0001f10d")
REAL_LICENCES = (
    "MIT", "CC0", "CC0-1.0", "CC-BY-4.0", "CC BY-NC-SA 4.0", "Apache-2.0", "GPL-3.0-or-later", "LGPL-2.1", "BSD-3-Clause", "0BSD", "ISC", "Zlib",
    "Unlicense", "The Unlicense", "WTFPL", "MPL-2.0", "OFL-1.1", "Public Domain", "Artistic License 2.0", "No Rights Reserved", "X11", "NCSA",
)
MAY_IT_BE_PASSED_ON = (
    ("MIT", True), ("MIT License", True), ("mit", True), ("The MIT Licence", True), ("MIT-0", True), ("(MIT)", True), ("MIT, \u00a9 2024 Sam Example", False),
    ("CC0", True), ("CC-BY-4.0", True), ("CC BY-SA 3.0", True), ("CC BY-NC-ND 4.0", True), ("cc-by", True), ("Creative Commons Attribution 4.0", True),
    ("Creative Commons Zero", True), ("CC BY-ND, no derivatives", False), ("CC-BY-NC-4.0, non-commercial use only", False),
    ("Apache-2.0", True), ("Apache License, Version 2.0", True), ("GPL-3.0-only", True), ("GPLv3", True), ("AGPL-3.0", True), ("LGPL-2.1-or-later", True),
    ("GNU General Public License v3", True), ("BSD-2-Clause", True), ("\u00a9 2024 Sam Example. All rights reserved. BSD-3-Clause", False), ("ISC", True),
    ("Mozilla Public License 2.0", True), ("SIL Open Font License 1.1", True), ("EUPL-1.2", True), ("Boost Software License 1.0", True), ("Unlicense", True),
    ("Public domain", True), ("No rights reserved", True), ("MIT, no warranty", False), ("Redistribution allowed", False), ("Free to share", False),
    ("May be redistributed", False), ("You may share it", False), ("Free to use and redistribute", False), ("Dual licensed: MIT or Apache-2.0", False),
    ("Proprietary", False), ("proprietary licence", False), ("No redistribution", False), ("Redistribution forbidden", False), ("Forbidden", False),
    ("All rights reserved", False), ("\u00a9 2024 Name", False), ("\u00a9 Sam Example", False), ("Copyright 2024 Sam Example. All rights reserved.", False),
    ("Private", False), ("Confidential", False), ("Personal use only", False), ("Free for personal use", False), ("Commercial", False), ("Paid", False),
    ("Royalty free", False), ("Free", False), ("Yes", False), ("Custom", False), ("See the readme", False), ("Ask me first", False), ("Do not share", False),
    ("Don\u2019t share", False), ("May not be shared", False), ("You may share it only with permission", False), ("Not free to share", False),
    ("Redistribution is not allowed", False), ("Not public domain", False), ("Not MIT", False), ("MIT, but no redistribution", False),
    ("CC-BY-4.0, redistribution prohibited", False), ("CC BY 4.0 except the hat", False), ("maybe MIT", False), ("MIT?", False), ("CC-BY-4.0 pending", False),
    ("Permitted", False), ("nur mit Erlaubnis", False), ("\u00a9 2024 MIT Press", False), ("Artistic work by Sam", False), ("Sam Apache", False),
    ("Commit", False), ("VRM Public License 1.0", False), ("Unknown Worlds licence 2.0", False),
)

SENTENCES_THAT_FORBID = (
    "CC-BY-4.0. Void Once Resold", "CC-BY-4.0. Blocked Resellers Beware", "CC-BY-4.0 Blocked Reupload Sites", "MIT License. Blocked Several Nations",
    "MIT. Void Outside Europe", "CC0. Barred Resellers", "Sharing by Banned Accounts, CC-BY-4.0", "CC-BY-4.0, reuploads by Blocked Accounts.",
    "CC-BY-4.0 by Forbidden Reupload", "CC-BY-4.0 Blocked Reselling This Hat", "CC-BY-4.0 Void Dark Reseller", "CC-BY-4.0. Blocked Out Hat",
    "Redistribution Prohibited. Textures are CC0.", "Do Not Redistribute. MIT", "Restricted. CC-BY-4.0 applies to the base mesh.",
    "Never share this file, even though it was CC0 before.", "Banned From Resale, CC-BY-4.0", "CC-BY-4.0. Reuploading elsewhere is theft.",
    "CC-BY-4.0 Only for friends", "CC-BY-4.0. Only for my patrons.", "CC-BY-4.0. Sharing Needs My Consent.", "CC-BY-4.0. Sharing requires a written yes.",
    "CC-BY-4.0. Reuploading Is Against My Terms.", "You can share it once I agree.", "CC-BY-4.0. Stop sharing this file.",
    "CC-BY-4.0. Keep this file to yourself.", "CC-BY-4.0. Licence terminated in 2024.", "MIT. Copies are for the buyer.", "CC-BY-4.0. Free to share by Blocked Studios.",
)
SENTENCES_NOT_UNDERSTOOD = (
    "This hat is licensed under CC-BY-4.0.", "Released under the MIT License by Sam Example.", "Licensed under the Apache License, Version 2.0.",
    "Dedicated to the public domain by its author.", "CC BY-SA 4.0. Share alike.",
    "CC-BY-4.0. Please credit Sam Example.", "CC0. You may copy, change and share it.", "You can freely share this hat with credit.",
    "This model may be redistributed.", "Redistribution is permitted.", "Free to use and share, also in games.", "CC-BY-4.0. Sharing is allowed.",
    "SIL Open Font License 1.1, see the readme.", "GPL-3.0-only, the source is on the site.", "Made by Sam Example in 2024, CC-BY-4.0",
    "CC-BY-NC 4.0. Commercial use prohibited.", "The Unlicense. No attribution required.", "CC-BY-4.0. Blender file included.",
    "MIT License. Comes with no warranty.", "CC0. Copying it is welcome.", "Dual licensed: MIT or Apache-2.0.", "CC-BY-4.0 by Void Studio.",
    "MIT License Void Star Hat", "CC-BY-4.0 Blocked Out Hat, by Void Studio (2024)", "CC-BY-ND 4.0. No derivatives.",
    "Mozilla Public License 2.0, with thanks to all testers.", "Zlib. Textures by Sam Example.",
)
SENTENCES_THAT_ALLOW = (
    "Creative Commons Attribution-ShareAlike 4.0 International", "CC-BY-4.0. Uploaded by Sam.", "Made by Sam Example, CC-BY-4.0", "CC-BY-4.0. Red Hat by Void Studio.",
    "MIT or Apache-2.0.", "CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)",
)


class ServingAddons(Server):
    def setUp(self):
        super().setUp()
        self.folder = new_folder()
        (self.folder / "First.vrm").write_bytes(GLB + b"a character")
        (self.folder / "Red-Hat.glb").write_bytes(HAT)
        (self.folder / "big_wave.VRMA").write_bytes(WAVE)
        (self.folder / "loose.glb").write_bytes(LOOSE)
        self.write_manifest(MANIFEST)
        self.use_folder(self.folder)

    def use_folder(self, folder):
        patch = unittest.mock.patch.dict(os.environ, {artybox_app.AVATAR_DIR_ENV: str(folder)})
        patch.start()
        self.addCleanup(patch.stop)

    def write_manifest(self, manifest):
        (self.folder / artybox_app.MANIFEST_NAME).write_text(manifest if isinstance(manifest, str) else json.dumps(manifest))

    def listing(self, headers=OWN_PAGE):
        status, body = self.request("GET", ADDONS, headers=headers)
        self.assertEqual(status, 200)
        self.assertNotIn(str(self.folder).encode(), body)
        return json.loads(body)

    def files(self, headers=OWN_PAGE):
        return [addon["file"] for addon in self.listing(headers)["addons"]]

    def fetched(self, file_name, headers=OWN_PAGE):
        return self.request("GET", f"{ADDONS}/{id_for(file_name)}", headers=headers)

    def licence_of_the_hat(self, **fields):
        self.write_manifest({**MANIFEST, "outfits": [{"id": "hat", "file": "Red-Hat.glb", **fields}]})
        self.manifests_written = getattr(self, "manifests_written", 0) + 1
        manifest = self.folder / artybox_app.MANIFEST_NAME
        own_time = manifest.stat().st_mtime_ns + self.manifests_written
        os.utime(manifest, ns=(own_time, own_time))
        return next((addon["licence"], addon["author"]) for addon in self.listing()["addons"] if addon["file"] == "Red-Hat.glb")

    def test_the_list_holds_items_and_animations_with_licence_author_and_manifest(self):
        self.assertEqual(self.listing(), {"addons": [WAVE_SHOWN, LOOSE_SHOWN, HAT_SHOWN], "skipped": [], "manifest": MANIFEST})

    def test_the_files_are_served_by_the_id_of_the_list(self):
        for file_name, data in (("Red-Hat.glb", HAT), ("big_wave.VRMA", WAVE)):
            for headers in ({}, OWN_PAGE):
                self.assertEqual(self.fetched(file_name, headers), (200, data))

    def test_list_and_file_are_private_and_the_file_has_its_type(self):
        for path, kind in ((ADDONS, "application/json"), (f"{ADDONS}/{id_for('Red-Hat.glb')}", "model/gltf-binary")):
            connection = http.client.HTTPConnection(*self.server.server_address, timeout=20)
            self.addCleanup(connection.close)
            connection.request("GET", path, headers={"Authorization": f"Bearer {brain.BRAIN_KEY}"})
            response = connection.getresponse()
            response.read()
            self.assertEqual((response.getheader("Content-Type"), response.getheader("Cache-Control")), (kind, "private, no-store"))

    def test_an_item_without_a_licence_goes_only_to_the_page_that_says_it_is_the_owners(self):
        self.assertEqual(self.fetched("loose.glb"), (200, LOOSE))
        for headers in ({}, {"X-ArtyBox-Own-Page": "0"}, {"X-ArtyBox-Own-Page": "true"}):
            with self.subTest(headers=headers):
                listed = self.listing(headers)
                self.assertEqual(listed["addons"], [WAVE_SHOWN, HAT_SHOWN])
                self.assertEqual(listed["skipped"], [LOOSE_HELD_BACK])
                status, body = self.fetched("loose.glb", headers)
                self.assertEqual(status, 404)
                self.assertNotIn(LOOSE, body)

    def test_every_address_needs_the_key_whatever_the_page_says(self):
        for path in (ADDONS, f"{ADDONS}/{id_for('Red-Hat.glb')}"):
            for key in ({}, {"Authorization": "Bearer wrong"}):
                status, body = self.request("GET", path, headers={**OWN_PAGE, **key}, authorised=False)
                self.assertEqual(status, 401)
                self.assertNotIn(b"Hat", body)
                self.assertNotIn(HAT, body)
            status, _ = self.request("GET", path, headers={**OWN_PAGE, "X-Arty-Other-Account": "1"})
            self.assertEqual(status, 403)

    def test_an_approved_device_gets_the_same_list(self):
        key = api_keys.make_device_key("Phone", "192.0.2.9")["api_key"]
        status, body = self.request("GET", ADDONS, headers={**OWN_PAGE, "Authorization": f"Bearer {key}"}, authorised=False)
        self.assertEqual((status, json.loads(body)), (200, self.listing()))

    def test_links_hidden_files_folders_and_other_files_are_neither_listed_nor_served(self):
        outside = new_folder()
        (outside / "secret.glb").write_bytes(OUTSIDE)
        (outside / "twice.glb").write_bytes(OUTSIDE)
        (self.folder / "linked.glb").symlink_to(outside / "secret.glb")
        os.link(outside / "twice.glb", self.folder / "hard.glb")
        (self.folder / ".hidden.glb").write_bytes(HAT)
        (self.folder / "folder.glb").mkdir()
        (self.folder / "folder.glb" / "inner.glb").write_bytes(HAT)
        (self.folder / "notes.txt").write_bytes(HAT)
        (self.folder / "empty.glb").write_bytes(b"")
        with self.assertLogs(brain.log, "WARNING"):
            listed = self.listing()
            self.assertEqual((listed["addons"], listed["skipped"]), ([WAVE_SHOWN, LOOSE_SHOWN, HAT_SHOWN], []))
            for name in ("linked.glb", "hard.glb", ".hidden.glb", "folder.glb", "inner.glb", "notes.txt", "empty.glb", "First.vrm",
                         artybox_app.MANIFEST_NAME):
                with self.subTest(name=name):
                    status, body = self.fetched(name)
                    self.assertEqual(status, 404)
                    self.assertNotIn(b"glTF", body)

    def test_a_path_is_never_taken_from_the_request_or_the_manifest(self):
        secret = new_folder() / "secret.glb"
        secret.write_bytes(OUTSIDE)
        outward = f"../{secret.parent.name}/{secret.name}"
        self.assertEqual((self.folder / outward).read_bytes(), OUTSIDE)
        self.write_manifest({**MANIFEST, "outfits": [{"id": "out", "file": outward, "licence": "CC0-1.0"},
                                                     {"id": "whole", "file": str(secret), "licence": "CC0-1.0"}]})
        self.assertNotIn(outward, self.files())
        wanted = id_for("Red-Hat.glb")
        for ending in (outward, outward.replace("/", "%2f"), outward.replace("..", "%2e%2e"), "Red-Hat.glb", "files/Red-Hat.glb", id_for(outward),
                       id_for(str(secret)), wanted.upper(), wanted + "0", wanted + "/x", ""):
            with self.subTest(ending=ending):
                status, body = self.request("GET", f"{ADDONS}/{ending}", headers=OWN_PAGE)
                self.assertNotIn(b"glTF", body)
                self.assertIn(status, (400, 404) if ending else (200, 400, 404))

    def test_a_file_of_the_wrong_type_or_too_large_is_named_and_the_others_stay(self):
        (self.folder / "page.glb").write_bytes(b"<!doctype html>")
        (self.folder / "short.vrma").write_bytes(b"glTF")
        (self.folder / "old.glb").write_bytes(b"glTF" + (1).to_bytes(4, "little") + b"version one")
        with (self.folder / "huge.glb").open("wb") as handle:
            handle.write(GLB)
            handle.truncate(artybox_app.MAX_FOLDER_AVATAR_BYTES + 1)
        with self.assertLogs(brain.log, "WARNING") as captured:
            listed = self.listing()
            for name in ("page.glb", "short.vrma", "old.glb", "huge.glb"):
                self.assertEqual(self.fetched(name)[0], 404, name)
        self.assertEqual(listed["addons"], [WAVE_SHOWN, LOOSE_SHOWN, HAT_SHOWN])
        self.assertEqual([(entry["name"], entry["reason"]) for entry in listed["skipped"]],
                         [("huge", "too big"), ("old", "wrong type"), ("page", "wrong type"), ("short", "wrong type")])
        self.assertNotIn(str(self.folder), "\n".join(captured.output))

    def test_a_file_that_cannot_be_read_is_named_and_the_others_stay(self):
        really_open = artybox_app.open_character

        def refuses_the_hat(found):
            if found.file == "Red-Hat.glb":
                raise PermissionError(13, "Permission denied")
            return really_open(found)

        with unittest.mock.patch.object(artybox_app, "open_character", refuses_the_hat), self.assertLogs(brain.log, "WARNING"):
            listed = self.listing()
        self.assertEqual(listed["addons"], [WAVE_SHOWN, LOOSE_SHOWN])
        self.assertEqual(listed["skipped"], [{"name": "Red Hat", "reason": "unreadable", "size": len(HAT)}])

    def test_wrong_files_never_push_good_ones_out_of_a_full_list(self):
        for number in range(3):
            (self.folder / f"a{number}.glb").write_bytes(b"not a model")
        with unittest.mock.patch.object(artybox_app, "MAX_LISTED_CHARACTERS", 3), self.assertLogs(brain.log, "WARNING"):
            self.assertEqual(self.files(), ["big_wave.VRMA", "loose.glb", "Red-Hat.glb"])

    def test_a_file_swapped_after_the_list_was_read_is_not_served(self):
        outside = new_folder() / "secret.glb"
        outside.write_bytes(OUTSIDE)
        hat = self.folder / "Red-Hat.glb"
        listed = artybox_addons.addon_by_id(id_for("Red-Hat.glb"), False)
        hat.write_bytes(b"<!doctype html>")
        self.assertIsNone(artybox_addons.open_addon(listed.found))
        hat.unlink()
        hat.symlink_to(outside)
        self.assertIsNone(artybox_addons.open_addon(listed.found))

    def test_every_file_that_was_looked_into_is_closed_again(self):
        (self.folder / "wrong.glb").write_bytes(b"no model at all")
        (self.folder / "broken.glb").write_bytes(GLB)
        opened, open_character = {}, artybox_app.open_character

        def opened_and_kept(found):
            handle = open_character(found)
            if found.path.name == "broken.glb":
                handle = unittest.mock.Mock(wraps=handle, read=unittest.mock.Mock(side_effect=OSError(5, "made-up fault")))
            opened[found.path.name] = handle
            return handle
        with unittest.mock.patch.object(artybox_app, "open_character", opened_and_kept), self.assertLogs("brain", "WARNING"):
            self.listing()
        self.assertLessEqual({"wrong.glb", "broken.glb", "Red-Hat.glb"}, set(opened))
        opened.pop("broken.glb").close.assert_called_once_with()
        self.assertEqual([name for name, handle in opened.items() if not handle.closed], [])

    def test_a_broken_manifest_leaves_every_item_with_an_unknown_licence(self):
        for broken in ("{not json", "[1, 2]", '{"a":' * 100_000 + "1" + "}" * 100_000, '{"name": "\\ud800"}'):
            self.write_manifest(broken)
            with self.assertLogs(brain.log, "WARNING"):
                listed = self.listing()
            self.assertIsNone(listed["manifest"])
            self.assertEqual([addon["licence"] for addon in listed["addons"]], ["licence unknown"] * 3)

    def test_a_folder_without_a_manifest_still_lists_its_files_to_the_owners_page(self):
        (self.folder / artybox_app.MANIFEST_NAME).unlink()
        listed = self.listing()
        self.assertIsNone(listed["manifest"])
        self.assertEqual([addon["licence"] for addon in listed["addons"]], ["licence unknown"] * 3)
        self.assertEqual(self.listing({})["addons"], [])

    def test_a_broken_manifest_entry_never_hides_the_others(self):
        self.write_manifest({**MANIFEST, "outfits": [None, 7, "hat", [], {"file": ["Red-Hat.glb"], "licence": "x"}, {"licence": "x"},
                                                     *MANIFEST["outfits"], {"file": "loose.glb", "licence": {"name": "x"}, "author": 5}]})
        self.assertEqual(self.listing()["addons"], [WAVE_SHOWN, LOOSE_SHOWN, HAT_SHOWN])

    def test_only_a_licence_that_says_something_counts(self):
        for licence in (None, "", "  ", 5, True, ["CC0-1.0"], "\u200b\u202e", "Licence unknown", "unknown", " LICENSE  UNKNOWN ",
                        "unknown license", "Unknown Licence", "none", "None", "n/a", " N/A "):
            with self.subTest(licence=licence):
                self.assertEqual(self.licence_of_the_hat(licence=licence, author="Sam Example"), ("licence unknown", "Sam Example"))
        self.assertEqual(self.licence_of_the_hat(license="CC-BY-4.0"), ("CC-BY-4.0", None))
        self.assertEqual(self.licence_of_the_hat(licence=" CC0\n1.0\u202e ", author="x" * 500), ("CC0 1.0", "x" * 200))

    def test_words_that_say_there_is_no_licence_never_count_as_one(self):
        for licence in ("no licence", "No  License", "-", "none", "?", "N/A", "\u200b unknown", "\u200bunknown", "\u2800", "un\u200bknown",
                        "unknown \ufeff", "\u3164unknown", "\u2060 - \u2060", "no\u200b licence", "?\ufe0f", "\u3164"):
            with self.subTest(licence=ascii(licence)):
                self.assertEqual(self.licence_of_the_hat(licence=licence, author="Sam Example"), ("licence unknown", "Sam Example"))
                self.assertNotIn("Red-Hat.glb", self.files({}))

    def test_only_words_that_allow_passing_it_on_count(self):
        self.assertEqual((len(MAY_IT_BE_PASSED_ON), len(dict(MAY_IT_BE_PASSED_ON))), (83, 83))
        for licence, may_be_passed_on in MAY_IT_BE_PASSED_ON:
            with self.subTest(licence=licence):
                self.assertEqual(self.licence_of_the_hat(licence=licence), (licence if may_be_passed_on else "licence unknown", None))
                self.assertEqual("Red-Hat.glb" in self.files({}), may_be_passed_on)

    def test_a_link_to_a_licence_counts_and_a_withdrawn_or_narrowed_one_does_not(self):
        links = ("https://creativecommons.org/licenses/by/4.0/", "http://www.apache.org/licenses/LICENSE-2.0", "https://opensource.org/licenses/MIT",
                 "CC Attribution 4.0", "CC-PDDC")
        lost = ("CC BY revoked", "CC BY 4.0 cancelled", "MIT expired", "MIT withdrawn", "May be shared within the company", "anything but MIT",
                "instead of MIT", "GPL-incompatible")
        self.assertEqual([artybox_addons.licence_among([licence]) for licence in links], list(links))
        self.assertEqual([artybox_addons.licence_among([licence]) for licence in lost], [None] * len(lost))

    def test_a_refusal_in_other_words_anywhere_in_the_text_allows_nothing(self):
        for refusal in ("CC-BY: redistribution disallowed", "MIT license: all sharing banned", "CC0, the author disallows sharing", "Sharing banned. MIT",
                        "The author forbids sharing, CC-BY-4.0", "MIT; the maker prohibits copies", "GPL-3.0, sharing restricted", "CC BY 4.0 (blocked)",
                        "MIT, unauthorised copies are illegal", "CC-BY-4.0, copies refused", "MIT, sharing dis\u200ballowed", "\uff42\uff41\uff4e\uff4e\uff45\uff44: MIT"):
            with self.subTest(refusal=ascii(refusal)):
                self.assertEqual(self.licence_of_the_hat(licence=refusal), ("licence unknown", None))
                self.assertNotIn("Red-Hat.glb", self.files({}))
        self.assertEqual(self.licence_of_the_hat(licence="MIT, made by Sam Banner"), ("MIT, made by Sam Banner", None))

    def test_a_rule_that_refuses_in_yet_other_words_allows_nothing(self):
        for refusal in ("CC-BY-4.0, prohibiting copies", "neither share nor copy, CC-BY-4.0", "CC-BY-4.0, neither share nor copy", "nothing may be shared",
                        "CC-BY-4.0, nothing may be shared", "CC-BY-4.0, forbidding copies", "CC-BY-4.0, denying all copies", "CC-BY-4.0, refusing all copies",
                        "CC-BY-4.0, restricting copies", "CC-BY-4.0, rejecting copies",
                        "CC-BY-4.0, nobody may be given a copy", "CC-BY-4.0, none may be shared",
                        "CC-BY-4.0, void", "CC-BY-4.0 is void", "CC0, the author rejects sharing", "CC0, copies are rejected", "CC-BY-4.0, we reject copies",
                        "CC-BY-4.0, copies are unlawful", "CC-BY-4.0, we deny copies", "CC-BY-4.0, the author denies copies", "CC-BY-4.0, sharing is impossible", "CC-BY-4.0, sharing is barred"):
            with self.subTest(refusal=refusal):
                self.assertEqual(self.licence_of_the_hat(licence=refusal), ("licence unknown", None))
                self.assertNotIn("Red-Hat.glb", self.files({}))

    def test_a_credit_names_the_item_itself_or_says_who_made_it(self):
        for licence, name in (("CC-BY 4.0, made by Void Studio", "Hat"), ("Red Hat by Banned Books, MIT", "Hat"), ("CC-BY-4.0, Blocked Out Hat by Void Studio", "Blocked Out Hat")):
            with self.subTest(licence=licence):
                self.assertEqual(self.licence_of_the_hat(licence=licence, name=name), (licence, None))
                self.assertIn("Red-Hat.glb", self.files({}))
        for licence in ("CC-BY 4.0 by Void Studio", "CC-BY-4.0 Blocked Out Hat", "MIT, by The Forbidden Planet", "MIT License Void Star Hat", "CC-BY-4.0 by Banned Books Studio",
                        "CC-BY-4.0, Blocked Out Hat by Void Studio", "Creative Commons Attribution 4.0 International Void Star Hat"):
            with self.subTest(licence=licence):
                self.assertEqual(self.licence_of_the_hat(licence=licence), ("licence unknown", None))

    def test_a_rule_that_looks_like_a_name_still_refuses(self):
        for refusal in ("CC-BY-4.0 Void", "CC-BY-4.0 Blocked", "CC-BY-4.0 Blocked Germany", "CC-BY-4.0 Blocked In Germany", "CC-BY-4.0 Void Where Prohibited",
                        "CC-BY-4.0 Forbidden Commercial Resale", "CC-BY-4.0 Blocked Pending Review", "CC-BY-4.0 Sharing Blocked Out Here",
                        "CC-BY-4.0 blocked out hat", "CC-BY-4.0 BLOCKED OUT HAT", "CC-BY-4.0, by Permission Only", "CC-BY-4.0 by Void Studio, sharing banned",
                        "CC-BY-4.0 by Sam Example Blocked", "CC-BY-4.0, blocked by Void Studio", "Sharing Blocked by Void Studio, MIT",
                        "CC-BY-4.0 Banned Across Europe", "CC-BY-4.0 Blocked Across Europe", "CC-BY-4.0 Forbidden Third Party Hosting", "CC-BY-4.0 Banned Books Hat",
                        "MIT by Forbidden Law", "CC-BY-4.0 by Void Studio Blocked In Germany"):
            with self.subTest(refusal=refusal):
                self.assertEqual(self.licence_of_the_hat(licence=refusal), ("licence unknown", None))

    def test_a_sentence_that_forbids_or_is_unclear_allows_nothing_and_a_clear_one_does(self):
        self.assertGreaterEqual(min(len(set(SENTENCES_THAT_FORBID)), len(set(SENTENCES_NOT_UNDERSTOOD))), 15)
        for licence, may_be_passed_on in (*((one, False) for one in (*SENTENCES_THAT_FORBID, *SENTENCES_NOT_UNDERSTOOD)), *((one, True) for one in SENTENCES_THAT_ALLOW)):
            with self.subTest(licence=licence):
                self.assertEqual(self.licence_of_the_hat(licence=licence), (licence if may_be_passed_on else "licence unknown", None))
                self.assertEqual("Red-Hat.glb" in self.files({}), may_be_passed_on)

    def test_words_on_commercial_use_next_to_a_licence_are_not_understood(self):
        for refusal in ("CC-BY-NC 4.0 (commercial use restricted)", "CC-BY-NC 4.0, commercial use is prohibited.", "CC-BY-NC 4.0: commercial use not allowed",
                        "CC-BY-NC 4.0, sharing and commercial use restricted", "CC-BY-NC 4.0, redistribution, commercial use prohibited",
                        "CC-BY-NC 4.0 (commercial use restricted to nobody)", "CC-BY-NC 4.0 (commercial use restricted), copies prohibited",
                        "CC-BY-NC 4.0, non-commercial use restricted", "CC-BY-NC 4.0, commercial use restricted and copies too"):
            with self.subTest(refusal=refusal):
                self.assertEqual(self.licence_of_the_hat(licence=refusal), ("licence unknown", None))

    def test_a_very_long_licence_is_read_quickly(self):
        for piece in ("Blocked Out Hat, ", "by Void Studio, ", "gpl 3 ", "CC-BY 4.0 ", "commercial use restricted ", "Void Out "):
            started = time.process_time()
            artybox_addons.licence_among([piece * (200_000 // len(piece))])
            with self.subTest(piece=piece):
                self.assertLess(time.process_time() - started, 2)

    def test_a_refusal_after_the_part_that_is_shown_still_counts(self):
        licence = f"CC-BY-4.0{', CC-BY-4.0' * 20}"
        self.assertGreater(len(licence), artybox_addons.MAX_STATED_CHARACTERS)
        self.assertEqual(self.licence_of_the_hat(licence=licence), (licence[:artybox_addons.MAX_STATED_CHARACTERS], None))
        self.assertEqual(self.licence_of_the_hat(licence=f"{licence}, no redistribution"), ("licence unknown", None))

    def test_invisible_letters_hide_neither_a_refusal_nor_a_licence(self):
        for unseen in ("\u200b", "\u034f", "\u115f", "\u2800", "\u3164", "\ufe0f", "\U000e0101"):
            with self.subTest(unseen=ascii(unseen)):
                self.assertEqual(self.licence_of_the_hat(licence=f"MIT, redistribution prohi{unseen}bited"), ("licence unknown", None))
                self.assertNotEqual(self.licence_of_the_hat(licence=f"M{unseen}IT")[0], "licence unknown")

    def test_a_name_nobody_knows_with_a_non_answer_in_it_allows_nothing(self):
        for licence in ("Unknown Worlds licence 2.0", "No Licence Fee 1.0", "None but the Brave licence", "Why? licence"):
            with self.subTest(licence=licence):
                self.assertEqual(self.licence_of_the_hat(licence=licence), ("licence unknown", None))

    def test_a_refusal_in_any_entry_wins_over_a_licence_in_another(self):
        for fields in ({"licence": "No redistribution", "license": "MIT"}, {"licence": "MIT", "license": "Proprietary"}):
            with self.subTest(fields=fields):
                self.assertEqual(self.licence_of_the_hat(**fields), ("licence unknown", None))
        self.assertEqual(self.licence_of_the_hat(licence="TBD", license="MIT"), ("MIT", None))

    def test_an_item_that_is_held_back_says_why(self):
        not_understood = "licence doesn't say it may be passed on: \"{}\" wasn't understood. Set the licence by its short name alone, such as CC-BY-4.0"
        for licence, reason in (("Proprietary", not_understood.format("Proprietary")), ("CC-BY-4.0. Weitergabe verboten.", not_understood.format("Weitergabe verboten")),
                                ("MIT, " + "x" * 90, not_understood.format("x" * 60 + "...")),
                                ("unknown", "licence unknown"), ("", "licence unknown"), (None, "licence unknown")):
            with self.subTest(licence=licence):
                self.licence_of_the_hat(licence=licence)
                self.assertIn({"name": "Red Hat", "reason": reason, "size": len(HAT)}, self.listing({})["skipped"])
                self.assertNotIn("Red Hat", [entry["name"] for entry in self.listing()["skipped"]])
                self.assertEqual((self.fetched("Red-Hat.glb", {})[0], self.fetched("Red-Hat.glb")), (404, (200, HAT)))

    def test_no_answer_is_no_licence_however_it_is_written(self):
        self.assertGreaterEqual(len(set(NON_ANSWERS)), 25)
        for licence in NON_ANSWERS:
            with self.subTest(licence=licence):
                self.assertEqual(self.licence_of_the_hat(licence=licence, author="Sam Example"), ("licence unknown", "Sam Example"))
                self.assertNotIn("Red-Hat.glb", self.files({}))

    def test_a_copyright_sign_allows_nothing_and_is_no_licence(self):
        for licence in ALLOWS_NOTHING:
            with self.subTest(licence=licence):
                self.assertEqual(self.licence_of_the_hat(licence=licence), ("licence unknown", None))
                self.assertNotIn("Red-Hat.glb", self.files({}))

    def test_a_creative_commons_or_public_domain_sign_allows_passing_it_on_so_it_counts(self):
        for licence in SIGNS_THAT_ALLOW_SOMETHING:
            with self.subTest(licence=ascii(licence)):
                self.assertEqual(self.licence_of_the_hat(licence=licence), (licence, None))
                self.assertIn("Red-Hat.glb", self.files({}))

    def test_a_copyright_line_with_a_licence_after_it_is_not_understood(self):
        for licence in ("\u00a9 2024 Sam Example, CC-BY-4.0", "Copyright 2024, MIT", "(c) 2024 GPL-3.0"):
            with self.subTest(licence=licence):
                self.assertEqual(self.licence_of_the_hat(licence=licence), ("licence unknown", None))

    def test_a_real_licence_name_counts(self):
        self.assertGreaterEqual(len(set(REAL_LICENCES)), 15)
        for licence in REAL_LICENCES:
            with self.subTest(licence=licence):
                self.assertEqual(self.licence_of_the_hat(licence=licence), (licence, None))
                self.assertIn("Red-Hat.glb", self.files({}))

    def test_an_author_whose_name_is_also_a_non_answer_keeps_it(self):
        for author in ("Na", "Nil", "No"):
            with self.subTest(author=author):
                self.assertEqual(self.licence_of_the_hat(licence="MIT", author=author), ("MIT", author))

    def test_no_folder_a_missing_one_and_an_empty_one_list_nothing(self):
        empty = new_folder()
        for folder in ("", empty, empty / "gone"):
            with self.subTest(folder=folder):
                self.use_folder(folder)
                self.assertEqual(self.listing(), {"addons": [], "skipped": [], "manifest": None})
                self.assertEqual(self.fetched("Red-Hat.glb")[0], 404)

    def test_a_folder_that_cannot_be_read_is_a_503_without_its_place(self):
        with unittest.mock.patch.object(artybox_app, "plain_files", side_effect=PermissionError(13, "no", str(self.folder))), \
                self.assertLogs(brain.log, "ERROR"):
            for path in (ADDONS, f"{ADDONS}/{id_for('Red-Hat.glb')}"):
                status, body = self.request("GET", path, headers=OWN_PAGE)
                self.assertEqual(status, 503)
                self.assertNotIn(str(self.folder).encode(), body)

    def test_an_item_whose_licence_says_there_is_none_goes_only_to_the_owners_page(self):
        for licence in ("unknown license", "none", "n/a"):
            with self.subTest(licence=licence):
                self.licence_of_the_hat(licence=licence)
                self.assertNotIn("Red-Hat.glb", self.files({}))
                self.assertEqual(self.fetched("Red-Hat.glb", {})[0], 404)

    def opened_by(self, work) -> list[str]:
        opened = []
        really_open = artybox_app.open_character

        def noted(found):
            opened.append(found.path.name)
            return really_open(found)

        with unittest.mock.patch.object(artybox_app, "open_character", noted):
            work()
        return sorted(opened)

    def test_the_files_are_opened_for_the_first_list_and_not_again(self):
        self.assertEqual(self.opened_by(self.listing), ["Red-Hat.glb", "big_wave.VRMA", "loose.glb"])
        self.assertEqual(self.opened_by(lambda: (self.listing(), self.listing({}))), [])
        self.assertEqual(self.opened_by(lambda: self.fetched("Red-Hat.glb")), ["Red-Hat.glb"])

    def test_only_what_changed_is_opened_again(self):
        self.listing()
        (self.folder / "scarf.glb").write_bytes(GLB + b"a scarf")
        self.assertEqual(self.opened_by(self.listing), ["scarf.glb"])
        (self.folder / "loose.glb").write_bytes(b"<!doctype html>")
        with self.assertLogs(brain.log, "WARNING"):
            self.assertEqual(self.opened_by(lambda: self.assertNotIn("loose.glb", self.files())), ["loose.glb"])
        (self.folder / "scarf.glb").unlink()
        self.assertNotIn("scarf.glb", self.files())
        self.write_manifest({**MANIFEST, "outfits": []})
        self.assertNotIn("Red-Hat.glb", self.files({}))

    def test_new_content_of_the_same_size_with_the_old_modified_time_is_noticed(self):
        hat, manifest = self.folder / "Red-Hat.glb", self.folder / artybox_app.MANIFEST_NAME
        for path, content, shows in ((hat, b"x" * len(HAT), lambda: "Red-Hat.glb" not in self.files()),
                                     (manifest, json.dumps(MANIFEST).replace("CC-BY-4.0", "CC-BY-3.0").encode(),
                                      lambda: self.listing()["manifest"]["outfits"][0]["licence"] == "CC-BY-3.0")):
            with self.subTest(name=path.name):
                self.listing()
                before = path.stat()
                time.sleep(PAST_A_CLOCK_TICK)
                path.write_bytes(content)
                os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
                after = path.stat()
                self.assertEqual((after.st_ino, after.st_size, after.st_mtime_ns), (before.st_ino, before.st_size, before.st_mtime_ns))
                self.assertTrue(shows())

    def test_each_of_the_files_times_alone_shows_a_change(self):
        info = {"st_ino": 1, "st_size": 2, "st_mtime_ns": 3, "st_ctime_ns": 4}
        for changed in info:
            with self.subTest(changed=changed):
                self.assertNotEqual(artybox_app.file_state(types.SimpleNamespace(**info)),
                                    artybox_app.file_state(types.SimpleNamespace(**{**info, changed: 9})))

    def test_a_file_that_was_still_being_copied_is_listed_once_it_is_whole(self):
        with (self.folder / "scarf.glb").open("wb") as handle:
            handle.write(GLB[:5])
            handle.flush()
            with self.assertLogs(brain.log, "WARNING"):
                self.assertNotIn("scarf.glb", self.files())
            handle.write(GLB[5:] + b"a scarf")
        self.assertEqual(next(entry["size"] for entry in self.listing()["addons"] if entry["file"] == "scarf.glb"), len(GLB + b"a scarf"))

    def test_a_bad_file_is_logged_once_however_often_the_list_is_asked_for(self):
        (self.folder / "page.glb").write_bytes(b"<!doctype html>")
        os.link(self.folder / "First.vrm", self.folder / "hard.glb")
        with (self.folder / "huge.glb").open("wb") as handle:
            handle.truncate(artybox_app.MAX_FOLDER_AVATAR_BYTES + 1)
        with self.assertLogs(brain.log, "WARNING") as captured:
            self.listing()
            self.fetched("page.glb")
            (self.folder / "scarf.glb").write_bytes(GLB + b"a scarf")
            self.assertIn("scarf.glb", self.files())
        for name in ("page.glb", "hard.glb", "huge.glb"):
            self.assertEqual(sum(name in line for line in captured.output), 1, name)

    def refusing(self, file_name):
        really_open = os.open
        refused = []

        def opened(path, *rest, **named):
            if Path(path).name == file_name:
                refused.append(file_name)
                raise OSError(errno.EIO, "Input/output error")
            return really_open(path, *rest, **named)

        return refused, unittest.mock.patch.object(artybox_app.os, "open", opened)

    def test_a_list_that_could_not_be_read_once_is_read_again_at_the_next_question(self):
        _, broken = self.refusing(artybox_app.MANIFEST_NAME)
        with broken, self.assertLogs(brain.log, "WARNING"):
            listed = self.listing({})
        self.assertEqual((listed["addons"], listed["manifest"]), ([], None))
        listed = self.listing({})
        self.assertEqual((listed["addons"], listed["manifest"]), ([WAVE_SHOWN, HAT_SHOWN], MANIFEST))

    def test_an_item_that_could_not_be_read_once_is_read_again_at_the_next_question(self):
        _, broken = self.refusing("Red-Hat.glb")
        with broken, self.assertLogs(brain.log, "WARNING"):
            self.assertEqual(self.files(), ["big_wave.VRMA", "loose.glb"])
        self.assertEqual(self.opened_by(lambda: self.assertIn("Red-Hat.glb", self.files())), ["Red-Hat.glb"])
        self.assertEqual(self.opened_by(self.listing), [])

    def test_a_read_that_keeps_failing_is_tried_each_time_and_logged_once(self):
        for file_name in (artybox_app.MANIFEST_NAME, "Red-Hat.glb"):
            os.utime(self.folder / file_name)
            refused, broken = self.refusing(file_name)
            with self.subTest(file_name=file_name), broken, self.assertLogs(brain.log, "WARNING") as captured:
                for _ in range(3):
                    self.listing()
                self.assertEqual((len(refused), len(captured.output)), (3, 1))
            self.listing()

    def test_a_wrong_list_is_not_read_again_until_it_changes(self):
        self.write_manifest("{not json")
        really_read = artybox_app.json.loads
        with self.assertLogs(brain.log, "WARNING") as captured, \
                unittest.mock.patch.object(artybox_app.json, "loads", side_effect=really_read) as read:
            for _ in range(3):
                self.assertEqual(self.request("GET", ADDONS, headers=OWN_PAGE)[0], 200)
            self.assertEqual((read.call_count, len(captured.output)), (1, 1))
        self.write_manifest(MANIFEST)
        self.assertEqual(self.listing()["manifest"], MANIFEST)

    def test_a_wrong_file_is_not_read_again_because_another_one_can_not_be_read(self):
        self.write_manifest("{not json")
        (self.folder / "page.glb").write_bytes(b"<!doctype html>")
        refused, broken = self.refusing("Red-Hat.glb")
        really_read, opened = artybox_app.json.loads, []
        with broken, self.assertLogs(brain.log, "WARNING"), \
                unittest.mock.patch.object(artybox_app.json, "loads", side_effect=really_read) as read:
            for _ in range(3):
                opened += self.opened_by(lambda: self.request("GET", ADDONS, headers=OWN_PAGE))
        self.assertEqual((read.call_count, opened.count("page.glb"), len(refused)), (1, 1, 3))

    def held_reading(self):
        is_reading, may_go_on, opened = threading.Event(), threading.Event(), []
        self.addCleanup(may_go_on.set)

        def slow_and_failing(found):
            opened.append(found.path.name)
            is_reading.set()
            self.assertTrue(may_go_on.wait(MOST_SECONDS_TO_WAIT))
            raise OSError(errno.EIO, "Input/output error")

        return is_reading, may_go_on, opened, unittest.mock.patch.object(artybox_app, "open_character", slow_and_failing)

    def names_read(self):
        return [addon.found.path.name for addon in artybox_addons.current_reading(self.folder).addons]

    def test_while_one_reads_again_the_others_get_the_last_known_list_at_once(self):
        _, broken = self.refusing("Red-Hat.glb")
        with broken, self.assertLogs(brain.log, "WARNING"):
            self.names_read()
        is_reading, may_go_on, opened, held = self.held_reading()
        with held, ThreadPoolExecutor(5) as pool:
            reader = pool.submit(self.names_read)
            self.assertTrue(is_reading.wait(MOST_SECONDS_TO_WAIT))
            others = [pool.submit(self.names_read) for _ in range(4)]
            try:
                self.assertEqual([other.result(MOST_SECONDS_TO_WAIT / 5) for other in others], [["big_wave.VRMA", "loose.glb"]] * 4)
                self.assertFalse(reader.done())
            finally:
                may_go_on.set()
            self.assertEqual(reader.result(MOST_SECONDS_TO_WAIT), ["big_wave.VRMA", "loose.glb"])
        self.assertEqual(opened, ["Red-Hat.glb"])

    def test_with_no_list_of_this_folder_yet_the_others_wait_for_the_one_reader(self):
        is_reading, may_go_on, opened, held = self.held_reading()
        with held, self.assertLogs(brain.log, "WARNING"), ThreadPoolExecutor(4) as pool:
            askers = [pool.submit(artybox_addons.current_reading, self.folder) for _ in range(4)]
            self.assertTrue(is_reading.wait(MOST_SECONDS_TO_WAIT))
            time.sleep(PAST_A_CLOCK_TICK)
            self.assertEqual([asker.done() for asker in askers], [False] * 4)
            may_go_on.set()
            found = [asker.result(MOST_SECONDS_TO_WAIT) for asker in askers]
        self.assertEqual([reading.state.folder for reading in found], [self.folder] * 4)
        self.assertEqual(sorted(opened), ["Red-Hat.glb", "big_wave.VRMA", "loose.glb"])

    @contextlib.contextmanager
    def while_a_slow_file_is_read(self, change_before=lambda: None):
        self.listing()
        (self.folder / "scarf.glb").write_bytes(GLB + b"a scarf")
        change_before()
        is_reading, may_go_on = threading.Event(), threading.Event()
        self.addCleanup(may_go_on.set)
        really_open = artybox_app.open_character

        def slow_for_the_scarf(found):
            if found.path.name == "scarf.glb":
                is_reading.set()
                may_go_on.wait(MOST_SECONDS_TO_WAIT)
            return really_open(found)
        with unittest.mock.patch.object(artybox_app, "open_character", slow_for_the_scarf), ThreadPoolExecutor(1) as pool:
            reader = pool.submit(lambda: [addon.found.path.name for addon in artybox_addons.current_addons(False).listed])
            self.assertTrue(is_reading.wait(MOST_SECONDS_TO_WAIT))
            try:
                yield lambda: (may_go_on.set(), reader.result(MOST_SECONDS_TO_WAIT))[1]
            finally:
                may_go_on.set()

    def test_an_unchanged_item_is_listed_and_served_while_a_slow_file_is_read(self):
        with self.while_a_slow_file_is_read():
            self.assertEqual(self.files({}), ["big_wave.VRMA", "Red-Hat.glb"])
            self.assertEqual(self.fetched("Red-Hat.glb", {}), (200, HAT))

    def test_a_licence_withdrawn_while_a_slow_file_is_read_counts_at_once(self):
        with self.while_a_slow_file_is_read() as read_to_the_end:
            self.without_the_hats_licence()
            self.assertNotIn("Red-Hat.glb", self.files({}))
            self.assertEqual(self.fetched("Red-Hat.glb", {})[0], 404)
            self.assertIsNone(self.listing({})["manifest"])
            self.assertNotIn("Red-Hat.glb", read_to_the_end())
        self.assertEqual(self.files({}), ["big_wave.VRMA"])

    def test_a_licence_withdrawn_just_before_a_slow_read_costs_only_that_item(self):
        with self.while_a_slow_file_is_read(self.without_the_hats_licence):
            self.assertEqual(self.files({}), ["big_wave.VRMA"])
            self.assertEqual(self.fetched("Red-Hat.glb", {})[0], 404)
            self.assertEqual(self.fetched("big_wave.VRMA", {}), (200, WAVE))

    def test_a_file_removed_or_changed_while_a_slow_file_is_read_is_left_out_at_once(self):
        hat = self.folder / "Red-Hat.glb"

        def same_size_and_time():
            before = hat.stat()
            time.sleep(PAST_A_CLOCK_TICK)
            hat.write_bytes(GLB + b"another thing"[:len(HAT) - len(GLB)])
            os.utime(hat, ns=(before.st_atime_ns, before.st_mtime_ns))
        for change in (hat.unlink, lambda: hat.write_bytes(HAT + b"more"), same_size_and_time):
            hat.write_bytes(HAT)
            (self.folder / "scarf.glb").unlink(missing_ok=True)
            with self.subTest(change=change), self.while_a_slow_file_is_read() as read_to_the_end:
                change()
                self.assertEqual(self.files({}), ["big_wave.VRMA"])
                self.assertEqual(self.fetched("Red-Hat.glb", {})[0], 404)
                self.assertEqual(read_to_the_end(), ["big_wave.VRMA"])

    def test_a_removed_file_is_not_named_as_skipped_while_a_slow_file_is_read(self):
        page = self.folder / "page.glb"
        page.write_bytes(b"<!doctype html>")
        with self.assertLogs(brain.log, "WARNING"), self.while_a_slow_file_is_read():
            self.assertEqual([entry["name"] for entry in self.listing()["skipped"]], ["page"])
            page.unlink()
            self.assertEqual(self.listing()["skipped"], [])

    def test_a_folder_that_hangs_holds_up_no_newly_chosen_one(self):
        chosen = new_folder()
        (chosen / "cap.glb").write_bytes(HAT)
        with self.while_a_slow_file_is_read() as read_to_the_end, ThreadPoolExecutor(1) as pool:
            other = pool.submit(lambda: [addon.found.path.name for addon in artybox_addons.current_reading(chosen).addons])
            try:
                self.assertEqual(other.result(MOST_SECONDS_TO_WAIT / 5), ["cap.glb"])
            finally:
                read_to_the_end()
            with unittest.mock.patch.object(artybox_app, "open_character", side_effect=AssertionError("read again")):
                self.assertEqual([addon.found.path.name for addon in artybox_addons.current_reading(chosen).addons], ["cap.glb"])

    def test_a_reader_that_breaks_lets_the_next_one_read(self):
        with unittest.mock.patch.object(artybox_app, "plain_files", side_effect=PermissionError(13, "no")), self.assertRaises(PermissionError):
            self.names_read()
        with ThreadPoolExecutor(1) as pool:
            self.assertEqual(pool.submit(self.names_read).result(MOST_SECONDS_TO_WAIT), ["big_wave.VRMA", "loose.glb", "Red-Hat.glb"])

    def test_a_file_deleted_while_the_list_is_read_is_left_out_without_a_word(self):
        really_open = artybox_app.open_character

        def deleted_first(found):
            if found.path.name == "Red-Hat.glb":
                found.path.unlink()
            return really_open(found)

        with unittest.mock.patch.object(artybox_app, "open_character", deleted_first), self.assertNoLogs(brain.log, "WARNING"):
            listed = self.listing()
        self.assertEqual((listed["addons"], listed["skipped"]), ([WAVE_SHOWN, LOOSE_SHOWN], []))

    def test_a_file_deleted_before_its_size_is_read_never_costs_the_whole_list(self):
        really_listable = artybox_app.is_listable

        def deleted_after(entry, suffixes):
            is_wanted = really_listable(entry, suffixes)
            if entry.name in ("Red-Hat.glb", "First.vrm"):
                Path(entry.path).unlink(missing_ok=True)
            return is_wanted

        with unittest.mock.patch.object(artybox_app, "is_listable", deleted_after):
            listed = self.listing()
            self.assertEqual((listed["addons"], listed["skipped"]), ([WAVE_SHOWN, LOOSE_SHOWN], []))
            (self.folder / "First.vrm").write_bytes(GLB + b"a character")
            self.assertEqual(self.request("GET", "/v1/artybox/characters")[0], 200)

    def test_an_unreadable_file_is_a_404_by_its_id_and_not_a_503(self):
        really_open = artybox_app.open_character

        def refuses_the_hat(found):
            if found.file == "Red-Hat.glb":
                raise PermissionError(13, "Permission denied")
            return really_open(found)

        with unittest.mock.patch.object(artybox_app, "open_character", refuses_the_hat), self.assertLogs(brain.log, "WARNING"):
            self.assertEqual(self.fetched("Red-Hat.glb")[0], 404)

    def test_what_is_not_an_id_is_refused_before_the_folder_is_read(self):
        wanted = id_for("Red-Hat.glb")
        with unittest.mock.patch.object(artybox_addons, "current_addons", side_effect=AssertionError("the folder was read")):
            for other in ("", wanted[:-1], wanted + "0", wanted.upper(), wanted + "\n", "g" * 16, "Red-Hat.glb", ".."):
                with self.subTest(other=other):
                    self.assertIsNone(artybox_addons.addon_by_id(other, True))

    def test_each_list_holds_200_entries_and_the_next_one_is_not_served(self):
        for number in range(201):
            (self.folder / f"b{number:03}.glb").write_bytes(GLB)
            (self.folder / f"a{number:03}.glb").write_bytes(b"not a model")
        with self.assertLogs(brain.log, "WARNING"):
            listed = self.listing()
        self.assertEqual([entry["file"] for entry in listed["addons"]], [f"b{number:03}.glb" for number in range(200)])
        self.assertEqual([entry["name"] for entry in listed["skipped"]], [f"a{number:03}" for number in range(200)])
        self.assertEqual((self.fetched("b199.glb")[0], self.fetched("b200.glb")[0]), (200, 404))

    def test_the_type_is_looked_at_again_when_the_file_is_fetched(self):
        really_find = artybox_addons.addon_by_id

        def swapped_after(wanted, for_own_page):
            found = really_find(wanted, for_own_page)
            found.found.path.write_bytes(b"<!doctype html>")
            return found

        with unittest.mock.patch.object(artybox_addons, "addon_by_id", swapped_after):
            status, body = self.fetched("Red-Hat.glb")
        self.assertEqual(status, 404)
        self.assertNotIn(b"doctype", body)

    def fetched_while(self, change, headers):
        really_open, changes = os.open, [change]

        def changed_first(path, *rest, **named):
            if Path(path).name == "Red-Hat.glb" and changes:
                changes.pop()()
            return really_open(path, *rest, **named)

        self.listing()
        with unittest.mock.patch.object(artybox_app.os, "open", changed_first):
            fetched = self.fetched("Red-Hat.glb", headers)
        self.assertEqual(changes, [])
        return fetched

    def test_only_the_file_that_was_checked_is_served_when_opening_it_takes_long(self):
        hat, new_hat = self.folder / "Red-Hat.glb", GLB + b"a new hat, not to be passed on"

        def replace_it():
            (self.folder / "new").write_bytes(new_hat)
            (self.folder / "new").replace(hat)

        for change, headers in (((replace_it, self.without_the_hats_licence), {}), ((replace_it,), {}), ((replace_it,), OWN_PAGE),
                                ((lambda: hat.write_bytes(new_hat),), {}), ((self.without_the_hats_licence,), {})):
            hat.write_bytes(HAT)
            self.write_manifest(MANIFEST)
            with self.subTest(changes=len(change), headers=headers):
                status, body = self.fetched_while(lambda: [step() for step in change], headers)
                self.assertEqual(status, 404)
                self.assertNotIn(b"glTF", body)
        self.write_manifest(MANIFEST)
        self.assertEqual(self.fetched_while(lambda: None, {}), (200, HAT))
        replace_it()
        self.assertEqual(self.fetched("Red-Hat.glb", {}), (200, new_hat))

    def without_the_hats_licence(self):
        self.write_manifest({**MANIFEST, "outfits": [{"id": "hat", "file": "Red-Hat.glb"}]})

    def test_the_characters_stay_as_they_were(self):
        status, body = self.request("GET", "/v1/artybox/characters")
        self.assertEqual((status, [entry["file"] for entry in json.loads(body)["characters"]]), (200, ["First.vrm"]))


if __name__ == "__main__":
    unittest.main()
