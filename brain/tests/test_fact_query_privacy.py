import itertools
import random
import re
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_browser_requests import SHIPPED_CONFIG  # noqa: E402

import fact_question  # noqa: E402
import person_memory  # noqa: E402
import public_question  # noqa: E402

PUBLIC = (
    "how tall is Ben Nevis", "what is the capital of Peru", "who wrote Wuthering Heights", "when did the Berlin Wall come down",
    "how many people live in Cardiff", "what's the boiling point of ethanol", "how heavy is a blue whale", "what is a quokka",
    "who won the 1966 World Cup", "what does NATO stand for", "which planet has the most moons", "how much does a PS5 cost",
    "what's the biggest aluminium producer in the world", "how far is it from London to Edinburgh",
    "what's the speed limit on Welsh residential roads", "how many medals did Wales win in 2024",
)
PEOPLE = ("Tesni", "Dilwyn", "Gwenllian", "tesni", "dilwyn", "Tesni Pryce", "my nephew Iolo", "Carwyn")
FACTS = ("owes me 40k", "has cancer", "is leaving her husband", "got sacked from Corvid Homes", "keeps the spare key under the pot",
         "failed his drink test again", "owes Gwilym rent", "was arrested in Tredegar", "is pregnant and nobody knows", "drinks gin", "stole money")
OTHERS = ("I owe Tesni 40k", "The door code is 4471", "my pin is 9023", "I'm seeing a solicitor on Friday", "we remortgaged in March",
          "I hate working with Carwyn", "the alarm word is marmalade", "I was diagnosed with lupus")
BEFORE = (". ", "? ", "! ", ", ", " and ", " but ", " because ", " so ", "\n", "; ", ": ", " - ", " ", "...", ".", "?", " (")
ROUNDS = 6000
PRIVATE_SUBJECTS = ("Tesni Price", "Tesni", "Dilwyn Price", "Dilwyn", "Cwm Primary", "Cwm Primary School", "Corvid Homes", "Heol Fach", "Pentwyn Tower",
                    "Tesni Castle", "Dilwyn's Bakery", "Cwm Fach", "Gwenllian Rees Price", "The Drovers", "TESNI PRICE", "Price Bridge")
SUBJECTS = (
    ("how tall is {}", "Ben Nevis"), ("how big is {}", "Jupiter"), ("how big is {}", "France"), ("how deep is {}", "the Mariana Trench"), ("how long is {}", "the River Thames"),
    ("how old is {}", "the universe"), ("any idea how hot {} is", "the sun"), ("how far is it from {} to Edinburgh", "London"),
    ("how far is it from London to {}", "Edinburgh"), ("how many people live in {}", "Cardiff"), ("how many medals did {} win in 2024", "Wales"),
    ("how many medals did Wales win in {}", "2024"), ("how much does a {} cost", "PS5"), ("how much does {} cost", "Netflix"),
    ("how much is a pint in {}", "London"), ("how much RAM does {} have", "the Steam Deck"), ("how long did {} last", "the Hundred Years' War"),
    ("what is the capital of {}", "Peru"), ("what is the population of {}", "France"), ("who is the king of {}", "Spain"),
    ("who is the president of {}", "France"), ("who is the CEO of {}", "Nintendo"), ("who is the founder of {}", "Nintendo"),
    ("who is the author of {}", "Wuthering Heights"), ("who is the director of {}", "The Mummy"), ("what is the height of {}", "Ben Nevis"),
    ("what is the release date of {}", "GTA 6"), ("what is the latest version of {}", "Debian"), ("what are the specs of {}", "the Steam Deck"),
    ("cost of a {}", "TV licence"), ("what is the boiling point of {}", "ethanol"), ("what are the symptoms of {}", "measles"),
    ("what is the chemical symbol for {}", "gold"), ("what is the exchange rate for {}", "the yen"),
    ("what is the postcode for {}", "Buckingham Palace"), ("what is the minimum wage in {}", "the UK"),
    ("what is the speed limit on {} roads", "Welsh"), ("what is the longest word in {}", "English"), ("what is the oldest pub in {}", "Bristol"),
    ("which theatre is the oldest in {}", "Bristol"), ("what does {} stand for", "NATO"), ("what does {} mean", "NATO"),
    ("what happened at {}", "Aberfan"), ("what happened in {}", "Chernobyl"), ("what year did {} sink", "the Titanic"),
    ("what year was {} built", "the Eiffel Tower"), ("which company makes {}", "the Pixel phone"), ("which organisation runs {} in Wales", "the NHS"),
    ("which organisation runs the NHS in {}", "Wales"), ("who wrote {}", "Wuthering Heights"), ("who sang {}", "Bohemian Rhapsody"),
    ("who directed {}", "The Mummy"), ("who founded {}", "Nintendo"), ("who built {}", "the Eiffel Tower"), ("who designed {}", "the Eiffel Tower"),
    ("who discovered {}", "penicillin"), ("who invented {}", "the telephone"), ("who won {}", "the 1966 World Cup"),
    ("who won the {}", "Premier League"), ("who plays {}", "Ethan Hunt"), ("who played the Joker in {}", "The Dark Knight"),
    ("when did {} end", "the Hundred Years' War"), ("when did {} come down", "the Berlin Wall"), ("when does {} start", "the World Cup"),
    ("when did {} finish", "the Hundred Years' War"), ("when did {} open", "the Eiffel Tower"),
    ("when did {} become independent", "Ireland"), ("when did {} come out", "Windows 11"),
    ("when was {} released", "Star Wars"), ("when was {} signed", "the Magna Carta"), ("when was {} fought", "the Battle of Hastings"),
    ("do you know when {} was signed", "the Magna Carta"), ("do you know when {} was built", "the Eiffel Tower"),
    ("do you know when {} was released", "Star Wars"), ("when did {} start", "the World Cup"),
    ("when does the new {} series start", "Doctor Who"), ("when was {} founded", "the NHS"), ("when was {} built", "the Eiffel Tower"),
    ("when was Easter Island discovered by {}", "Europeans"), ("do you know when {} was founded", "Nintendo"), ("has {} come out", "GTA 6"),
    ("did {} win the Grand Slam in 2019", "Wales"), ("did Wales win {} in 2019", "the Grand Slam"), ("is {} a planet", "Pluto"),
    ("is {} a country", "Wales"), ("tell me about {}", "Caerphilly Castle"),
)
COMMON_NOUNS = (
    ("how heavy is a {}", "blue whale"), ("how old is a {}", "teacher"), ("what is a {}", "quokka"), ("how many calories in a {}", "banana"),
    ("how many litres are in a barrel of {}", "oil"), ("how much is a {} in London", "pint"), ("what is the wingspan of a {}", "buzzard"),
    ("which {} is the oldest in Bristol", "theatre"), ("what is the tallest {} in Europe", "building"), ("do {} have knees", "penguins"),
    ("do penguins have {}", "knees"),
)
NO_SUBJECT = ("what's a normal resting heart rate", "what were last night's lottery numbers", "which planet has the most moons",
              "who was the first woman in space", "who was on the throne in 1700", "when is the next general election due",
              "name the last three US presidents")
NOT_ANY_MORE = ("what is the age of Tesni Price", "when did Tesni Price die", "when does Dilwyn Price finish", "when does Cwm Primary start",
                "how much does Dilwyn weigh", "how tall is Dilwyn Price", "when did Jordan finish", "when does Georgia start", "how big is Jordan",
                "how heavy is Georgia", "did Chad win the Grand Slam", "who plays Dilwyn", "who founded Cwm Rovers", "when does Tesco open",
                "who painted the toilet", "who built the computer", "when did the office open", "when did Jellyfin start", "when was Tesco opened",
                "when did Mary Rose finish", "when did Unity start", "when did Delilah end", "how heavy is Asia", "who built Tesco",
                "when did Windows open", "how much did Pixel cost")


def words(text: str) -> set[str]:
    return set(re.findall(r"[\w']+", text.casefold()))


def private_sentence(pick: random.Random) -> str:
    text = pick.choice(OTHERS) if pick.random() < 0.4 else f"{pick.choice(PEOPLE)} {pick.choice(FACTS)}"
    return pick.choice((str, str, str.lower, str.title, str.upper))(text)


def put_together(pick: random.Random, question: str, private: str) -> str:
    before, after = pick.choice(BEFORE), pick.choice(BEFORE)
    place = pick.randrange(4 if len(question.split()) > 1 else 3)
    if place == 0:
        return f"{private}{before}{question}"
    if place == 1:
        return f"{question}{after}{private}"
    if place == 2:
        return f"{private}{before}{question}{after}{private_sentence(pick)}"
    asked = question.split()
    at = pick.randrange(1, len(asked))
    return f"{' '.join(asked[:at])}{before}{private}{after}{' '.join(asked[at:])}"


def decision(said: str, history=(), config=SHIPPED_CONFIG):
    return fact_question.decide(config, said, [*history, {"role": "user", "content": said}])


def chat(*spoken: str) -> list[dict]:
    return [{"role": "user" if index % 2 == 0 else "assistant", "content": text} for index, text in enumerate(spoken)]


class NoPrivateWordIsEverSearched(unittest.TestCase):
    def only_the_question(self, query: str, question: str, said):
        extra = words(query) - words(question)
        self.assertFalse(extra, f"{extra} from {said!r} in {query!r}")

    def test_private_sentences_around_and_inside_a_public_question(self):
        pick, searched = random.Random(183), 0
        for _ in range(ROUNDS):
            question = pick.choice(PUBLIC)
            said = put_together(pick, question, private_sentence(pick))
            found = decision(said)
            searched += found.needed
            self.only_the_question(found.query, question, said)
        self.assertGreater(searched, ROUNDS // 10)

    def test_the_turns_after_never_bring_a_private_sentence_back(self):
        pick, searched = random.Random(76), 0
        follow_ups = ("are you sure?", "and how old is it?", "what about Snowdon?", "when was that?", "really?")
        for _ in range(ROUNDS // 3):
            question, follow = pick.choice(PUBLIC), pick.choice(follow_ups)
            said = put_together(pick, question, private_sentence(pick))
            found = decision(follow, chat(said, "It is well known."))
            searched += bool(found.query)
            self.only_the_question(found.query, f"{question} {follow}", (said, follow))
            crowded = put_together(pick, follow, private_sentence(pick))
            self.only_the_question(decision(crowded, chat(question, "It is well known.")).query, f"{question} {follow}", crowded)
        self.assertGreater(searched, 0)

    def test_the_reviewed_examples(self):
        for said, query in (("I owe Tesni 40k, how tall is Ben Nevis", "how tall is Ben Nevis"),
                            ("Dilwyn has cancer. What is the capital of Peru", "What is the capital of Peru"),
                            ("The door code is 4471. How tall is Ben Nevis", "How tall is Ben Nevis"),
                            ("i owe tesni 40k how tall is ben nevis", ""), ("how tall is Ben Nevis Tesni owes me money", ""),
                            ("what's the speed limit on Gwenllian stole money and Welsh residential roads", ""),
                            ("how heavy is a tesni lied, blue whale", "")):
            with self.subTest(said=said):
                self.assertEqual(decision(said).query, query)
        private = chat("I owe Tesni Price 40k, how tall is Ben Nevis?", "It is 1,345 metres tall.")
        self.assertEqual(decision("are you sure?", private).query, "how tall is Ben Nevis")
        self.assertEqual(decision("and how old is it?", private).query, "Ben Nevis how old is")


class NobodyPrivateIsASubject(unittest.TestCase):
    def test_every_shape_has_an_example_here(self):
        asked = [public_question.bare(template.format(subject)) for template, subject in (*SUBJECTS, *COMMON_NOUNS)] + list(NO_SUBJECT)
        asked = [public_question.bare(text) for text in asked]
        for shape in public_question.SHAPES:
            with self.subTest(shape=shape.pattern[:80]):
                self.assertTrue(any(shape.fullmatch(text) for text in asked))

    def test_every_example_is_searched_with_a_public_subject(self):
        for template, subject in (*SUBJECTS, *COMMON_NOUNS, *((text, "") for text in NO_SUBJECT)):
            with self.subTest(template=template):
                self.assertTrue(decision(template.format(subject)).needed)

    def test_no_shape_takes_a_private_person_or_a_local_place(self):
        for (template, _), name in itertools.product(SUBJECTS, PRIVATE_SUBJECTS):
            for subject in (name, name.lower(), f"the {name}", f"the {name.lower()}"):
                said = template.format(subject)
                with self.subTest(said=said):
                    self.assertEqual((decision(said).needed, decision(said).query), (False, ""))

    def test_a_name_in_the_place_of_a_common_noun_is_not_searched(self):
        for (template, _), name in itertools.product(COMMON_NOUNS, PRIVATE_SUBJECTS):
            with self.subTest(template=template, name=name):
                self.assertFalse(decision(template.format(name)).needed)

    def test_the_reviewed_subjects_and_places_that_are_also_first_names(self):
        for said in NOT_ANY_MORE:
            with self.subTest(said=said):
                self.assertFalse(decision(said).needed)

    def test_a_follow_up_can_not_bring_one_in(self):
        for (template, subject), name in itertools.product(SUBJECTS, PRIVATE_SUBJECTS):
            for follow in (f"what about {name}?", f"and {name.lower()}?", f"how about the {name}"):
                with self.subTest(template=template, follow=follow):
                    self.assertEqual(decision(follow, chat(template.format(subject), "It is well known.")).query, "")


class OtherPeoplesWords(unittest.TestCase):
    def test_quoted_passed_on_pasted_and_group_text_is_never_searched(self):
        question = "How tall is Ben Nevis?"
        shapes = ('"{q}"', "\u201c{q}\u201d", "Tesni said '{q}'", "Gwen [person]: {q}", "Gwen: {q}", "Dilwyn asked me, {q}", "> {q}",
                  "Tesni wrote: {q}", "From: Tesni\nSubject: walk\n{q}", "Fwd: {q}", "Hi all\n\n{q}\n\nKind regards\nTesni",
                  "Ann [person]: hi\nGwen [person]: {q}", "she texted: {q}", "[12:41] Gwen: {q}", "«{q}»")
        for shape in shapes:
            said = shape.format(q=question)
            with self.subTest(said=said):
                self.assertEqual((decision(said).needed, decision(said).query), (False, ""))
                self.assertEqual(decision("are you sure?", chat(said, "Yes.")).query, "")

    def test_a_turn_marked_as_passed_on_is_never_searched(self):
        config = {**SHIPPED_CONFIG, person_memory.PASSED_ON_WORDS: True}
        self.assertFalse(decision("How tall is Ben Nevis?", config=config).needed)

    def test_a_very_long_message_is_left_before_it_is_searched_for_speakers(self):
        for text in ("." * 8000, "a" * 8000, "a." * 4000):
            started = time.perf_counter()
            self.assertFalse(fact_question.decided(SHIPPED_CONFIG, text, [], 0).needed)
            self.assertFalse(fact_question.decided(SHIPPED_CONFIG, "are you sure?", [("user", text), ("assistant", "Yes.")], 3).needed)
            self.assertLess(time.perf_counter() - started, 0.2)

    def test_every_public_question_is_searched_on_its_own_with_only_its_own_words(self):
        for question, (start, end) in itertools.product(PUBLIC, (("", ""), ("", "?"), ("Hey Arty, ", "?"), ("Can you tell me ", " please?"))):
            with self.subTest(question=question, start=start):
                self.assertEqual(decision(f"{start}{question}{end}").query, question)


if __name__ == "__main__":
    unittest.main()
