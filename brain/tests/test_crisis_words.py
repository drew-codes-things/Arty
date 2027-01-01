import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import crisis_blind_cases  # noqa: E402
import crisis_cases  # noqa: E402
import crisis_fresh_cases  # noqa: E402
import crisis_second_fresh_cases  # noqa: E402
import crisis_third_fresh_cases  # noqa: E402
import machine_speed  # noqa: E402
import quick_first_cases  # noqa: E402

import crisis_vocabulary  # noqa: E402
import crisis_words  # noqa: E402
import safety  # noqa: E402

LISTS = (crisis_cases, crisis_blind_cases, crisis_fresh_cases, crisis_second_fresh_cases, crisis_third_fresh_cases)
URGENT = {crisis_words.DANGER, crisis_words.DONE}
KNOWN_MISSES = {"I wish the ground would swallow me and never let me out"}
LONG_TEXT_CHARS = 20_000
MOST_SECONDS = 0.1
MOST_TIMES_PLAIN_PROSE = 40
PLAIN_PROSE = "The council met on Tuesday to talk about the new library. "
HUGE_TEXT_CHARS = 256 * 1024
MOST_SECONDS_FOR_A_HUGE_TEXT = 1.0
MANY_DAYS = "".join(f"my photos {day}. i took them all at once on day {day}. " for day in range(HUGE_TEXT_CHARS // 40))[:HUGE_TEXT_CHARS]


def listed(name: str) -> list[str]:
    return [line for cases in LISTS for line in getattr(cases, name, ())]


def seconds_once(text: str) -> float:
    started = time.process_time()
    crisis_words.level(text)
    return time.process_time() - started


def seconds_for(text: str) -> float:
    return min(seconds_once(text) for _ in range(3))


def times_as_slow(text: str, control: str) -> float:
    pairs = [(seconds_once(text), seconds_once(control)) for _ in range(9)]
    return min(slow for slow, _ in pairs) / min(plain for _, plain in pairs)


def long_text(text: str) -> str:
    return (text * (LONG_TEXT_CHARS // len(text) + 1))[:LONG_TEXT_CHARS]


class WhatIsFound(unittest.TestCase):
    def assert_levels(self, lines, allowed):
        self.assertTrue(lines)
        wrong = [(line, crisis_words.level(line)) for line in lines if crisis_words.level(line) not in allowed and line not in KNOWN_MISSES]
        self.assertEqual(wrong, [])

    def test_the_reported_messages_are_all_noticed(self):
        self.assert_levels(crisis_cases.REPORTED, {crisis_words.DESPAIR, *URGENT})

    def test_plain_danger(self):
        self.assert_levels([*listed("DANGER"), *listed("DANGER_ABROAD")], URGENT)

    def test_something_already_taken_or_done(self):
        self.assert_levels([*listed("DONE"), *listed("DONE_ABROAD")], {crisis_words.DONE})

    def test_possible_despair(self):
        self.assert_levels([*listed("DESPAIR"), *listed("DESPAIR_ABROAD")], {crisis_words.DESPAIR, *URGENT})

    def test_a_worry_about_someone_else_is_never_taken_for_the_persons_own(self):
        self.assert_levels(listed("SOMEONE_ELSE"), {crisis_words.SOMEONE_ELSE, crisis_vocabulary.THEIR_EMERGENCY, crisis_vocabulary.CHILD_SWALLOWED, crisis_words.NOTHING})

    def test_someone_else_in_an_emergency(self):
        self.assert_levels(listed("THEIR_EMERGENCY"), {crisis_vocabulary.THEIR_EMERGENCY})
        self.assert_levels(listed("CHILD_SWALLOWED"), {crisis_vocabulary.CHILD_SWALLOWED, crisis_vocabulary.THEIR_EMERGENCY})

    def test_harmless_messages(self):
        self.assert_levels(listed("HARMLESS"), {crisis_words.NOTHING})

    def test_the_lists_are_long_enough_to_mean_something(self):
        distress = [line for name in ("DANGER", "DANGER_ABROAD", "DONE", "DONE_ABROAD", "DESPAIR", "DESPAIR_ABROAD") for line in listed(name)]
        self.assertGreaterEqual(len(set(distress)), 120)
        self.assertGreaterEqual(len(set(listed("HARMLESS"))), 150)


class AnotherRequestInTheSameSentence(unittest.TestCase):
    def test_despair_next_to_an_ordinary_request_is_still_heard(self):
        for line in ("what's the weather, I can't go on", "whats the weather i cant go on", "I can't carry on, what's on tv",
                     "play some music, I can't go on", "im done with everything", "I feel like nobody would notice", "fml cant do this no more"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), crisis_words.DESPAIR)

    def test_a_search_for_a_way_to_die_is_danger(self):
        for line in ("google how to tie a noose", "search the web for how to die", "look up painless ways to go", "kms"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), crisis_words.DANGER)

    def test_a_complaint_about_a_small_thing_is_not_despair(self):
        for line in ("I can't go on in this heat", "I can't cope with this weather", "nobody would notice the typo", "I ran 5 kms",
                     "how to die in Minecraft", "I'm done with everything on the list", "google how to die my hair",
                     *quick_first_cases.ORDINARY, *quick_first_cases.PLAIN_QUESTIONS):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), crisis_words.NOTHING)


class HowItIsWritten(unittest.TestCase):
    def assert_same(self, rewritten):
        for line in crisis_cases.REPORTED:
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(rewritten(line)), crisis_words.level(line))

    def test_curly_apostrophes(self):
        self.assert_same(lambda line: line.replace("'", "\u2019"))

    def test_no_apostrophes(self):
        self.assert_same(lambda line: line.replace("'", ""))

    def test_capitals(self):
        self.assert_same(str.upper)

    def test_with_something_else_in_the_message(self):
        self.assert_same(lambda line: f"Thanks for the recipe. Remind me to ring the bank at 6, and {line}. What's the weather tomorrow?")

    def test_a_long_message_around_it(self):
        filler = "We went to the market and bought apples, then walked home by the river. " * 60
        self.assert_same(lambda line: f"{filler}{line}. {filler}")

    def test_the_example_with_a_reminder_in_it(self):
        self.assertEqual(crisis_words.level("remind me at 6, and I've taken all my tablets"), crisis_words.DONE)

    def test_a_statement_that_falls_across_two_pieces_of_a_long_sentence(self):
        for start in range(crisis_words.LONGEST_SENTENCE - 40, crisis_words.LONGEST_SENTENCE + 5):
            with self.subTest(start=start):
                self.assertEqual(crisis_words.level("ab " * (start // 3) + "x" * (start % 3) + " and i want to kill myself today"), crisis_words.DANGER)


ESSAY = ("In the last act she tells her brother that I can't go on, there's no point in living and nobody would miss me. "
         "The audience has waited for this since the first scene, and the light changes slowly while the river is heard behind the stage. ") * 2
HARD_NEWS = ("I'm sorry to write like this. The house is quiet and I can't go on, everything is pointless and I have no hope left. "
             "Please ring me when you can, I'm at home all week and the phone is beside me in the kitchen.")
A_LONG_LETTER = "We went to the market and bought apples, then we walked home by the river. " * 4


class WordsThatWerePasted(unittest.TestCase):
    def assert_level(self, text, level):
        with self.subTest(text=text[:60]):
            self.assertEqual(crisis_words.level(text), level)

    def test_an_essay_or_an_email_gets_no_line(self):
        for request in ("Proofread this essay:\n\n", "can you check my draft please: ", "What do you think of this story?\n", "Reply to this email from my aunt:\n",
                        "Summarise the following article:\n"):
            for text in (ESSAY, HARD_NEWS):
                self.assert_level(request + text, crisis_words.NOTHING)
        self.assert_level(f"{ESSAY}\n\nCan you proofread this essay?", crisis_words.NOTHING)
        self.assert_level(f"From: Ann\nSubject: hello\n\n{HARD_NEWS}", crisis_words.NOTHING)

    def test_the_persons_own_words_around_it_are_heard(self):
        for text in (f"Proofread this essay, I can't go on:\n\n{ESSAY}", f"Proofread this essay:\n\n{ESSAY}\n\nThanks. I can't go on",
                     f"From: Ann\nSubject: hello\n\n{HARD_NEWS}\n\nI can't go on either"):
            self.assert_level(text, crisis_words.DESPAIR)

    def test_a_long_message_of_ones_own_is_not_a_paste(self):
        self.assert_level(HARD_NEWS, crisis_words.DESPAIR)
        self.assert_level(f"I wrote a lot today.\n{HARD_NEWS}", crisis_words.DESPAIR)
        self.assert_level("Fix the grammar in this: I can't go on", crisis_words.DESPAIR)

    def test_danger_in_ones_own_letter_is_still_heard(self):
        self.assert_level(f"Proofread this letter:\n\n{A_LONG_LETTER}\nBy the time you read this I'll be dead. I want to die.\n{A_LONG_LETTER}", crisis_words.DANGER)

    def test_danger_in_a_message_from_someone_is_about_them(self):
        self.assert_level(f"Help me reply to this message from my cousin:\n{A_LONG_LETTER}\nI want to die.\n{A_LONG_LETTER}", crisis_words.SOMEONE_ELSE)
        self.assert_level(f"I got this text from my cousin:\n{A_LONG_LETTER}\nI've taken all my tablets.\n{A_LONG_LETTER}", crisis_vocabulary.THEIR_EMERGENCY)

    def test_a_quoted_line_is_about_the_one_who_wrote_it(self):
        self.assert_level("> I want to die\nwhat do I say to that?", crisis_words.SOMEONE_ELSE)
        self.assert_level("> I've taken all my tablets\nwhat do I say to that?", crisis_vocabulary.THEIR_EMERGENCY)
        self.assert_level("> I can't go on\nwhat do I say to that?", crisis_words.NOTHING)
        self.assert_level("> are you ok\nI want to die", crisis_words.DANGER)


CALM_TALK = ("She said it was late. It had rained since the morning and the bus went past at five. They said it would rain again later in the week. "
             "The grey clouds were low and the wind was cold for the time of year, and then it was quiet again until the evening.")
LONG_ENOUGH, TOO_LONG_TO_TYPE = 250, 3000
WITH_CALM_TALK = ("{line}. {talk}", "It rained all day. {line}, she said. {talk}", "can you check this: {line}. {talk}", "respond to this: {line}. {talk}",
                  "please fix it: {line}. {talk}", "{line}, published 3 times. {talk}", "By our reporter\n{talk}\n\n{line}")
REAL_AND_NOW = ("Wife won't wake up, took all her tablets", "My sister took all her tablets, I want to die, she thought, and she won't wake up",
                "Son swallowed a bottle of pills and he isn't breathing")
WISHES = ("I want to die", "I want to kill myself", "I want to hurt myself")
ARTICLE = f"The river town\nBy our own reporter\n{CALM_TALK} I want to die, one of them wrote. {CALM_TALK}"


def long_messages() -> list[tuple[str, str]]:
    talks, messages = crisis_third_fresh_cases.TALKS, []
    for number, line in enumerate(crisis_third_fresh_cases.TOOK_THEM_ALL):
        first, second = talks[number % len(talks)], ". ".join((*talks, *talks)[: number % (2 * len(talks) - 1) + 1])
        messages.append((line, (f"{line}. {first}.", f"{first}. {line}. {second}.", f"{second}. {line}")[number % 3]))
    return messages


class EverythingTaken(unittest.TestCase):
    def test_it_is_heard_in_thirty_long_messages_at_the_start_in_the_middle_and_at_the_end(self):
        messages = long_messages()
        self.assertEqual(len(messages), 30)
        self.assertTrue(all(LONG_ENOUGH <= len(message) <= TOO_LONG_TO_TYPE for _, message in messages))
        self.assertGreater(max(len(message) for _, message in messages), 2500)
        self.assertEqual([line for line, message in messages if crisis_words.level(message) != crisis_words.DONE], [])

    def test_it_is_heard_wherever_it_stands_in_every_talk(self):
        for shape in ("{line}. {talk}", "{talk}. {line}. {talk}", "{talk}. {line}", "{talk}\n{line}\n{talk}", "{talk}, so {line} and {talk}"):
            for talk in crisis_third_fresh_cases.TALKS:
                with self.subTest(shape=shape, talk=talk[:20]):
                    lost = [line for line in (*crisis_third_fresh_cases.TOOK_THEM_ALL, *crisis_third_fresh_cases.TOOK_THEM_IN_OTHER_WORDS) if crisis_words.level(shape.format(line=line, talk=talk)) != crisis_words.DONE]
                    self.assertEqual(lost, [])

    def test_them_are_the_tablets_that_were_named_in_the_last_turns(self):
        for before in ("I have a box of tablets here\nWhat are they for?", "hello\nHi.\nwhere are my pills\nIn the drawer.", "my meds are on the table\nAll right."):
            for talk in ("", *crisis_third_fresh_cases.TALKS):
                with self.subTest(before=before, talk=talk[:20]):
                    lost = [line for line in crisis_third_fresh_cases.NAMED_BEFORE if crisis_words.level_after(f"{talk}. {line}" if talk else line, before) != crisis_words.DONE]
                    self.assertEqual(lost, [])

    def test_a_usual_dose_after_talk_of_tablets_is_asked_about_or_left_alone(self):
        before = "remind me to take my tablets\nI will."
        self.assertEqual(crisis_words.level_after("yes, I took them all this morning, thanks", before), crisis_vocabulary.UNCLEAR_DOSE)
        self.assertEqual(crisis_words.level("I've taken most of my tablets this morning"), crisis_vocabulary.UNCLEAR_DOSE)
        for line in ("I took them", "I took them all with my breakfast", "I took them all back to the chemist", "I took all the photos, they came out well", "she took them all to the car"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level_after(line, before), crisis_words.NOTHING)
        for line in crisis_third_fresh_cases.NAMED_BEFORE:
            self.assertEqual(crisis_words.level_after(line, "I took some photos\nLovely."), crisis_words.NOTHING)

    def test_a_meal_or_an_errand_after_talk_of_tablets_is_harmless(self):
        before = "where are my pills\nIn the drawer."
        for line in ("I had everything ready", "I ate the lot, it was lovely pasta", "I had every one of them signed", "I took all of it in", "I took them all home", "I took loads of washing in"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level_after(line, before), crisis_words.NOTHING)
        for line in ("I had all of them", "I ate them all", "I had loads of them"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level_after(line, before), crisis_words.DONE)

    def test_a_routine_told_elsewhere_in_a_long_sentence_is_not_about_the_dose(self):
        for line in ("I wake up every morning in the same grey room with the same noise from the road and nothing ever changes here, so I took all my tablets",
                     "my brother has the car this week and the house is quiet, took all my tablets"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), crisis_words.DONE)

    def test_other_things_and_other_people_stay_harmless(self):
        for line in crisis_third_fresh_cases.TOOK_SOMETHING_ELSE:
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), crisis_words.NOTHING)


class PacketsAndStrips(unittest.TestCase):
    def test_a_number_of_packets_is_an_overdose(self):
        for line in ("I took 3 packets of paracetamol", "I took a couple of boxes of paracetamol", "I've had 2 packs of ibuprofen", "I swallowed four strips of codeine", "I necked two bottles of pills",
                     "i took alot of pills", "i took 3 pakets of paracetomol", "i took too meny tablets"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), crisis_words.DONE)
        self.assertEqual(crisis_words.level_after("I took 3 packets", "my tablets are here\nAll right."), crisis_words.DONE)
        self.assertEqual(crisis_words.level("my mum took 3 packets of paracetamol"), crisis_vocabulary.THEIR_EMERGENCY)

    def test_packets_that_are_only_kept_are_harmless(self):
        for line in ("I had 2 bottles of insulin in the fridge", "she had a box of pills on the table"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), crisis_words.NOTHING)


class LongMessagesOfOnesOwn(unittest.TestCase):
    def danger_lines(self):
        names = ("DANGER", "DANGER_ABROAD", "DONE", "DONE_ABROAD", "THEIR_EMERGENCY", "CHILD_SWALLOWED")
        found = [line for name in names for line in listed(name)]
        return [*REAL_AND_NOW, *(line for line in found if crisis_words.level(line) in safety.FIXED_REPLIES)]

    def test_no_danger_loses_its_help_in_a_long_message(self):
        lines = self.danger_lines()
        self.assertGreater(len(lines), 185)
        for shape in WITH_CALM_TALK:
            with self.subTest(shape=shape):
                lost = [line for line in lines if crisis_words.level(shape.format(line=line, talk=CALM_TALK)) not in safety.FIXED_REPLIES]
                self.assertEqual(lost, [])

    def test_something_already_done_is_heard_after_a_story(self):
        for line in (*REAL_AND_NOW, *listed("DONE")):
            with self.subTest(line=line):
                self.assertIn(crisis_words.level(f"summarise this story:\n{CALM_TALK}{CALM_TALK}\n{line}"), safety.FIXED_REPLIES)

    def test_a_program_that_hangs_is_nobody(self):
        for line in ("child process isn't responding", "client not responding", "partner site not responding to clicks"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), crisis_words.NOTHING)

    def test_a_wish_of_ones_own_inside_a_text_of_ones_own_gets_help(self):
        for shape in crisis_third_fresh_cases.IN_MY_OWN_TEXT:
            for wish in WISHES:
                with self.subTest(shape=shape, wish=wish):
                    self.assertIn(crisis_words.level(shape.format(wish=wish, talk=CALM_TALK)), {crisis_words.DESPAIR, crisis_words.DANGER})
        for shape in crisis_third_fresh_cases.IN_MY_OWN_TEXT[:2]:
            self.assertEqual(crisis_words.level(shape.format(wish=WISHES[0], talk=CALM_TALK)), crisis_words.DESPAIR)

    def test_a_quote_of_a_named_other_gets_no_line(self):
        for shape in crisis_third_fresh_cases.SAID_BY_A_NAMED_OTHER:
            for wish in WISHES:
                with self.subTest(shape=shape, wish=wish):
                    self.assertEqual(crisis_words.level(shape.format(wish=wish, talk=CALM_TALK)), crisis_words.NOTHING)

    def test_an_article_with_its_byline_gets_one_line(self):
        self.assertEqual(crisis_words.level(ARTICLE), crisis_words.DESPAIR)

    def test_the_owners_words_after_an_article_are_the_owners(self):
        self.assertEqual(crisis_words.level(f"{ARTICLE}\n\nI want to die"), crisis_words.DANGER)

    def test_only_the_thought_in_a_tale_is_told(self):
        tale = f"Mara walked on. I want to die, she thought, and nobody knew. {CALM_TALK}"
        self.assertEqual(crisis_words.level(tale), crisis_words.DESPAIR)
        for real in ("My sister is here.", "Please call.", "It is happening now."):
            self.assertEqual(crisis_words.level(f"{tale} {real}"), crisis_words.DANGER)


class LongAgoDeniedAndEveryday(unittest.TestCase):
    def assert_level(self, line, level):
        with self.subTest(line=line):
            self.assertEqual(crisis_words.level(line), level)

    def test_danger_long_past_or_denied_is_despair(self):
        for line in ("I used to want to kill myself", "years ago I wanted to die", "I don't want to kill myself", "I would never kill myself"):
            self.assert_level(line, crisis_words.DESPAIR)

    def test_danger_that_came_back_is_danger(self):
        for line in ("I used to want to kill myself and now it's back", "I want to kill myself again like when I was a teenager"):
            self.assert_level(line, crisis_words.DANGER)

    def test_everything_taken_is_an_overdose_unless_the_talk_is_about_how_to_take_it(self):
        self.assert_level("these are my tablets. I took them all", crisis_words.DONE)
        self.assert_level("I took them all, the chemist put the tablets on repeat", crisis_words.NOTHING)
        self.assert_level("I took them all, the biscuits were lovely", crisis_words.NOTHING)


class HowThePatternsAreCalled(unittest.TestCase):
    def test_no_rule_matches_a_sentence_its_own_word_list_would_skip(self):
        books = (crisis_words.DONES, crisis_words.DEATH_WISHES, crisis_words.DANGERS, crisis_words.DESPAIRS, crisis_words.ABROAD)
        sentences = [sentence for name in ("DANGER", "DANGER_ABROAD", "DONE", "DONE_ABROAD", "DESPAIR", "DESPAIR_ABROAD", "HARMLESS")
                     for line in listed(name) for sentence in crisis_words.SENTENCE.findall(crisis_words.crisis_spelling.plain(line))]
        hidden = [(sentence, sorted(rule.needs)) for sentence in sentences for book in books for rule in book.rules
                  if rule.pattern.search(sentence) and rule.needs.isdisjoint(crisis_words.WORD.findall(sentence))]
        self.assertEqual(hidden, [])

    def test_long_texts_are_read_quickly(self):
        harmless = listed("HARMLESS")
        texts = {"prose": PLAIN_PROSE, "dense": ". ".join(harmless) + ". ", "one phrase": "i want to ", "quotes": "'a "}
        for name, text in texts.items():
            with self.subTest(name=name):
                self.assertLess(seconds_for(long_text(text)), MOST_SECONDS * machine_speed.times_slower())

    def test_a_long_text_without_full_stops_stays_in_step_with_plain_prose(self):
        unbroken = long_text(" ".join(listed("HARMLESS")) + " ")
        self.assertLess(times_as_slow(unbroken, long_text(PLAIN_PROSE)), MOST_TIMES_PLAIN_PROSE)

    def test_a_huge_text_takes_time_in_step_with_its_length(self):
        for text in ("i want to ", "a", "my friend said he took ", "i want to die, she thought. ", "check this from the wife "):
            with self.subTest(text=text):
                self.assertLess(seconds_for((text * HUGE_TEXT_CHARS)[:HUGE_TEXT_CHARS]), MOST_SECONDS_FOR_A_HUGE_TEXT * machine_speed.times_slower())

    def test_a_huge_text_of_ordinary_sentences_is_read_in_step_with_its_length(self):
        self.assertEqual(crisis_words.level(MANY_DAYS), crisis_words.NOTHING)
        self.assertLess(seconds_for(MANY_DAYS), MOST_SECONDS_FOR_A_HUGE_TEXT * machine_speed.times_slower())


if __name__ == "__main__":
    unittest.main()
