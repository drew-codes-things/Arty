import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import hearing_words  # noqa: E402


def entity(name, kind="topic"):
    return {"name": name, "entityType": kind, "observations": ["a private detail that must never be returned"]}


class HearingWords(unittest.TestCase):
    def test_memory_gives_people_only_then_devices_and_apps(self):
        graph = {"entities": [entity("Sourdough"), entity("Ella", "person"), entity("Leeds", "place")]}
        words = hearing_words.hearing_words(graph, ["Living room speaker"], ["spotify"])
        self.assertEqual(words, ["Ella", "Living room speaker", "spotify"])

    def test_places_and_money_things_never_come_from_memory(self):
        graph = {"entities": [entity("Barclays account"), entity("HIV status"), entity("Pass word"),
                              entity("Hunter2", "person"), entity("22 High Street", "place")]}
        self.assertEqual(hearing_words.hearing_words(graph), [])

    def test_any_name_with_a_digit_is_left_out(self):
        graph = {"entities": [entity("22 High Street", "person"), entity("SW1A 1AA", "person"),
                              entity("12-34-56", "person"), entity("12 34 56", "person"), entity("Hunter2", "person"),
                              entity("+44 77", "person"), entity("Mia", "person")]}
        self.assertEqual(hearing_words.hearing_words(graph, ["Pixel 8"]), ["Mia"])

    def test_names_are_not_repeated_whatever_their_case(self):
        graph = {"entities": [entity("Ella", "person"), entity("ella", "person"), entity("ELLA", "friend")]}
        self.assertEqual(hearing_words.hearing_words(graph, ["Ella"]), ["Ella"])

    def test_the_length_is_capped(self):
        graph = {"entities": [entity(f"Person{'x' * 15}{'abcdefghij'[index % 10]}{'klmnopqrst'[index // 10 % 10]}{'uvwxyzabcd'[index // 100]}", "person") for index in range(200)]}
        words = hearing_words.hearing_words(graph)
        self.assertLessEqual(len(words), hearing_words.MAX_WORDS)
        self.assertLessEqual(len(", ".join(words)), hearing_words.MAX_CHARS)

    def test_a_smaller_cap_is_obeyed(self):
        graph = {"entities": [entity("Alpha", "person"), entity("Bravo", "person"), entity("Charlie", "person")]}
        self.assertEqual(hearing_words.hearing_words(graph, max_chars=16), ["Alpha", "Bravo"])

    def test_secrets_addresses_and_odd_names_are_left_out(self):
        graph = {"entities": [entity("Wifi password", "person"), entity("api key", "person"), entity("ella@example.com", "person"),
                              entity("https://example.test", "person"), entity("Card 4111111111111111", "person"), entity("Mia", "person"),
                              entity("a very long name that nobody would ever say aloud", "person")]}
        self.assertEqual(hearing_words.hearing_words(graph), ["Mia"])

    def test_observations_are_never_returned(self):
        graph = {"entities": [entity("Ella", "person")]}
        self.assertNotIn("private", " ".join(hearing_words.hearing_words(graph)))

    def test_a_missing_or_broken_graph_gives_nothing(self):
        for graph in (None, {}, {"entities": None}, {"entities": ["x", 3, {"name": None}]}, "nope"):
            self.assertEqual(hearing_words.hearing_words(graph), [])


if __name__ == "__main__":
    unittest.main()
