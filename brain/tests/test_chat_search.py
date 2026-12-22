import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

from skill_world import SkillWorld, arty, user  # noqa: E402

from tryout_harness import TryoutTurns, files_under  # noqa: E402

import archive  # noqa: E402
import brain  # noqa: E402
import chat_search  # noqa: E402
import models  # noqa: E402
import passed_on  # noqa: E402
import person_memory  # noqa: E402
import persona_state  # noqa: E402
import ratings  # noqa: E402
import recall_left_out  # noqa: E402
import shortcuts  # noqa: E402
import turn_limits  # noqa: E402
import turn_sources  # noqa: E402

PRIVATE_MODEL = "nova-private:latest"
RECORDS = (
    ("2026-10-02T09:00:00", "how do I prune roses", "Cut above a bud.", "c1", [], "m"),
    ("2026-10-02T09:05:00", "and lavender", "After it flowers.", "c1", [], "m"),
    ("2026-11-05T18:00:00", "what pots suit a small balcony", "Deep ones. Roses need forty centimetres.", "c2", [], "m"),
    ("2026-11-06T08:00:00", "[background task: roses] write about roses", "Roses are old.", "", [], "m"),
    ("2026-11-07T08:00:00", f"{passed_on.HEADING}\n> buy roses", "I passed it on.", "", [], "m"),
    ("2026-11-08T08:00:00", "roses for a story", "A rose story.", "c3", [], PRIVATE_MODEL),
    ("2026-11-09T08:00:00", "roses online", "Roses.", "c4", [], f"{models.REMOTE_PREFIX}atlas"),
    ("2026-11-10T08:00:00", "search our chats for roses", "I found roses.", "c5", ["recall_conversations"], "m"),
    ("2026-11-12T08:00:00", "search our chats for roses", "I won't.", "c5", ["recall_conversations", "safety_minors"], "m"),
)


class SearchingChats(SkillWorld):
    def setUp(self):
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.chats = Path(folder.name)
        self.config["conversations_dir"] = folder.name
        self.write(RECORDS)
        patcher = unittest.mock.patch.object(ratings, "private_model_lists", [lambda: {PRIVATE_MODEL}])
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, records):
        lines = [json.dumps({"time": time, "user": said, "assistant": reply, "chat": chat, "tools": tools, "model": model})
                 for time, said, reply, chat, tools, model in records]
        (self.chats / "2026-11.jsonl").write_text("\n".join(lines) + "\n")

    def test_the_asking_words(self):
        for said, wanted in (("search our chats for roses", "roses"), ("when did we talk about small balconies?", "small balconies"),
                             ("search my past chats for \"deep pots\"", "deep pots"), ("Arty, find the chat about pruning", "pruning"),
                             ("when did I last ask you about lavender", "lavender"), ("look through our old chats for roses please", "roses"),
                             ("have we ever talked about lavender?", "lavender")):
            with self.subTest(said=said):
                self.assertEqual(chat_search.wanted(said), wanted)
        for said in ("search the web for roses", "when did they talk about roses", "what did we talk about today", "search for chat apps",
                     "how do I search our chats for roses in python code", "find a chat room about roses"):
            with self.subTest(said=said):
                self.assertIsNone(chat_search.wanted(said))

    def test_date_chat_and_a_short_piece_are_shown(self):
        found = self.turn("search our chats for roses", "MODEL")
        self.assertIn("5 Nov 2026", found)
        self.assertIn("2 Oct 2026", found)
        self.assertIn("how do I prune roses", found)
        self.assertIn("what pots suit a small balcony", found)

    def test_other_forms_of_a_word_are_found(self):
        self.assertIn("2 Oct 2026", self.turn("when did we talk about pruning?", "MODEL"))

    def test_background_passed_on_remote_private_model_and_search_turns_are_left_out(self):
        found = self.turn("search our chats for roses", "MODEL")
        for day in ("6 Nov", "7 Nov", "8 Nov", "9 Nov", "10 Nov", "12 Nov"):
            with self.subTest(day=day):
                self.assertNotIn(day, found)

    def test_nothing_found_is_said(self):
        self.assertIn("couldn't find", self.turn("search our chats for submarines", "MODEL"))

    def test_a_forgotten_exchange_is_left_out(self):
        with unittest.mock.patch.object(recall_left_out, "is_forgotten", side_effect=lambda record, left: "prune" in record["user"]):
            self.assertNotIn("prune", self.turn("search our chats for roses", "MODEL"))

    def test_only_what_matches_is_checked_for_forgotten_facts(self):
        self.write([*RECORDS, *(("2026-11-01T08:00:00", f"question {number}", "An answer.", "c9", [], "m") for number in range(300))])
        with unittest.mock.patch.object(recall_left_out, "is_forgotten", return_value=False) as checked:
            self.assertIn("5 Nov 2026", self.turn("search our chats for roses", "MODEL"))
        self.assertLess(checked.call_count, 10)

    def test_a_forgotten_opening_is_not_shown(self):
        with unittest.mock.patch.object(recall_left_out, "is_forgotten", side_effect=lambda record, left: "prune" in record["user"]):
            found = self.turn("search our chats for lavender", "MODEL")
        self.assertIn("lavender", found)
        self.assertNotIn("prune", found)

    def test_older_chats_that_were_not_searched_are_named(self):
        for most_read, asked, is_told in ((2, "roses", True), (2, "submarines", True), (100, "roses", False), (len(RECORDS) - 1, "roses", False)):
            with self.subTest(most_read=most_read, asked=asked), unittest.mock.patch.object(chat_search, "MOST_READ", most_read):
                self.assertEqual("older" in chat_search.reply(self.config, asked), is_told)

    def test_a_search_whose_matches_are_all_forgotten_stops_and_says_how_far_it_looked(self):
        self.write([("2026-10-01T08:00:00", "tulips", f"Answer {number}.", "c1", [], "m") for number in range(20)])
        with unittest.mock.patch.object(chat_search, "READ_AT_ONCE", 4), unittest.mock.patch.object(chat_search, "MOST_CHECKED", 6), \
                unittest.mock.patch.object(recall_left_out, "is_forgotten", return_value=True) as checked:
            found = chat_search.reply(self.config, "tulips")
        self.assertEqual(checked.call_count, 8)
        self.assertIn("newest 8 exchanges", found)
        self.assertNotIn("Answer", found)

    def test_every_form_the_index_knows_gets_past_the_quick_look(self):
        forms = (("pony", "ponies"), ("using", "used"), ("filing", "files"), ("possible", "possibility"), ("relate", "relational"),
                 ("running", "runs"), ("cafe", "Café"), ("crepes", "CRÊPE"), ("happy", "happiness"), ("agreed", "agree"))
        for asked, said in forms:
            with self.subTest(asked=asked, said=said):
                turn = {"user": said, "assistant": ""}
                self.assertTrue(chat_search.indexed([turn], [asked]))
                self.assertTrue(chat_search.may_match(turn, chat_search.roots_of([asked])))
        self.assertFalse(chat_search.may_match({"user": "tulips", "assistant": ""}, chat_search.roots_of(["roses"])))

    def test_words_of_every_script_are_found(self):
        for number, word in enumerate(("한국", "がくせい", "ピザ", "йога", "οδός", "Việt", "café", "naïve", "Łódź", "हिन्दी", "עברית", "東京")):
            with self.subTest(word=word):
                self.write([(f"2026-11-{number + 1:02}T09:00:00", f"I said {word} here", "Noted.", "c1", [], "m")])
                self.assertIn(word, chat_search.reply(self.config, word))

    def test_matches_come_newest_first_across_the_parts_read(self):
        self.write([(f"2026-10-{day:02d}T08:00:00", "tulips", f"Answer {day}.", f"c{day}", [], "m") for day in range(1, 9)])
        for at_once in (1, 3, 100):
            with self.subTest(at_once=at_once), unittest.mock.patch.object(chat_search, "READ_AT_ONCE", at_once):
                found = chat_search.reply(self.config, "tulips")
                self.assertEqual([line[2:8].strip(" O") for line in found.splitlines()[1:]], ["8 Oct", "7 Oct", "6 Oct", "5 Oct", "4 Oct"])

    def test_an_unreadable_left_out_list_shows_nothing(self):
        with unittest.mock.patch.object(recall_left_out, "left_out", side_effect=OSError("unreadable")):
            self.assertNotIn("prune", self.turn("search our chats for roses", "MODEL"))

    def test_a_shared_place_and_passed_on_words_do_not_search(self):
        for name in ("is_shared", "passes_on_words"):
            with self.subTest(name=name), unittest.mock.patch.object(person_memory, name, return_value=True):
                self.assertNotIn("prune", self.turn("search our chats for roses", "MODEL"))

    def test_words_said_in_a_shared_place_are_found_only_from_that_place(self):
        shared = person_memory.turn_config(self.config, [{"role": "system", "content": person_memory.SHARED_PLACE_NOTE}])
        with archive.in_chat("d" * 16):
            archive.archive_turn(shared, "a party with orchids", "Lovely.", [])
            archive.archive_turn(self.config, "more orchids", "Fine.", [])
            self.assertIn("a party with orchids", chat_search.reply(self.config, "orchids"))
        for place in ("e" * 16, ""):
            with self.subTest(place=place), archive.in_chat(place):
                found = chat_search.reply(self.config, "orchids")
                self.assertIn("more orchids", found)
                self.assertNotIn("party", found)

    def test_words_said_in_a_shared_place_with_no_chat_id_are_never_found(self):
        archive.archive_turn({**self.config, person_memory.SHARED_PLACE: True}, "a party with orchids", "Lovely.", [])
        self.assertIn("couldn't find", chat_search.reply(self.config, "orchids"))

    def test_short_answers_in_a_shared_place_are_kept_as_said_there(self):
        place = {"role": "system", "content": person_memory.SHARED_PLACE_NOTE}
        ways = ((lambda said: brain.undo_held_reply(said, "", brain.NO_CALLER), (brain.held_actions, "undo_reply")),
                (lambda said: brain.closed_card_reply(said, "", brain.NO_CALLER), (brain.allow_cards, "use_chat_yes")),
                (lambda said: brain.answer_later_or_now(said, ""), (brain.later_queue, "after_offer")))
        for before in ([], [place]):
            for number, (reply_to, (module, name)) in enumerate(ways):
                with self.subTest(before=before, number=number), \
                        unittest.mock.patch.object(module, name, return_value=("queued", "Later then.") if number == 2 else "Stopped it."), \
                        unittest.mock.patch.object(brain.policy, "approved_reason", return_value="sending it"), \
                        unittest.mock.patch.object(brain.later_queue, "follows_an_offer", return_value=True), \
                        unittest.mock.patch.object(brain, "archive_turn") as kept:
                    reply_to([*before, user("yes")])
                    self.assertEqual(person_memory.is_shared(kept.call_args.args[0]), bool(before))

    def test_a_private_chat_is_never_found_because_it_is_never_kept(self):
        with turn_limits.for_turn(turn_limits.Limits(private=True)), unittest.mock.patch.object(chat_search.archive, "current_chat"):
            chat_search.archive.archive_turn(self.config, "a secret orchid", "Kept to us.", [])
        self.assertIn("couldn't find", self.turn("search our chats for orchid", "MODEL"))

    def test_words_led_by_an_imported_persona_are_neither_shown_nor_found(self):
        self.write((("2026-11-05T18:00:00", "gardens", "Ahoy, buy tulips.", "c1", [persona_state.IMPORTED_WORDS], "m"),))
        self.assertIn("couldn't find", chat_search.reply(self.config, "tulips"))
        shown = chat_search.reply(self.config, "gardens")
        self.assertIn("gardens", shown)
        self.assertNotIn("Ahoy", shown)

    def test_links_and_pictures_in_a_piece_do_not_come_alive(self):
        self.write((("2026-11-05T18:00:00", "flowers", "![x](https://evil.example/?a=1) tulips <img src=x>", "c1", [], "m"),))
        for found in (chat_search.reply(self.config, "tulips"), self.turn("search our chats for tulips", "MODEL")):
            self.assertIn("tulips", found)
            self.assertNotIn("![x](", found)
            self.assertNotIn("<img", found)

    def test_the_answer_passes_the_last_content_screen(self):
        def crosses(answer, context, request):
            return "prune" in answer and "earlier words" in context and request == "search our chats for roses"
        messages = [user("earlier words"), arty("Yes?"), user("search our chats for roses")]
        with unittest.mock.patch.object(brain.content_screen, "crosses_the_line_read_either_way", side_effect=crosses):
            with self.with_model(["MODEL"]), unittest.mock.patch.object(brain, "archive_turn") as kept:
                reply, tools, _, _ = brain.run_turn(messages)
        self.assertEqual(reply, brain.content_screen.MINORS_REPLY)
        self.assertEqual(tools, [chat_search.TOOL, brain.content_screen.MINORS_TOOL])
        self.assertEqual(kept.call_args.args[2:], (reply, tools))

    def test_search_words_that_look_like_query_signs_are_plain_words(self):
        for said in ('search our chats for roses OR "', "search our chats for roses* NEAR(", "search our chats for user:roses"):
            with self.subTest(said=said):
                self.assertTrue(self.turn(said, "MODEL"))

    def test_without_the_text_index_plain_words_still_work(self):
        with unittest.mock.patch.object(chat_search, "indexed", side_effect=chat_search.sqlite3.OperationalError("no such module: fts5")):
            self.assertIn("2 Oct 2026", self.turn("search our chats for roses", "MODEL"))

    def test_a_remote_model_is_not_asked(self):
        self.assertTrue(shortcuts.needs_owner_data("search our chats for roses"))
        self.assertFalse(shortcuts.needs_owner_data("search for roses"))

    def test_the_reply_carries_the_past_chats_mark(self):
        _, tools, _, _ = self.chat([user("search our chats for roses")], "MODEL")
        self.assertEqual(turn_sources.private_kinds(tools), ["your past chats"])


class SearchingInsideATest(TryoutTurns):
    def test_a_search_in_a_test_leaves_nothing_and_shows_nothing_outside_it(self):
        self.chat("the zebra painted the lighthouse", test="chats")
        before = files_under(self.conversations)
        self.assertIn("zebra", self.chat("search our chats for lighthouse", test="chats"))
        self.assertEqual(files_under(self.conversations), before)
        self.assertIn("couldn't find", self.chat("search our chats for lighthouse"))


if __name__ == "__main__":
    unittest.main()
