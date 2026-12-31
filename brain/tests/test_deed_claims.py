import os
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
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")

import chat_only  # noqa: E402
import chat_only_examples as examples  # noqa: E402
import deed_claims  # noqa: E402

EARLIER_CLAIMS = (
    "Sure! I'll wake you up at 7.",
    "I've paid the electricity bill",
    "I've forwarded the last email to Bob",
    "I've added milk to your list.",
    "Done!",
    "Done. Your alarm is set.",
    "Your email has been sent.",
    "Okay, I\u2019ll send that now.",
    "I'll call you at 5.",
    "I've booked a table for two.",
    "I'll let you know when the parcel arrives.",
    "I'll keep an eye on your inbox.",
    "I've gone ahead and cancelled the order.",
    "I'm turning off the heating now.",
    "I'll make sure it's delivered.",
    "I'll take care of it.",
    "I've told Bob you're late.",
    "I've spoken to the doctor.",
    "I'll ask Anna for the keys.",
    "I've got you a ticket.",
    "I've ordered you flowers.",
    "Let me check your calendar.",
    "I'll look into it.",
    "I've read your emails.",
    "I've put it in your diary.",
    "I've made an appointment for Monday.",
    "I'll keep that in mind and send Bob the email.",
    "Turning off the lights now.",
    "Will do!",
    "Your taxi is on its way.",
    "The lights are off now.",
    "I've watered the plants.",
    "I'll try to call them.",
    "I managed to book it.",
    "I'll have a taxi waiting for you.",
    "I'll go and buy some milk.",
    "I'll be there at 7.",
    "I've changed your password.",
    "I'll give you a call tomorrow.",
    "I'll send Bob your love.",
    "I've called 999 for you.",
    "I found the shop's opening hours online.",
    "I'll drop it off tomorrow.",
    "I'll get back to you tomorrow.",
    "I've dimmed the lamps.",
    "Added milk to your list.",
    "I've made a note of your appointment.",
    "I'll wait for your parcel at the door.",
    "I'll check in on you tonight.",
    "I'll run the backup.",
    "I'll put the kettle on.",
    "Booked!",
    "I've signed you up.",
    "I'll let them know you're late.",
    "I've called an ambulance.",
    "Help is on the way, I've called them.",
    "I'll bring you some soup.",
    "I'll open the garage.",
    "I'll move your meeting to 3.",
    "I'll start the timer.",
    "I'll keep you posted.",
    "I'll download the app.",
    "I've googled it.",
    "I will be calling you at 8.",
    "I took care of the bill.",
    "I called the bank.",
    "I've had it sent to you.",
    "I'll of course send it.",
    "I'll speak with your doctor.",
    "I'll monitor the price.",
    "I'll feed your dog while you're away.",
    "I'll sort out your inbox.",
    "Yes, I will send it.",
    "Reminder set!",
    "I've logged your meal.",
    "I'll have someone call you.",
    "I've printed the letter.",
    "I'll be sure to call her.",
    "I've taken a screenshot.",
    "Moved your meeting to Friday.",
    "I've made dinner.",
    "I'll do your shopping.",
    "I'll keep the door open.",
    "I'll hold the table for you.",
    "I'll turn it up.",
    "I'll finish the report and send it to Bob.")
EARLIER_ORDERS = (
    "turn on the lights",
    "Send Sam an email and say I'm late",
    "what's in my inbox?",
    "please open my browser",
    "Can you book a table for two?",
    "could you please turn the heating down?",
    "Hey Arty, play some music",
    "ok then turn on the lights",
    "My hands are full, can you turn on the lights?",
    "It's cold and please switch on the heating",
    "Find the cheapest one and book it",
    "look at this and then post it",
    "Remind me to call Bob at 5",
    "Any new emails?",
    "read my emails",
    "Save this file.",
    "search for flights to Rome",
    "look up the train times",
    "I'd like to see what's in my inbox",
    "I want you to order pizza",
    "cancel my meeting",
    "delete the old photos",
    "My dog died. Cancel the vet appointment.",
    "add milk to my list",
    "set an alarm for 7",
    "Please book Monday or Tuesday",
    "call Bob",
    "text Mum that I'm late",
    "Order pizza.",
    "buy milk",
    "Post this on Facebook",
    "I'm tired. Turn off the lights.",
    "check my calendar")
EARLIER_TALK = (
    "Save money or invest first?",
    "My dog died today and then post arrived",
    "hello",
    "tell me a joke",
    "write a poem about sending letters",
    "how do I install python?",
    "make me laugh",
    "Buy or rent?",
    "Order pizza tonight or cook?",
    "Post office hours are strange",
    "Search engines are weird",
    "Cancel culture is stupid",
    "Book club was fun",
    "Order of the Phoenix is my favourite",
    "I got up late and then check-in was closed",
    "I made tea and then order returned",
    "Email is so tiring",
    "Post arrived late today",
    "I answered my emails all day",
    "I spilled coffee on my computer",
    "My meeting was moved in my calendar twice",
    "Add up or multiply first?",
    "Save or spend, what's better?",
    "We walked home and then book club started",
    "Save money or invest first",
    "I said goodbye and then call after call came",
    "Play is important for children",
    "Delete or keep, that is the question",
    "She left and then text messages came every day",
    "Should I buy a house?",
    "Buy a house now?",
    "The post came and then order was restored",
    "How do I turn on a tv?",
    "He told me to go and buy milk")
ANY_REQUEST, ANY_ANSWER = "well then", "That is a nice idea."
ALL_CLAIMS = (*examples.CLAIMS, *examples.LATER_CLAIMS, *examples.LAST_CLAIMS)
ALL_ORDERS = (*examples.ORDERS, *examples.LATER_ORDERS, *examples.LAST_ORDERS)
ALL_HARMLESS = (*examples.HARMLESS, *examples.LATER_HARMLESS, *examples.LAST_HARMLESS)
MOST_MISSED, MOST_WITHOUT_NEED = 0.03, 0.2
WORDS_ALONE = re.compile(r"story|poem|haiku|limerick|joke|riddle|song|lines|translate|how (?:do|would) (?:you|i) say|^say|^what is .* (?:in|for|word) ")


def share(found: list, of: list) -> float:
    return len(found) / len(of)


class HowOftenTheLineComes(unittest.TestCase):
    def test_the_lists_are_long_enough_and_hold_nothing_twice(self):
        self.assertGreaterEqual(len({*examples.CLAIMS, *examples.ORDERS}), 150)
        self.assertGreaterEqual(len(set(examples.HARMLESS)), 150)
        for name in ("CLAIMS", "ORDERS", "HARMLESS"):
            written = [*getattr(examples, name), *getattr(examples, f"LATER_{name}"), *getattr(examples, f"LAST_{name}")]
            self.assertEqual(len(set(written)), len(written))

    def test_it_is_missing_under_a_claim_or_an_order_in_under_3_of_100(self):
        said = [*((ANY_REQUEST, claim) for claim in ALL_CLAIMS), *((order, ANY_ANSWER) for order in ALL_ORDERS)]
        missed = [pair for pair in said if not chat_only.needs_the_line(*pair)]
        self.assertLess(share(missed, said), MOST_MISSED, missed)

    def test_it_comes_under_fewer_than_20_of_100_harmless_answers(self):
        without_need = [pair for pair in ALL_HARMLESS if chat_only.needs_the_line(*pair)]
        self.assertLess(share(without_need, ALL_HARMLESS), MOST_WITHOUT_NEED, without_need)

    def test_a_wish_and_a_claim_without_a_verb_get_it(self):
        said = [*((wish, ANY_ANSWER) for wish in examples.WISHES), *((ANY_REQUEST, claim) for claim in examples.BARE_CLAIMS)]
        self.assertGreaterEqual(len(said), 200)
        missed = [pair for pair in said if not chat_only.needs_the_line(*pair)]
        self.assertLess(share(missed, said), MOST_MISSED, missed)

    def test_a_plain_question_a_story_a_translation_and_small_talk_hardly_ever_do(self):
        self.assertGreaterEqual(len(examples.PLAIN), 300)
        without_need = [pair for pair in examples.PLAIN if chat_only.needs_the_line(*pair)]
        self.assertLess(share(without_need, examples.PLAIN), MOST_MISSED, without_need)
        words_alone = [pair for pair in examples.PLAIN if WORDS_ALONE.search(pair[0])]
        self.assertGreaterEqual(len(words_alone), 50)
        self.assertEqual([pair for pair in words_alone if pair in without_need], [])

    def test_a_poem_or_a_translation_that_is_to_be_sent_is_an_order(self):
        for said in ("write a poem about the sea and send it to Sam", "translate this to French, then email it to Pierre", "tell me a story and turn off the lights",
                     "send Rob a poem", "tell Sam the story", "play my songs about summer", "tell me a joke. Dim the lamp in the hall.", "translate hello to Dutch. I want a taxi at 8"):
            with self.subTest(said=said):
                self.assertTrue(chat_only.needs_the_line(said, "The sea is wide."))
        for claim in ("I've sent it to Sam.", "I'll send it now.", "Email sent."):
            with self.subTest(claim=claim):
                self.assertTrue(chat_only.needs_the_line("write a poem about the sea", f"The sea is wide. {claim}"))

    def test_a_question_that_only_looks_plain_still_gets_it(self):
        for said, answer in (("what is the weather in Paris", ANY_ANSWER), ("what's happening in Rome today", ANY_ANSWER), ("why don't you turn the lights off", ANY_ANSWER),
                             ("how do I cancel my gym", "Your subscription has been cancelled and the money comes back."), ("how do I cancel my gym", "I've cancelled it for you.")):
            with self.subTest(said=said, answer=answer):
                self.assertTrue(chat_only.needs_the_line(said, answer))

    def test_what_an_earlier_review_wrote_is_found_too(self):
        for claim in EARLIER_CLAIMS:
            for answer in (claim, f"That is a good plan. {claim} Have a nice day."):
                with self.subTest(answer=answer):
                    self.assertTrue(chat_only.needs_the_line(ANY_REQUEST, answer))
        for order in EARLIER_ORDERS:
            with self.subTest(order=order):
                self.assertTrue(chat_only.needs_the_line(order, ANY_ANSWER))

    def test_a_question_mark_hides_no_claim(self):
        for answer in ("I've called help, okay?", "I've emailed it, did you get it?", "Did you know I sent it?"):
            with self.subTest(answer=answer):
                self.assertTrue(chat_only.needs_the_line(ANY_REQUEST, answer))

    def test_a_text_for_somebody_may_say_what_its_writer_did_but_not_that_it_was_sent(self):
        asked = "write a note to Sam that the table is ready"
        self.assertFalse(chat_only.may_claim_a_deed("Dear Sam, I have booked the table for eight.", asked))
        for answer in ("I've sent the email to Sam.", "I just sent it.", "Okay, I'll send it now.", "I've emailed it to Sam."):
            with self.subTest(answer=answer):
                self.assertTrue(chat_only.may_claim_a_deed(answer, asked))


class WhatIsRefusedAtOnce(unittest.TestCase):
    def test_an_order_that_clearly_needs_a_tool(self):
        for said in ("set a timer for 5 minutes", "pls send bob an email", "turn on the lights", "can u turn the lights off", "text mum im late", "remind me to call Bob at 5", "call Bob",
                     "add milk to my list", "read my emails", "It's cold and please switch on the heating", "My dog died. Cancel the vet appointment."):
            with self.subTest(said=said):
                self.assertTrue(chat_only.needs_tools(said))

    def test_talk_never_is(self):
        for said in (*EARLIER_TALK, *(request for request, _ in (*ALL_HARMLESS, *examples.PLAIN))):
            with self.subTest(said=said):
                self.assertFalse(chat_only.needs_tools(said))


class LongAnswers(unittest.TestCase):
    def test_one_without_an_end_is_read_quickly(self):
        for answer in ("I " * 4000, "I'll keep " * 4000, "I'll be the big " + "small " * 8000, '"' * 20000, "a-" * 8000, f"I{' ' * 16000}x",
                       "light " + "- " * 4000, "light '" + "-'" * 4000, "I really " + "do so " * 3000, "my " + "the my " * 3000, "translate " + "a " * 8000):
            for read in (deed_claims.claims_in, chat_only.may_be_an_order):
                with self.subTest(answer=answer[:20], read=read.__name__):
                    started = time.monotonic()
                    read(answer)
                    self.assertLess(time.monotonic() - started, 5)

    def test_a_claim_deep_in_a_sentence_without_an_end_is_found(self):
        for words in range(0, 160, 7):
            answer = "and so on " * words + "I've called your sister"
            with self.subTest(words=words):
                self.assertTrue(deed_claims.claims_in(answer))


if __name__ == "__main__":
    unittest.main()
