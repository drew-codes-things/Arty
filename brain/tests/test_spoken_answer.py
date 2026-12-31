import random
import sys
import time
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import chat_only  # noqa: E402
import notify  # noqa: E402
import only_talks  # noqa: E402
import policy  # noqa: E402
import safety  # noqa: E402
import spoken_answer  # noqa: E402

PRICES = ("| Plan | Price |\n|---|---|\n| Basic | £3.50 |\n| Family | £9 |\n| Student | £4 |\n| Pro | £12 |\n")
SAID = (
    ("You need three things:\n- milk\n- eggs\n- bread\n\nThat's all.",
     ["You need three things: first milk, second eggs, third bread.", "That's all."]),
    ("- milk\n- eggs\n- bread", ["Three things: first milk, second eggs, third bread."]),
    ("To pack:\n1. Socks\n2. Shoes\n3. Hat\n4. Gloves\n5. Scarf", ["To pack: first Socks, second Shoes, third Hat.", "Fourth Gloves, fifth Scarf."]),
    ("1. Open the settings. Then tap the Wi-Fi row near the top.\n2. Tap your network.",
     ["Two things:", "First, Open the settings. Then tap the Wi-Fi row near the top.", "Second, Tap your network."]),
    ("- [x] Milk\n- [ ] Eggs", ["Two things: first Milk, done, second Eggs."]),
    ("- Fruit\n  - apples\n  - pears\n- Bread", ["Two things: first Fruit, apples, pears, second Bread."]),
    ("1. Just restart it", ["Just restart it."]),
    ("3. Boil\n4. Stir\n7. Serve", ["Three things: third Boil, fourth Stir, seventh Serve."]),
    ("1. Boil\n1. Stir\n1. Serve", ["Three things: first Boil, second Stir, third Serve."]),
    ("Run this:\n```bash\nrm -rf build\n```\nThen restart.", ["Run this:", "The code is on your screen.", "Then restart."]),
    ("Run `npm install` in `app`.", ["Run the code on your screen in app."]),
    (f"{PRICES}\nGet Family.", ["Price goes from 3 pounds 50 for Basic to 12 pounds for Pro.", "The full table is on your screen.", "Get Family."]),
    ("| Fruit | Price |\n|---|---|\n| Apples | £1 |\n| Pears | £2.50 |", ["Apples: 1 pound.", "Pears: 2 pounds 50."]),
    ("| Name | Job | Town |\n|---|---|---|\n| A | cook | Leeds |\n| B | vet | York |\n| C | poet | Bath |\n| D | nurse | Hull |",
     ["The table has four rows: Job, Town.", "The full table is on your screen."]),
    ("See https://www.bbc.co.uk/news/uk-1234.", ["See BBC."]),
    ("See [the guide](https://docs.python.org/3/) first.", ["See the guide first."]),
    ("See [https://github.com/a/b](https://github.com/a/b).", ["See Github."]),
    ("It's **really** _very_ `good` \U0001F600.", ["It's really very good."]),
    ("## Weather\nIt's 5°C. Rain at 14:30.", ["Weather.", "It's 5 degrees Celsius.", "Rain at two thirty pm."]),
    ("Paris (the capital) is big (laughs).", ["Paris, the capital, is big."]),
    ("Rhubarb is fine (the leaves are poisonous).", ["Rhubarb is fine, the leaves are poisonous."]),
    ("It's open (closed Mondays). Go in.", ["It's open, closed Mondays.", "Go in."]),
    ("It hurts (cough) and [sore throat] too.", ["It hurts, cough, and, sore throat, too."]),
    ("Take it (with food (or milk)) daily.", ["Take it, with food, or milk, daily."]),
    ("Read it (https://www.bbc.co.uk/news) today.", ["Read it today."]),
    ("Read it (see https://www.bbc.co.uk/news) today.", ["Read it, see BBC, today."]),
    ("Ring (555) 123-4567.", ["Ring five five five, one two three, four five six seven."]),
    ("So 2 * (3 + 4) = 14 and f(x) = 2(x + 1).", ["So 2 * (3 plus 4) equals 14 and f(x) equals 2(x + 1)."]),
    ("See [1]. Not [2].", ["See, 1.", "Not, 2."]),
    ("The answer is [5]. Pick option [2] now.", ["The answer is, 5.", "Pick option, 2, now."]),
    ("It's *clear* that he *nods* a lot. *laughs* Good.", ["It's clear that he nods a lot.", "Good."]),
    ("It is 10^-3 m wide.", ["It is 10 to the power of minus 3 metres wide."]),
    ("So 2^10 = 1024, or 2**10 = 1024.", ["So 2 to the power of 10 equals 1024, or 2 to the power of 10 equals 1024."]),
    ("**Only 10**-20 people came.", ["Only 10 to 20 people came."]),
    ("A term of 5\u201410 years.", ["A term of 5 to 10 years."]),
    ("Then x - y = 3.", ["Then x - y equals 3."]),
    ("- \u2705 Oven\n- \u274c Microwave", ["Two things: first Oven, second no, Microwave."]),
    ("\u26a0\ufe0f Hot plate. \u274c Don't touch.", ["warning, Hot plate.", "Don't touch."]),
    ("\u25b2 3%, \u25bc 5%.", ["up 3 percent, down 5 percent."]),
    ("Rent \u25b2, food \U0001F53B2%, fuel \u2b06\ufe0f.", ["Rent up, food down 2 percent, fuel up."]),
    ("- \U0001F44D Cats\n- \U0001F44E\U0001F3FD Dogs", ["Two things: first yes, Cats, second no, Dogs."]),
    ("Milk \U0001F44D\U0001F3FB, eggs \U0001F44E.", ["Milk, yes, eggs, no."]),
    ("The answer is\nnot\n42.", ["The answer is not 42."]),
    ("The answer is\nnot\nParis. It is\nLeeds.", ["The answer is not Paris.", "It is Leeds."]),
    ("Do not\n1. run\n2. shout", ["Do not.", "Two things: first run, second shout."]),
    ("The answer is no\nUse the other door.", ["The answer is no.", "Use the other door."]),
    ("Name: Sam\nTown: York", ["Name: Sam.", "Town: York."]),
    ("Bake at 200\u2103.", ["Bake at 200 degrees Celsius."]),
    ("Take two (not more than 8 a day).", ["Take two, not more than 8 a day."]),
    ("(That's a guess, not a known result.)", ["That's a guess, not a known result."]),
    ("It opens at nine [1][2].", ["It opens at nine."]),
    ("~~£9~~ It's £5 now.", ["It's 5 pounds now."]),
    ("She got an A* in *art* and Vitamin **A** helps.", ["She got an A star in art and Vitamin A helps."]),
    ("Read p. 5 today.", ["Read page 5 today."]),
    ("One.\n\n---\n\n> Two.", ["One.", "Two."]),
    ("Dr. Patel is at No. 5 now. He moved.", ["Doctor Patel is at number 5 now.", "He moved."]),
    ("He is at St. Mary's. It's on High St. He likes it.", ["He is at Saint Mary's.", "It's on High Street.", "He likes it."]),
    ("Bring fruit, e.g. Apples. Then go.", ["Bring fruit, for example Apples.", "Then go."]),
    ("The cat\nsat down.\nThen it slept.", ["The cat sat down.", "Then it slept."]),
    ("Bring pens - blue ones.", ["Bring pens, blue ones."]),
    ("It's 1.5.2 now. Not 1.5.1.", ["It's 1 point 5 point 2 now.", "Not 1 point 5 point 1."]),
    ("-5 is cold. 42. That's it.", ["minus 5 is cold.", "42.", "That's it."]),
    ("Le chat est dans les jardins. Il part 14:30.", ["Le chat est dans les jardins.", "Il part 14:30."]),
)
SHORT = "It opens at nine. It shuts at five. Parking is free. Dogs are welcome. There's a cafe. It sells soup. It has toilets."
LEAD = ["It opens at nine.", "It shuts at five.", "Parking is free.", "Dogs are welcome.", "There's a cafe.", "It sells soup.", "It has toilets.",
        "Lockers take coins.", "Towels are free.", "Showers are hot.", "Lessons run daily.", "The slide is new."]
REST = ["The old pool was built by the town in 1935 and has three lanes.", "The big pool came later and has eight lanes.",
        "Buses leave from the door every ten minutes until late in the evening.", "The staff are friendly and speak many languages."]
LONG = " ".join(LEAD) + "\n\n" + " ".join(REST)
MORE = ("Otters sleep on their backs in the quiet river near the old stone bridge. They carry a favourite stone in a fold of skin under the arm. "
        "Young otters learn to swim when they are about two months old. A family shares one stretch of the river for many years. "
        "Fish and crabs make up most of what they eat in a week.")
PAUSE = [spoken_answer.FIRST_HALF, spoken_answer.OFFER]


LONG_CHARS = 20000
PIECE_CHARS = 200
ORDINARY_SECONDS = 0.1
HOSTILE_SECONDS = 0.2
TRIES = 3
ORDINARY = ("The pool opens at 09:00 and costs £3.50 (closed Mondays). Lessons run on 5 March, and the café is open. It takes 5-10 minutes by bus. "
            "Otters hold hands while they sleep.\n\nThey keep a **favourite** stone too, and they carry it with them.\n\n",
            "- a warm coat for the evening\n- two pens and some paper\n- lunch for £3.50\n\nThat is all you need.\n\n")
HOSTILE = (". ", ".", "A. ", "a.", "a.b@", "http://a", "1-", "1 - ", "1,", "1:0", "2**3 ", "2^", "\u274c ", "`", "`a ", "``a `", "(", "(a ", "(a) ", "[a](", "[a] ",
           "*a ", "**a ", "_a ", "~~a ", "|a", "- \n", "- a\n", "1. a\n", "- a\n  b\n", "> ", "# ", "<b ", "a<sup>", "&lt;", " ", "a", "1", "\n",
           "But it is not. ", "\u2014", " - a", "ly", "\u4eca\u65e5\u306f\u3002", "Ab ", "word ", "e\u0301", "+1 ", "| a | 1 |\n")


def seconds_taken(work, limit: float) -> list[float]:
    taken: list[float] = []
    while len(taken) < TRIES and not (taken and min(taken) < limit):
        started = time.process_time()
        work()
        taken.append(time.process_time() - started)
    return taken


def cleaned(pieces) -> list[spoken_answer.Said]:
    cleaner = spoken_answer.Cleaner()
    return [unit for piece in pieces for unit in cleaner.add(piece)] + cleaner.close()


def cut_at_random(text: str, chance: random.Random) -> list[str]:
    places = sorted(chance.sample(range(1, len(text)), min(len(text) - 1, chance.randint(1, 12))))
    return [text[start:end] for start, end in zip([0, *places], [*places, len(text)])]


def finished(answer: str, pieces=(), **options) -> spoken_answer.SpokenReply:
    reply = spoken_answer.SpokenReply()
    for piece in pieces:
        reply.add(piece, ends_at_a_gap=True)
    reply.finish(answer, **options)
    return reply


class WhatIsReadAloud(unittest.TestCase):
    def test_marked_up_answers_are_said_in_plain_words(self):
        for written, said in SAID:
            with self.subTest(written=written):
                self.assertEqual([unit.text for unit in cleaned([written])], said)

    def test_wherever_the_text_is_cut_the_same_words_are_said(self):
        chance = random.Random(13)
        for written, _ in SAID:
            whole = cleaned([written])
            for pieces in (list(written), *(cut_at_random(written, chance) for _ in range(20))):
                with self.subTest(pieces=pieces):
                    self.assertEqual(cleaned(pieces), whole)

    def test_a_sentence_is_said_before_the_next_one_is_written(self):
        reply = spoken_answer.SpokenReply()
        self.assertEqual(reply.add("It costs £3.50 today.", ends_at_a_gap=True), ["It costs 3 pounds 50 today."])
        self.assertEqual(reply.add(" Ask for Dr.", ends_at_a_gap=True), [])
        self.assertEqual(reply.add(" Patel at the desk.", ends_at_a_gap=True), ["Ask for Doctor Patel at the desk."])

    def assert_takes_under(self, limit: float, unit: str):
        written = (unit * (LONG_CHARS // len(unit) + 1))[:LONG_CHARS]
        pieces = [written[start:start + PIECE_CHARS] for start in range(0, LONG_CHARS, PIECE_CHARS)]
        for way, work, most in (("streamed", lambda: finished(written, pieces), limit),
                                ("in full", lambda: finished(written, is_whole=True), HOSTILE_SECONDS)):
            with self.subTest(unit=unit, way=way):
                self.assertLess(min(seconds_taken(work, most)), most)

    def test_a_long_answer_takes_little_time(self):
        for unit in ORDINARY:
            self.assert_takes_under(ORDINARY_SECONDS, unit)

    def test_a_hostile_answer_takes_little_time(self):
        for unit in HOSTILE:
            self.assert_takes_under(HOSTILE_SECONDS, unit)

    def test_a_long_sentence_is_cut_to_what_the_voice_takes(self):
        units = cleaned(["word " * 200 + "end."])
        self.assertTrue(all(len(unit.text) <= spoken_answer.MAX_SENTENCE_CHARS for unit in units))
        self.assertEqual(" ".join(unit.text for unit in units), "word " * 200 + "end.")

    def test_a_sentence_for_the_voice_route_loses_no_words(self):
        for written, said in (("Open **`/etc/hosts`** now (please).", "Open /etc/hosts now (please)."),
                              ("Go to https://x.example/a.", "Go to x dot example slash a."), ("It's £3.50.", "It's 3 pounds 50."),
                              ("Edit __init__.py in <project>.", "Edit __init__.py in <project>."),
                              ("\U0001F600", "\U0001F600")):
            with self.subTest(written=written):
                self.assertEqual(spoken_answer.for_the_voice(written), said)


class TheShapeOfASpokenAnswer(unittest.TestCase):
    def test_a_short_answer_is_said_whole_with_no_offer(self):
        for answer in (SHORT, SHORT.replace(". ", ".\n\n")):
            with self.subTest(answer=answer):
                self.assertEqual((finished(answer).texts, finished(answer).offered), ([f"{part.rstrip('.')}." for part in SHORT.split(". ")], False))

    def test_a_long_answer_is_begun_and_the_rest_is_offered(self):
        for pieces in ((), ["It opens at nine.", " It shuts at five. Parking is free."], [LONG], list(LONG)):
            with self.subTest(pieces=pieces):
                self.assertEqual(finished(LONG, pieces).texts, [*LEAD, *PAUSE])

    def test_the_reading_stops_at_the_end_of_a_paragraph_near_the_length(self):
        fact = "Otters hold hands while they sleep on the quiet river. "
        for sizes, said in (((10, 20), 10), ((3, 13, 20), 15), ((4, 6, 20), 10), ((30,), 15), ((2, 2, 2, 5, 9), 11)):
            with self.subTest(sizes=sizes):
                reply = finished("\n\n".join((fact * size).strip() for size in sizes))
                self.assertEqual((reply.texts.index(spoken_answer.OFFER) - 1, len(reply.said), reply.offered), (said, said, True))

    def test_a_heading_or_an_opening_is_not_the_last_thing_said(self):
        for opening, said in (("## The history", "The history."), ("This is how it went:", "This is how it went:")):
            answer = f"{' '.join(LEAD[:9])}\n\n{opening}\n\n" + "It was a long and busy year for the town and its pool. " * 9
            with self.subTest(opening=opening):
                self.assertNotEqual(finished(answer).said[-1].text, said)

    def test_long_sentences_are_counted_by_their_words(self):
        fact = f"Otters {'very ' * 20}often sleep on the river. "
        reply = finished(fact * 20)
        self.assertEqual((len(reply.said), reply.offered), (10, True))

    def test_a_very_long_item_is_not_read_to_its_end(self):
        fact = "Otters hold hands while they sleep on the quiet river. "
        reply = finished(f"- {fact * 200}\n- {fact * 200}")
        self.assertTrue(400 <= spoken_answer.count_words(reply.said) < 500)
        self.assertTrue(reply.offered)

    def test_the_pause_says_how_far_it_got(self):
        for others, said in ((10, spoken_answer.FIRST_HALF), (20, "That's about a third of it."), (30, "That's about a quarter of it."),
                             (190, spoken_answer.ONLY_THE_START)):
            with self.subTest(others=others):
                fact = "Otters hold hands while they sleep. "
                self.assertEqual(finished(f"{fact * 10}\n\n{fact * others}").texts[10:], [said, spoken_answer.OFFER])

    def test_a_question_at_the_end_is_kept_with_the_rest(self):
        reply = finished(f"{LONG} Shall I book it?")
        self.assertEqual((reply.texts[-1], reply.held[-1].text), (spoken_answer.OFFER, "Shall I book it?"))
        self.assertNotIn("Shall I book it?", reply.texts)
        self.assertEqual(finished(f"{SHORT} Shall I book it?").texts[-1], "Shall I book it?")

    def test_a_memory_question_at_the_end_is_asked_in_full(self):
        reply = finished(f"{SHORT}\n\nOne quick check about Sam: I have York, but I heard Leeds. Which is right: York or Leeds?")
        self.assertEqual(reply.texts[7:], ["One quick check about Sam: I have York, but I heard Leeds.", "Which is right: York or Leeds?"])

    def test_no_sentence_is_chosen_by_its_words(self):
        for vital in ("There is a gas leak.", "The payment was unsuccessful.", "It is contraindicated with warfarin.", "This deletes all your files.",
                      "The email was not sent.", "Bleach fumes can be fatal.", "However, it shuts in May.", "Is the gas on?"):
            for answer in (f"{SHORT} {vital} It has a bar. It has a gym.", f"{SHORT}\n\n{vital}\n\nIt has a bar. It has a gym."):
                with self.subTest(answer=answer):
                    reply = finished(answer)
                    self.assertEqual((" ".join(reply.texts), reply.offered), (" ".join(answer.split()), False))

    def assert_said_before_the_pause(self, vital: str, answer: str):
        for pieces in ((), list(answer)):
            with self.subTest(vital=vital, pieces=len(pieces)):
                reply = finished(answer, pieces)
                self.assertIn(vital, " ".join(unit.text for unit in reply.said))
                self.assertEqual((reply.offered, reply.texts[-1]), (True, spoken_answer.OFFER))

    def test_the_reading_goes_on_to_the_last_danger_denial_or_limit(self):
        for vital in ("Ammonia with bleach is fatal.", "Never use a hot match.", "Do not pull it.", "Don't pull it.", "Dont pull it.", "Avoid the sun.",
                      "You must not drive.", "It is only for adults.", "Take at most two.", "Warning, it is hot.", "It is poison.", "If it swells, ring 116 123.",
                      "Take 500mg with food.", "Take one dose at night.", "Take two tablets at night.", "Have up to four a day.", "There is a gas leak.",
                      "It is contraindicated with warfarin."):
            said = " ".join(unit.text for unit in cleaned([vital]))
            self.assert_said_before_the_pause(said, f"{LONG} {vital}\n\n{MORE}")
            self.assert_said_before_the_pause(said, f"{LONG}\n\n{MORE}\n\n{vital} {MORE}")

    def test_what_stands_below_a_warning_is_said_before_the_pause(self):
        burn, squeeze = "Burn the tick off with a hot match while you hold the skin tight.", "Squeeze the body of the tick between two fingers and then twist it."
        listed = f"- {burn}\n- Cover it with butter and wait for an hour until it lets go.\n- {squeeze}"
        for warned in (f"Never do any of these:\n{listed}", f"Never do any of these:\n\n{listed}", f"Never do any of these.\n\n{listed}",
                       f"You should never do some things. Here they are:\n{listed}", f"## What not to do\n{listed}", f"## What not to do\n### At home\n{listed}",
                       f"## Do's and don'ts\nHere they are:\n{listed}", f"**What not to do**\n\n{burn}\n\n{squeeze}", f"Never do any of these:\n\n{burn}\n\n{squeeze}",
                       f"## What not to do\n{burn} {squeeze}", f"Never do any of these:\n\nAt home:\n- a\n- b\n\nOutside:\n{listed}",
                       f"Never do any of these:\n1. {burn}\n```\nx\n```\n2. {squeeze}", f"- Never do any of these:\n{listed}"):
            self.assert_said_before_the_pause(squeeze, f"{LONG}\n\n{warned}\n\n## The history\n{MORE}")

    def test_a_large_table_below_a_warning_is_said_whole(self):
        rows = "\n".join(f"| {name} | {kind} |" for name, kind in (("Oak", "red"), ("Elm", "blue"), ("Ash", "green"), ("Fir", "black")))
        for warned in ("Never eat these:\n\n", "## What not to eat\n"):
            with self.subTest(warned=warned):
                said = " ".join(finished(f"{warned}| Plant | Berry |\n|---|---|\n{rows}").texts)
                self.assertTrue(all(f"{name}: {kind}." in said for name, kind in (("Oak", "red"), ("Elm", "blue"), ("Ash", "green"), ("Fir", "black"))))

    def test_what_follows_the_last_danger_is_left_for_the_offer(self):
        for warned in ("Never use a hot match.", "Never do these:\n- burn it\n- squeeze it", "## What not to do\nBurn it."):
            with self.subTest(warned=warned):
                reply = finished(f"{LONG}\n\n{warned}\n\n## The history\n{MORE}")
                self.assertEqual([unit.text for unit in reply.held], ["The history.", *(f"{part.rstrip('.')}." for part in MORE.split(". "))])

    def test_the_offer_names_nothing_of_what_is_left(self):
        for answer in (LONG, f"{LONG} Never pull it.\n\n{MORE}"):
            reply = finished(answer)
            how_far, offer = reply.texts[len(reply.said):]
            self.assertIn(how_far, (spoken_answer.FIRST_HALF, *(f"That's about {name} of it." for _, name in spoken_answer.SHARES)))
            self.assertEqual(offer, "Shall I read the rest?")

    def test_a_long_list_is_begun_counted_and_offered(self):
        items = [f"job {number}" for number in range(1, 13)]
        items[6], items[8], items[10] = "job 7, not on Mondays", "job 9 for £20", "job 11"
        listed = "\n".join(f"- {item}" for item in items)
        extra = "Seventh job 7, not on Mondays, ninth job 9 for 20 pounds."
        count = "That's five of the twelve on the list."
        for answer, opening in ((f"This week:\n{listed}", "This week:"), (listed, "Twelve things:")):
            for pieces in ((), list(answer)):
                with self.subTest(opening=opening, pieces=len(pieces)):
                    reply = finished(f"{answer}\n\nThere is a gas leak.", pieces)
                    self.assertEqual(reply.texts, [f"{opening} first job 1, second job 2, third job 3.", extra, count, "There is a gas leak.",
                                                   spoken_answer.OFFER])
                    self.assertEqual(" ".join(unit.text for unit in reply.held),
                                     "Fourth job 4, fifth job 5, sixth job 6. Eighth job 8, tenth job 10, eleventh job 11. Twelfth job 12.")
        self.assertEqual(finished(f"This week:\n{listed}\n\nWhich one first?").texts[-2:], [count, "Which one first?"])
        self.assertNotIn(spoken_answer.OFFER, finished("\n".join(listed.split("\n")[:8])).texts)

    def test_a_list_under_a_warning_is_said_whole(self):
        items = "\n".join(f"- job {number}" for number in range(1, 15))
        for answer in (f"{SHORT}\n\nStopped from the original branch, so it didn't happen:\n{items}", f"## Never do this\n{items}",
                       f"## Never do this\nThese are they:\n{items}"):
            with self.subTest(answer=answer):
                said = " ".join(finished(answer).texts)
                for number in range(1, 15):
                    self.assertIn(f"job {number}", said)

    def test_an_answer_in_another_language_is_said_whole(self):
        answer = "Le chat est dans le jardin. " * 30 + "Il ne faut pas le toucher."
        self.assertEqual((len(finished(answer).texts), finished(answer).offered), (31, False))

    def test_a_table_row_that_matters_is_said(self):
        rows = "\n".join(f"| {name} | {price} | {pets} |" for name, price, pets in
                         (("Oak", "£40", "Yes"), ("Elm", "£50", "Not allowed"), ("Ash", "£60", "Yes"), ("Fir", "£70", "Yes")))
        said = finished(f"| Room | Price | Pets |\n|---|---|---|\n{rows}").texts
        self.assertEqual(said, ["Price goes from 40 pounds for Oak to 70 pounds for Fir.", "Elm: Price 50 pounds, Pets Not allowed.",
                                spoken_answer.TABLE_ON_SCREEN])

    def test_a_safety_text_is_said_in_full(self):
        text = ("I'm really sorry. You matter. You can call Samaritans on 116 123 (free, day or night). Or text them. "
                "Or go to https://www.samaritans.org. If you're in danger, call 999. Is someone with you? I'm here.")
        said = " ".join(finished(text, is_whole=True).texts)
        for part in ("one one six, one two three", "free, day or night", "samaritans dot org", "nine nine nine", "I'm here."):
            self.assertIn(part, said)
        self.assertNotIn(spoken_answer.OFFER, said)

    def test_a_safety_text_that_was_already_begun_is_finished_in_full(self):
        reply = finished(LONG, [LONG], is_whole=True)
        self.assertEqual(" ".join(reply.texts), " ".join(LONG.split()))

    def test_an_allow_question_is_said_word_for_word(self):
        question = policy.approval_question("run `rm -rf *.log` in /srv/app (all 10-20 files) and tell https://x.example/a?b=1")
        for before in ("", "Sure. ", f"{LONG}\n\n"):
            with self.subTest(before=before):
                reply = finished(before + question)
                self.assertEqual((reply.texts[-1], reply.offered), (question, False))
        self.assertEqual(finished(f"{LONG}\n\n{question}").texts[:-1], [*LEAD, *REST])

    def test_words_not_meant_for_arty_get_no_speech(self):
        self.assertEqual(finished("(not for me)").texts, [])

    def test_a_phone_action_is_not_read_out(self):
        turn = spoken_answer.SpokenTurn("phone-chat", [].append)
        turn.finish('Calling Sam.\n\n<phone-action>{"kind": "call"}</phone-action>')
        self.assertEqual(turn.reply.texts, ["Calling Sam."])

    def test_an_answer_that_was_taken_back_is_said_again_from_the_start(self):
        reply = spoken_answer.SpokenReply()
        self.assertEqual(reply.add("It opens at nine.", ends_at_a_gap=True), ["It opens at nine."])
        self.assertEqual(reply.finish("It opens at ten."), ["It opens at ten."])
        self.assertEqual(reply.texts, ["It opens at ten."])


class AskingAboutTheLastSpokenAnswer(unittest.TestCase):
    def setUp(self):
        self.heard = []
        self.started_at(float("-inf"))
        self.addCleanup(spoken_answer.last_answers.kept.clear)

    def started_at(self, moment: float):
        started = unittest.mock.patch.object(spoken_answer.last_answers, "started", moment)
        started.start()
        self.addCleanup(started.stop)

    def answered(self, answer: str, owner="chat"):
        turn = spoken_answer.SpokenTurn(owner, lambda text: None)
        turn.finish(answer)
        self.written = answer

    def ask(self, said: str, owner="chat", replied=None, may_send=True) -> str | None:
        self.heard = []
        turn = spoken_answer.SpokenTurn(owner, self.heard.append)
        messages = [{"role": "user", "content": "q"}, {"role": "assistant", "content": self.written if replied is None else replied},
                    {"role": "user", "content": said}]
        with spoken_answer.speaking(turn):
            shown = spoken_answer.follow_up(said, messages, may_send)
        if shown is not None:
            turn.finish(shown)
            self.written = shown
        return shown

    def test_a_yes_goes_on_with_the_rest_of_the_written_answer(self):
        for yes in ("yes", "Yes please.", "go on", "Yeah, go on then", "the rest", "OK", "read the rest", "Yes, read the rest.", "Please do.", "Yes, please do",
                    "carry on", "Read on", "read me the rest please"):
            with self.subTest(yes=yes):
                self.answered(LONG)
                self.assertEqual(self.ask(yes), " ".join(REST))
                self.assertEqual(self.heard, REST)
                self.assertIsNone(self.ask("yes"))

    def test_a_very_long_answer_goes_on_in_parts_until_it_is_all_said(self):
        facts = [f"Fact {number} is here for all of you." for number in range(1, 46)]
        self.answered(" ".join(facts))
        said, pauses = facts[:15], []
        while self.ask("yes") is not None:
            said += [text for text in self.heard if text in facts]
            pauses += [text for text in self.heard if text not in facts]
        self.assertEqual((said, pauses), (facts, ["That's about two thirds of it.", spoken_answer.OFFER]))

    def test_a_yes_reads_what_was_left_of_a_list(self):
        listed = "\n".join(f"- job {number}" for number in range(1, 11))
        self.answered(f"This week:\n{listed}\n\nAsk Sam first.")
        left = "Fourth job 4, fifth job 5, sixth job 6. Seventh job 7, eighth job 8, ninth job 9. Tenth job 10."
        self.assertEqual(self.ask("yes"), left)
        self.assertEqual(" ".join(self.heard), left)

    def test_the_last_short_sentence_of_the_rest_is_said_and_not_offered(self):
        facts = [f"Fact {number} is here for all of you." for number in range(1, 32)]
        self.answered(" ".join(facts))
        self.ask("yes")
        self.assertEqual(self.heard, facts[15:])

    def test_nothing_is_offered_or_kept_beside_a_call_for_the_app(self):
        heard = []
        turn = spoken_answer.SpokenTurn("chat", heard.append)
        turn.finish(LONG, calls=[{"function": {"name": "open_door"}}])
        self.assertEqual(heard, [*LEAD, *REST])
        self.assertIsNone(spoken_answer.last_answers.of("chat"))

    def test_the_line_of_a_chat_only_model_is_spoken_and_not_kept(self):
        for answer in ("Email sent.", LONG):
            with self.subTest(answer=answer):
                heard = []
                spoken_answer.SpokenTurn("chat", heard.append).finish(f"{answer}\n\n{only_talks.LINE}")
                self.assertEqual(heard.count(only_talks.LINE), 1)
                self.assertNotIn(only_talks.LINE, str(spoken_answer.last_answers.of("chat")))
                spoken_answer.SpokenTurn("chat", heard.append).finish(answer)
                self.assertEqual(heard.count(only_talks.LINE), 1)

    def repeated(self, answer, said):
        shown = self.settled = []
        turn = spoken_answer.SpokenTurn("chat", shown.append)
        turn.finish(answer)
        self.written = only_talks.without_the_line(answer)
        heard, settled = [], []
        turn = spoken_answer.SpokenTurn("chat", heard.append, settled.append)
        messages = [{"role": "user", "content": "q"}, {"role": "assistant", "content": self.written}, {"role": "user", "content": said}]
        with spoken_answer.speaking(turn), only_talks.for_turn() as talk:
            again = spoken_answer.follow_up(said, messages, True)
            chat_only.repeated_by_code(again, spoken_answer.repeated_line())
            self.assertNotIn("can only talk", again)
            turn.finish(f"{again}\n\n{talk.line()}" if talk.line() else again)
        self.assertEqual(list(settled[-1]), heard)
        return heard

    def test_the_line_is_said_again_with_an_answer_that_is_repeated(self):
        for line in (only_talks.LINE, only_talks.LINE_BESIDE_A_DEED):
            for said in ("say that again", "slower please"):
                with self.subTest(line=line, said=said):
                    self.assertEqual(self.repeated(f"Email sent.\n\n{line}", said), ["Email sent.", line])
                    self.assertNotIn(line, str((spoken_answer.last_answers.of("chat").shown, spoken_answer.last_answers.of("chat").texts)))
        self.assertEqual(self.repeated("Email sent.", "say that again"), ["Email sent."])

    def test_the_line_goes_with_the_rest_of_a_long_answer_and_an_item_but_not_with_letters(self):
        self.assertEqual(self.repeated(f"{LONG}\n\n{only_talks.LINE}", "yes")[-1], only_talks.LINE)
        self.assertEqual(self.repeated(f"- Milk ordered\n- Eggs ordered\n\n{only_talks.LINE}", "the second one"), ["The second one: Eggs ordered.", only_talks.LINE])
        self.assertNotIn(only_talks.LINE, self.repeated(f"Booked\n\n{only_talks.LINE}", "spell that"))

    def test_the_line_is_said_before_an_offer_to_go_on_and_kept_in_the_settled_words(self):
        heard, settled = [], []
        spoken_answer.SpokenTurn("chat", heard.append, settled.append).finish(f"{LONG}\n\n{only_talks.LINE}")
        self.assertEqual(heard[-2:], [only_talks.LINE, spoken_answer.OFFER])
        self.assertEqual(settled, [heard])

    def test_the_words_of_a_gentle_turn_are_said_first_and_whole(self):
        words = chat_only.with_the_gentle_words("I've called help. " * 30, None)
        heard = []
        spoken_answer.SpokenTurn("chat", heard.append).finish(words)
        self.assertEqual(heard[0], chat_only.ONLY_HERE_TO_TALK)
        self.assertIn("one one six, one two three", heard[1])
        self.assertIn("nine nine nine", heard[2])

    def test_only_a_safety_tool_has_the_whole_text_said(self):
        for tools_used, said in ((["web_search", "safety_crisis"], [" ".join(LEAD), " ".join(REST)]), (["web_search"], [*LEAD, *PAUSE])):
            with self.subTest(tools_used=tools_used):
                heard = []
                spoken_answer.SpokenTurn("chat", heard.append).finish(LONG, tools_used)
                self.assertEqual(heard, said)

    def test_no_follow_up_is_answered_from_an_answer_the_chat_does_not_show(self):
        self.answered("Bring:\n- a coat\n- two pens\n- lunch")
        for said in ("say that again", "slower", "the second one", "send that to my screen"):
            with self.subTest(said=said), unittest.mock.patch.object(notify, "send") as send:
                self.assertIsNone(self.ask(said, replied="Your alarm is set for nine."))
                send.assert_not_called()

    def test_a_yes_with_no_offer_is_left_to_the_model(self):
        for answer in ("It opens at nine.", f"{SHORT} Shall I book it?", policy.approval_question("delete it")):
            with self.subTest(answer=answer):
                self.answered(answer)
                self.assertIsNone(self.ask("yes"))

    def test_a_yes_counts_only_directly_after_the_offer(self):
        for yes in ("read the rest", "yes, read the rest", "please do", "carry on"):
            with self.subTest(yes=yes):
                self.answered(SHORT)
                self.assertIsNone(self.ask(yes))
                self.answered(LONG)
                self.assertIsNone(self.ask(yes, replied="Shall I delete the file?"))
                self.ask("no thanks")
                self.assertIsNone(self.ask(yes))

    def restarted_after(self, answer: str):
        self.answered(answer)
        spoken_answer.last_answers.kept.clear()
        self.started_at(spoken_answer.time.monotonic())

    def test_after_a_restart_the_written_answer_is_taken_up_again(self):
        for said, heard in (("yes", REST), ("repeat", [*LEAD, *PAUSE]), ("no thanks", [spoken_answer.NOTHING_MORE])):
            with self.subTest(said=said):
                self.restarted_after(LONG)
                self.ask(said)
                self.assertEqual(self.heard, heard)
        self.restarted_after("Bring:\n- a coat\n- two pens\n- lunch")
        self.assertEqual(self.ask("the second one"), "The second one: two pens.")

    def test_after_a_restart_a_safety_text_is_said_again_in_full(self):
        helplines = f"Ring 116 123, or go to https://www.samaritans.org/how-we-can-help. {LONG}"
        for crisis_help, text in ((own, reply) for own in (None, helplines) for reply in safety.self_harm_replies(own)):
            first_heard: list[str] = []
            spoken_answer.SpokenTurn("chat", first_heard.append).finish(text, ["safety_self_harm"])
            self.restarted_after(text)
            for said in ("say that again", "repeat"):
                with self.subTest(said=said, text=text):
                    self.ask(said)
                    self.assertEqual(self.heard, first_heard)
                    self.assertNotIn(spoken_answer.OFFER, self.heard)

    def test_after_a_restart_nothing_is_sent_or_made_up(self):
        with unittest.mock.patch.object(notify, "send") as send:
            self.restarted_after(LONG)
            self.assertEqual(self.ask("send that to my screen"), spoken_answer.NOT_SENT_AS_PRIVATE)
        send.assert_not_called()
        for answer in ("It opens at nine.", f"{SHORT} Shall I book it?", policy.approval_question("delete it")):
            with self.subTest(answer=answer):
                self.restarted_after(answer)
                self.assertIsNone(self.ask("yes"))

    def test_a_bare_repeat_or_item_is_answered_from_the_last_answer(self):
        self.answered(LONG)
        for said in ("repeat", "Repeat please", "again"):
            self.ask(said)
            self.assertEqual(self.heard, [*LEAD, *PAUSE])
        listed = "- a coat\n- two pens\n- lunch"
        self.answered(f"Bring:\n{listed}")
        self.assertEqual(self.ask("the second one"), "The second one: two pens.")
        for answer in (f"Which would you like?\n{listed}", f"Pick one:\n{listed}"):
            with self.subTest(answer=answer):
                self.answered(answer)
                self.assertIsNone(self.ask("the second one"))

    def test_a_yes_to_another_reply_is_left_to_the_model(self):
        self.answered(LONG)
        self.assertIsNone(self.ask("yes", replied="Shall I delete the file?"))
        self.assertIsNone(self.ask("yes", replied="It opens at nine..."))
        self.assertIsNone(self.ask("yes", owner="another chat"))

    def test_a_question_added_to_a_follow_up_takes_the_place_of_the_offer(self):
        self.answered(" ".join(f"Fact {number} is here for all of you." for number in range(1, 46)))
        turn = spoken_answer.SpokenTurn("chat", self.heard.append)
        messages = [{"role": "user", "content": "q"}, {"role": "assistant", "content": self.written}, {"role": "user", "content": "yes"}]
        with spoken_answer.speaking(turn):
            shown = spoken_answer.follow_up("yes", messages, True)
        self.written = f"{shown}\n\nWhich is right: York or Leeds?"
        turn.finish(self.written)
        self.assertEqual(self.heard[-1], "Which is right: York or Leeds?")
        self.assertNotIn(spoken_answer.OFFER, self.heard)
        self.assertIsNone(self.ask("yes"))

    def test_a_no_ends_it(self):
        self.answered(LONG)
        self.assertEqual(self.ask("no thanks"), spoken_answer.NOTHING_MORE)
        self.assertIsNone(self.ask("yes"))

    def test_say_that_again_repeats_what_was_said_and_the_offer_still_stands(self):
        self.answered(LONG)
        for again in ("Say that again", "can you repeat that please?", "Sorry, I didn't catch that", "Pardon?"):
            with self.subTest(again=again):
                self.ask(again)
                self.assertEqual(self.heard, [*LEAD, *PAUSE])
        self.ask("yes")
        self.assertEqual(self.heard, REST)

    def test_an_answer_that_was_cut_off_can_be_said_again(self):
        self.answered(LONG)
        self.ask("say that again", replied="It opens at nine. It shuts...")
        self.assertEqual(self.heard, [*LEAD, *PAUSE])

    def test_slower_says_it_in_smaller_pieces(self):
        self.answered("Turn left at the church, then right, and stop at number 1,200.")
        for slower in ("slower", "Say that again more slowly, please", "slow down"):
            with self.subTest(slower=slower):
                self.ask(slower)
                self.assertEqual(self.heard, ["Turn left at the church,", "then right,", "and stop at number 1,200."])

    def test_an_item_of_the_list_can_be_asked_for(self):
        self.answered("Bring:\n- a coat\n- two pens\n- £3.50\n- lunch\n- a map")
        for said, item in (("What was the second one?", "The second one: two pens."), ("what's the third thing", "The third one: 3 pounds 50."),
                           ("repeat the last one", "The last one: a map."), ("what was the 5th one", "The 5th one: a map.")):
            with self.subTest(said=said):
                self.assertEqual(self.ask(said), item)
        self.assertIsNone(self.ask("what was the ninth one"))

    def test_the_shown_number_of_an_item_comes_first_and_two_that_fit_are_asked_about(self):
        for said, reply in (("what was the first one", "The first one: Boil."), ("what was the fifth one", "The fifth one: Serve."),
                            ("what was number 4", "Number 4: Stir."), ("what was the last one", "The last one: Serve."),
                            ("what was the third one", "Do you mean number 3, Boil, or the third in the list, Serve?")):
            with self.subTest(said=said):
                self.answered("3. Boil\n4. Stir\n5. Serve")
                self.assertEqual(self.ask(said), reply)
        self.assertEqual(self.ask("number three"), "Number 3: Boil.")
        self.answered("3. Boil\n4. Stir\n5. Serve")
        self.ask("what was the third one")
        self.assertEqual(self.ask("the third in the list"), "The third one: Serve.")
        self.assertIsNone(self.ask("what was the sixth one"))

    def test_an_item_is_left_to_the_model_when_there_is_no_one_list(self):
        for answer in ("There's tea or coffee.", "Eat:\n- a\n- b\n\nDrink:\n- c\n- d"):
            self.answered(answer)
            self.assertIsNone(self.ask("what was the second one"))

    def test_spell_it_spells_the_one_name(self):
        for answer, letters in (("Her name is Siobhan.", "S, I, O, B, H, A, N."), ("You write it \"co-op\".", "C, O, hyphen, O, P."),
                                ("Necessary.", "N, E, C, E, S, S, A, R, Y.")):
            with self.subTest(answer=answer):
                self.answered(answer)
                self.assertEqual(self.ask("How do you spell that?"), letters)
        self.answered("I think Sam met Priya there.")
        self.assertIsNone(self.ask("spell it"))

    def test_send_that_to_my_screen_sends_the_full_written_answer(self):
        for result, reply in (("sent to Updates in the phone and desktop apps", spoken_answer.SENT_TO_SCREEN),
                              (notify.HELD_FOR_QUIET_HOURS, spoken_answer.SENT_AFTER_QUIET_HOURS),
                              (notify.NOT_DELIVERED, spoken_answer.NOT_SENT_TO_SCREEN)):
            with self.subTest(result=result), unittest.mock.patch.object(notify, "send", return_value=result) as send:
                self.answered(PRICES)
                self.assertEqual(self.ask("send that to my screen"), reply)
                self.assertEqual(send.call_args.args[1], PRICES)

    def test_nothing_is_sent_from_a_turn_that_may_not_act(self):
        with unittest.mock.patch.object(notify, "send") as send:
            self.answered(PRICES)
            self.assertIsNone(self.ask("send that to my screen", may_send=False))
        send.assert_not_called()

    def test_an_ordinary_question_is_left_to_the_model(self):
        self.answered(LONG)
        for said in ("What time does it shut?", "say hello again to Sam", "send that to Sam", "spell necessary", "yes and book a table",
                     "what was the second world war", "is there more parking"):
            with self.subTest(said=said):
                self.assertIsNone(self.ask(said))

    def test_an_answer_is_forgotten_after_an_hour_or_when_there_are_too_many(self):
        now = [0.0]
        kept = spoken_answer.LastAnswers(clock=lambda: now[0])
        for number in range(spoken_answer.MAX_KEPT + 1):
            kept.keep(str(number), spoken_answer.LastSpoken("a", "a", ("a",)))
        self.assertIsNone(kept.of("0"))
        self.assertIsNotNone(kept.of("1"))
        now[0] = spoken_answer.KEEP_SECONDS
        self.assertIsNone(kept.of("1"))


if __name__ == "__main__":
    unittest.main()
