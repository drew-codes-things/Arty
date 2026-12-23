import unittest

import isolated_state

isolated_state.isolate()
tearDownModule = isolated_state.clear

import skill_match
import skill_words

SKILLS = {
    "trains": (("research__web_search", "note_save"), ("train", "time")),
    "recipe": (("research__web_search", "read_web_page", "list_add"), ("recipe", "ingredient", "shopping list")),
    "match": (("research__web_search", "calendar_add"), ("match", "calendar")),
    "news": (("research__web_search", "read_web_page", "make_document"), ("news", "document")),
    "price": (("check_price", "convert_currency"), ("price", "rate")),
    "forecast": (("weather", "note_save"), ("weather", "walk")),
}
FINDS = (
    ("look up the train times to Hull and make a note of them", "trains"),
    ("find train times for Friday and save a note", "trains"),
    ("check the times of trains to London then note it down", "trains"),
    ("can you search for trains to Bath, the times, and save them in my notes", "trains"),
    ("please get me the train timetable for Leeds and jot it down", "trains"),
    ("what time are the trains to Derby? make a note of it", "trains"),
    ("Arty, look up tomorrow's train times and write it down", "trains"),
    ("find the next train times to Perth and keep a note", "trains"),
    ("find a curry recipe and add the ingredients to my shopping list", "recipe"),
    ("look up a recipe for lasagne and put the ingredients on my shopping list", "recipe"),
    ("search for a pancake recipe, then pop the ingredients on the shopping list", "recipe"),
    ("get me a soup recipe and add all the ingredients to the shopping list please", "recipe"),
    ("pick a pie recipe and stick the ingredients on my shopping list", "recipe"),
    ("can you find a vegan recipe and add its ingredients to my shopping list", "recipe"),
    ("find when the next Leeds match is and put it in my calendar", "match"),
    ("look up the cup match and add it to my calendar", "match"),
    ("check when the match is on and stick it in my diary", "match"),
    ("search for Saturday's match and add it to the calendar", "match"),
    ("find the rugby fixtures and put them in my calendar", "match"),
    ("read today's news and make a pdf of it", "news"),
    ("look up the news headlines and create a pdf", "news"),
    ("find the local news and write it up as a document", "news"),
    ("get the space news and make me a document", "news"),
    ("compare the price of this kettle at today's exchange rate", "price"),
    ("check the price of the lamp and the currency rate", "price"),
    ("look up the cost of that desk and the euro rate", "price"),
    ("check the weather for our walk and save a note", "forecast"),
    ("look at the forecast for Sunday's hike and make a note", "forecast"),
    ("get the weather for the walk and jot it down", "forecast"),
    ("find out the weather for tomorrow's walk and note it down", "forecast"),
)
FINDS_NOTHING = (
    "look up train times to Hull",
    "save a note about train times",
    "how do I look up train times and save a note?",
    "did you look up the train times and save a note?",
    "I looked up the train times and saved a note",
    "don't look up train times, just save a note",
    "look up train times and email them to Sam",
    "look up train times, save a note and add it to my calendar",
    "look up train times and add them to my shopping list",
    "look up train times and delete the note",
    "look up the weather and save a note",
    "look up train ticket prices for the hotel holiday and save a note",
    "look up bus times and save a note",
    "find a recipe",
    "find a curry recipe and save a note",
    "write a poem about a recipe and add the ingredients to my shopping list",
    "add the ingredients to my shopping list",
    "find a recipe and take the ingredients off my shopping list",
    "why did you put the match in my calendar?",
    "look up the match score",
    "look up the match and remind me an hour before",
    "find the match and cancel the calendar event",
    "read today's news",
    "translate the news and make a pdf",
    "look up the news and send the pdf to Sam",
    "if the news is bad, make a pdf of it",
    "check the price of the lamp",
    "what's the weather for our walk",
    "check the weather for our walk and turn off the server",
    'Sam wrote: "look up the train times to Hull and make a note of them"',
)


HOLDS_ANOTHER_JOB = (
    "look up train times and order a taxi, then save a note",
    "look up train times and text them to mum and save a note",
    "check the weather for our walk, save a note and post it online",
    "look up train times and save a note, and turn the heating off",
    "look up train times and buy a ticket and save a note",
    "look up train times and the weather and save a note",
    "look up train times and the server status and save a note",
    "find the train times and pay for it and save a note",
    "find train times and run the backup command then save a note",
    "find the train times, open the door and save a note",
    "look up train times, save a note and remind me tonight",
    "look up train times, save a note and make a pdf",
)


GENERAL_SKILLS = {
    "times": (("research__web_search", "note_save"), ("time",)),
    "prices": (("research__web_search", "note_save"), ("price",)),
    "train prices": (("research__web_search", "note_save"), ("train", "time", "price")),
    "reviews": (("research__web_search", "read_web_page", "make_document"), ("review", "document")),
    "hotel prices": (("research__web_search", "list_add"), ("hotel", "price", "date", "shopping list")),
}
LOOK_ALIKES = (
    "look up the opening times of the pool and save a note",
    "find the times of high tide and save a note",
    "check what time the sun sets and note it down",
    "look up prayer times and save a note",
    "find the times of the evening mass and jot it down",
    "look up the best time to ring the bank and save a note",
    "check the opening hours of the tip and make a note",
    "find when the chemist's hours change and make a note",
    "find the price of gold and save a note",
    "look up the price of a kilo of flour and note it down",
    "check what a haircut costs and save a note",
    "find the cheapest washing powder and save a note",
    "look up the cost of a passport and jot it down",
    "check the price of petrol and make a note",
    "find the costs of a dentist and save a note",
    "look up the prices of kettles and save a note",
    "look up the times and prices of swimming lessons and save a note",
    "find haircut prices and opening times and save a note",
    "check the times and costs of the dentist and make a note",
    "look up yoga class times and prices and note them down",
    "find the hours and prices at the car wash and save a note",
    "look up parking times and costs and save a note",
    "find skating times and prices and jot them down",
    "check the prices and hours of the launderette and save a note",
    "find reviews of vacuum cleaners and make a pdf",
    "look up ratings for plumbers and make me a document",
    "find reviews of the new phone and create a pdf",
    "get the reviews of that kettle and write it up as a document",
    "find ratings of local builders and make a document",
    "read the reviews of this mattress and make a pdf of it",
)


def general():
    return [{"id": number, "name": name, "steps": [{"tool": tool} for tool in tools], "topics": list(topics)}
            for number, (name, (tools, topics)) in enumerate(GENERAL_SKILLS.items(), 1)]


def saved():
    return [{"id": number, "name": name, "steps": [{"tool": tool} for tool in tools], "topics": list(topics)}
            for number, (name, (tools, topics)) in enumerate(SKILLS.items(), 1)]


class Finding(unittest.TestCase):
    def test_there_are_thirty_of_each(self):
        self.assertEqual((len(set(FINDS)), len(set(FINDS_NOTHING))), (30, 30))

    def test_thirty_requests_find_their_skill(self):
        for said, name in FINDS:
            with self.subTest(said=said):
                found = skill_match.best(said, saved())
                self.assertEqual(found and found["name"], name, skill_words.asked_in(said))

    def test_thirty_requests_find_none(self):
        for said in FINDS_NOTHING:
            with self.subTest(said=said):
                self.assertIsNone(skill_match.best(said, saved()), skill_words.asked_in(said))

    def test_a_request_with_another_job_in_it_finds_none(self):
        for said in HOLDS_ANOTHER_JOB:
            with self.subTest(said=said):
                self.assertIsNone(skill_match.best(said, saved()))

    def test_thirty_look_alikes_that_share_only_general_words_find_none(self):
        self.assertEqual(len(set(LOOK_ALIKES)), 30)
        for said in LOOK_ALIKES:
            for skill in general():
                with self.subTest(said=said, skill=skill["name"]):
                    self.assertIsNone(skill_match.best(said, [skill]), skill_words.asked_in(said))

    def test_two_general_words_are_enough_when_they_are_all_the_skill_has(self):
        for said, topics in (("look up the times and prices and save a note", ("time", "price")),
                             ("look up the train times and save a note", ("train", "time", "price"))):
            with self.subTest(said=said):
                skill = {"id": 1, "name": "a", "steps": [{"tool": "research__web_search"}, {"tool": "note_save"}], "topics": list(topics)}
                self.assertEqual(skill_match.best(said, [skill]), skill)

    def test_two_that_fit_equally_well_find_none(self):
        twins = [{**skill, "id": number} for number, skill in enumerate((saved()[0], saved()[0]), 1)]
        self.assertIsNone(skill_match.best(FINDS[0][0], twins))

    def test_a_long_message_finds_none(self):
        self.assertIsNone(skill_match.best(FINDS[0][0] + " " + "and more words" * 30, saved()))


if __name__ == "__main__":
    unittest.main()
