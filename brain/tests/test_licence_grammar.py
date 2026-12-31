import json
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "brain"))

import licence_grammar  # noqa: E402

NAMES = ["Red Hat", "Winter Outfit"]
UNDERSTOOD = (
    "MIT", "mit", "The MIT Licence", "(MIT)", "MIT-0", "CC0", "CC0-1.0", "CC0 1.0 Universal", "CC", "\U0001f16d", "\U0001f16d BY", "\U0001f16e", "\U0001f10d",
    "CC-BY-4.0", "CC-BY-4.0.", "cc by 4.0", "CC-BY 4", "CC\u2011BY\u20114.0", "CC BY-NC-SA 4.0", "CC Attribution 4.0", "CC-PDDC",
    "CC BY SA 4.0", "Public Domain Mark 1.0", "MIT No Attribution", "CC0 1.0 Universal Public Domain Dedication", "CC0 1.0 Universal (CC0 1.0) Public Domain Dedication",
    "Creative Commons Attribution-ShareAlike 4.0 International", "Creative Commons Attribution 4.0 International Public License",
    "Creative Commons Attribution-NonCommercial-NoDerivatives 4.0 International License", "Creative Commons Attribution 4.0 International (CC BY 4.0)",
    "Apache-2.0", "Apache License, Version 2.0", "GPL-3.0-or-later", "GPLv3+", "GNU General Public License v3.0 or later", "LGPL-2.1", "AGPL-3.0-only",
    "BSD-3-Clause", "3-Clause BSD License", "0BSD", "ISC", "zlib License", "The Unlicense", "WTFPL", "Mozilla Public License 2.0", "SIL Open Font License 1.1",
    "EUPL-1.2", "BSL-1.0", "Boost Software License 1.0", "Artistic License 2.0", "EPL-2.0", "Free Art License 1.3", "Public Domain", "No rights reserved",
    "MIT or Apache-2.0", "MIT OR Apache-2.0", "(MIT OR Apache-2.0)", "MIT/Apache-2.0", "MIT, ISC and Zlib", "CC-BY-4.0, CC0, or MIT", "MIT\nApache-2.0",
    "https://creativecommons.org/licenses/by/4.0/", "https://creativecommons.org/licenses/by-sa/4.0/deed.de", "http://www.apache.org/licenses/LICENSE-2.0",
    "CC-BY-4.0 https://creativecommons.org/licenses/by/4.0/", "CC BY (https://creativecommons.org/licenses/by/4.0/legalcode).",
    "MIT, https://opensource.org/licenses/MIT", "GPL-3.0, https://www.gnu.org/licenses/gpl-3.0.html", "CC0 https://creativecommons.org/publicdomain/zero/1.0/",
    "CC-BY-4.0. Uploaded by Sam.", "CC-BY-4.0. Uploaded by Sam", "CC-BY-4.0, made by Sam Example", "CC-BY-4.0 made by Zo\u00eb Example", "Made by Sam, CC-BY-4.0.",
    "CC-BY-4.0. Red Hat by Sam Example.", "Red Hat by Sam Example, CC-BY-4.0", "\"Winter Outfit\" by Sam. CC0", "CC-BY-4.0 https://creativecommons.org/licenses/by/4.0/ Made by Sam.",
)
NOT_UNDERSTOOD = (
    ("Redistribution allowed after payment.", "Redistribution allowed after payment."), ("Sharing is allowed for patrons.", "Sharing is allowed for patrons."),
    ("Formerly CC-BY-4.0.", "Formerly CC-BY-4.0."), ("CC-BY-4.0. Weitergabe verboten.", "Weitergabe verboten"),
    ("CC-BY-4.0. F\u043erbidden", "F\u043erbidden"), ("F\u043erbidden", "F\u043erbidden"), ("CC-BY-4.0, partage interdit", "partage interdit"),
    ("MIT. Prohibida su distribuci\u00f3n.", "Prohibida su distribuci\u00f3n"), ("CC0. Vietato condividere", "Vietato condividere"),
    ("CC-BY-4.0. Verspreiden is niet toegestaan.", "Verspreiden is niet toegestaan"), ("CC-BY-4.0. \u0420\u0430\u0441\u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0435\u043d\u0438\u0435 \u0437\u0430\u043f\u0440\u0435\u0449\u0435\u043d\u043e.", "\u0420\u0430\u0441\u043f\u0440\u043e\u0441\u0442\u0440\u0430\u043d\u0435\u043d\u0438\u0435 \u0437\u0430\u043f\u0440\u0435\u0449\u0435\u043d\u043e"),
    ("CC-BY-4.0\u3002\u7981\u6b62\u8f6c\u8f7d", "\u3002\u7981\u6b62\u8f6c\u8f7d"), ("CC-BY-4.0 nur f\u00fcr Freunde", "nur f\u00fcr Freunde"),
    ("Redistribution allowed", "Redistribution allowed"), ("Free to share", "Free to share"), ("You may share it", "You may share it"),
    ("CC-BY-4.0. Sharing is allowed.", "Sharing is allowed"), ("CC-BY-4.0. Share alike.", "Share alike"), ("CC-BY-4.0. Please credit Sam.", "Please credit Sam"),
    ("CC-BY-4.0 until 2025", "until 2025"), ("CC-BY-4.0 (old version)", "(old version)"), ("CC-BY-4.0 for patrons", "for patrons"), ("CC-BY-4.0 soon", "soon"),
    ("CC-BY-4.0?", "?"), ("CC-BY-4.0!", "!"), ("CC-BY-4.0,", ","), ("CC-BY-4.0. .", ". ."), ("CC-BY-4.0...", "..."), ("MIT or", "or"), ("or MIT", "or MIT"), ("MIT,, ISC", "ISC"),
    ("not MIT", "not MIT"), ("MIT not", "not"), ("MITs", "MITs"), ("MIT\u0430", "\u0430"), ("\u041cIT", "\u041cIT"), ("M\u0131T", "M\u0131T"), ("Commit", "Commit"),
    ("MIT 2.0", "2.0"), ("CC-BY-9.0", "CC-BY-9.0"), ("CC-BY-4.0.1", "CC-BY-4.0.1"), ("Apache-3.0", "Apache-3.0"), ("CC-BY-XX", "CC-BY-XX"), ("BSL 1.1", "BSL 1.1"),
    ("BSL", "BSL"), ("Artistic", "Artistic"), ("AFL", "AFL"), ("MIT or Proprietary", "or Proprietary"), ("MIT and a fee", "and a fee"), ("MIT & ISC", "& ISC"),
    ("MIT (ISC", "MIT (ISC"), ("((MIT))", "((MIT))"), ("(MIT (ISC)", "(MIT (ISC)"), ("MIT)", ")"), ("(MIT", "(MIT"), ("GPL-3.0 with exceptions", "with exceptions"), ("MIT with permission", "with permission"),
    ("Dual licensed: MIT or ISC", "Dual licensed: MIT or ISC"), ("Licence: MIT", "Licence: MIT"), ("\u00a9 2024 Sam, MIT", "\u00a9 2024 Sam, MIT"),
    ("VRM Public License 1.0", "VRM Public License 1.0"), ("Proprietary", "Proprietary"), ("All rights reserved", "All rights reserved"),
    ("https://example.test/licenses/by/4.0/", "https://example.test/licenses/by/4.0/"), ("https://creativecommons.org/", "https://creativecommons.org/"),
    ("https://creativecommons.org.example.test/licenses/by/4.0/", "https://creativecommons.org.example.test/licenses/by/4.0/"),
    ("CC-BY-4.0 https://creativecommons.org/licenses/by/4.0/?but=no", "https://creativecommons.org/licenses/by/4.0/?but=no"),
    ("CC-BY-4.0 https://creativecommons.org/licenses/by-nd/4.0/", "https://creativecommons.org/licenses/by-nd/4.0/"),
    ("CC-BY-4.0 https://creativecommons.org/licenses/by/3.0/", "https://creativecommons.org/licenses/by/3.0/"),
    ("MIT https://opensource.org/licenses/NotOne", "https://opensource.org/licenses/NotOne"), ("CC-BY-4.0 https://example.test", "https://example.test"),
    ("Made by Sam", "Made by Sam"), ("Made by Sam.", "Made by Sam."), ("CC-BY-4.0 by Sam", "by Sam"), ("CC-BY-4.0 by Permission Only", "by Permission Only"),
    ("Sharing Blocked by Void Studio, MIT", "Sharing Blocked by Void Studio, MIT"), ("CC-BY-4.0. Sharing forbidden by Sam.", "Sharing forbidden by Sam"),
    ("CC-BY-4.0. Blue Hat by Sam", "Blue Hat by Sam"), ("CC-BY-4.0. Red Hat", "Red Hat"), ("CC-BY-4.0. Red Hat by Sam for patrons", "Red Hat by Sam for patrons"),
    ("CC-BY-4.0. Uploaded by Sam without permission", "Uploaded by Sam without permission"), ("CC-BY-4.0. Uploaded by Sam Without Permission", "Uploaded by Sam Without Permission"),
    ("CC-BY-4.0. Uploaded by mistake.", "Uploaded by mistake"), ("CC-BY-4.0. UPLOADED BY MISTAKE", "UPLOADED BY MISTAKE"), ("CC-BY-4.0. Uploaded by S\u0430m.", "Uploaded by S\u0430m"),
    ("CC-BY-4.0. Uploaded by \u7981\u6b62\u8f6c\u8f7d", "Uploaded by \u7981\u6b62\u8f6c\u8f7d"), ("CC-BY-4.0. Uploaded by No Reuploads", "Uploaded by No Reuploads"),
    ("CC-BY-4.0. Uploaded by Sam Only", "Uploaded by Sam Only"), ("CC-BY-4.0. Made by Public Domain", "Made by Public Domain"), ("CC-BY-4.0. Made by Sam. Keep it.", "Keep it"),
    ("CC-BY-4.0. Made by Sam, no copies", "no copies"), ("Made by Sam. CC-BY-4.0. Uploaded by Kim.", "Uploaded by Kim"), ("Made by Sam. Keep it. MIT", "Keep it. MIT"),
    ("CC-BY-4.0. Made by Sam\u2019s", "Made by Sam\u2019s"), ("CC-BY-4.0Made by Sam", "CC-BY-4.0Made by Sam"), ("CC-BY-4.0.Uploaded by Sam", "Uploaded by Sam"),
)


class TheWholeText(unittest.TestCase):
    def test_the_table_is_long_enough(self):
        self.assertGreaterEqual(len(set(UNDERSTOOD)), 30)
        self.assertGreaterEqual(len(set(UNDERSTOOD)) + len(dict(NOT_UNDERSTOOD)), 100)
        self.assertEqual(len(dict(NOT_UNDERSTOOD)), len(NOT_UNDERSTOOD))

    def test_what_the_grammar_uses_up_is_understood(self):
        for text in UNDERSTOOD:
            with self.subTest(text=ascii(text)):
                self.assertIsNone(licence_grammar.part_not_understood(text, NAMES))

    def test_anything_left_over_is_named(self):
        for text, part in NOT_UNDERSTOOD:
            with self.subTest(text=ascii(text)):
                self.assertEqual(licence_grammar.part_not_understood(text, NAMES), part)

    def test_a_word_put_before_after_or_between_is_never_understood(self):
        for word in ("sharing", "verboten", "nope", "Zzz", "\u7981\u6b62", "7", "!", "\u00a9"):
            for text in (f"{word} CC-BY-4.0", f"CC-BY-4.0 {word}", f"MIT or {word} or ISC", f"MIT, {word}", f"{word}. Made by Sam, MIT", f"MIT. Made by Sam. {word}"):
                with self.subTest(text=ascii(text)):
                    self.assertIsNotNone(licence_grammar.part_not_understood(text, NAMES))

    def test_a_title_counts_only_as_the_plain_name_of_the_item(self):
        for name in ("No Sharing", "Not By Sam", "One Two Three Four Five", "MIT Hat", "Blue Hat"):
            with self.subTest(name=name):
                expected = None if name == "Blue Hat" else f"{name} by Sam"
                self.assertEqual(licence_grammar.part_not_understood(f"MIT. {name} by Sam", [name]), expected)

    def test_a_long_text_is_read_quickly_and_a_far_too_long_one_not_at_all(self):
        for piece in ("CC-BY 4.0 ", "gpl 3, ", "(MIT) ", "Red Hat by Sam, ", "https://creativecommons.org/licenses/by/4.0/ ", "Red ", "((((", "a"):
            for length in (licence_grammar.MOST_CHARACTERS_READ, 200_000):
                started = time.process_time()
                licence_grammar.part_not_understood(piece * (length // len(piece)), NAMES)
                with self.subTest(piece=piece, length=length):
                    self.assertLess(time.process_time() - started, 1)
        fits = "MIT," * (licence_grammar.MOST_CHARACTERS_READ // 4 - 1) + "MIT"
        self.assertIsNone(licence_grammar.part_not_understood(fits, []))
        self.assertIsNotNone(licence_grammar.part_not_understood(f"{fits},MIT", []))

    def test_the_example_in_the_docs_is_understood(self):
        docs = (ROOT / "docs" / "API.md").read_text(encoding="utf-8")
        manifest = json.loads(docs[docs.index('{"format": "artybox-addons"'):].partition("```")[0])
        licences = [entry["licence"] for section in ("outfits", "animations") for entry in manifest[section]]
        self.assertEqual(licences, ["CC-BY-4.0", "CC0-1.0"])
        self.assertEqual([licence_grammar.part_not_understood(licence, []) for licence in licences], [None, None])


if __name__ == "__main__":
    unittest.main()
