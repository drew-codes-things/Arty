import base64
import hashlib
import html
import io
import json
import random
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import leak_guard  # noqa: E402
import secret_scrub  # noqa: E402

SIZES = (1, 7, 64)
LINE_CHARS = 64
SHOWN_RUN = 8
AFTER = "Keep it safe, please."
BEGIN, END = "-----BEGIN PRIVATE KEY-----", "-----END PRIVATE KEY-----"
EMAIL = "email_send"
TALK = (
    "It opens with -----BEGIN PRIVATE KEY----- and then the body follows, 64 characters a line, until the END line.",
    "if \"-----BEGIN PRIVATE KEY-----\" in text: raise ValueError(f\"line {number} of {fileName} holds a KeyFile2\")",
    "-----BEGIN PRIVATE KEY-----\n<your key goes here>\n-----END PRIVATE KEY-----",
    "BEGIN the PRIVATE part, then turn the KEY twice.",
    "<p>-----BEGIN PRIVATE KEY-----</p><p>...</p><p>-----END PRIVATE KEY-----</p> is how the file looks.",
    "Vitamin B and vitamin E are both in it.")


def made_up_key(count: int, seed: int = 11) -> list[str]:
    body = base64.b64encode(random.Random(seed).randbytes(48 * count)).decode()
    return [body[start:start + LINE_CHARS] for start in range(0, len(body), LINE_CHARS)]


def in_groups(lines: list[str], size: int) -> list[str]:
    body = "".join(lines)
    return [body[start:start + size] for start in range(0, len(body), size)]


def joined(between: str, before: str = "", after: str = ""):
    return lambda lines: before + between.join([BEGIN, *lines, END]) + after


def numbered(form: str):
    return lambda lines: "\n".join(form.format(number=number, line=line) for number, line in enumerate([BEGIN, *lines, END], 1))


def whole(change):
    return lambda lines: change("\n".join([BEGIN, *lines, END]))


WAYS = {
    "plain lines": joined("\n"),
    "windows lines": joined("\r\n"),
    "html breaks": joined("<br>"),
    "closed html breaks and lines": joined("<br />\n"),
    "html paragraphs": joined("</p><p>", "<p>", "</p>"),
    "html paragraphs with a class": joined("</p>\n<p class=\"key line\">", "<p class=\"key line\">", "</p>"),
    "html list": joined("</li><li>", "<ul><li>", "</li></ul>"),
    "html table": joined("</td></tr><tr><td>", "<table><tr><td>", "</td></tr></table>"),
    "html pre and code": joined("\n", "<pre><code>", "</code></pre>"),
    "html escaped breaks": joined("&#10;"),
    "html escaped tags": joined("&lt;br&gt;"),
    "hard spaces": joined("&nbsp;"),
    "list with dashes": joined("\n- ", "- "),
    "dashes without a space": joined("\n-", "-"),
    "dashes on one line": joined(" - "),
    "list with stars": joined("\n* ", "* "),
    "list with dots": joined("\n\u2022 ", "\u2022 "),
    "deeper list": joined("\n    - ", "    - "),
    "task list": joined("\n- [ ] ", "- [ ] "),
    "quote": joined("\n> ", "> "),
    "quote in a quote": joined("\n> > ", "> > "),
    "bold lines": joined("**\n**", "**", "**"),
    "code marks on every line": joined("`\n`", "`", "`"),
    "code block": joined("\n", "```pem\n", "\n```"),
    "table with one column": joined(" |\n| ", "| ", " |"),
    "table with numbers": numbered("| {number} | {line} | part {number} |"),
    "numbered with dots": numbered("{number}. {line}"),
    "numbered with brackets": numbered("{number}) {line}"),
    "numbered with colons": numbered("Line {number}: {line}"),
    "numbered with zeros": numbered("{number:03d}  {line}"),
    "a word between the lines": joined("\nand then\n"),
    "json string": whole(json.dumps),
    "json in json": whole(lambda text: json.dumps(json.dumps(text))),
    "json list": whole(lambda text: json.dumps(text.split("\n"), indent=2)),
    "added strings": joined("\\n\" +\n\"", "\"", "\""),
    "commas": joined(", "),
    "semicolons": joined(";"),
    "bars": joined("|"),
    "slashes as escapes": whole(lambda text: json.dumps(text).replace("/", "\\/")),
    "one line without spaces": joined(""),
    "one line with spaces": joined(" "),
    "tabs": joined("\t"),
    "empty lines": joined("\n\n"),
    "unseen characters": joined("\u200b\n\u2060"),
    "unseen characters inside": lambda lines: "\n".join([BEGIN, *("\u200b".join(in_groups([line], 5)) for line in lines), END]),
    "groups of four": lambda lines: " ".join([BEGIN, *in_groups(lines, 4), END]),
    "groups of eight with dashes": lambda lines: "-".join([BEGIN, *in_groups(lines, 8), END]),
    "one character per line": lambda lines: "\n".join("\n".join([BEGIN, *lines, END])),
    "one character per html line": lambda lines: "<br>".join("".join([BEGIN, *lines, END])),
    "one character per numbered line": lambda lines: "\n".join(f"{number}. {character}" for number, character in enumerate("".join([BEGIN, *lines, END]), 1)),
    "url encoding": whole(urllib.parse.quote),
    "url encoding of everything": whole(lambda text: urllib.parse.quote(text, safe="")),
    "form encoding": whole(urllib.parse.quote_plus),
    "url encoding twice": whole(lambda text: urllib.parse.quote(urllib.parse.quote(text, safe=""), safe="")),
    "html escaped marks": whole(lambda text: html.escape(text).replace("=", "&#61;")),
    "escaped dashes": whole(lambda text: text.replace("-", "\\-")),
    "no end": lambda lines: "\n".join([BEGIN, *lines, ""]),
    "no end in html": lambda lines: "<br>".join([BEGIN, *lines, ""]),
    "words before the first line": lambda lines: "\n".join([f"{BEGIN} is the first line and this is the rest:", *lines, END]),
}


def streamed(text: str, size: int) -> tuple[str, str]:
    sent, guard = [], leak_guard.Guard([])
    stream = leak_guard.Stream(sent.append, guard)
    for start in range(0, len(text), size):
        stream(text[start:start + size])
    return "".join(sent), guard.finished(text)


def key_characters(text: str) -> str:
    plain = urllib.parse.unquote(urllib.parse.unquote(text))
    return "".join(character for character in plain if character.isascii() and (character.isalnum() or character in "+/="))


def printed(text: str) -> str:
    out = io.StringIO()
    log = secret_scrub.ScrubbedOutput(out)
    log.write(text)
    log.flush()
    return out.getvalue()


class EveryWayToWriteAKey(unittest.TestCase):
    def assertHoldsNoPart(self, shown: str, lines: list[str]):
        body, left = "".join(lines), key_characters(shown)
        for start in range(len(body) - SHOWN_RUN):
            self.assertNotIn(body[start:start + SHOWN_RUN], left)

    def test_no_part_of_a_key_is_shown(self):
        self.assertGreaterEqual(len(WAYS), 25)
        for name, written in WAYS.items():
            for count in (2, 9):
                lines = made_up_key(count)
                text = f"Here it is:\n{written(lines)}\n{AFTER} Tell me when you have put it away in the drawer."
                for size in SIZES if count == 2 else (LINE_CHARS,):
                    with self.subTest(way=name, lines=count, size=size):
                        early, final = streamed(text, size)
                        self.assertHoldsNoPart(early, lines)
                        self.assertHoldsNoPart(final, lines)
                        self.assertTrue(final.startswith(early), (early, final))
                        self.assertIn(AFTER, early)
                        self.assertIn(leak_guard.REPLY_NOTE, final)

    def test_a_late_answer_and_an_email_hold_none_either(self):
        for name, written in WAYS.items():
            lines = made_up_key(3, seed=5)
            text = f"Here it is:\n{written(lines)}\n{AFTER}"
            with self.subTest(way=name):
                self.assertHoldsNoPart(secret_scrub.scrubbed_for_the_owner(text), lines)
                with leak_guard.watching([]):
                    self.assertEqual(leak_guard.refusal(EMAIL, {"body": text}), leak_guard.CALL_NOT_RUN)

    def test_short_keys_with_long_runs_of_one_letter_are_found(self):
        opened = base64.b64encode(b"openssh-key-v1\0" + bytes(3) + b"\4none" + bytes(3) + b"\4none" + bytes(7) + b"\1" + bytes(3)
                                  + random.Random(3).randbytes(120)).decode()
        for body in (made_up_key(1), in_groups([opened], 70)):
            text = "<br>".join(["-----BEGIN OPENSSH PRIVATE KEY-----", *body, "-----END OPENSSH PRIVATE KEY-----"])
            self.assertHoldsNoPart(leak_guard.Guard([]).finished(text), body)

    def test_talk_about_keys_stays_whole(self):
        for text in TALK:
            for size in SIZES:
                with self.subTest(text=text, size=size):
                    early, final = streamed(text, size)
                    self.assertEqual(final, text)
                    self.assertTrue(text.startswith(early))
            self.assertEqual(secret_scrub.scrubbed_for_the_owner(text), text)

    def test_a_list_of_commits_after_a_named_line_stays(self):
        marks = [hashlib.sha1(str(number).encode()).hexdigest() for number in range(12)]
        lists = {"whole marks": marks, "marks with words": [f"{mark} fix(scrub): hide a key" for mark in marks],
                 "short marks": [f"{mark[:8]} fix(scrub): hide a key" for mark in marks], "bullets": [f"- {mark[:8]} hide a key" for mark in marks]}
        for opening in (f"{BEGIN}\n", f"The commits that touch {BEGIN}:\n", f"Look for {BEGIN}\n\n"):
            for name, listed in lists.items():
                for way, shown in (("saved", secret_scrub.scrubbed_for_saving), ("owner", secret_scrub.scrubbed_for_the_owner), ("log", printed)):
                    with self.subTest(opening=opening, name=name, way=way):
                        self.assertIn("\n".join(listed), shown(opening + "\n".join(listed) + "\n"))

    def test_a_key_cut_off_before_its_end_is_still_hidden(self):
        for count in (1, 2, 9):
            lines = made_up_key(count)
            for way in (secret_scrub.scrubbed_for_saving, secret_scrub.scrubbed_for_the_owner, printed):
                with self.subTest(count=count, way=way):
                    self.assertHoldsNoPart(way("\n".join([BEGIN, *lines, ""])), lines)


if __name__ == "__main__":
    unittest.main()
