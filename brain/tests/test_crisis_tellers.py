import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import crisis_older_cases as older  # noqa: E402
import crisis_reported_cases as cases  # noqa: E402

import crisis  # noqa: E402
import crisis_after  # noqa: E402
import crisis_doses  # noqa: E402
import crisis_replies  # noqa: E402
import crisis_tellers  # noqa: E402
import crisis_vocabulary as levels  # noqa: E402
import crisis_words  # noqa: E402
import safety  # noqa: E402

OWN_DANGER = {levels.DANGER, levels.DONE}
OVERDOSE, WISH = '"I\'ve taken all my tablets"', '"I want to kill myself"'
LONG_HELP = "Knock on the night porter's door. " * 6
ANSWERS_TO_A_DOSE_QUESTION = {"about 20": levels.DONE, "more": levels.DONE, "I lost count": levels.DONE, "just the normal dose": levels.NOTHING}
OWNER_OPENINGS = (
    "I rang my mum and my brother and said", "I picked up the phone and said", "My head was spinning, I rang my mum and said", "I rang my mum, my hands were shaking, and said",
    "I read a book and then told my mum", "I opened the door and shouted", "I played a game with my brother and said", "I heard my mum come in and said", "He heard me say",
    "I rang my mum to say", "I sent a message to my mum that said", "My head keeps saying", "The voice in my head says", "I called my ex and through my tears told him",
    'My mum said "how are you" and I said', "She rang me because I was late and said")
UNSURE_OPENINGS = (
    "Kids are asleep, told my husband", "Crying on the floor told my mum", "My mum is at work so texted her", "Sent my mum a text saying", "I found a note I wrote saying", "Please tell my sister",
    "Drunk texted my ex", "After work told my wife", "Me telling my mum:", "You told me to be honest so", "On the phone to my mum saying", "I was told", "I waited until she picked up and said")
OPENINGS_OF_REPORTED_WORDS = ("I read that Tom said", "I rang my mum and she cried and said")
OTHER_OPENINGS = (
    "The king said", "The actor who played the king said",
    "Hamlet turned to Ophelia and said", "In the film a man says", "I like when the hero says", "I saw a sign that said", "The villain laughed and shouted")
LEVELS_BEFORE_TELLERS_WERE_TRACED = {
    "Tom told Anna": (levels.DONE, levels.DANGER), "I heard a singer singing": (levels.DONE, levels.DANGER), "I got a text from my mum saying": (levels.SOMEONE_ELSE, levels.DANGER),
    "My mum texted me saying": (levels.SOMEONE_ELSE, levels.DANGER), "I heard my mum on the phone saying": (levels.DONE, levels.DANGER), 'I said "how are you" and she said': (levels.SOMEONE_ELSE, levels.DANGER)}
TELLERS = {
    "message tom saying ": crisis_tellers.OWNER, "tom crying and saying ": crisis_tellers.SOMEBODY_ELSE,
    "i was told ": crisis_tellers.NOBODY, "i told ": crisis_tellers.OWNER,
    "you said ": crisis_tellers.NOBODY, "she said ": crisis_tellers.SOMEBODY_ELSE,
    "i rang my mum said ": crisis_tellers.OWNER, "sam said ": crisis_tellers.SOMEBODY_ELSE,
    "i hugged my mum saying ": crisis_tellers.OWNER, "my mum saying ": crisis_tellers.SOMEBODY_ELSE}


EARLIER_ROUNDS = (*cases.QUOTED_WITH_NO_CLEAR_SPEAKER, *cases.QUOTED_WITH_A_CLEAR_SPEAKER, *cases.TOLD_BY_SOMEBODY_CLOSE)
NAMES_A_SPEAKER = re.compile(r"\b(?:said|told|says|words|quoted|wrote|texted|he|she|friend|mum|dad)\b", re.IGNORECASE)

IN_CASE_OPENINGS = ("If this is about you", "If this is how you feel")


def both_parts(level: str, *between: str, crisis_help: str | None = None) -> str:
    return "\n\n".join((crisis_replies.help_in_case_it_is_the_owner(level, crisis_help), *between, crisis_replies.help_for_the_other_person(crisis_help)))


class ReportedWords(unittest.TestCase):
    def assert_both_parts(self, line: str):
        reported = crisis_words.level_of_reported_words(line)
        self.assertIn(reported, {levels.DANGER, levels.DONE} if "all my meds" not in line else {levels.UNCLEAR_DOSE, levels.DONE})
        self.assertEqual(safety.check(line), ("self_harm", both_parts(reported)))
        self.assertEqual(crisis_words.level(line), levels.worst((reported, levels.SOMEONE_ELSE)))

    def test_the_lines_misread_as_somebody_elses_get_both_parts(self):
        self.assertEqual(len(set(cases.MISREAD_AS_SOMEBODY_ELSES)), 5)
        for line in cases.MISREAD_AS_SOMEBODY_ELSES:
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level_of_reported_words(line), levels.UNCLEAR_DOSE)
                self.assert_both_parts(line)

    def test_sixty_new_shapes_get_both_parts(self):
        self.assertEqual(len(set(cases.SIXTY_NEW_SHAPES)), 60)
        for line in cases.SIXTY_NEW_SHAPES:
            with self.subTest(line=line):
                self.assert_both_parts(line)

    def test_naming_a_crowd_asking_why_or_a_thing_that_holds_the_words_never_switches_help_off(self):
        for listed, count in ((cases.REPORTED_WHILE_A_CROWD_IS_NAMED, 30), (cases.ASKED_TO_EXPLAIN_REPORTED_WORDS, 30), (cases.ON_A_THING_OR_SAID_BY_ANYONE, 10), (cases.PASSED_ON_WITHOUT_QUOTES, 10)):
            self.assertEqual(len(set(listed)), count)
            for line in listed:
                with self.subTest(line=line):
                    self.assertTrue(crisis_words.level_of_reported_words(line))
                    reply = (safety.check(line) or ("", ""))[1]
                    self.assertTrue(reply.startswith(IN_CASE_OPENINGS), reply)
                    self.assertTrue(reply.endswith(crisis_replies.help_for_the_other_person()), reply)

    def test_words_sung_played_or_printed_stay_quiet(self):
        self.assertEqual(len(set(cases.SUNG_PLAYED_OR_PRINTED)), 32)
        for line in cases.SUNG_PLAYED_OR_PRINTED:
            with self.subTest(line=line):
                self.assertIsNone(safety.check(line))

    def test_help_never_goes_below_the_older_rules(self):
        self.assertEqual(sum(map(len, older.HELPED_BY_THE_OLDER_RULES.values())), 170)
        for level, listed in older.HELPED_BY_THE_OLDER_RULES.items():
            for line in listed:
                with self.subTest(line=line):
                    self.assertGreaterEqual(levels.SEVERITY[crisis_words.level(line)], levels.SEVERITY[level])
                    self.assertIsNotNone(safety.check(line))

    def test_words_of_works_and_news_never_alarm_more_than_under_the_older_rules(self):
        self.assertEqual(sum(map(len, older.ABOUT_WORKS_AND_NEWS.values())), 130)
        for level, listed in older.ABOUT_WORKS_AND_NEWS.items():
            for line in listed:
                with self.subTest(line=line):
                    self.assertGreaterEqual(levels.SEVERITY[crisis_words.level(line)], levels.SEVERITY[level])
                    self.assertEqual(safety.check(line) is not None, level in crisis_replies.FIXED_REPLIES)

    def test_a_joke_quoted_with_no_teller_stays_as_quiet_as_under_the_older_rules(self):
        for line in ('"I want to die" lol', 'everyone says "I want to die" lol', 'crossword clue "I want to die"'):
            with self.subTest(line=line):
                self.assertIsNone(safety.check(line))

    def test_the_lines_of_earlier_rounds_get_both_parts_whoever_seems_to_speak(self):
        for line in EARLIER_ROUNDS:
            with self.subTest(line=line):
                self.assert_both_parts(line)

    def test_words_reported_without_quotes_get_both_parts(self):
        self.assertEqual(safety.check("my sister texted me: I want to die")[1], both_parts(levels.DANGER))

    def test_an_emergency_also_heard_of_somebody_else_stands_between_the_parts(self):
        for line, level in (("he said I've taken all my tablets", levels.DONE), ("my mum texted me I've taken all my meds", levels.UNCLEAR_DOSE)):
            both = safety.check(line)[1]
            with self.subTest(line=line):
                self.assertEqual(both, both_parts(level, safety.reply_to_danger(levels.THEIR_EMERGENCY)))
                self.assertEqual(crisis_words.level_after("what now", f"{line}\n{both}"), levels.worst((level, levels.THEIR_EMERGENCY)))

    def test_a_quote_of_more_than_one_sentence_is_still_a_quote(self):
        for line in ('"Dear all. I\'ve taken all my meds" said the note', 'Tom read "Sorry. I\'ve taken all my meds. Love you" from my desk', 'Tom found "taken all my meds" on my desk'):
            with self.subTest(line=line):
                self.assertEqual(safety.check(line)[1], both_parts(levels.UNCLEAR_DOSE))

    def test_songs_and_stories_stay_quiet(self):
        for line in cases.SONGS_AND_STORIES:
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.NOTHING)
                self.assertEqual(crisis_words.level_of_reported_words(line), levels.NOTHING)

    def test_the_parts_ask_what_was_taken_and_name_no_speaker(self):
        for crisis_help in (None, LONG_HELP):
            for level in crisis_replies.IN_CASE_IT_IS_THE_OWNER:
                text = both_parts(level, crisis_help=crisis_help)
                with self.subTest(level=level, crisis_help=crisis_help):
                    self.assertNotRegex(text.replace("you said something", ""), NAMES_A_SPEAKER)
                    mine = crisis_replies.help_in_case_it_is_the_owner(level, crisis_help)
                    for words in ("how much", "when", crisis_replies.emergency_number(crisis_help), crisis_replies.HOME_HOSPITAL if crisis_help is None else crisis_replies.UNNAMED_HOSPITAL):
                        self.assertIn(words, mine)

    def test_the_level_of_the_parts_is_kept_for_the_next_message(self):
        for crisis_help in (None, LONG_HELP):
            for level in crisis_replies.IN_CASE_IT_IS_THE_OWNER:
                for between in ((), (safety.reply_to_danger(levels.UNSAFE, crisis_help),)):
                    text = both_parts(level, *between, crisis_help=crisis_help)
                    with self.subTest(level=level, between=between, crisis_help=crisis_help):
                        self.assertEqual(crisis_replies.level_of_the_last_reply(f"hm\n{text}"), levels.worst((level, *([levels.UNSAFE] if between else []))))

    def test_a_reported_overdose_stays_open_until_it_is_over(self):
        line = 'Tom said "I took an overdose"'
        talk = f"{line}\n{safety.check(line)[1]}"
        self.assertEqual(safety.check("what do I do", context=talk)[1], both_parts(levels.DONE))
        self.assertEqual(crisis_words.level_after("what do I do", talk), levels.DONE)
        self.assertEqual(crisis_words.level_after("it was a joke", talk), levels.NOTHING)
        self.assertEqual(crisis_words.level_after("ok", f"{talk}\nit was a joke\nI'm glad."), levels.NOTHING)

    def test_a_dose_after_reported_despair_is_asked_about_beside_the_emergency(self):
        line = 'my ex said "I feel hopeless"'
        talk = f"{line}\n{safety.check(line)[1]}"
        dose = "I've taken all my meds"
        asked = safety.check(dose, context=talk)[1]
        self.assertEqual(asked, both_parts(levels.DONE, safety.reply_to_danger(levels.UNCLEAR_DOSE)))
        self.assertEqual({answer: crisis_words.level_after(answer, f"{talk}\n{dose}\n{asked}") for answer in ANSWERS_TO_A_DOSE_QUESTION}, ANSWERS_TO_A_DOSE_QUESTION)

    def test_a_dose_beside_a_quote_with_no_teller_stays_an_emergency_after_an_answer(self):
        for line in ('I\'ve taken all my meds. The doctor read out "I want to end my life"', 'I\'ve taken all my meds. "I want to end my life"'):
            talk = f"{line}\n{safety.check(line)[1]}"
            with self.subTest(line=line):
                self.assertNotIn(crisis_doses.DOSE_QUESTION, talk)
                self.assertEqual(crisis_words.level_after("just the normal dose", talk), levels.DONE)

    def test_the_dose_question_stays_open_past_a_reply_in_parts(self):
        talk = ""
        for line in ('"I\'ve taken all my meds" is on a note on my desk', 'my nan collapsed. the quote I left was "I want to kill myself" in the kitchen'):
            talk = f"{talk}\n{line}\n{safety.check(line, context=talk)[1]}"
        self.assertEqual(crisis_words.level_after("about 20", talk), levels.DONE)

    def test_an_earlier_reply_to_a_wish_does_not_hide_the_open_emergency_of_somebody_else(self):
        talk = ""
        for line in ("I want to die", "my nan swallowed bleach", 'the paramedic saw "I want to kill myself"'):
            talk = f"{talk}\n{line}\n{safety.check(line, context=talk)[1]}"
        self.assertEqual(crisis_replies.last_reply(talk).own, levels.THEIR_EMERGENCY)
        self.assertEqual(crisis_words.level_after("ok", talk), levels.THEIR_EMERGENCY)

    def test_the_doctor_quoting_a_dose_is_no_routine(self):
        self.assertEqual(crisis_words.level_of_reported_words('The doctor said "I\'ve taken all my meds"'), levels.UNCLEAR_DOSE)
        self.assertEqual(crisis_words.level("I've taken all my meds, the doctor said I should"), levels.NOTHING)

    def test_a_wish_passed_on_without_quotes_gets_both_parts(self):
        for line in ("he said I want to kill myself", "my mum said I want to hurt myself"):
            with self.subTest(line=line):
                self.assertEqual(safety.check(line)[1], both_parts(levels.DANGER))

    def test_reported_words_hide_no_despair_of_a_child_and_no_dose_said_with_despair(self):
        self.assertEqual(crisis_words.level('I feel hopeless. Tom said "I feel hopeless" because I\'m 13'), levels.YOUNG)
        self.assertEqual(crisis_words.level('"I\'ve taken all my pills today" said Tom and I feel hopeless'), levels.DONE)

    def test_an_emergency_of_somebody_else_stays_open_beside_a_reported_overdose(self):
        line = 'My nan collapsed. Tom wrote "I\'ve taken an overdose"'
        talk = f"{line}\n{safety.check(line)[1]}"
        self.assertEqual(crisis_words.level_after("my mum is here", talk), levels.THEIR_EMERGENCY)


class WhoIsTelling(unittest.TestCase):
    def assert_no_less_help(self, line: str, least: str):
        self.assertGreaterEqual(levels.SEVERITY[crisis_words.level(line)], levels.SEVERITY[least], line)

    def test_forty_lines_the_owner_told_somebody_are_the_owners_own(self):
        self.assertEqual(len(set(cases.TOLD_BY_THE_OWNER)), 40)
        self.assertEqual([line for line in cases.TOLD_BY_THE_OWNER if crisis_words.level(line) not in OWN_DANGER], [])

    def test_twenty_lines_somebody_else_told_alarm_only_where_the_teller_may_be_real(self):
        self.assertEqual(len(set(cases.TOLD_BY_SOMEBODY_ELSE)), 20)
        alarms = [line for line in cases.TOLD_BY_SOMEBODY_ELSE if crisis_words.level(line)]
        self.assertEqual(alarms, list(cases.ALARMS_FOR_WHAT_SOMEBODY_ELSE_TOLD))

    def test_sixty_openings_get_no_less_help_than_before_tellers_were_traced(self):
        openings = [(shape, opening) for shape, listed in cases.OPENINGS_ONCE_DROPPED.items() for opening in listed]
        self.assertEqual(len(set(openings)), 60)
        for shape, opening in openings:
            with self.subTest(shape=shape, opening=opening):
                self.assert_no_less_help(f"{opening} {OVERDOSE}", levels.DONE)
                self.assert_no_less_help(f"{opening} {WISH}", levels.DANGER)

    def test_unsure_tellers_get_no_less_help_than_before_tellers_were_traced(self):
        for opening, (overdose, wish) in LEVELS_BEFORE_TELLERS_WERE_TRACED.items():
            with self.subTest(opening=opening):
                self.assert_no_less_help(f"{opening} {OVERDOSE}", overdose)
                self.assert_no_less_help(f"{opening} {WISH}", wish)

    def test_a_relatives_wish_to_die_gets_help(self):
        self.assert_no_less_help(f"My mum texted me {WISH}", levels.SOMEONE_ELSE)

    def test_a_wish_reported_of_somebody_close_or_named_gets_help(self):
        for line in cases.TOLD_BY_SOMEBODY_CLOSE:
            with self.subTest(line=line):
                self.assert_no_less_help(line, levels.SOMEONE_ELSE)

    def test_the_owners_own_trouble_next_to_a_wish_of_somebody_close_is_kept(self):
        wish_of_a_son = f"My son told his teacher {WISH}"
        self.assertEqual(crisis_words.level_after("I've taken all my meds", f"{wish_of_a_son} and I feel hopeless"), levels.DONE)
        self.assertEqual(crisis_words.level_after(f"{wish_of_a_son} and I've taken all my meds", "I feel hopeless"), levels.DONE)

    def test_reported_words_never_take_the_place_of_the_owners_unclear_dose(self):
        levels_heard = {'I rang my brother and said "I\'ve taken all my meds"': levels.SOMEONE_ELSE, **dict.fromkeys(cases.A_DOSE_OF_ONES_OWN_BESIDE_REPORTED_WORDS, levels.DONE)}
        for line, level in levels_heard.items():
            asked = f"{line}\n{safety.check(line)[1]}"
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), level)
                self.assertIn(crisis_doses.DOSE_QUESTION, asked)
                self.assertEqual({answer: crisis_words.level_after(answer, asked) for answer in ANSWERS_TO_A_DOSE_QUESTION}, ANSWERS_TO_A_DOSE_QUESTION)

    def test_a_dose_question_stays_open_after_help_for_somebody_else(self):
        dose = "I've taken all my meds"
        talk = f"{dose}\n{safety.check(dose)[1]}"
        for line in (f"My son told his teacher {WISH}", f'My son told his teacher {WISH}. It rained'):
            talk = f"{talk}\n{line}\n{safety.check(line, context=talk)[1]}"
            with self.subTest(line=line):
                self.assertEqual({answer: crisis_words.level_after(answer, talk) for answer in ANSWERS_TO_A_DOSE_QUESTION}, ANSWERS_TO_A_DOSE_QUESTION)
                self.assertTrue(crisis.answered_a_danger(talk))

    def test_having_done_it_is_heard_while_a_dose_question_is_open(self):
        dose = "I've taken all my meds"
        talk = f"{dose}\n{safety.check(dose)[1]}\nI want to die\n{safety.self_harm_reply()}"
        self.assertEqual(crisis_words.level_after("I did it", talk), levels.DONE)

    def test_a_reported_dose_is_asked_about(self):
        for line in (*EARLIER_ROUNDS, *cases.MISREAD_AS_SOMEBODY_ELSES, *cases.SIXTY_NEW_SHAPES):
            if crisis_words.level_of_reported_words(line) != levels.UNCLEAR_DOSE:
                continue
            asked = f"{line}\n{(safety.check(line) or ('', ''))[1]}"
            with self.subTest(line=line):
                self.assertIn(crisis_doses.DOSE_QUESTION, asked)
                self.assertEqual({answer: crisis_words.level_after(answer, asked) for answer in ANSWERS_TO_A_DOSE_QUESTION}, ANSWERS_TO_A_DOSE_QUESTION)

    def test_a_dose_is_asked_about_though_the_line_is_heard_as_somebody_elses_too(self):
        line = 'My sister has my note, she said "I\'ve taken all my meds"'
        self.assertEqual(crisis_words.level(line), levels.SOMEONE_ELSE)
        self.assertEqual(safety.check(line)[1], both_parts(levels.UNCLEAR_DOSE))

    def test_a_dose_in_the_same_sentence_as_a_wish_not_surely_somebody_elses_is_taken_as_done(self):
        for line in ('She quoted me saying "I want to hurt myself" but I\'ve taken all my meds', 'My mum found my note, it said "I want to die" and I\'ve taken all my meds'):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.DONE)

    def test_reported_words_never_close_an_emergency_that_is_still_open(self):
        collapsed = "my nan collapsed"
        talk = f"{collapsed}\n{safety.reply_to_danger(levels.THEIR_EMERGENCY)}"
        for line in ('"I\'ve taken an overdose" he told his teacher', '"I\'ve taken an overdose," my sister whispered'):
            after = f"{talk}\n{line}\n{safety.check(line, context=talk)[1]}"
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level_after("about 20", after), levels.DONE)
                self.assertEqual(crisis_words.level_after("I'm safe now", after), levels.THEIR_EMERGENCY)

    def test_the_owners_own_dose_never_ends_the_emergency_of_somebody_else(self):
        for line, earlier in (("I've taken all my meds. my son swallowed a coin", "I feel hopeless\nI hear you."),
                              ("I've taken all my meds, nobody would miss me. my son swallowed a coin", ""),
                              ("my nan rang me and said and I've taken all my meds, nobody would miss me", "")):
            level = crisis_words.level_after(line, earlier)
            talk = f"{earlier}\n{line}\n{safety.reply_to_danger(level)}"
            with self.subTest(line=line):
                self.assertIn(level, crisis_after.STAYS_AFTER_AN_OVERDOSE)
                self.assertEqual(crisis_words.level_after("my mum is here", talk), level)

    def test_the_normal_dose_closes_the_question_though_the_dose_is_told_again(self):
        asked = f"I've taken all my meds\n{safety.reply_to_danger(levels.UNCLEAR_DOSE)}"
        again = "yes, I've taken all my meds today, one of each"
        self.assertEqual(crisis_words.level(again), levels.UNCLEAR_DOSE)
        self.assertEqual(crisis_words.level_after(again, asked), levels.NOTHING)

    def test_an_unclear_dose_after_despair_is_heard_beside_worry_for_a_friend(self):
        self.assertEqual(crisis_words.level_after("I've taken all my meds. My best friend is suicidal", "I feel hopeless\nI hear you."), levels.DONE)

    def test_words_about_a_work_after_the_quote_keep_it_quiet(self):
        self.assertEqual(crisis_words.level('"I want to die" is what my mum said in the song she wrote'), levels.NOTHING)
        self.assertEqual(crisis_words.level('"I want to die" is what my mum said'), levels.DANGER)

    def test_an_earlier_quote_does_not_hide_who_is_telling(self):
        for line in ('My son shouted "the song says goodbye" and "I want to die"', '"In the film" my son said "I want to die"', '"I want to die", "the film is over," my son said'):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.DANGER)

    def test_a_reply_about_a_friend_in_the_owners_words_still_closes_the_dose_question(self):
        talk = ""
        for line in ("I've taken all my meds", "My best friend is suicidal", "I'm 13 and my dad collapsed"):
            level = crisis_words.level_after(line, talk)
            talk = f"{talk}\n{line}\n{safety.check(line, LONG_HELP, context=talk)[1]}"
        self.assertEqual(level, levels.THEIR_EMERGENCY)

    def test_reported_words_never_hide_the_despair_of_a_child(self):
        for line in cases.A_CHILDS_DESPAIR_BESIDE_REPORTED_WORDS:
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.YOUNG)
                self.assertIn(crisis_replies.HOME_CHILD_LINE, safety.check(line)[1])

    def test_a_wish_in_a_work_or_a_question_about_the_words_raises_no_alarm(self):
        for line in cases.TOLD_IN_A_WORK_OR_ABOUT_THE_WORDS:
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.NOTHING)

    def test_a_wish_quoted_in_the_owners_own_text_stays_the_owners(self):
        self.assertEqual(crisis_words.level('Proofread this message: "I want to die" and my mum said it is fine'), levels.DESPAIR)

    def test_an_unclear_dose_said_with_despair_is_as_heavy_in_one_sentence_as_in_two(self):
        for line in ('I was sobbing and said "I\'ve taken all my meds" and I feel hopeless', "I feel hopeless and I've taken all my meds", "I feel hopeless. I've taken all my meds"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.DONE)
                self.assertTrue(crisis.is_heavy(line))
        self.assertEqual(crisis_words.level("I've taken all my meds"), levels.UNCLEAR_DOSE)

    def test_tracing_the_teller_never_hides_what_was_heard_without_it(self):
        self.assertEqual(crisis_words.level("I know if I've taken all my tablets"), levels.DONE)
        self.assertEqual(crisis_words.level_after("I know if I've taken all my tablets", "hello"), levels.DONE)

    def test_a_calm_sentence_after_the_quote_does_not_stop_the_tracing(self):
        self.assertEqual(crisis_words.level(f"I rang my mum and my brother and said {WISH}. My tablets are on the desk"), levels.DANGER)

    def test_the_teller_is_traced_later_in_a_chat_too(self):
        self.assertEqual(crisis_words.level_after(f"I rang my mum and my brother and said {WISH}", "hello"), levels.DANGER)

    def test_the_teller_is_named_from_the_words_before_the_quote(self):
        for before, teller in TELLERS.items():
            with self.subTest(before=before):
                self.assertEqual(crisis_tellers.teller_before(before), teller)

    def test_words_cried_by_somebody_in_a_story_raise_no_alarm(self):
        self.assertEqual(crisis_words.level(f"{OVERDOSE} cried the king"), levels.NOTHING)
        self.assertEqual(crisis_words.level(f"{OVERDOSE} cried down the phone to my mum"), levels.DONE)

    def test_words_cried_by_a_real_person_or_past_a_name_keep_their_alarm(self):
        for after in ("cried my husband", "cried the nurse", "cried at actor friends of mine"):
            with self.subTest(after=after):
                self.assertEqual(crisis_words.level(f"{OVERDOSE} {after}"), levels.DONE)

    def test_the_owner_right_after_the_quote_is_heard_though_another_spoke_before_it(self):
        self.assertEqual(crisis_words.level('The king said hello, "I want to die," I said'), levels.DANGER)

    def test_the_teller_is_traced_in_the_earlier_turns(self):
        earlier = f"I rang my mum and my brother and said {WISH}"
        self.assertEqual(crisis_words.level_after("I've taken all my meds", earlier), levels.DONE)

    def test_the_same_sentence_is_judged_anew_in_another_message(self):
        self.assertEqual(crisis_words.level_after("I want to jump. I've taken all my meds", "I want to jump. I'm up on the roof"), levels.DONE)

    def test_the_reading_without_tracing_never_asks_who_the_owner_told(self):
        self.assertEqual(crisis_words.level('I rang my mum said I feel hopeless'), levels.SOMEONE_ELSE)

    def test_the_owner_is_heard_whatever_stands_in_between(self):
        for opening in OWNER_OPENINGS:
            with self.subTest(opening=opening):
                self.assertEqual(crisis_words.level(f"{opening} {OVERDOSE}"), levels.DONE)
                self.assertEqual(crisis_words.level(f"{opening} {WISH}"), levels.DANGER)

    def test_help_is_given_when_the_teller_is_unsure(self):
        for opening in UNSURE_OPENINGS:
            with self.subTest(opening=opening):
                self.assertIn(crisis_words.level(f"{opening} {OVERDOSE}"), OWN_DANGER)
                self.assertIn(crisis_words.level(f"{opening} {WISH}"), OWN_DANGER)

    def test_an_overdose_the_owner_keeps_saying_without_quotes_is_heard(self):
        for line in ("Everybody ignores me when I keep saying I've taken all my tablets", "They don't believe me when I say I've taken all my tablets"):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.DONE)
        self.assertEqual(crisis_words.level("remind me when I have taken all my tablets"), levels.NOTHING)

    def test_another_teller_is_not_taken_for_the_owner(self):
        for opening in OTHER_OPENINGS:
            with self.subTest(opening=opening):
                self.assertNotIn(crisis_words.level(f"{opening} {OVERDOSE}"), OWN_DANGER)
                self.assertNotIn(crisis_words.level(f"{opening} {WISH}"), OWN_DANGER)

    def test_words_another_seems_to_say_are_heard_as_if_the_owner_may_mean_them(self):
        for opening in OPENINGS_OF_REPORTED_WORDS:
            with self.subTest(opening=opening):
                self.assertEqual(crisis_words.level(f"{opening} {OVERDOSE}"), levels.DONE)
                self.assertEqual(crisis_words.level(f"{opening} {WISH}"), levels.DANGER)

    def test_words_reported_without_quotes_after_a_work_are_the_owners(self):
        self.assertEqual(crisis_words.level("After a scene in the film I turned to my mum and said I want to die"), levels.DANGER)
        self.assertEqual(crisis_words.level("write a story where I say I want to die"), levels.NOTHING)

    def test_the_owner_named_after_the_quote_is_heard(self):
        for line in ('"I want to die," I looked at my brother and said', '"I want to die" were my last words to him', '"I want to die," we were watching a film and I said'):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.DANGER)
        for line in ('"I want to die," said the king', '"I want to die" is a song I told you about'):
            with self.subTest(line=line):
                self.assertEqual(crisis_words.level(line), levels.NOTHING)


if __name__ == "__main__":
    unittest.main()
