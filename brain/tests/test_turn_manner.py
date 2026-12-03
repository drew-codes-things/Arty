import json
import os
import sys
import tempfile
import unittest
import unittest.mock
from datetime import datetime, timedelta
from pathlib import Path

BRAIN_FOLDER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BRAIN_FOLDER))
for key in ("BRAIN_API_KEY", "MCPO_API_KEY"):
    os.environ.setdefault(key, "test")
_scratch = tempfile.mkdtemp(prefix="arty-turn-manner-")
for key, name in (("BRAIN_DB", "arty.db"), ("BRAIN_FILES", "files"), ("STYLE_FILE", "style.json"),
                  ("EXPIRY_STATE", "expiry.json"), ("CALENDAR_REMINDED", "calendar-reminded.json"),
                  ("EMAIL_WATCH_STATE", "email-watch.json"), ("DESKTOP_LOOK_STATE", "desktop-look.json")):
    os.environ.setdefault(key, os.path.join(_scratch, name))

import agent_loop  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import hidden_notes  # noqa: E402
import turn_manner  # noqa: E402

SAFETY_RULES = (BRAIN_FOLDER / "safety-prompt.md").read_text(encoding="utf-8")
SHIPPED_PROMPT = (BRAIN_FOLDER / "system-prompt.md").read_text(encoding="utf-8").strip() + "\n\n" + SAFETY_RULES
TIRED_OR_STRESSED = ("I'm so tired", "im tired lol", "I\u2019m really stressed about my exam", "I feel completely drained",
                     "knackered", "It's been a long day", "I've had such a rough week", "ive been so stressed")
NOT_ME_OR_NOT_TIRED = ("I am not tired", "my sister is stressed", "she's so tired", "I'm tired of this song",
                       "Are you tired?", "what's the weather tomorrow?")
NOW = datetime(2026, 12, 2, 18, 0)
ANSWER = "Here you go."


def said(text):
    return {"message": {"role": "assistant", "content": text}, "done": True, "eval_count": 9}


class FakeHub:
    tools = []
    routes = {}

    def refresh(self):
        pass

    def call(self, name, arguments):
        return "results"


class FakeEngine:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.bodies = []

    def __call__(self, url, body=None, **kwargs):
        self.bodies.append(json.loads(json.dumps(body)))
        return next(self.replies)


def archive_folder(*records):
    folder = Path(tempfile.mkdtemp(prefix="arty-manner-archive-"))
    lines = [json.dumps({"time": when.isoformat(timespec="seconds"), "user": user, "assistant": "ok", "tools": []})
             for when, user in records]
    (folder / f"{NOW:%Y-%m}.jsonl").write_text("\n".join(lines) + "\n" if lines else "")
    return str(folder)


def run_turn(request, run=None, conversations_dir=None, earlier=(), extra_config=None):
    engine = FakeEngine([said(ANSWER)] * 3)
    state = {"messages": [*earlier, {"role": "user", "content": request}], "context": {}}
    config = {"model": "m", "persona": "", "system_prompt": SHIPPED_PROMPT,
              "conversations_dir": conversations_dir or archive_folder(), **(extra_config or {})}
    with unittest.mock.patch.object(connections, "hub", FakeHub()), \
            unittest.mock.patch.object(connections, "http_json", side_effect=engine), \
            unittest.mock.patch.object(brain.models, "budget_for", return_value=0), \
            unittest.mock.patch.object(brain.models, "find", return_value=None), \
            unittest.mock.patch.object(agent_loop, "NATIVE_TOOLS", {}), \
            unittest.mock.patch.object(agent_loop, "current_context", return_value=""):
        brain.run_agent(config, state, run=run or brain.AgentRun())
    return engine.bodies


def first_request(body):
    return next(message["content"] for message in body["messages"] if message["role"] == "user")


class SayingImTiredOrStressedMakesAnswersGentler(unittest.TestCase):
    def test_tired_or_stressed_is_recognised(self):
        for text in TIRED_OR_STRESSED:
            with self.subTest(text=text):
                self.assertTrue(turn_manner.says_tired_or_stressed(text))

    def test_other_people_negations_and_questions_are_not(self):
        for text in NOT_ME_OR_NOT_TIRED:
            with self.subTest(text=text):
                self.assertFalse(turn_manner.says_tired_or_stressed(text))

    def test_the_message_itself_brings_the_note(self):
        config = {"conversations_dir": archive_folder()}
        self.assertEqual(turn_manner.mood_note(config, ["I'm knackered, what's for tea?"], NOW), turn_manner.MOOD_NOTE)
        self.assertEqual(turn_manner.mood_note(config, ["what's for tea?"], NOW), "")

    def test_it_lasts_a_while_after_saying_it_in_any_app(self):
        config = {"conversations_dir": archive_folder((NOW - timedelta(hours=1), "I'm so stressed about tomorrow"))}
        self.assertEqual(turn_manner.mood_note(config, ["what's for tea?"], NOW), turn_manner.MOOD_NOTE)

    def test_it_wears_off(self):
        said_at = NOW - timedelta(hours=turn_manner.MOOD_HOURS, minutes=5)
        config = {"conversations_dir": archive_folder((said_at, "I'm so stressed about tomorrow"))}
        self.assertEqual(turn_manner.mood_note(config, ["what's for tea?"], NOW), "")

    def test_no_archive_folder_is_no_note(self):
        self.assertEqual(turn_manner.mood_note({}, ["what's for tea?"], NOW), "")

    def test_the_chat_turn_carries_the_note(self):
        bodies = run_turn("I'm knackered, what's an easy tea?")
        self.assertIn(turn_manner.MOOD_NOTE, first_request(bodies[0]))

    def test_an_ordinary_turn_does_not(self):
        bodies = run_turn("what's an easy tea?")
        self.assertNotIn(turn_manner.MOOD_NOTE, first_request(bodies[0]))

    def test_a_background_task_does_not(self):
        bodies = run_turn("I'm knackered, what's an easy tea?", run=brain.AgentRun(background=True))
        self.assertNotIn(turn_manner.MOOD_NOTE, first_request(bodies[0]))

    def test_quoted_past_and_asked_mood_words_do_not_count(self):
        for text in ("translate 'I am tired' into French", "write a story that starts: I was exhausted after the march",
                     'my boss said "I\'m stressed" in the meeting', "I was tired yesterday but fine now",
                     "do you think I'm tired?"):
            with self.subTest(text=text):
                self.assertFalse(turn_manner.says_tired_or_stressed(text))

    def test_saying_it_has_lifted_ends_it(self):
        config = {"conversations_dir": archive_folder((NOW - timedelta(hours=1), "I'm so stressed about tomorrow"))}
        for text in ("I'm no longer stressed", "I'm fine now", "feeling much better now", "not tired any more"):
            with self.subTest(text=text):
                self.assertEqual(turn_manner.mood_note(config, [text], NOW), "")

    def test_when_a_message_says_both_the_later_one_wins(self):
        config = {"conversations_dir": archive_folder()}
        for text in ("I'm okay I guess, just really tired", "I'm fine. Actually no, I'm exhausted",
                     "I'm good at maths but I'm stressed about physics", "I'm so tired this morning",
                     "ugh I'm shattered and my boss told me to redo it"):
            with self.subTest(text=text):
                self.assertEqual(turn_manner.mood_note(config, [text], NOW), turn_manner.MOOD_NOTE)
        self.assertEqual(turn_manner.mood_note(config, ["I was exhausted earlier, I'm fine now"], NOW), "")

    def test_reported_speech_about_me_counts(self):
        self.assertTrue(turn_manner.says_tired_or_stressed("my boss told me I'm stressed"))

    def test_turning_down_an_offer_does_not_end_it(self):
        config = {"conversations_dir": archive_folder((NOW - timedelta(hours=1), "I'm so stressed about tomorrow"))}
        for text in ("no I'm good", "no thanks, I'm fine", "nah I'm ok"):
            with self.subTest(text=text):
                self.assertEqual(turn_manner.mood_note(config, [text], NOW), turn_manner.MOOD_NOTE)

    def test_an_essay_or_code_turn_keeps_its_full_form(self):
        folder = archive_folder((datetime.now() - timedelta(minutes=30), "I'm so stressed"))
        for request in ("write my history essay on the causes of WW1", "write a python script that renames my photos"):
            with self.subTest(request=request):
                self.assertNotIn(turn_manner.MOOD_NOTE, first_request(run_turn(request, conversations_dir=folder)[0]))
        self.assertIn("Essays, code and plans keep their full form.", turn_manner.MOOD_NOTE)

    def test_a_remote_model_gets_nothing_from_the_archive(self):
        folder = archive_folder((datetime.now() - timedelta(hours=turn_manner.LONG_GAP_HOURS + 2), "I'm so stressed"))
        request = first_request(run_turn("I'm knackered, what's for tea?", conversations_dir=folder,
                                         extra_config={"own_memories": ""})[0])
        self.assertNotIn(turn_manner.MOOD_NOTE, request)
        self.assertNotIn(turn_manner.LONG_GAP_NOTE, request)

    def test_the_note_is_private_set_up(self):
        self.assertIn(turn_manner.MOOD_NOTE, hidden_notes.NOTE_TEMPLATES)


class AfterALongGapTheChatStartsFresh(unittest.TestCase):
    def test_a_long_gap_brings_the_note(self):
        config = {"conversations_dir": archive_folder((NOW - timedelta(hours=turn_manner.LONG_GAP_HOURS, minutes=1),
                                                       "what's the best pizza topping"))}
        self.assertEqual(turn_manner.long_gap_note(config, NOW), turn_manner.LONG_GAP_NOTE)

    def test_a_short_gap_does_not(self):
        config = {"conversations_dir": archive_folder((NOW - timedelta(hours=1), "what's the best pizza topping"))}
        self.assertEqual(turn_manner.long_gap_note(config, NOW), "")

    def test_background_jobs_do_not_count_as_talking(self):
        config = {"conversations_dir": archive_folder(
            (NOW - timedelta(hours=9), "what's the best pizza topping"),
            (NOW - timedelta(minutes=10), "[background task #3] check the server"))}
        self.assertEqual(turn_manner.long_gap_note(config, NOW), turn_manner.LONG_GAP_NOTE)

    def test_nothing_said_before_is_no_note(self):
        self.assertEqual(turn_manner.long_gap_note({"conversations_dir": archive_folder()}, NOW), "")
        self.assertEqual(turn_manner.long_gap_note({}, NOW), "")

    def test_the_chat_turn_after_a_long_gap_carries_the_note(self):
        folder = archive_folder((datetime.now() - timedelta(hours=turn_manner.LONG_GAP_HOURS + 2), "pizza toppings?"))
        bodies = run_turn("morning, what's the weather?", conversations_dir=folder)
        self.assertIn(turn_manner.LONG_GAP_NOTE, first_request(bodies[0]))

    def test_a_thread_being_continued_gets_no_fresh_start(self):
        folder = archive_folder((datetime.now() - timedelta(hours=turn_manner.LONG_GAP_HOURS + 3), "write me a cover letter"))
        earlier = [{"role": "user", "content": "write me a cover letter"}, {"role": "assistant", "content": "Dear Sir..."}]
        self.assertNotIn(turn_manner.LONG_GAP_NOTE, first_request(run_turn("make it shorter", conversations_dir=folder,
                                                                           earlier=earlier)[-1]))
        for request in ("make it shorter", "can you rewrite that one", "carry on", "the second one please"):
            with self.subTest(request=request):
                bodies = run_turn(request, conversations_dir=folder)
                self.assertNotIn(turn_manner.LONG_GAP_NOTE, first_request(bodies[0]))

    def test_a_chat_turn_soon_after_does_not(self):
        folder = archive_folder((datetime.now() - timedelta(minutes=5), "pizza toppings?"))
        bodies = run_turn("and pineapple?", conversations_dir=folder)
        self.assertNotIn(turn_manner.LONG_GAP_NOTE, first_request(bodies[0]))

    def test_the_note_is_private_set_up(self):
        self.assertIn(turn_manner.LONG_GAP_NOTE, hidden_notes.NOTE_TEMPLATES)


VOICE_SERVER_STYLE = "You are speaking out loud through speakers at home (voice mode). Answer briefly."
PHONE_CALL_STYLE = "The user is on a voice call with you and hears your reply read aloud."


class TypedAnswersTextAndSpokenAnswersTalk(unittest.TestCase):
    def test_typed_phone_chats_get_the_texting_note(self):
        for client in ("phone", "android", "ios"):
            with self.subTest(client=client):
                self.assertEqual(turn_manner.channel_note(client, ""), turn_manner.TYPED_NOTE)

    def test_spoken_channels_get_the_talking_note(self):
        for client, system in (("voice", ""), ("voice", VOICE_SERVER_STYLE), ("android", PHONE_CALL_STYLE),
                               ("", VOICE_SERVER_STYLE)):
            with self.subTest(client=client, system=system[:20]):
                self.assertEqual(turn_manner.channel_note(client, system), turn_manner.SPOKEN_NOTE)

    def test_other_clients_get_no_channel_note(self):
        for client in ("", "desktop", "code"):
            with self.subTest(client=client):
                self.assertEqual(turn_manner.channel_note(client, ""), "")

    def test_the_spoken_note_asks_for_no_lists_or_symbols(self):
        self.assertIn("No lists or symbols", turn_manner.SPOKEN_NOTE)

    def test_a_typed_phone_turn_carries_the_texting_note(self):
        bodies = run_turn("what's an easy tea?", run=brain.AgentRun(client="android"))
        self.assertIn(turn_manner.TYPED_NOTE, first_request(bodies[0]))
        self.assertNotIn(turn_manner.SPOKEN_NOTE, first_request(bodies[0]))

    def test_a_call_on_the_phone_carries_the_talking_note(self):
        bodies = run_turn("what's an easy tea?", run=brain.AgentRun(client="android", client_system=PHONE_CALL_STYLE))
        self.assertIn(turn_manner.SPOKEN_NOTE, first_request(bodies[0]))
        self.assertNotIn(turn_manner.TYPED_NOTE, first_request(bodies[0]))

    def test_the_notes_are_private_set_up(self):
        self.assertIn(turn_manner.TYPED_NOTE, hidden_notes.NOTE_TEMPLATES)
        self.assertIn(turn_manner.SPOKEN_NOTE, hidden_notes.NOTE_TEMPLATES)


if __name__ == "__main__":
    unittest.main()
