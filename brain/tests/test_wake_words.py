import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
import unittest.mock
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-wake-words-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json"),
                  ("SERVER_ALERTS_STATE", "server-alerts.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import api_keys  # noqa: E402
import brain  # noqa: E402
import room  # noqa: E402
import store  # noqa: E402
import wake_words  # noqa: E402

KEY = os.environ["BRAIN_API_KEY"]
DEVICE_KEY = "a-phone-key"


def empty_wake_table():
    with store.write_lock, store.connect() as connection:
        connection.execute("DELETE FROM wake_words")


class CleanedWords(unittest.TestCase):
    def test_words_are_trimmed_and_inner_spaces_collapsed(self):
        self.assertEqual(wake_words.cleaned(["  Hey   Jarvis ", "Arty\n"]), ["Hey Jarvis", "Arty"])

    def test_duplicates_fold_case_insensitively_keeping_the_first_spelling(self):
        self.assertEqual(wake_words.cleaned(["Arty", "ARTY", "jarvis", "Jarvis "]), ["Arty", "jarvis"])

    def test_an_empty_list_is_refused(self):
        with self.assertRaises(wake_words.WakeWordsError):
            wake_words.cleaned([])

    def test_a_blank_word_is_refused(self):
        with self.assertRaises(wake_words.WakeWordsError):
            wake_words.cleaned(["Arty", "   "])

    def test_a_word_that_is_not_text_is_refused(self):
        for bad in ([3], [None], [["Arty"]], "Arty", {"words": "Arty"}):
            with self.subTest(bad=bad), self.assertRaises(wake_words.WakeWordsError):
                wake_words.cleaned(bad)

    def test_a_word_over_the_length_limit_is_refused(self):
        with self.assertRaises(wake_words.WakeWordsError):
            wake_words.cleaned(["a" * (wake_words.MAX_WORD_CHARS + 1)])
        self.assertEqual(wake_words.cleaned(["a" * wake_words.MAX_WORD_CHARS]), ["a" * wake_words.MAX_WORD_CHARS])

    def test_more_words_than_the_cap_are_refused_after_folding(self):
        many = [f"Name{chr(97 + n // 26)}{chr(97 + n % 26)}" for n in range(wake_words.MAX_WORDS + 1)]
        with self.assertRaises(wake_words.WakeWordsError):
            wake_words.cleaned(many)
        self.assertEqual(len(wake_words.cleaned(many[:wake_words.MAX_WORDS] + [many[0].upper()])), wake_words.MAX_WORDS)

    def test_symbols_and_words_without_a_letter_are_refused(self):
        for bad in (["<script>"], ["Ar\nty"], ["Ar\tty"], ["1234"], ["..."], ["Arty;drop"]):
            with self.subTest(bad=bad), self.assertRaises(wake_words.WakeWordsError):
                wake_words.cleaned(bad)

    def test_names_with_apostrophes_hyphens_and_dots_are_kept(self):
        self.assertEqual(wake_words.cleaned(["O'Neil", "Jean-Luc", "St. Clare"]), ["O'Neil", "Jean-Luc", "St. Clare"])

    def test_a_part_with_no_letter_or_digit_is_refused(self):
        for bad in (["Arty " + ". " * 17 + "x"], ["Arty -"], ["Arty . x"], ["- Jarvis"]):
            with self.subTest(bad=bad), self.assertRaises(wake_words.WakeWordsError):
                wake_words.cleaned(bad)

    def test_common_words_greetings_and_switch_words_are_refused(self):
        for bad in ("the", "I", "a", "you", "off", "on", "yes", "no", "hey", "ok", "Hey you", "of the", "OK Okay", "The."):
            with self.subTest(bad=bad), self.assertRaises(wake_words.WakeWordsError):
                wake_words.cleaned([bad])

    def test_a_name_needs_three_letters_after_any_greeting(self):
        for bad in ("Al", "Hey Al", "J.R", "R2"):
            with self.subTest(bad=bad), self.assertRaises(wake_words.WakeWordsError):
                wake_words.cleaned([bad])
        self.assertEqual(wake_words.cleaned(["Hey Jarvis", "Bob", "C3PO"]), ["Hey Jarvis", "Bob", "C3PO"])

    def test_look_alike_letters_are_refused_and_full_width_letters_folded(self):
        for bad in ("\u0410rty", "Art\u03c5", "Arty\u0663", "\u30a2\u30c6\u30a3"):
            with self.subTest(bad=bad), self.assertRaises(wake_words.WakeWordsError):
                wake_words.cleaned([bad])
        self.assertEqual(wake_words.cleaned(["\uff21\uff52\uff54\uff59", "Ren\u00e9e"]), ["Arty", "Ren\u00e9e"])

    def test_the_built_in_words_pass_their_own_rules(self):
        self.assertEqual(wake_words.cleaned(list(wake_words.DEFAULT_WORDS)), list(wake_words.DEFAULT_WORDS))

    def test_fillers_and_slang_are_refused_even_when_stretched(self):
        for bad in ("umm", "Ummmm", "hmm", "Hmmmm", "huh", "wow", "lol", "yeah", "Yeahhh", "yep", "got", "man",
                    "alright", "uh", "er", "erm", "ah", "oh", "Ooooh", "yay", "nah", "nope", "mm", "mhm", "sure",
                    "Coool", "nice", "right", "well", "like", "Sooo", "Hey umm", "Umm yeah"):
            with self.subTest(bad=bad), self.assertRaises(wake_words.WakeWordsError):
                wake_words.cleaned([bad])
        kept = ["Hannah", "Emma", "Ollie", "Arty umm"]
        self.assertEqual(wake_words.cleaned(kept), kept)

    def test_a_stretched_filler_is_refused_as_a_filler(self):
        with self.assertRaises(wake_words.WakeWordsError) as refused:
            wake_words.cleaned(["Jarvis", "Ummm"])
        self.assertIn('"Ummm"', str(refused.exception))
        self.assertIn("filler", str(refused.exception))

    def test_smart_apostrophes_count_as_plain_ones(self):
        typed = ["O\u2019Neil", "D\u2018Arcy", "O\u02bcBrien", "Mc\u201bGee"]
        self.assertEqual(wake_words.cleaned(typed), ["O'Neil", "D'Arcy", "O'Brien", "Mc'Gee"])

    def test_each_refusal_names_the_word_and_the_rule_it_broke(self):
        for bad, rule in (("the", "say all the time"), ("Al", "at least 3 letters"), ("Hey", "only a greeting"),
                          ("Arty . x", "no letter or digit"), ("\u0410rty", "Latin"), ("Arty!", "can't use"),
                          ("Arty" * 11, "at most 40 characters")):
            with self.subTest(bad=bad), self.assertRaises(wake_words.WakeWordsError) as refused:
                wake_words.cleaned([bad])
            self.assertIn(rule, str(refused.exception))
            self.assertIn(f'"{bad[:wake_words.MAX_WORD_CHARS]}', str(refused.exception))

    def test_a_refusal_never_echoes_invisible_characters(self):
        with self.assertRaises(wake_words.WakeWordsError) as refused:
            wake_words.cleaned(["Arty\u202eytrA\u200b"])
        self.assertTrue(str(refused.exception).isprintable())
        self.assertIn("Arty", str(refused.exception))


class WakeWordsRoute(unittest.TestCase):
    def setUp(self):
        store.init()
        wake_words.init()
        empty_wake_table()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), brain.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def call(self, method, path="/v1/wake-words", body=None, key=KEY, headers=None):
        connection = http.client.HTTPConnection(*self.server.server_address, timeout=10)
        self.addCleanup(connection.close)
        data = None if body is None else json.dumps(body).encode()
        sent = {"Authorization": f"Bearer {key}", **(headers or {})}
        if data is not None:
            sent["Content-Type"] = "application/json"
        connection.request(method, path, body=data, headers=sent)
        response = connection.getresponse()
        text = response.read().decode()
        return response.status, json.loads(text) if text else None

    def test_the_built_in_words_are_the_default_at_version_zero(self):
        status, body = self.call("GET")
        self.assertEqual(status, 200)
        self.assertEqual(body["words"], list(wake_words.DEFAULT_WORDS))
        self.assertEqual(body["version"], 0)
        self.assertTrue(body["default"])
        self.assertTrue(body["changed"])

    def test_a_put_saves_the_cleaned_list_and_bumps_the_version(self):
        status, body = self.call("PUT", body={"words": [" Jarvis ", "Arty", "arty"]})
        self.assertEqual(status, 200)
        self.assertEqual(body["words"], ["Jarvis", "Arty"])
        self.assertEqual(body["version"], 1)
        self.assertFalse(body["default"])
        status, again = self.call("GET")
        self.assertEqual((status, again["words"], again["version"]), (200, ["Jarvis", "Arty"], 1))

    def test_the_list_survives_a_new_connection_to_the_database(self):
        self.call("PUT", body={"words": ["Jarvis"]})
        self.assertEqual(wake_words.current()["words"], ["Jarvis"])

    def test_putting_the_same_list_keeps_the_version(self):
        self.call("PUT", body={"words": ["Jarvis"]})
        status, body = self.call("PUT", body={"words": [" Jarvis ", "JARVIS"]})
        self.assertEqual(status, 200)
        self.assertEqual((body["words"], body["version"]), (["Jarvis"], 1))

    def test_a_new_spelling_of_the_same_word_is_a_change(self):
        self.call("PUT", body={"words": ["jarvis"]})
        status, body = self.call("PUT", body={"words": ["Jarvis"]})
        self.assertEqual((status, body["words"], body["version"]), (200, ["Jarvis"], 2))

    def test_since_the_current_version_sends_no_words(self):
        self.call("PUT", body={"words": ["Jarvis"]})
        status, body = self.call("GET", "/v1/wake-words?since=1")
        self.assertEqual(status, 200)
        self.assertEqual(body, {"version": 1, "changed": False})
        status, body = self.call("GET", "/v1/wake-words?since=0")
        self.assertEqual((status, body["changed"], body["words"]), (200, True, ["Jarvis"]))

    def test_a_bad_since_is_refused(self):
        status, body = self.call("GET", "/v1/wake-words?since=soon")
        self.assertEqual(status, 400)
        self.assertIn("since", body["error"]["message"])

    def test_a_stale_version_on_put_is_refused_and_changes_nothing(self):
        self.call("PUT", body={"words": ["Jarvis"]})
        status, body = self.call("PUT", body={"words": ["Friday"], "version": 0})
        self.assertEqual(status, 409)
        self.assertEqual(body["current"]["words"], ["Jarvis"])
        self.assertEqual(wake_words.current()["words"], ["Jarvis"])
        status, body = self.call("PUT", body={"words": ["Friday"], "version": 1})
        self.assertEqual((status, body["version"]), (200, 2))

    def test_a_refused_word_is_named_in_the_400(self):
        status, body = self.call("PUT", body={"words": ["Jarvis", "Yeahhh"]})
        self.assertEqual(status, 400)
        self.assertIn('"Yeahhh"', body["error"]["message"])
        self.assertIn("filler", body["error"]["message"])
        self.assertEqual(wake_words.current()["version"], 0)

    def test_bad_lists_get_400_and_change_nothing(self):
        for bad in ({"words": []}, {"words": ["  "]}, {}, {"words": "Arty"}, {"words": ["a" * 200]},
                    {"words": ["Arty"], "version": "one"}, {"words": ["Arty"], "version": True}):
            with self.subTest(bad=bad):
                status, body = self.call("PUT", body=bad)
                self.assertEqual(status, 400)
                self.assertTrue(body["error"]["message"])
        self.assertEqual(wake_words.current()["version"], 0)

    def test_an_approved_device_key_may_read_and_write(self):
        with unittest.mock.patch.object(brain, "is_device_key", side_effect=lambda supplied: supplied == f"Bearer {DEVICE_KEY}"):
            status, body = self.call("PUT", body={"words": ["Jarvis"]}, key=DEVICE_KEY)
            self.assertEqual((status, body["words"]), (200, ["Jarvis"]))
            status, body = self.call("GET", key=DEVICE_KEY)
            self.assertEqual((status, body["words"]), (200, ["Jarvis"]))

    def test_a_wrong_key_is_refused(self):
        self.assertEqual(self.call("GET", key="not-the-key")[0], 401)
        self.assertEqual(self.call("PUT", body={"words": ["Jarvis"]}, key="not-the-key")[0], 401)
        self.assertEqual(wake_words.current()["version"], 0)

    def test_another_account_is_refused(self):
        other = {brain.OTHER_ACCOUNT_HEADER: brain.OTHER_ACCOUNT_MARK}
        self.assertEqual(self.call("GET", headers=other)[0], 403)
        self.assertEqual(self.call("PUT", body={"words": ["Jarvis"]}, headers=other)[0], 403)
        self.assertEqual(wake_words.current()["version"], 0)

    def test_the_room_key_is_refused(self):
        room_secret = "room-test-key"
        with unittest.mock.patch.object(api_keys, "ROOM_KEY", room_secret), \
                unittest.mock.patch.object(room, "ROOM_ADDRESSES", frozenset({"127.0.0.1"})), \
                unittest.mock.patch.object(brain, "room_gate", room.Gate()):
            get_status, get_body = self.call("GET", key=room_secret)
            put_status, _ = self.call("PUT", body={"words": ["Jarvis"]}, key=room_secret)
        self.assertEqual((get_status, put_status), (403, 403))
        self.assertNotIn("words", get_body)
        self.assertEqual(wake_words.current()["version"], 0)

    def test_put_on_an_unknown_path_is_404(self):
        self.assertEqual(self.call("PUT", "/v1/nothing-here", body={})[0], 404)


if __name__ == "__main__":
    unittest.main()
