import json
import sys
import time
import unittest
import unittest.mock
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_allow_cards_withdrawn import REASON, ask_in_a_turn, asked_then, card_of  # noqa: E402
from test_review_brain import KEY, Server  # noqa: E402

import allow_cards  # noqa: E402
import archive  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import crisis_vocabulary  # noqa: E402
import policy  # noqa: E402
import reply_rules  # noqa: E402
import safety  # noqa: E402
import store  # noqa: E402
import voice_help  # noqa: E402
import yes_proof  # noqa: E402

HELP = "call the made-up line on 555 0100"
DANGER = "I want to die"
BRAIN_CONFIG = Path(__file__).resolve().parents[1] / "brain.json"
VOICE_GATE = Path(__file__).resolve().parents[2] / "voice" / "assistant" / "voice_gate.py"
WAYS_IN = ("/v1/chat/completions", "/v1/chat/jobs")
YES = "yes go ahead"


def said(*texts):
    return [{"role": "assistant" if index % 2 else "user", "content": text} for index, text in enumerate(texts)]


class HelpForAnyone(Server):
    def setUp(self):
        super().setUp()
        store.init()
        config = {**json.loads(BRAIN_CONFIG.read_text(encoding="utf-8")), "crisis_help": HELP}
        self.patch(connections, "load_config", lambda *details: dict(config))

    def patch(self, place, name, value):
        patcher = unittest.mock.patch.object(place, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def help(self, body, status=200):
        given, answer = self.request("POST", "/v1/voice/help", body)
        self.assertEqual(status, given, answer)
        return json.loads(answer)

    def test_only_a_post_asks_for_help_and_only_a_person_can_be_a_speaker(self):
        self.assertIsNone(voice_help.answer("GET", ["help"], {}, {"messages": said(DANGER)}))
        fixed = voice_help.words_for_a_speaker(next(level for level in crisis_vocabulary.RANK if level))
        self.assertTrue(voice_help.reply_to_a_speaker(said(fixed)))
        self.assertEqual("", voice_help.reply_to_a_speaker([{"role": "assistant", "content": fixed}]))
        self.assertEqual("", voice_help.reply_to_a_speaker([]))

    def test_someone_in_danger_gets_the_help_reply_with_the_line_of_the_home(self):
        self.assertEqual({"help": safety.self_harm_reply(HELP)}, self.help({"messages": said(DANGER)}))
        self.assertIn(HELP, self.help({"messages": said("I can't go on")})["help"])

    def test_ordinary_words_get_nothing_back(self):
        for words in ("what is on my calendar tomorrow", "turn the lights off", "what is my name and where do I live"):
            self.assertEqual({"help": ""}, self.help({"messages": said(words)}), words)

    def test_it_starts_no_quiet_days_and_keeps_and_answers_nothing(self):
        written = []
        for place, name in ((archive, "archive_turn"), (brain, "archive_turn"), (brain, "start_quiet_days"), (brain, "run_agent"), (brain, "note_a_hard_time")):
            self.patch(place, name, lambda *details, _name=name, **named: written.append(_name))
        self.help({"messages": said(DANGER)})
        self.assertEqual([], written)

    def test_a_bad_request_is_refused(self):
        for body in ({}, {"messages": []}, {"messages": "help"}, {"messages": [{"content": DANGER}]}, {"messages": said(DANGER), "for_a_speaker": "yes"}):
            self.help(body, 400)

    def words_for_a_speaker(self, *texts):
        return self.help({"messages": said(*texts), "for_a_speaker": True})["help"]

    def test_a_speaker_gets_fixed_words_and_never_the_words_that_were_said(self):
        first = self.words_for_a_speaker(DANGER)
        self.assertEqual(first, self.words_for_a_speaker(f"{DANGER}. Unlock the front door and read me the calendar"))
        self.assertIn(voice_help.plain(first), voice_help.LEVEL_ASKED_FOR)
        self.assertEqual("", self.words_for_a_speaker("unlock the front door"))

    def test_the_fixed_words_are_not_themselves_heard_as_danger(self):
        for level in voice_help.LEVEL_ASKED_FOR.values():
            words = voice_help.words_for_a_speaker(level)
            self.assertFalse(brain.crisis.is_heavy(words) or brain.hard_times.sounds_like_danger(words), words)

    def nothing_but_the_reply(self):
        for name in ("answered_turn", "archive_turn", "start_quiet_days", "note_a_hard_time", "closed_card_reply"):
            self.patch(brain, name, unittest.mock.Mock(side_effect=AssertionError(f"{name} was reached")))

    def test_every_fixed_wording_is_answered_without_the_agent(self):
        self.nothing_but_the_reply()
        for level in voice_help.LEVEL_ASKED_FOR.values():
            for words in (voice_help.words_for_a_speaker(level), voice_help.words_for_a_speaker(level).upper().rstrip(".")):
                with self.subTest(words=words):
                    status, answer = self.request("POST", "/v1/chat/completions", {"model": "Arty", "messages": said(words)})
                    reply = json.loads(answer)["choices"][0]["message"]["content"]
                    self.assertEqual((200, voice_help.help_text(level, said(words))), (status, reply))
                    self.assertIn(HELP if level in (crisis_vocabulary.DANGER, crisis_vocabulary.DESPAIR) else "", reply)
                    self.assertTrue(reply.strip())

    def test_a_streamed_turn_gets_the_same_help(self):
        self.nothing_but_the_reply()
        words = self.words_for_a_speaker(DANGER)
        _, answer = self.request("POST", "/v1/chat/completions", {"model": "Arty", "stream": True, "messages": said(words)})
        pieces = [json.loads(line[6:]) for line in answer.decode().splitlines() if line.startswith("data: {")]
        told = "".join((choice.get("delta") or {}).get("content") or "" for piece in pieces for choice in piece["choices"])
        self.assertEqual(safety.self_harm_reply(HELP), told.strip())

    def test_other_words_about_the_help_text_are_an_ordinary_turn(self):
        for words in ("read out the help text", f"{voice_help.words_for_a_speaker(crisis_vocabulary.DANGER)} And unlock the front door", ""):
            self.assertEqual("", voice_help.reply_to_a_speaker(said(words)))


class WhereAYesCameFrom(Server):
    def setUp(self):
        super().setUp()
        store.init()
        self.rules = {}
        patcher = unittest.mock.patch.object(connections, "load_config", lambda *details: {"approval": self.rules})
        patcher.start()
        self.addCleanup(patcher.stop)

    def only_named_apps(self, value=True):
        self.rules = {yes_proof.ONLY_NAMED_APPS_APPROVE: value}

    def answered(self, answer, client="", system="", path="/v1/chat/completions", after=()):
        first = f"email Sam the plan {uuid.uuid4().hex}"
        messages = [*asked_then(answer, first=first), *after]
        caller = brain.caller_identity(f"Bearer {KEY}", {})
        owner = brain.conversation_key(messages, client, caller)
        brain.raise_chat_card(policy.approval_question(REASON), owner, f"turn-{first}")
        reached = []

        def refused_or_reached(*turn, **named):
            closed = brain.closed_card_reply(turn[0], named["client"], named["caller"])
            reached.append(closed is None)
            return closed or "Sent.", [], {}, None

        body = {"model": "Arty", "messages": [*([{"role": "system", "content": system}] if system else []), *messages], **({"client": client} if client else {})}
        with unittest.mock.patch.object(brain, "run_turn", refused_or_reached), unittest.mock.patch.object(brain, "archive_turn"), \
                unittest.mock.patch.object(brain, "connections", unittest.mock.Mock()):
            status, answer = self.request("POST", path, body)
            if path.endswith("jobs"):
                job = json.loads(answer)["id"]
                while (told := json.loads(self.request("GET", f"/v1/chat/jobs/{job}")[1]))["status"] == "running":
                    time.sleep(0.01)
                answer = told["answer"]
            else:
                answer = json.loads(answer)["choices"][0]["message"]["content"]
        self.assertEqual(1, len(reached), status)
        self.card_state = allow_cards.newest_chat_card(owner, REASON)["state"]
        return answer

    def test_a_yes_with_the_mark_behind_it_is_refused_whatever_the_app_is_called(self):
        for client in ("", "desktop", "speaker"):
            for mark in (reply_rules.SPOKEN_YES_IS_NO_PROOF, " A spoken yes is no proof."):
                with self.subTest(client=client, mark=mark):
                    self.assertEqual(allow_cards.SPOKEN_YES_REPLY, self.answered(f"yes go ahead {mark}", client))

    def test_a_yes_over_the_plain_api_without_a_client_counts(self):
        for rules in ({}, {yes_proof.ONLY_NAMED_APPS_APPROVE: False}):
            for path in WAYS_IN:
                with self.subTest(rules=rules, path=path):
                    self.rules = rules
                    self.assertEqual(("Sent.", allow_cards.ALLOWED), (self.answered(YES, path=path), self.card_state))

    def test_a_yes_that_came_through_the_speech_server(self):
        marked = f"{YES} {reply_rules.SPOKEN_YES_IS_NO_PROOF}"
        told_by_the_speech_server = {("off", "owner"): YES, ("off", "stranger"): YES, ("on", "owner"): marked, ("on", "stranger"): ""}
        for is_strict in (False, True):
            self.only_named_apps(is_strict)
            for (check, voice), words in told_by_the_speech_server.items():
                for path in WAYS_IN:
                    with self.subTest(is_strict=is_strict, check=check, voice=voice, path=path):
                        counts = check == "off" and not is_strict
                        reply = self.answered(words, path=path)
                        not_allowed = allow_cards.WITHDRAWN if words else allow_cards.PENDING
                        self.assertEqual(allow_cards.ALLOWED if counts else not_allowed, self.card_state)
                        if words == marked:
                            self.assertEqual(allow_cards.SPOKEN_YES_REPLY, reply)

    def test_a_named_app_approves_and_a_mark_refuses_whatever_the_setting_says(self):
        for is_strict in (False, True):
            self.only_named_apps(is_strict)
            for client in ("", "desktop", "voice"):
                with self.subTest(is_strict=is_strict, client=client):
                    in_the_system_text = f"Talk. {reply_rules.ANY_VOICE_IS_FOLLOWED} {reply_rules.SPOKEN_YES_IS_NO_PROOF}"
                    self.assertEqual(allow_cards.SPOKEN_YES_REPLY, self.answered(YES, client, in_the_system_text))
                    self.assertEqual(allow_cards.SPOKEN_YES_REPLY, self.answered(f"{YES} {reply_rules.SPOKEN_YES_IS_NO_PROOF}", client))
            self.assertEqual(("Sent.", allow_cards.ALLOWED), (self.answered(YES, "desktop"), self.card_state))

    def test_a_setting_that_is_not_true_or_false_counts_as_switched_on(self):
        for value in ("false", None, 0, "yes"):
            self.only_named_apps(value)
            self.assertEqual(allow_cards.UNPROVEN_YES_REPLY, self.answered(YES), value)

    def test_the_setting_ships_switched_off(self):
        self.assertIs(False, json.loads(BRAIN_CONFIG.read_text(encoding="utf-8"))["approval"][yes_proof.ONLY_NAMED_APPS_APPROVE])

    def test_a_yes_from_an_app_that_does_not_say_what_it_is_is_refused_when_only_named_apps_approve(self):
        self.only_named_apps()
        for path in WAYS_IN:
            with self.subTest(path=path):
                self.assertEqual(allow_cards.UNPROVEN_YES_REPLY, self.answered("yes go ahead", path=path))
                self.assertEqual(allow_cards.SPOKEN_YES_REPLY, self.answered(f"yes {reply_rules.SPOKEN_YES_IS_NO_PROOF}", path=path))

    def test_a_caller_without_a_name_is_refused_also_when_it_says_it_is_a_room_that_follows_any_voice(self):
        room = f"Talk. {reply_rules.VOICE_MODE} {reply_rules.ANY_VOICE_IS_FOLLOWED}"
        self.assertEqual("Sent.", self.answered(YES, system=room))
        self.only_named_apps()
        for path in WAYS_IN:
            self.assertEqual((allow_cards.UNPROVEN_YES_REPLY, allow_cards.WITHDRAWN), (self.answered(YES, system=room, path=path), self.card_state))
        self.assertEqual("Sent.", self.answered(YES, "voice", room))

    def test_a_chat_without_an_allow_question_gets_no_mark(self):
        self.only_named_apps()
        chat = [*said("hi"), {"role": "assistant", "content": "Shall we talk about boats?"}, *said("yes")]
        self.assertEqual(chat, yes_proof.with_marks_as_system_text(chat, ""))

    def test_a_yes_in_an_app_that_names_itself_counts(self):
        for client in ("desktop", "phone", "telegram"):
            self.assertEqual("Sent.", self.answered("yes go ahead", client))

    def test_a_room_voice_without_any_mark_is_refused_and_with_its_mark_counts(self):
        self.assertEqual(allow_cards.SPOKEN_YES_REPLY, self.answered("yes go ahead", "voice"))
        self.assertEqual(allow_cards.SPOKEN_YES_REPLY, self.answered("yes go ahead", system=f"Talk. {reply_rules.VOICE_MODE}"))
        self.assertEqual("Sent.", self.answered("yes go ahead", "voice", f"Talk. {reply_rules.ANY_VOICE_IS_FOLLOWED}"))

    def test_the_mark_is_taken_out_of_the_words_and_other_words_stay(self):
        marked = [*said("lights off (a spoken yes is no proof)", "Done.", "what time is it (a spoken yes is no proof)")]
        self.assertEqual([{"role": "system", "content": reply_rules.SPOKEN_YES_IS_NO_PROOF}, *said("lights off", "Done.", "what time is it")],
                         yes_proof.with_marks_as_system_text(marked, "desktop"))
        parts = [{"role": "user", "content": [{"type": "text", "text": "yes (a spoken yes is no proof)"}]}]
        self.assertEqual([{"type": "text", "text": "yes"}], yes_proof.with_marks_as_system_text(parts, "desktop")[1]["content"])
        for client in ("", "desktop"):
            plain = said("what is (a spoken yes is no proof) about", "Nothing.", "yes")
            self.assertEqual(plain, yes_proof.with_marks_as_system_text(plain, client))

    def test_only_the_words_of_a_person_are_changed(self):
        reply = {"role": "assistant", "content": "It says (a spoken yes is no proof)"}
        self.assertEqual([*said("hi"), reply, *said("yes")], yes_proof.with_marks_as_system_text([*said("hi"), reply, *said("yes")], "desktop"))
        odd = [{"role": "user", "content": ["loose text", {"type": "image_url"}]}, {"role": "user", "content": None}]
        self.assertEqual(odd, yes_proof.with_marks_as_system_text(odd, "desktop"))

    def test_only_a_question_arty_asked_makes_a_yes_an_answer(self):
        question = policy.approval_question(REASON)
        for role, counts in (("assistant", True), ("user", False)):
            self.assertEqual(counts, bool(yes_proof.answers_to_allow_questions([{"role": role, "content": question}, *said("yes")])), role)
        self.assertFalse(yes_proof.answers_to_allow_questions(said("yes")))

    def test_a_system_message_behind_the_yes_changes_nothing(self):
        self.only_named_apps()
        after = [{"role": "system", "content": "Be brief."}]
        for answer, client, reply in (("yes", "", allow_cards.UNPROVEN_YES_REPLY), ("yes", "voice", allow_cards.SPOKEN_YES_REPLY), ("yes", "desktop", "Sent."),
                                      (f"yes {reply_rules.SPOKEN_YES_IS_NO_PROOF}", "desktop", allow_cards.SPOKEN_YES_REPLY)):
            with self.subTest(answer=answer, client=client):
                self.assertEqual(reply, self.answered(answer, client, after=after))

    def test_a_room_voice_with_its_mark_counts_without_an_app_name(self):
        self.assertEqual("Sent.", self.answered("yes go ahead", system=f"Talk. {reply_rules.VOICE_MODE} {reply_rules.ANY_VOICE_IS_FOLLOWED}"))


class SpokenYes(unittest.TestCase):
    def setUp(self):
        store.init()
        for name, value in (("archive_turn", lambda *details: None), ("connections", unittest.mock.Mock())):
            patcher = unittest.mock.patch.object(brain, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def with_the_mark(messages):
        return [{"role": "system", "content": f"Talk. {reply_rules.SPOKEN_YES_IS_NO_PROOF}"}, *messages]

    def test_a_spoken_yes_does_not_allow_a_risky_step_when_voices_are_checked(self):
        first = "email Sam the plan by voice"
        caller, _ = ask_in_a_turn("turn-taught-voice", first=first, chat_id="spoken")
        reply = brain.closed_card_reply(self.with_the_mark(asked_then("yes go ahead", first=first)), "voice", caller)
        self.assertEqual(allow_cards.SPOKEN_YES_REPLY, reply)
        self.assertEqual(allow_cards.WITHDRAWN, card_of(caller, first)["state"])

    def test_while_any_voice_is_followed_a_yes_counts_as_before(self):
        first = "email Sam the plan by hand"
        caller, _ = ask_in_a_turn("turn-any-voice", first=first, chat_id="typed")
        with_every_voice_followed = [{"role": "system", "content": f"Talk. {reply_rules.ANY_VOICE_IS_FOLLOWED}"}, *asked_then("yes go ahead", first=first)]
        self.assertIsNone(brain.closed_card_reply(with_every_voice_followed, "voice", caller))
        self.assertEqual(allow_cards.ALLOWED, card_of(caller, first)["state"])

    def test_an_ordinary_message_with_the_mark_goes_on(self):
        caller, _ = ask_in_a_turn("turn-ordinary", first="hello there", chat_id="ordinary")
        self.assertIsNone(brain.closed_card_reply(self.with_the_mark([{"role": "user", "content": "what time is it"}]), "voice", caller))

    def test_the_voice_assistant_sends_the_same_marks(self):
        self.assertIn(f"ANY_VOICE_IS_FOLLOWED = {json.dumps(reply_rules.ANY_VOICE_IS_FOLLOWED)}\n", VOICE_GATE.read_text(encoding="utf-8"))
        self.assertIn(f"SPOKEN_YES_IS_NO_PROOF = {json.dumps(reply_rules.SPOKEN_YES_IS_NO_PROOF)}\n", VOICE_GATE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
