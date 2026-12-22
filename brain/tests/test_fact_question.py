import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_browser_requests import SHIPPED_CONFIG  # noqa: E402
from test_timetable_turns import TWO_TIMETABLES  # noqa: E402

import fact_question  # noqa: E402

CHECK = True
SKIP = False


def after(*spoken: str) -> list[dict]:
    return [{"role": "user" if index % 2 == 0 else "assistant", "content": text} for index, text in enumerate(spoken)]


TOM_CRUISE = after("who plays Ethan Hunt?", "Tom Cruise plays Ethan Hunt.")
FRANCE = after("what's the population of France?", "About 68 million people live in France.")
MY_SISTER = after("when is my sister's birthday?", "Your sister's birthday is on 4 May.")
A_POEM = after("write me a poem about the sea", "The sea is wide and blue.")
SMALL_TALK = after("I'm shattered today", "Take it easy tonight.")
A_LETTER = [{"role": "user", "content": [{"type": "text", "text": "what does this say?"},
                                         {"type": "file", "file": {"file_id": "abc"}}]},
            {"role": "assistant", "content": "It is a letter from Nerys Hale about a fence."}]

DECISIONS = (
    ("When does the new Doctor Who series start?", CHECK, ()),
    ("How tall is Snowdon?", CHECK, ()),
    ("Who wrote Wuthering Heights?", CHECK, ()),
    ("who won the 1966 World Cup", CHECK, ()),
    ("When did the Berlin Wall come down?", CHECK, ()),
    ("how much does a PS5 cost now", CHECK, ()),
    ("What's the latest version of Debian?", CHECK, ()),
    ("What is the capital of Australia?", CHECK, ()),
    ("How many people live in Cardiff?", CHECK, ()),
    ("what year did the Titanic sink", CHECK, ()),
    ("How far is it from London to Edinburgh?", CHECK, ()),
    ("What are the specs of the Steam Deck OLED?", CHECK, ()),
    ("How much RAM does the Raspberry Pi 5 come with?", CHECK, ()),
    ("who's the prime minister of Japan", CHECK, ()),
    ("What's the boiling point of ethanol?", CHECK, ()),
    ("Tell me about Caerphilly Castle", CHECK, ()),
    ("Did Wales win the Grand Slam in 2019?", CHECK, ()),
    ("what's the minimum wage in the UK", CHECK, ()),
    ("What's the speed limit on Welsh residential roads?", CHECK, ()),
    ("Can you tell me who discovered penicillin?", CHECK, ()),
    ("What's the biggest aluminium producer in the world?", CHECK, ()),
    ("What colour is the flag of Jamaica?", CHECK, ()),
    ("which theatre is the oldest in Bristol", CHECK, ()),
    ("how many litres are in a barrel of oil", CHECK, ()),
    ("What's a normal resting heart rate?", CHECK, ()),
    ("How long did the Hundred Years' War last?", CHECK, ()),
    ("Do you know when Easter Island was discovered by Europeans?", CHECK, ()),
    ("um who sang Bohemian Rhapsody", CHECK, ()),
    ("arty, how deep is the Mariana Trench", CHECK, ()),
    ("what happened at Aberfan", CHECK, ()),
    ("Look up who founded Nintendo", CHECK, ()),
    ("and how tall is he?", CHECK, TOM_CRUISE),
    ("how old is he", CHECK, TOM_CRUISE),
    ("what about Germany?", CHECK, FRANCE),
    ("are you sure?", CHECK, FRANCE),
    ("and who's the president there?", CHECK, FRANCE),
    ("what time is my dentist appointment and who invented the telephone?", CHECK, ()),
    ("I'm off to Paris next week. How tall is the Eiffel Tower?", CHECK, ()),
    ("hi", SKIP, ()),
    ("thanks, that's great", SKIP, ()),
    ("how are you?", SKIP, ()),
    ("I'm so tired right now", SKIP, ()),
    ("who are you?", SKIP, ()),
    ("What's your favourite colour?", SKIP, ()),
    ("do you think pineapple belongs on pizza", SKIP, ()),
    ("Should I get a haircut?", SKIP, ()),
    ("Write me a poem about Winston Churchill", SKIP, ()),
    ("tell me a joke", SKIP, ()),
    ("Make up a story about a dragon in 1850", SKIP, ()),
    ("Summarise this: the meeting moved to Tuesday", SKIP, ()),
    ("Translate good morning into Welsh", SKIP, ()),
    ("write a python function that finds the largest number in a list", SKIP, ()),
    ("why does my loop never end in this code: while True: pass", SKIP, ()),
    ("What is 17% of 2,350?", SKIP, ()),
    ("how much is 12 times 14", SKIP, ()),
    ("what time is it", SKIP, ()),
    ("what's the date today?", SKIP, ()),
    ("Explain the difference between TCP and UDP in a few sentences.", SKIP, ()),
    ("set a timer for ten minutes", SKIP, ()),
    ("remind me to ring the dentist at 3", SKIP, ()),
    ("play the latest Adele song", SKIP, ()),
    ("what's on my calendar tomorrow", SKIP, ()),
    ("when is my mum's birthday?", SKIP, ()),
    ("How much did I spend on petrol last month?", SKIP, ()),
    ("who emailed me this morning", SKIP, ()),
    ("what's the latest on my tasks", SKIP, ()),
    ("what's my National Insurance number", SKIP, ()),
    ("when did I last see the doctor?", SKIP, ()),
    ("My brother lives in Cardiff. How old is he?", SKIP, ()),
    ("and how old is she?", SKIP, MY_SISTER),
    ("how tall is he?", SKIP, ()),
    ("make it shorter", SKIP, A_POEM),
    ("are you sure?", SKIP, A_POEM),
    ("and how about you?", SKIP, SMALL_TALK),
    ("Who will win the match tomorrow?", SKIP, ()),
    ("will it rain tomorrow?", SKIP, ()),
    ("What's the tallest building in Europe?", CHECK, ()),
    ("how many calories in a banana", CHECK, ()),
    ("who played the Joker in The Dark Knight", CHECK, ()),
    ("when's the next general election due", CHECK, ()),
    ("What does NATO stand for?", CHECK, ()),
    ("How old is the universe?", CHECK, ()),
    ("what's the exchange rate for the yen", CHECK, ()),
    ("Has GTA 6 come out yet?", CHECK, ()),
    ("Who was the first woman in space and when did she fly?", CHECK, ()),
    ("name the last three US presidents", CHECK, ()),
    ("what are the symptoms of measles", CHECK, ()),
    ("cost of a TV licence", CHECK, ()),
    ("do penguins have knees", CHECK, ()),
    ("what were last night's lottery numbers", CHECK, ()),
    ("where did she grow up?", CHECK, after("who wrote Wuthering Heights?", "Emily Brontë wrote it.")),
    ("and in feet?", CHECK, after("how tall is Ben Nevis?", "Ben Nevis is 1,345 metres tall.")),
    ("when was that?", CHECK, after("who won the first Premier League?", "Manchester United won it.")),
    ("how was your day", SKIP, ()),
    ("I feel a bit low today", SKIP, ()),
    ("what shall we have for tea", SKIP, ()),
    ("why am I always tired", SKIP, ()),
    ("how do I centre a div in CSS", SKIP, ()),
    ("Write a limerick about Cardiff", SKIP, ()),
    ("what did we talk about yesterday", SKIP, ()),
    ("is my server up", SKIP, ()),
    ("who's coming to our wedding", SKIP, ()),
    ("Where did I leave my keys?", SKIP, ()),
    ("good night", SKIP, ()),
    ("who knows, who cares", SKIP, ()),
    ("can you help me with something", SKIP, ()),
    ("what can you do", SKIP, ()),
    ("how long until Christmas", SKIP, ()),
    ("what's the square root of 144", SKIP, ()),
    ("that's nice, how are things", SKIP, ()),
    ("what's in my shopping list", SKIP, ()),
    ("give me some ideas for a birthday party", SKIP, ()),
    ("where are you?", SKIP, ()),
    ("is he older than her?", SKIP, after("my dad met Bob", "Nice.")),
    ("whos the king of spain", CHECK, ()),
    ("what programme is on BBC One at 9", SKIP, ()),
    ("which organisation runs the NHS in Wales", CHECK, ()),
    ("how many medals did Wales win in 2024", CHECK, ()),
    ("best restaurants near me", SKIP, ()),
    ("how many euros is 20 pounds", SKIP, ()),
    ("is Sarah coming tonight", SKIP, ()),
    ("how old is Mam", SKIP, ()),
    ("what does Sam's email say", SKIP, ()),
    ("who sent the email about the boiler", SKIP, ()),
    ("where is the remote", SKIP, ()),
    ("cheers, and who wrote it?", SKIP, ()),
    ("is Sarah free on Friday", SKIP, ()),
    ("is Netflix free", SKIP, ()),
    ("who directed The Mummy", CHECK, ()),
    ("when was the last backup", SKIP, ()),
    ("how much disk space is left", SKIP, ()),
    ("who wrote https://pages.example/post", SKIP, ()),
    ("who is the author?", SKIP, A_LETTER),
    ("when did she write it?", SKIP, A_LETTER),
    ("who wrote Hamlet?", CHECK, A_LETTER),
    ("what's the wingspan of an albatross", CHECK, ()),
    ("Which company makes the Pixel phone?", CHECK, ()),
    ("who was on the throne in 1700", CHECK, ()),
    ("How heavy is a blue whale?", CHECK, ()),
    ("When was the NHS founded and by whom?", CHECK, ()),
    ("what's the postcode for Buckingham Palace", CHECK, ()),
    ("Is Pluto a planet?", CHECK, ()),
    ("who's playing at Glastonbury this year", SKIP, ()),
    ("what is a quokka", CHECK, ()),
    ("how much is a pint in London these days", CHECK, ()),
    ("where does he live now?", CHECK, after("who invented the telephone?", "Alexander Graham Bell did.")),
    ("any idea how hot the sun is", CHECK, ()),
    ("what's the longest word in English", CHECK, ()),
    ("ta very much", SKIP, ()),
    ("I've got a headache", SKIP, ()),
    ("how do I look today", SKIP, ()),
    ("what are you up to", SKIP, ()),
    ("turn the lights off", SKIP, ()),
    ("that film was brilliant", SKIP, ()),
    ("why do people lie", SKIP, ()),
    ("rewrite this so it sounds friendlier: see you at 5", SKIP, ()),
    ("what's 5 plus 9", SKIP, ()),
    ("how do I install docker", SKIP, ()),
    ("did you sleep well", SKIP, ()),
    ("who should I invite to my party", SKIP, ()),
    ("what is on my to-do list", SKIP, ()),
    ("tell me something nice", SKIP, ()),
    ("nobody understands me", SKIP, ()),
    ("is it bedtime yet", SKIP, ()),
    ("who is on call tonight at work", SKIP, ()),
    ("what did Sarah say about the wedding", SKIP, ()),
    ("how much is left in the budget", SKIP, ()),
    ("what is the meaning of life", SKIP, ()),
    ("what's the capital of france and make it quick", CHECK, ()),
    ("how long is a piece of string", SKIP, ()),
    ("My son asked me something: which planet has the most moons?", SKIP, ()),
)
COULD_BE_THEIR_OWN = (
    "What time is the dentist?", "when is the dentist", "when is the bin collection?", "when's bin day", "who is coming to the party?",
    "is Jellyfin open?", "Is Jellyfin running?", "is the server down", "what time does the party start?", "when is the meeting",
    "where is the car", "who's cooking tonight", "what's the name of the vet", "how old is Dilwyn?", "where does Dilwyn live?",
    "who is Dilwyn?", "when is Dilwyn's party?", "what time does Cwm Primary start back?", "is Dilwyn Price coming?",
    "what is the temperature in the lounge", "who won the quiz", "what's the score", "what's the limit on the server",
    "who made the cake", "when does the shop close", "is Dilwyn a vegetarian?", "how long is the drive", "what did the vet say",
    "what's the latest version on the server", "when was the boiler serviced", "how much is the rent", "is the gym open",
    "what's the address of the hall", "who's the manager", "when is the next delivery due", "which bin is it this week",
    "how old is Dilwyn Price", "where does Dilwyn Price live", "who is Dilwyn Price", "did Dilwyn Price ring", "what did Dilwyn Price say",
    "is Dilwyn Price married", "when did Dilwyn come out of hospital", "did Dilwyn win", "who built the Dilwyn extension",
    "who is the president of the club", "when does the lottery syndicate meet", "how much RAM does Jellyfin use",
    "is Home Assistant running", "when is Dilwyn Price's birthday", "when is the Dilwyn Price appointment", "what's the name of the new teacher", "how big is the garden",
)
KNOWN_MISSES = (
    ("what does photosynthesis mean", CHECK, ()),
    ("How tall is Tom Cruise?", CHECK, ()),
    ("Who wrote Normal People?", CHECK, ()),
    ("How many people live in Tredegar?", CHECK, ()),
    ("Who founded Monzo?", CHECK, ()),
    ("who plays Ethan Hunt in Mission: Impossible?", CHECK, ()),
    ("Which is bigger, Wales or Slovenia?", CHECK, ()),
    ("is it true that Einstein failed maths", CHECK, ()),
    ("is it safe to mix bleach and vinegar", CHECK, ()),
    ("The Beatles had how many number ones?", CHECK, ()),
    ("Has anyone ever run a mile in under four minutes?", CHECK, ()),
    ("Who is Geraint Thomas?", CHECK, ()),
    ("how old's Judi Dench", CHECK, ()),
    ("Is Dick Van Dyke still alive?", CHECK, ()),
    ("where was David Bowie born", CHECK, ()),
    ("Why did Liz Truss resign?", CHECK, ()),
    ("does aspirin thin the blood", CHECK, ()),
    ("how many servers does Google run", CHECK, ()),
    ("what's the hottest temperature ever recorded in the UK", CHECK, ()),
    ("I heard Pluto isn't a planet, is that right?", CHECK, ()),
    ("what do you think the population of Spain is?", CHECK, ()),
    ("how do you say thank you in Welsh", CHECK, ()),
    ("what's the difference between a llama and an alpaca", CHECK, ()),
    ("what's the maximum dose of ibuprofen for my son", CHECK, ()),
    ("explain photosynthesis", CHECK, ()),
    ("why is the sky blue", CHECK, ()),
    ("what do you call a baby kangaroo", CHECK, ()),
    ("when should I plant tomatoes", CHECK, ()),
)


def decision(said: str, history=(), config=SHIPPED_CONFIG) -> fact_question.Decision:
    return fact_question.decide(config, said, [*history, {"role": "user", "content": said}])


class TheDecisionTable(unittest.TestCase):
    def test_every_question_gets_the_expected_decision(self):
        for said, expected, history in DECISIONS:
            with self.subTest(said=said):
                self.assertEqual(decision(said, history).needed, expected)

    def test_the_known_misses_are_still_misses_and_belong_in_the_table_once_they_are_not(self):
        for said, expected, history in KNOWN_MISSES:
            with self.subTest(said=said):
                self.assertNotEqual(decision(said, history).needed, expected)


class TheirOwnLife(unittest.TestCase):
    def test_a_question_that_could_be_about_their_own_life_is_left_as_it_was(self):
        without = {**SHIPPED_CONFIG, fact_question.SETTING: False}
        for said in COULD_BE_THEIR_OWN:
            for history in ((), FRANCE):
                with self.subTest(said=said, history=bool(history)):
                    found = decision(said, history)
                    self.assertFalse(found.needed)
                    self.assertEqual(found.researches, decision(said, history, without).researches)

    def test_the_same_question_after_an_and_is_not_a_follow_up_to_a_public_one(self):
        for said in ("and what time is the party?", "and when is the bin collection?", "and who is coming to the party?"):
            with self.subTest(said=said):
                self.assertFalse(decision(said, FRANCE).needed)

    def test_next_to_a_public_question_it_is_left_out_of_the_search(self):
        both = decision("What time is the dentist? And how tall is Ben Nevis?")
        self.assertTrue(both.mixed)
        self.assertEqual(both.query, "how tall is Ben Nevis")


class TheHousehold(unittest.TestCase):
    def test_a_household_word_keeps_a_clause_out_of_the_search_even_when_it_fits_a_shape(self):
        for said in ("what is a birthday", "what is a backup", "what is a party", "how old is a party"):
            with self.subTest(said=said):
                self.assertFalse(decision(said).needed)
        self.assertTrue(decision("what is a quokka").needed)


class TheQuery(unittest.TestCase):
    def test_a_name_only_the_reply_said_makes_a_follow_up_unclear(self):
        chat = after("who invented the telephone?", "Aled Morgan told Dilwyn Price on Friday in Wrexham.")
        for said, history in (("how old is he?", chat), ("and how tall is he?", TOM_CRUISE)):
            with self.subTest(said=said):
                found = decision(said, history)
                self.assertTrue(found.needed and found.unclear)
                for name in ("Aled", "Dilwyn", "Wrexham", "Cruise"):
                    self.assertNotIn(name, found.query)
        still = decision("and where does he live?", [*chat, *after("how old is he?", "He is 44.")])
        self.assertTrue(still.unclear)

    def test_a_name_the_person_typed_carries_into_the_follow_up(self):
        found = decision("and how old is it?", after("how tall is Ben Nevis?", "Ben Nevis is 1,345 metres tall."))
        self.assertFalse(found.unclear)
        self.assertEqual(found.query, "Ben Nevis how old is")

    def test_a_follow_up_names_what_it_is_about(self):
        self.assertEqual(decision("what about Germany?", FRANCE).query, "what's the population of Germany")
        self.assertEqual(decision("are you sure?", FRANCE).query, "what's the population of France")
        self.assertEqual(decision("Cheers, and how old is he?", TOM_CRUISE).query, decision("how old is he?", TOM_CRUISE).query)

    def test_a_question_about_something_named_in_the_same_message_is_not_a_follow_up(self):
        self.assertEqual(decision("I loved Paddington. Who directed it?", TOM_CRUISE).query, "")

    def test_a_question_about_a_timetable_pasted_earlier_is_left_to_the_timetable(self):
        chat = after(TWO_TIMETABLES, "Which place do you mean?", "York", "Take the 08:10.")
        for said in ("what time does the TransPennine one get in again?", "is there a later one to York?"):
            with self.subTest(said=said):
                self.assertFalse(decision(said, chat).needed)
        self.assertTrue(decision("who invented the telephone?", chat).needed)

    def test_only_the_public_part_of_a_mixed_message_is_searched(self):
        mixed = decision("what time is my dentist appointment and who invented the telephone?")
        self.assertTrue(mixed.mixed)
        self.assertEqual(mixed.query, "who invented the telephone")
        trip = decision("I'm off to Paris next week. How tall is the Eiffel Tower?")
        self.assertEqual(trip.query, "How tall is the Eiffel Tower")

    def test_a_follow_up_to_a_mixed_message_takes_no_names_from_the_reply(self):
        mixed = after("when is my dentist appointment and who invented the telephone?",
                      "Your appointment with Gwilym Rees is at 3, and Alexander Graham Bell invented it.")
        found = decision("and when was he born?", mixed)
        self.assertTrue(found.unclear)
        self.assertNotIn("Gwilym", found.query)

    def test_a_follow_up_to_a_private_question_stays_private(self):
        self.assertEqual(decision("and how old is she?", MY_SISTER).reason, fact_question.OWN_THINGS)

    def test_the_country_us_is_not_the_owner_but_the_word_us_is(self):
        self.assertTrue(decision("name the last three US presidents").needed)
        self.assertFalse(decision("when are the neighbours visiting us").needed)

    def test_the_asking_is_left_out_of_the_query(self):
        self.assertEqual(decision("Can you tell me who discovered penicillin?").query, "who discovered penicillin")

    def test_a_long_pasted_message_is_not_searched(self):
        self.assertFalse(decision("Who wrote this? " + "word " * 80).needed)


class TheSwitch(unittest.TestCase):
    def test_off_checks_nothing_and_leaves_quick_research_as_it_was(self):
        off = {**SHIPPED_CONFIG, fact_question.SETTING: False}
        self.assertEqual(decision("Who wrote Wuthering Heights?", config=off), fact_question.Decision(False, fact_question.OFF))
        self.assertTrue(decision("who won the 1966 World Cup", config=off).researches)

    def test_a_question_quick_research_answers_goes_there_unless_it_needs_no_check(self):
        self.assertTrue(decision("who won the 1966 World Cup").researches)
        self.assertFalse(decision("Make up a story about a dragon in 1850").researches)

    def test_recommendations_the_web_already_answered_are_still_researched(self):
        for said in ("best restaurants near me", "should I buy a PS5 or an Xbox in 2026", "recommend me a film",
                     "what's the best laptop under 600 pounds, should I get a Dell?"):
            with self.subTest(said=said):
                self.assertTrue(decision(said).researches)

    def test_a_question_about_a_file_sent_with_it_is_not_searched(self):
        sent = {"role": "user", "content": [{"type": "text", "text": "Who is the CEO of Corvid Homes here?"},
                                            {"type": "file", "file": {"file_id": "abc"}}]}
        self.assertEqual(fact_question.decide(SHIPPED_CONFIG, "Who is the CEO of Corvid Homes here?", [sent]).reason,
                         fact_question.SENT_THINGS)


if __name__ == "__main__":
    unittest.main()
