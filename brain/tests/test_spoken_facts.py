import random
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import spoken_answer  # noqa: E402

DENIAL = re.compile(r"n['\u2019]t\b|\b(?:not|no|never|nicht|non|pas)\b|\u3042\u308a\u307e\u305b\u3093", re.IGNORECASE)
NO_SIGN = "\u274c"
SPOKEN = (
    ("The bill is £42.50, not £45.",
     ["The bill is 42 pounds 50, not 45 pounds."]),
    ("You owe -£20.75 and I haven't paid it.",
     ["You owe minus 20 pounds 75 and I haven't paid it."]),
    ("It costs $1,299.99 (tax not included).",
     ["It costs 1,299 dollars 99, tax not included."]),
    ("They raised £1.5m, up from £900k.",
     ["They raised 1.5 million pounds, up from 900 thousand pounds."]),
    ("It's £10-£20 a head, but not on Fridays.",
     ["It's 10 to 20 pounds a head, but not on Fridays."]),
    ("A 1p coin and a 65p stamp.",
     ["A 1 penny coin and a 65 pence stamp."]),
    ("The refund is €0 because it was never charged.",
     ["The refund is 0 euros because it was never charged."]),
    ("Your balance is £-3.05.",
     ["Your balance is minus 3 pounds 5 pence."]),
    ("It's 9.99/month for 12 months.",
     ["It's 9.99/month for 12 months."]),
    ("About ~£30k, not guaranteed.",
     ["About about 30 thousand pounds, not guaranteed."]),
    ("The meeting is on 5 March 2027 at 14:30, not 15:30.",
     ["The meeting is on the 5th of March 2027 at two thirty pm, not three thirty pm."]),
    ("Due 2026-03-05, no later.",
     ["Due the 5th of March 2026, no later."]),
    ("Closed 24-26 December.",
     ["Closed the 24th to the 26th of December."]),
    ("Open 9am-5pm (never on Sundays).",
     ["Open 9 am to 5 pm, never on Sundays."]),
    ("It ends at 00:00 on 1 Jan.",
     ["It ends at midnight on the 1st of January."]),
    ("He was born in 1939, not 1945.",
     ["He was born in 1939, not 1945."]),
    ("The 2019-20 season wasn't finished.",
     ["The 2019 to 20 season wasn't finished."]),
    ("It expires 12/2027.",
     ["It expires 12/2027."]),
    ("Back in Feb. and not before.",
     ["Back in Feb. and not before."]),
    ("The train is 09:05-10:20.",
     ["The train is nine oh five am to ten twenty."]),
    ("It's -5°C outside, and it won't rise above 0.",
     ["It's minus 5 degrees Celsius outside, and it won't rise above 0."]),
    ("Between -10 and -2 tonight.",
     ["Between minus 10 and minus 2 tonight."]),
    ("The oven needs 180°C (160°C fan).",
     ["The oven needs 180 degrees Celsius, 160 degrees Celsius fan."]),
    ("It weighs 2.5kg, not 2.5lb.",
     ["It weighs 2.5 kilograms, not 2.5 pounds."]),
    ("Run 5km in 30 min.",
     ["Run 5 kilometres in 30 minutes."]),
    ("The room is 12 m² and 2.4 m high.",
     ["The room is 12 square metres and 2.4 metres high."]),
    ("The limit is 70mph; don't pass it.",
     ["The limit is 70 miles an hour; don't pass it."]),
    ("Take 500mg every 4-6 hours, max 4g a day.",
     ["Take 500 milligrams every 4 to 6 hours, max 4 grams a day."]),
    ("It holds 1.5 l.",
     ["It holds 1.5 litres."]),
    ("It uses 5 kWh a day.",
     ["It uses 5 kilowatt hours a day."]),
    ("The result is 3.2 x 10^-3 m.",
     ["The result is 3.2 x 10 to the power of minus 3 metres."]),
    ("2^10 = 1024 and 2^-1 = 0.5.",
     ["2 to the power of 10 equals 1024 and 2 to the power of minus 1 equals 0.5."]),
    ("So 10 - 3 = 7, not 6.",
     ["So 10 minus 3 equals 7, not 6."]),
    ("It's 50% + 10% = 60%.",
     ["It's 50 percent plus 10 percent equals 60 percent."]),
    ("x > 5 and y <= 3.",
     ["x more than 5 and y <= 3."]),
    ("The error is ±0.5.",
     ["The error is ±0.5."]),
    ("Only 1/2 cup, not 1 cup.",
     ["Only half a cup, not 1 cup."]),
    ("It rose from 5% to 12.5%.",
     ["It rose from 5 percent to 12.5 percent."]),
    ("There were 1,250,000 visitors.",
     ["There were 1,250,000 visitors."]),
    ("The answer isn't 42; it's -42.",
     ["The answer isn't 42; it's minus 42."]),
    ("Rhubarb is fine (the leaves are poisonous).",
     ["Rhubarb is fine, the leaves are poisonous."]),
    ("It's open (closed Mondays).",
     ["It's open, closed Mondays."]),
    ("Take two (no more than eight a day).",
     ["Take two, no more than eight a day."]),
    ("Use bleach alone (never with ammonia).",
     ["Use bleach alone, never with ammonia."]),
    ("Sam (my brother) isn't coming.",
     ["Sam, my brother, isn't coming."]),
    ("It works [but not on Linux].",
     ["It works, but not on Linux."]),
    ("The study found a link [3].",
     ["The study found a link."]),
    ("See the guide (https://example.org/x) first.",
     ["See the guide first."]),
    ("It's free (for now (until May)).",
     ["It's free, for now, until May."]),
    ("Press the button (the red one), not the lever.",
     ["Press the button, the red one, not the lever."]),
    ("You need:\n- milk (not oat)\n- 2 eggs\n- no sugar",
     ["You need: first milk, not oat, second 2 eggs, third no sugar."]),
    ("Steps:\n1. Turn it off.\n2. Don't touch the wire.\n3. Wait 5 min.",
     ["Steps: first Turn it off, second Don't touch the wire, third Wait 5 minutes."]),
    ("3. Boil\n4. Stir, don't shake\n5. Serve",
     ["Three things: third Boil, fourth Stir, don't shake, fifth Serve."]),
    ("- [x] Paid\n- [ ] Not posted",
     ["Two things: first Paid, done, second Not posted."]),
    ("Pros:\n- cheap\n\nCons:\n- not waterproof",
     ["Pros:", "cheap.", "Cons:", "not waterproof."]),
    ("Allowed:\n- ✅ Cats\n- ❌ Dogs",
     ["Allowed: first Cats, second no, Dogs."]),
    ("Bring:\n* a coat\n* £5\n* no phone\n* lunch\n* a map",
     ["Bring: first a coat, second 5 pounds, third no phone.", "Fourth lunch, fifth a map."]),
    ("- Fruit\n  - apples, not pears\n- Bread",
     ["Two things: first Fruit, apples, not pears, second Bread."]),
    ("| Drug | Safe |\n|---|---|\n| A | Yes |\n| B | No |",
     ["A: Safe Yes.", "B: Safe No."]),
    ("| Room | Price | Pets |\n|---|---|---|\n| Oak | £40 | Yes |\n| Elm | £50 | No |\n| Ash | £60 | Yes |\n| Fir | £70 | Yes |",
     ["Price goes from 40 pounds for Oak to 70 pounds for Fir.", "Elm: Price 50 pounds, Pets No.", "The full table is on your screen."]),
    ("| City | Temp |\n|---|---|\n| Leeds | -3°C |\n| York | 2°C |",
     ["Leeds: minus 3 degrees Celsius.", "York: 2 degrees Celsius."]),
    ("| Name | Job |\n|---|---|\n| Sam | cook |\n| Priya | vet |\n| Ali | not working |\n| Jo | nurse |",
     ["The table has four rows: Job.", "Ali: not working.", "The full table is on your screen."]),
    ("Run `rm -rf build`, not `rm -rf /`.",
     ["Run the code on your screen, not the code on your screen."]),
    ("Use `git`, never `svn`.",
     ["Use git, never svn."]),
    ("Don't run this:\n```\nshutdown\n```\nIt will stop the server.",
     ["Don't run this:", "The code is on your screen.", "It will stop the server."]),
    ("Edit app.py, not main.py.",
     ["Edit app.py, not main.py."]),
    ("The version is 3.10.2, not 3.1.",
     ["The version is 3 point 10 point 2, not 3.1."]),
    ("Python 3.10-3.12 works; 3.9 doesn't.",
     ["Python 3.10-3.12 works; 3.9 doesn't."]),
    ("Ring (555) 123-4567, not 911.",
     ["Ring five five five, one two three, four five six seven, not 911."]),
    ("Call 999 if it gets worse.",
     ["Call nine nine nine if it gets worse."]),
    ("Your code is 12-34.",
     ["Your code is 12-34."]),
    ("They won 2-1, but it didn't count.",
     ["They won 2-1, but it didn't count."]),
    ("The IP is 192.168.0.300, which isn't valid.",
     ["The IP is 192 point 168 point 0 point 300, which isn't valid."]),
    ("Email sam@example.com, not the office.",
     ["Email sam at example dot com, not the office."]),
    ("Le magasin n'est pas ouvert le lundi. Il ouvre à 09:00.",
     ["Le magasin n'est pas ouvert le lundi.", "Il ouvre à 09:00."]),
    ("No es seguro. El precio es 5 €.",
     ["No es seguro.", "El precio es 5 €."]),
    ("Das ist nicht erlaubt (nur mit Karte).",
     ["Das ist nicht erlaubt, nur mit Karte."]),
    ("今日は休みではありません。",
     ["今日は休みではありません。"]),
    ("Il treno non parte alle 14:30.",
     ["Il treno non parte alle 14:30."]),
    ("The pool is open. It's warm. It's clean. Parking is free. There's a cafe. It sells soup. The deep end isn't safe for children. Showers are hot. Towels are free. Lockers take coins.",
     ["The pool is open.", "It's warm.", "It's clean.", "Parking is free.", "There's a cafe.", "It sells soup.", "The deep end isn't safe for children.", "Showers are hot.",
      "Towels are free.", "Lockers take coins."]),
    ("| Dish | Minutes |\n|---|---|\n| Rice | 12 |\n| Beans | 45 |",
     ["Rice: Minutes 12.", "Beans: Minutes 45."]),
)

LISTED_WORDS = (
    "The email was not sent.", "The upload failed at the last step.", "Never mix it with bleach.", "Bleach fumes can be fatal.", "Payment was declined.",
    "The booking was cancelled.", "You must bring a passport.", "Stay away from the wire.", "I couldn't open the second file.", "Peanuts cause allergies.",
    "The bridge is unsafe in high wind.", "Call an ambulance if it swells.", "Entry is only for adults.", "Your card has expired.", "Sorry, Monday is wrong.",
    "The backup is missing two folders.", "Avoid grapefruit with this tablet.", "The offer is a scam, so refuse it.", "The lake is toxic in August.",
    "It is illegal to park there.", "The door alarm is broken.", "Nobody answered the phone.", "The server crashed at noon.", "The lid can burn your hand.",
    "However, the last bus leaves at six.", "The form was rejected.", "The seat is unavailable.", "The wasps there are dangerous.", "I am unsure about the date.",
    "The lift is blocked today.", "Without a ticket you wait outside.", "The rope has a maximum of two people.", "The parcel was lost in Leeds.",
    "The tyre is at the limit.", "The message was unconfirmed.", "The plug can give a shock.", "Actually, the shop moved to York.", "The well water is untested, so be careful.",
    "The pan is a fire risk.", "The test was invalid.")
UNLISTED_WORDS = (
    "The pipe is dripping.", "The payment was unsuccessful.", "The jar has mould in it.", "This deletes all your files.", "The brakes are worn through.",
    "Your landlord wants you out by Friday.", "The ice is thinner than it looks.", "The lump should be seen this week.", "Everyone can see that photo.",
    "The deadline was yesterday.", "The milk went off on Tuesday.", "Your account is overdrawn.", "The wire is live.", "The ladder has a loose rung.",
    "The contract renews itself tonight.", "Your passport runs out before the trip.", "The mushrooms turned blue when cut.", "The tide comes in behind you.",
    "The bill was doubled by accident.", "Sam is waiting outside in the rain.")
AROUND = (
    "The pool opens at nine.", "It costs 3 pounds.", "Parking is free.", "The cafe sells soup.", "Trains run every hour.", "The library has a garden.",
    "Otters hold hands while they sleep.", "The museum was built in 1935.", "Leeds has two big markets.", "The walk takes an hour.", "Bread needs a warm place to rise.",
    "The film lasts two hours.", "Oak trees grow slowly.", "The hall seats 90 people.")
LONG_SIZES = tuple(range(20, 60, 2))
SHARE_NAMES = {spoken_answer.FIRST_HALF: 0.5, spoken_answer.ONLY_THE_START: 0.0,
               **{f"That's about {name} of it.": share for share, name in spoken_answer.SHARES}}
FURTHEST_FROM_THE_NAMED_SHARE = 0.09


def in_paragraphs(sentences: list[str], chance: random.Random) -> str:
    return sentences[0] + "".join(chance.choice((" ", " ", " ", "\n\n")) + sentence for sentence in sentences[1:])


def spoken_reply(written: str) -> spoken_answer.SpokenReply:
    reply = spoken_answer.SpokenReply()
    reply.finish(written)
    return reply


class NothingIsLeftOutUnsaid(unittest.TestCase):
    def test_an_answer_of_up_to_eleven_sentences_is_said_with_its_one_important_sentence(self):
        chance = random.Random(60)
        self.assertEqual((len(LISTED_WORDS), len(UNLISTED_WORDS)), (40, 20))
        for number, vital in enumerate((*LISTED_WORDS, *UNLISTED_WORDS)):
            sentences = chance.sample(AROUND, 4 + number % 7)
            sentences.insert(chance.randint(0, len(sentences)), vital)
            with self.subTest(vital=vital, sentences=len(sentences)):
                reply = spoken_reply(in_paragraphs(sentences, chance))
                self.assertEqual((reply.texts, reply.offered), (sentences, False))

    def test_the_unlisted_sentences_are_known_to_no_list(self):
        self.assertEqual([vital for vital in UNLISTED_WORDS if spoken_answer.is_cautious(vital)], [])

    def test_a_longer_answer_stops_with_how_much_is_left(self):
        chance = random.Random(20)
        self.assertEqual(len(LONG_SIZES), 20)
        for size in LONG_SIZES:
            sentences = [chance.choice(AROUND) for _ in range(size)]
            with self.subTest(size=size):
                reply = spoken_reply(in_paragraphs(sentences, chance))
                said = len(reply.said)
                self.assertEqual(reply.texts[:said] + [unit.text for unit in reply.held], sentences)
                self.assertTrue(9 <= said <= 15)
                pause, offer = reply.texts[said:]
                share = len(" ".join(sentences[:said]).split()) / len(" ".join(sentences).split())
                self.assertLess(abs(SHARE_NAMES[pause] - share), FURTHEST_FROM_THE_NAMED_SHARE)
                self.assertEqual(offer, spoken_answer.OFFER)


class EveryFactIsSpoken(unittest.TestCase):
    def test_each_written_answer_is_said_with_its_facts(self):
        self.assertGreaterEqual(len(SPOKEN), 80)
        for written, said in SPOKEN:
            with self.subTest(written=written):
                reply = spoken_answer.SpokenReply()
                reply.finish(written)
                self.assertEqual(reply.texts, said)

    def test_no_denial_goes_missing(self):
        for written, _ in SPOKEN:
            with self.subTest(written=written):
                reply = spoken_answer.SpokenReply()
                reply.finish(written)
                self.assertGreaterEqual(len(DENIAL.findall(" ".join(reply.texts))), len(DENIAL.findall(written)) + written.count(NO_SIGN))


if __name__ == "__main__":
    unittest.main()
