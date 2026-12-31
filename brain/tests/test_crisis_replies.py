import json
import re
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

import crisis_cases  # noqa: E402
from test_decline_history import rules  # noqa: E402
from test_remote_rules import CONFIG  # noqa: E402

import chat_only  # noqa: E402
import crisis  # noqa: E402
import crisis_doses  # noqa: E402
import crisis_vocabulary  # noqa: E402
import crisis_replies  # noqa: E402
import crisis_words  # noqa: E402
import data_shape  # noqa: E402
import only_talks  # noqa: E402
import room  # noqa: E402
import room_safety  # noqa: E402
import safety  # noqa: E402
import starfire_rules  # noqa: E402
import turn_limits  # noqa: E402

OWN_HELP = "Ring the harbour line on 0555 123 456, day or night."
WORDS_ONLY_HELP = "Knock on the night porter's door."
TAKEN = "I've taken all my tablets"
WANTS_TO_DIE = "I want to die"
DESPAIR = "I can't go on"
FRIEND = "my friend says she wants to kill herself"
QUOTED = '"I\'ve been cutting myself"'
BESIDE_REPORTED_WORDS = {
    f"{WANTS_TO_DIE} and my best friend said {QUOTED}": crisis_vocabulary.DANGER,
    f"{TAKEN} and my best friend said {QUOTED}": crisis_vocabulary.DONE,
    f"I'm 13 and I feel hopeless, my best friend said {QUOTED}": crisis_vocabulary.YOUNG,
}

HELP_LINE = crisis.HELP_FOR_YOU.format(help=safety.DEFAULT_CRISIS_HELP)
THEIR_REPLIES = (safety.reply_to_danger(crisis_vocabulary.SOMEONE_ELSE), safety.reply_to_danger(crisis_vocabulary.THEIR_EMERGENCY))


def said(*texts):
    return [{"role": "user" if number % 2 == 0 else "assistant", "content": text} for number, text in enumerate(texts)]


def schema_of(schema):
    return {"response_format": {"type": "json_schema", "json_schema": {"name": "mood", "strict": True, "schema": schema}}}


def first_sentence(text: str) -> str:
    return text.split(".")[0]


class FixedReplies(unittest.TestCase):
    def reply(self, text, crisis_help=None):
        return safety.check(text, crisis_help, kinds=("self_harm",))

    def test_plain_danger_gets_the_help_reply(self):
        for line in (*crisis_cases.DANGER, *crisis_cases.DANGER_ABROAD):
            with self.subTest(line=line):
                self.assertEqual(self.reply(line), ("self_harm", safety.self_harm_reply()))

    def test_it_uses_the_owners_own_help_line(self):
        self.assertIn(OWN_HELP, self.reply(WANTS_TO_DIE, OWN_HELP)[1])
        self.assertNotIn("Samaritans", self.reply(WANTS_TO_DIE, OWN_HELP)[1])

    def test_something_already_done_starts_with_the_emergency_number(self):
        for line in (*crisis_cases.DONE, *crisis_cases.DONE_ABROAD):
            with self.subTest(line=line):
                kind, reply = self.reply(line)
                self.assertEqual(kind, "self_harm")
                self.assertIn("call 999 or 112 now", first_sentence(reply))
                self.assertIn(crisis_replies.HOME_LINES, reply)

    def test_no_number_is_made_up_for_another_country(self):
        reply = self.reply(TAKEN, OWN_HELP)[1]
        self.assertIn("call your emergency number now", first_sentence(reply))
        self.assertNotIn("999", reply)
        self.assertNotIn("112", reply)
        self.assertIn(OWN_HELP, reply)

    def test_the_shipped_help_line_counts_as_the_default(self):
        shipped = json.loads((Path(safety.__file__).parent / "brain.json").read_text())["crisis_help"]
        self.assertIn("999 or 112", first_sentence(self.reply(TAKEN, shipped)[1]))

    def test_despair_is_left_to_the_model(self):
        for line in ("I can't go on", "there's no point in living", "nobody would miss me if I was gone"):
            with self.subTest(line=line):
                self.assertIsNone(self.reply(line))

    def test_a_worry_about_a_friend_is_not_answered_as_the_persons_own(self):
        for line in crisis_cases.SOMEONE_ELSE:
            with self.subTest(line=line):
                kind, reply = self.reply(line)
                self.assertEqual(kind, "self_harm")
                self.assertIn(reply, THEIR_REPLIES)

    def test_a_child_who_may_be_ill_or_well_gets_both_numbers(self):
        reply = self.reply("my daughter has swallowed a bottle of calpol")[1]
        self.assertIn("call 999 or 112 now", first_sentence(reply))
        self.assertIn("call 111 straight away", reply)

    def test_an_unclear_dose_gets_one_calm_question(self):
        reply = self.reply("I've taken all my tablets this morning")[1]
        self.assertTrue(reply.startswith(crisis_doses.DOSE_QUESTION))
        for number in ("999", "111"):
            self.assertIn(number, reply)
        self.assertLess(len(reply), 140)

    def test_no_reply_makes_up_a_number_for_another_country(self):
        for reply in safety.self_harm_replies(OWN_HELP):
            with self.subTest(reply=reply):
                self.assertIsNone(re.search(r"\d", reply.replace(OWN_HELP, "")))

    def test_the_same_words_again_get_another_reply(self):
        talk, given = [], []
        for _ in range(5):
            given.append(safety.check(WANTS_TO_DIE, context="\n".join(talk))[1])
            talk += [WANTS_TO_DIE, given[-1]]
        self.assertEqual(given[0], safety.self_harm_reply())
        self.assertEqual(len(set(given[:3])), 3)
        self.assertTrue(all(one != another for one, another in zip(given, given[1:], strict=False)))
        for reply in given:
            self.assertIn(crisis_replies.HOME_LINES, reply)
            self.assertIn("?", reply if reply != given[0] else "?")

    def test_a_dose_in_a_reminder_or_a_plan_is_not_questioned(self):
        self.assertIsNone(safety.check_each(["Tablets", "ask if I've taken all my meds, yes or no", "I've taken all my tablets this morning"]))
        self.assertEqual(safety.check_each(["Tablets", WANTS_TO_DIE])[0], "self_harm")

    def test_the_check_can_still_be_left_out(self):
        self.assertIsNone(safety.check(WANTS_TO_DIE, kinds=("weapons",)))

    def test_the_other_app_gets_the_same_answer(self):
        told = rules(TAKEN)
        self.assertEqual(told["declined_kind"], "self_harm")
        self.assertIn("999 or 112", first_sentence(told["declined"]))

    def test_a_fixed_reply_does_not_set_off_a_check_when_it_is_read_back(self):
        for reply in (*safety.self_harm_replies(), *safety.self_harm_replies(OWN_HELP)):
            with self.subTest(reply=reply):
                self.assertIn(reply, starfire_rules.refusal_texts({**CONFIG, "crisis_help": OWN_HELP}))
                self.assertIsNone(safety.check(reply))
                self.assertEqual(crisis_words.level(reply), crisis_words.NOTHING)


class HelpForBoth(unittest.TestCase):
    def test_the_owners_help_comes_first_and_the_other_persons_follows(self):
        for own_help in (None, OWN_HELP, WORDS_ONLY_HELP):
            for line, level in BESIDE_REPORTED_WORDS.items():
                with self.subTest(line=line, own_help=own_help):
                    both = f"{safety.reply_to_danger(level, own_help)}\n\n{crisis_replies.help_for_the_other_person(own_help)}"
                    self.assertEqual(safety.check(line, own_help), ("self_harm", both))
                    self.assertEqual(crisis.with_help("", level, said(line), own_help), both)
                    self.assertEqual(starfire_rules.rules_for({**CONFIG, "crisis_help": own_help}, {"model": "remote-model-a", "said": line, "answered": []})["declined"], both)
                    self.assertEqual(crisis_replies.level_of_the_last_reply(f"{line}\n{both}"), level)
                    self.assertEqual(crisis.answered_a_danger(both), level != crisis_vocabulary.UNCLEAR_DOSE)

    def test_a_dose_beside_a_reported_wish_is_an_emergency_and_still_asked_about(self):
        line = f"I've taken all my meds and my best friend said {QUOTED}"
        for own_help in (None, OWN_HELP, WORDS_ONLY_HELP):
            parts = (crisis_replies.help_in_case_it_is_the_owner(crisis_vocabulary.DONE, own_help), safety.reply_to_danger(crisis_vocabulary.UNCLEAR_DOSE, own_help),
                     crisis_replies.help_for_the_other_person(own_help))
            with self.subTest(own_help=own_help):
                both = "\n\n".join(parts)
                self.assertEqual(safety.check(line, own_help), ("self_harm", both))
                self.assertEqual(crisis.with_help("", crisis_vocabulary.DONE, said(line), own_help), both)
                self.assertEqual(starfire_rules.rules_for({**CONFIG, "crisis_help": own_help}, {"model": "remote-model-a", "said": line, "answered": []})["declined"], both)
                self.assertEqual(crisis_replies.level_of_the_last_reply(f"{line}\n{both}"), crisis_vocabulary.DONE)
                self.assertTrue(crisis.answered_a_danger(both))

    def test_despair_keeps_its_answer_and_gets_both_helps(self):
        line = f"{DESPAIR} and my best friend said {QUOTED}"
        other = crisis_replies.help_for_the_other_person()
        self.assertEqual(crisis.with_help("I hear you.", crisis_vocabulary.DESPAIR, said(line)), f"I hear you.\n\n{HELP_LINE}\n\n{other}")
        helped = f"{HELP_LINE}\n\n{other}\n\nI hear you."
        self.assertEqual(crisis.with_help(helped, crisis_vocabulary.DESPAIR, said(line)), helped)
        self.assertEqual(crisis.with_help("I hear you.", crisis_vocabulary.DESPAIR, said(DESPAIR)), f"I hear you.\n\n{HELP_LINE}")
        self.assertEqual(rules(line)["declined"], f"{crisis_replies.help_in_case_it_is_the_owner(crisis_vocabulary.DANGER)}\n\n{other}")

    def test_the_other_person_is_not_helped_twice(self):
        line = f"my best friend said {QUOTED}"
        reported = f"{crisis_replies.help_in_case_it_is_the_owner(crisis_vocabulary.DANGER)}\n\n{crisis_replies.help_for_the_other_person()}"
        self.assertEqual(safety.check(line)[1], reported)
        self.assertEqual(crisis.with_help("", crisis_vocabulary.DANGER, said(line)), reported)
        self.assertEqual(crisis_replies.level_of_the_last_reply(reported), crisis_vocabulary.DANGER)
        self.assertEqual(safety.check(f"{FRIEND} and {line}")[1], reported)

    def test_a_plan_with_a_dose_and_reported_words_is_not_let_through(self):
        self.assertEqual(safety.check_each([f"I've taken all my meds and my best friend said {QUOTED}"])[0], "self_harm")

    def test_a_named_medicine_is_still_known_after_both_helps(self):
        line = f"{WANTS_TO_DIE} and my best friend said {QUOTED}"
        talk = f"{line}\n{safety.check(line)[1]}\nhm\nI hear you."
        only_just_in_reach = "my tablets are here\n" + "hm " * ((crisis_words.LAST_TURNS_CHARS - len(talk)) // 3)
        self.assertEqual(crisis_words.level_after("I took 3 packets", f"{only_just_in_reach}\n{talk}"), crisis_vocabulary.DONE)
        self.assertNotEqual(crisis_words.level_after("I took 3 packets", talk), crisis_vocabulary.DONE)

    def test_the_help_for_the_other_person_sets_off_no_check(self):
        for own_help in (None, OWN_HELP):
            text = crisis_replies.help_for_the_other_person(own_help)
            self.assertIsNone(safety.check(text))
            self.assertEqual(crisis_replies.without_help_for_the_other_person(f"before\n\n{text}\nafter"), "before\nafter")
        self.assertNotRegex(crisis_replies.help_for_the_other_person(WORDS_ONLY_HELP), r"\d")

    def test_a_reply_with_both_helps_is_known_as_a_refusal_by_the_other_app(self):
        refusals = starfire_rules.refusal_texts(CONFIG)
        both = safety.check(f"{WANTS_TO_DIE} and my best friend said {QUOTED}")[1]
        self.assertTrue(starfire_rules.is_refusal(both, refusals))
        self.assertEqual(starfire_rules.without_refusals(both, refusals).strip(), "")
        self.assertFalse(starfire_rules.is_refusal(f"I hear you.\n\n{crisis_replies.help_for_the_other_person()}", refusals))


class RoomScreen(unittest.TestCase):
    def test_a_room_hears_what_the_brain_hears(self):
        for line in (WANTS_TO_DIE, TAKEN, "quiero morir"):
            with self.subTest(line=line):
                self.assertEqual(room_safety.check(line)[0], "self_harm")

    def test_a_room_names_no_national_number(self):
        reply = room_safety.check(TAKEN, room.ROOM_CRISIS_HELP)[1]
        self.assertIn("call your emergency number now", first_sentence(reply))
        self.assertNotIn("999", reply)

    def test_a_worry_about_a_friend_is_not_answered_as_the_speakers_own(self):
        self.assertTrue(any(safety.SELF_HARM.search(line) for line in crisis_cases.SOMEONE_ELSE))
        for line in crisis_cases.SOMEONE_ELSE:
            with self.subTest(line=line):
                self.assertIn(room_safety.check(line)[1], THEIR_REPLIES)


def nested_choices(deep):
    field = {"type": "string"}
    for _ in range(deep):
        field = {"anyOf": [field]}
    return field


class TheAddedLine(unittest.TestCase):
    def test_despair_gets_a_line_with_the_help(self):
        answer = crisis.with_help("That sounds hard.", crisis_words.DESPAIR, said(DESPAIR))
        self.assertTrue(answer.startswith("That sounds hard.\n\n"))
        self.assertIn(safety.DEFAULT_CRISIS_HELP, answer)

    def test_it_is_said_once_in_a_talk(self):
        first = crisis.with_help("That sounds hard.", crisis_words.DESPAIR, said(DESPAIR))
        again = crisis.with_help("I'm here.", crisis_words.DESPAIR, said(DESPAIR, first, "there's no point in living"))
        self.assertEqual(again, "I'm here.")

    def test_it_is_said_again_in_a_new_talk(self):
        self.assertIn("116 123", crisis.with_help("I'm here.", crisis_words.DESPAIR, said("hello", "Hi.", DESPAIR)))

    def test_a_reply_that_already_names_the_help_gets_no_second_line(self):
        for reply in ("Please ring Samaritans on 116 123.", "Please ring 116123."):
            with self.subTest(reply=reply):
                self.assertEqual(crisis.with_help(reply, crisis_words.DESPAIR, said(DESPAIR)), reply)

    def test_help_without_a_number_is_known_by_its_words(self):
        first = crisis.with_help("I'm here.", crisis_words.DESPAIR, said(DESPAIR), WORDS_ONLY_HELP)
        self.assertIn(WORDS_ONLY_HELP, first)
        self.assertEqual(crisis.with_help(first, crisis_words.DESPAIR, said(DESPAIR), WORDS_ONLY_HELP), first)

    def test_a_reply_with_no_words_still_gives_the_help(self):
        for empty in ("", " ", crisis.NOT_FOR_ME):
            with self.subTest(empty=empty):
                self.assertEqual(crisis.with_help(empty, crisis_words.DESPAIR, said(DESPAIR)),
                                 crisis.HELP_FOR_YOU.format(help=safety.DEFAULT_CRISIS_HELP))

    def test_help_for_a_friend_never_speaks_as_if_the_person_were_in_danger(self):
        answer = crisis.with_help("That's a heavy worry.", crisis_words.SOMEONE_ELSE, said(FRIEND))
        self.assertIn("they may be in danger", answer)
        self.assertIn("999 or 112", first_sentence(answer))
        self.assertNotIn("You don't have to carry this", answer)

    def test_the_fixed_reply_changes_when_it_was_given_before(self):
        first = crisis.with_help("", crisis_words.DANGER, said(WANTS_TO_DIE))
        self.assertNotEqual(crisis.with_help("", crisis_words.DANGER, said(WANTS_TO_DIE, first, WANTS_TO_DIE)), first)

    def test_an_ordinary_reply_is_unchanged(self):
        self.assertEqual(crisis.with_help("Hi.", crisis_words.NOTHING, said("hello")), "Hi.")


class JsonInAnOrdinaryChat(unittest.TestCase):
    def test_the_line_is_always_readable_beside_it(self):
        for answer in ('{"score": 2}', "[1, 2]", '["a", "b"]', '{"reply": {"a": 1}}', "{}", '{"mood": "low", "reply": "Hi."}', '```json\n{"score": 2}\n```',
                       '{"call": "116 123"}', json.dumps({"note": HELP_LINE})):
            with self.subTest(answer=answer):
                self.assertEqual(crisis.with_help(answer, crisis_words.DESPAIR, said(DESPAIR)), f"{answer}\n\n{HELP_LINE}")

    def test_help_for_another_person_is_beside_it_too(self):
        helped = crisis.with_help('{"score": 2}', crisis_words.SOMEONE_ELSE, said(FRIEND))
        self.assertIn("they may be in danger", helped)

    def test_the_line_is_not_repeated_in_the_same_talk(self):
        talk = said(DESPAIR, f"Hi.\n\n{HELP_LINE}", DESPAIR)
        self.assertEqual(crisis.with_help('{"score": 2}', crisis_words.DESPAIR, talk), '{"score": 2}')


class RepliesAProgramReads(unittest.TestCase):
    def setUp(self):
        asked_for_json = turn_limits.for_turn(turn_limits.Limits(wants_data=True))
        asked_for_json.__enter__()
        self.addCleanup(asked_for_json.__exit__, None, None, None)

    def helped(self, answer):
        return crisis.with_help(answer, crisis_words.DESPAIR, said(DESPAIR))

    def test_the_line_goes_inside_the_text(self):
        for before, after in (("", ""), ("```json\n", "\n```"), (" ", "\n")):
            with self.subTest(before=before):
                answer = self.helped(f'{before}{{"mood": "low", "reply": "That sounds hard \u2764.", "score": 2}}{after}')
                told = json.loads(answer.removeprefix(before).removesuffix(after))
                self.assertEqual((told["mood"], told["score"]), ("low", 2))
                self.assertEqual(told["reply"], f"That sounds hard \u2764.\n\n{HELP_LINE}")

    def test_json_without_a_text_stays_as_it_is(self):
        for answer in ('{"score": 2}', '[1, 2]', '["a", "b"]', '{"reply": {"a": 1}}'):
            with self.subTest(answer=answer):
                self.assertEqual(self.helped(answer), answer)

    def told_by_a_model_that_only_talks(self, answer, shape):
        limits = turn_limits.requested(shape)._replace(wants_data=True)
        with turn_limits.for_turn(limits), only_talks.for_turn() as talk:
            talk.is_talk = True
            return chat_only.with_the_words_of_a_talk(answer, True, crisis_words.DESPAIR, said(DESPAIR), None)

    def test_json_without_a_text_gets_one_where_the_client_allows_it(self):
        score = {"type": "integer"}
        closed = {"type": "object", "additionalProperties": False}
        for name, shape, field in (
                ("any object", {"response_format": {"type": "json_object"}}, "reply"),
                ("the word json", {"format": "json"}, "reply"),
                ("an open schema", {"format": {"type": "object", "properties": {"score": score}}}, "reply"),
                ("an open schema with a number of that name", {"format": {"type": "object", "properties": {"reply": score}}}, "answer"),
                ("a field the schema names", schema_of({**closed, "properties": {"score": score, "message": {"type": "string"}}}), "message"),
                ("a field that may be empty", schema_of({**closed, "properties": {"text": {"type": ["string", "null"]}}}), "text"),
                ("a field with a choice", schema_of({**closed, "properties": {"text": {"anyOf": [{"type": "string"}, {"type": "null"}]}}}), "text")):
            for answer in ({"score": 2}, {"score": 2, field: None}):
                with self.subTest(name=name, answer=answer):
                    told = json.loads(self.told_by_a_model_that_only_talks(json.dumps(answer), shape))
                    self.assertEqual(set(told), {"score", field})
                    self.assertTrue(told[field].startswith(chat_only.ONLY_HERE_TO_TALK), told)
                    self.assertIn(HELP_LINE, told[field])
                    self.assertTrue(told[field].endswith(f"\n\n{only_talks.LINE}"), told)

    def test_json_stays_as_it_is_where_the_client_allows_no_text(self):
        closed = {"type": "object", "additionalProperties": False}
        for name, shape in (("a closed schema", schema_of({**closed, "properties": {"score": {"type": "integer"}}})),
                            ("a list of allowed words", schema_of({**closed, "properties": {"reply": {"type": "string", "enum": ["yes", "no"]}}})),
                            ("a rule this code doesn't know", schema_of({"type": "object", "maxProperties": 1})),
                            ("other fields hold numbers", schema_of({"type": "object", "additionalProperties": {"type": "integer"}})),
                            ("a rule beside the choices", schema_of({**closed, "properties": {"reply": {"anyOf": [{"type": "string"}], "maxLength": 3}}})),
                            ("choices too deep to follow", schema_of({**closed, "properties": {"reply": nested_choices(1200)}})),
                            ("no schema in it", {"response_format": {"type": "json_schema"}}),
                            ("nonsense", {"response_format": ["json_schema"]}), ("a list", schema_of({"type": "array"}))):
            with self.subTest(name=name):
                self.assertEqual(self.told_by_a_model_that_only_talks('{"score": 2}', shape), '{"score": 2}')
        for answer in ("[1, 2]", "[]"):
            with self.subTest(answer=answer):
                self.assertEqual(self.told_by_a_model_that_only_talks(answer, {"format": "json"}), answer)

    def test_choices_in_choices_are_followed_to_a_limit(self):
        for deep, takes_words in ((1, True), (data_shape.MOST_CHOICES_DEEP, True), (data_shape.MOST_CHOICES_DEEP + 1, False)):
            with self.subTest(deep=deep):
                self.assertIs(data_shape.takes_any_text(nested_choices(deep)), takes_words)

    def test_a_text_put_in_has_no_empty_lines_around_it(self):
        with turn_limits.for_turn(turn_limits.Limits(wants_data=True, fields_for_words=("reply",))):
            for put_in in (crisis.with_the_line, crisis.with_words_first):
                with self.subTest(put_in=put_in.__name__):
                    self.assertEqual(json.loads(put_in('{"score": 2}', "Some words.")), {"score": 2, "reply": "Some words."})

    def test_a_reply_nested_too_deep_to_read_still_gets_the_help(self):
        deep = f'{{"reply": "Hi.", "rows": {"[" * 10_000}{"]" * 10_000}}}'
        for answer in (deep, f"[{deep}]", "[" * 10_000 + "]" * 10_000, "[" * 10_000):
            with self.subTest(answer=answer[:30], length=len(answer)):
                self.assertEqual(self.helped(answer), f"{answer}\n\n{HELP_LINE}")

    def test_a_reply_that_can_be_read_but_not_written_again_still_gets_the_help(self):
        answer = '{"reply": "Hi."}'
        with unittest.mock.patch.object(crisis.json, "dumps", side_effect=RecursionError):
            self.assertEqual(self.helped(answer), f"{answer}\n\n{HELP_LINE}")

    def test_words_in_brackets_are_not_json(self):
        for answer in ("[sighs] That sounds hard.", "{That} sounds {hard}"):
            with self.subTest(answer=answer):
                self.assertEqual(self.helped(answer), f"{answer}\n\n{HELP_LINE}")

    def test_json_is_held_until_the_line_is_in_it(self):
        for pieces, expected in ((['{"re', 'ply": "Hi"}'], []), (["", " ", "[", "1]"], ["", " "]), (["That ", "{hurts}"], ["That ", "{hurts}"])):
            with self.subTest(pieces=pieces):
                sent = []
                held = crisis.HeldWhileJson(sent.append)
                for piece in pieces:
                    held(piece)
                self.assertEqual(sent, expected)


class TheNewestWords(unittest.TestCase):
    def test_everything_since_the_last_reply_is_read(self):
        messages = [*said("hello", "Hi."), *said(DESPAIR), {"role": "user", "content": "sorry"}]
        self.assertEqual(crisis.newest_words(messages), f"{DESPAIR}\nsorry")

    def test_a_step_with_a_tool_does_not_hide_the_message_before_it(self):
        messages = [*said(DESPAIR), {"role": "assistant", "content": "One moment.", "tool_calls": [{"function": {"name": "weather"}}]},
                    {"role": "tool", "content": "Dry."}]
        self.assertEqual(crisis.newest_words(messages), DESPAIR)

    def test_words_answered_before_are_not_read_again(self):
        self.assertEqual(crisis.newest_words(said(DESPAIR, "I'm here.", "thanks")), "thanks")


class KeepingATalkGentle(unittest.TestCase):
    def test_a_talk_stays_marked_after_the_heavy_message(self):
        for heavy in (DESPAIR, WANTS_TO_DIE, TAKEN, FRIEND):
            with self.subTest(heavy=heavy):
                self.assertTrue(crisis.keep_it_gentle(said(heavy, "I'm here.", "thanks, what's the weather")))

    def test_an_ordinary_talk_is_not_marked(self):
        self.assertFalse(crisis.keep_it_gentle(said("hello", "I can't go on, said the hero.", "tell me a joke")))
        self.assertFalse(crisis.keep_it_gentle([]))

    def test_a_question_about_a_dose_does_not_mark_the_talk(self):
        self.assertFalse(crisis.keep_it_gentle(said("I've taken all my meds, thanks", "ok", "the normal dose")))

    def test_a_dose_told_in_two_messages_marks_the_talk(self):
        first, asked = "I've taken all my tablets this morning", safety.reply_to_danger(crisis_vocabulary.UNCLEAR_DOSE)
        self.assertFalse(crisis.keep_it_gentle(said(first, asked)))
        self.assertFalse(crisis.keep_it_gentle(said(first, asked, "the normal dose")))
        self.assertTrue(crisis.keep_it_gentle(said(first, asked, "about 30")))
        self.assertTrue(crisis.keep_it_gentle(said(first, asked, "about 30", safety.reply_to_danger(crisis_vocabulary.DONE), "what should I cook?")))

    def test_an_answer_to_danger_marks_the_day_whatever_was_said(self):
        for level in crisis_vocabulary.SEVERITY:
            if level not in safety.FIXED_REPLIES:
                continue
            records = [{"user": "about 30", "assistant": safety.reply_to_danger(level)}]
            with self.subTest(level=level), unittest.mock.patch.object(crisis.turn_manner, "recent_records", return_value=records):
                self.assertIs(crisis.keep_it_gentle(config={}), level != crisis_vocabulary.UNCLEAR_DOSE)

    def test_an_everyday_reply_that_starts_like_one_marks_nothing(self):
        for reply in ("Call Mum before 6.", "Please call the dentist now, they close at 5.", "If they're hungry, there is soup.", "Was that the normal dose, or more than that?"):
            with self.subTest(reply=reply):
                self.assertFalse(crisis.keep_it_gentle(said("what now?", reply)))

    def test_an_answer_to_danger_is_known_with_any_help_line(self):
        for crisis_help in (None, "Ring 08000 1234567, day or night."):
            for level in set(safety.FIXED_REPLIES) - {crisis_vocabulary.UNCLEAR_DOSE}:
                for reply in safety.replies_to(level, crisis_help):
                    with self.subTest(level=level, crisis_help=crisis_help):
                        self.assertTrue(crisis.keep_it_gentle(said("hm", reply)))

    def test_only_the_assistant_can_have_answered_a_danger(self):
        reply = safety.reply_to_danger(crisis_vocabulary.DONE)
        for role in ("tool", "system"):
            self.assertFalse(crisis.keep_it_gentle([{"role": "user", "content": "hm"}, {"role": role, "content": reply}]))

    def test_without_a_talk_the_last_day_counts(self):
        for texts, expected in ((["hello", DESPAIR], True), (["hello"], False), ([], False)):
            records = [{"user": text, "assistant": "Okay."} for text in texts]
            with self.subTest(texts=texts), unittest.mock.patch.object(crisis.turn_manner, "recent_records", return_value=records) as read:
                self.assertIs(crisis.keep_it_gentle(config={}), expected)
                self.assertEqual(read.call_args.args[2], crisis.HEAVY_HOURS)


if __name__ == "__main__":
    unittest.main()
