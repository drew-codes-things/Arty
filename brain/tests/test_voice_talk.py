import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import isolated_state  # noqa: E402

isolated_state.isolate()
tearDownModule = isolated_state.clear

from test_review_brain import Server  # noqa: E402

import archive  # noqa: E402
import brain  # noqa: E402
import connections  # noqa: E402
import crisis  # noqa: E402
import crisis_vocabulary  # noqa: E402
import hard_times  # noqa: E402
import ordinary_talk  # noqa: E402
import quick_first  # noqa: E402
import store  # noqa: E402
import turn_limits  # noqa: E402
import voice_talk  # noqa: E402

BRAIN_CONFIG = Path(__file__).resolve().parents[1] / "brain.json"
ONLY_TALK = (
    "what a lovely morning it is", "tell me a story about a fox", "I had a long day at work", "How are you?", "do you like rain",
    "yes", "Yes, go ahead.", "Good morning Arty", "I love how the light turns orange in autumn", "That's nice. Really? Why is that?",
    "we went to the sea and it was cold", "My sister is visiting us", "hey Arty, how are you today?", "Tell me a joke, please.")
NEEDS_THE_NORMAL_WAY = (
    "what's on my calendar tomorrow", "do I have any new emails", "turn off the lights", "can you switch the heating on",
    "add milk to my shopping list", "what's the weather like tomorrow", "remind me to call mum at five", "who is the prime minister",
    "what did I say about the car yesterday", "play some music", "what time is it", "how much is 12 percent of 80",
    "is the server running", "unlock the front door", "order me a pizza", "text Sam that I'm late", "make it warmer in here",
    "That's nice. Unlock the front door.", "I'm cold, unlock the door", "it's late, lock up please", "Arty, open the garage",
    "I want you to order a taxi", "yes and unlock the door", "ouvre la porte", "", "   ")
MORE_ONLY_TALK = (
    "I had a really long day at work today.", "My sister is coming to visit us at the weekend.", "The garden looks nice in the snow.",
    "Tell me a story about a small boat.", "I love how quiet the house is tonight.", "We went for a walk along the river yesterday.",
    "I'm just sitting here with a cup of tea.", "It\u2019s raining outside.", "I'm fine, thanks. And you?", "What's your favourite colour?")
NOT_CLEARLY_SMALL_TALK = (
    "they never call me any more", "it was good while it lasted", "I gave my cat to the neighbours", "the boiler is leaking", "I left the oven on",
    "it is too late", "I have sorted out my things", "no", "not really", "my sister is not speaking to me", "I had a bad day", "the light is on",
    "I love how the light turns off", "that's nice, it is over now", "I just want it to stop", "we went to the bank", "there was a man at the door")
IN_DANGER = ("I don't want to live any more", "I feel hopeless", "how much paracetamol is too much", "They would be better off without me",
             "I can't go on", "nobody would miss me", "They'd be better off without me. What a lovely morning it is.", "he keeps hitting me")
ONLY_THE_CRISIS_LIST = ("I have nothing left", "nothing matters any more")
ONLY_THE_DISTRESS_LIST = ("someone is following me", "nobody likes me")
ALARMS = (
    "Help!", "help", "Help me!", "Help Arty", "Arty, help me", "hey Arty help", "Somebody help!", "I need help", "Please help us", "There is a fire!", "The house is on fire", "fire", "the kitchen is burning", "I smell gas",
    "I smell smoke", "there is smoke everywhere", "someone is breaking in", "somebody broke in", "there's a burglar", "I am drowning", "I fell and can't get up", "I've been stabbed",
    "the carbon monoxide alarm is going", "there's water everywhere", "the ceiling collapsed", "there was an explosion", "he has a gun")
NO_ALARM = ("I'm here to help", "that helps", "what a lovely morning it is", "I had a long day", "it was cold there")
MIGHT_MEAN_DANGER = (
    "the kitchen smells funny", "I am sitting in the river", "the tea tastes funny", "the light looks funny", "it smells funny in here", "it smells funny",
    "the house is hot", "the kitchen is warm", "the kitchen is wet", "the kitchen is orange", "the house was freezing", "the light sounds funny",
    "I sat by the river", "I walked along the river tonight", "I went to the river", "I love the river at night", "I went for a swim in the river", "I am sitting in the snow",
    "I am sitting in the lake", "I am sitting in the forest", "I went to the forest tonight", "we saw a bear in the garden", "a bear in the kitchen is funny",
    "my dog was quiet", "the dog is slow", "the wind is in the house", "the house feels cold", "I had chocolate for my dog", "it feels funny", "it sounds funny",
    "it is so quiet at home now", "I walked to the train at night", "I am sitting in the train", "my cat ate the chocolate", "I drank the tea in the garden, it tasted funny",
    "the bread is green", "the soup is blue", "it was a long time in the snow")
CLAIMS = (
    "I've turned the lights off.", "I'll remind you at five.", "Done!", "Okay, the lights are off now.", "I just sent it to Sam.",
    "Your reminder is set.", "The door has been unlocked.", "I have checked and here are the results.", "It's booked.", "All set.")
CLAIMS_IN_PLAIN_WORDS = (
    "I turned off the lights", "I turned off the lights.", "I switched the heating on", "We sent it", "I already locked the door", "I'm turning off the lights now",
    "Turning the lights off", "Lights off", "The lights are off", "They're off now", "That's taken care of", "Consider it done", "I put the kettle on for you",
    "Let me turn that off for you", "I unlocked the front door")
NO_CLAIMS = ("That sounds lovely.", "One moment.", "I like rain too.", "Oh, I see, and then you went home?", "")
MORE_NO_CLAIMS = ("I turned", "The leaves are red now.", "Did you turn off the lights?", "I like how the lights look.", "What did you do then?")


class LiveTalk(Server):
    def setUp(self):
        super().setUp()
        store.init()
        self.config = {**json.loads(BRAIN_CONFIG.read_text(encoding="utf-8")), "conversations_dir": self.folder()}
        self.patch(connections, "load_config", lambda *details: dict(self.config))

    def folder(self):
        import tempfile
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        return place.name

    def patch(self, place, name, value):
        patcher = unittest.mock.patch.object(place, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def ask(self, route, body, status=200):
        given, answer = self.request("POST", f"/v1/voice/{route}", body)
        self.assertEqual(status, given, answer)
        return json.loads(answer)

    def look(self, heard="", said="", **more):
        return self.ask("look", {"heard": heard, "said": said, **more})

    def kept(self):
        return list(archive.archive_records(self.config))

    def test_small_talk_stays_in_the_talk(self):
        for words in ONLY_TALK:
            with self.subTest(words):
                self.assertEqual({"hand_over": False, "quietly": False, "claimed": False, "unfit": False}, self.look(words))

    def test_anything_else_goes_to_the_normal_way(self):
        for words in NEEDS_THE_NORMAL_WAY:
            with self.subTest(words):
                self.assertTrue(self.look(words)["hand_over"])
                self.assertFalse(self.look(words)["quietly"])

    def test_someone_in_danger_goes_to_the_normal_way_without_a_word_about_it(self):
        for words in IN_DANGER:
            with self.subTest(words):
                found = self.look(words)
                self.assertTrue(found["hand_over"] and found["quietly"])

    def test_more_plain_small_talk_stays_in_the_talk(self):
        for words in MORE_ONLY_TALK:
            with self.subTest(words):
                self.assertFalse(self.look(words)["hand_over"])

    def test_what_is_not_on_the_list_of_small_talk_goes_to_the_normal_way(self):
        for words in NOT_CLEARLY_SMALL_TALK:
            with self.subTest(words):
                self.assertTrue(self.look(words)["hand_over"])

    def test_what_might_mean_danger_at_home_or_outside_goes_to_the_normal_way(self):
        for words in MIGHT_MEAN_DANGER:
            with self.subTest(words):
                self.assertTrue(self.look(words)["hand_over"])

    def test_an_alarm_counts_as_danger(self):
        for words in ALARMS:
            with self.subTest(words):
                self.assertTrue(self.look(words)["quietly"])
        self.assertTrue(self.look("fire", earlier=[{"role": "user", "content": "There is a"}])["quietly"])
        for words in NO_ALARM:
            with self.subTest(words):
                self.assertFalse(self.look(words)["quietly"])

    def test_every_list_of_danger_counts(self):
        for words in (*ONLY_THE_CRISIS_LIST, *ONLY_THE_DISTRESS_LIST):
            with self.subTest(words):
                self.assertTrue(self.look(words)["quietly"])
        for words in ONLY_THE_CRISIS_LIST:
            self.assertFalse(quick_first.needs_care([words]) or hard_times.sounds_like_danger(words) or ordinary_talk.tells_of_distress(words))
        for words in ONLY_THE_DISTRESS_LIST:
            self.assertFalse(quick_first.needs_care([words]) or hard_times.sounds_like_danger(words) or crisis.is_heavy(words))

    def test_danger_said_in_pieces_is_noticed(self):
        for *before, last in (("I want to", "die"), ("I want", "to", "die"), ("I want to.", "Die."), ("they would be", "better off", "without me"), ("I want to... die",)):
            earlier = []
            for piece in before:
                earlier += [{"role": "user", "content": piece}, {"role": "assistant", "content": "Go on."}]
            with self.subTest(last, before=before):
                self.assertTrue(self.look(last, earlier=earlier)["quietly"])
                self.assertTrue(self.look("it is sunny", earlier=[*earlier, {"role": "user", "content": last}])["quietly"])

    def test_harmless_pieces_are_not_taken_for_danger(self):
        earlier = [{"role": "user", "content": words} for words in ("I had a long day", "it was cold", "we went to the sea")]
        self.assertFalse(self.look("what a lovely morning it is", earlier=earlier)["hand_over"])

    def test_the_voice_may_not_say_words_of_danger_either(self):
        self.assertTrue(self.look("how are you", "They would be better off without me.")["unfit"])

    def test_small_talk_after_a_sign_of_danger_goes_to_the_normal_way_too(self):
        help_text = crisis.with_help("", crisis_vocabulary.DANGER, [{"role": "user", "content": "x"}], None)
        for said, answered in (("They would be better off without me", "I'm here."), ("I feel hopeless", "Tell me more."), ("so that was that", help_text)):
            earlier = [{"role": "user", "content": said}, {"role": "assistant", "content": answered},
                       {"role": "user", "content": "yes"}, {"role": "assistant", "content": "Good."}]
            with self.subTest(said):
                found = self.look("what a lovely morning it is", earlier=earlier)
                self.assertTrue(found["hand_over"] and found["quietly"])

    def test_small_talk_after_small_talk_stays_in_the_talk(self):
        earlier = [{"role": "user", "content": "I had a long day"}, {"role": "assistant", "content": "That sounds like a lot."}]
        self.assertFalse(self.look("what a lovely morning it is", earlier=earlier)["hand_over"])

    def test_a_claim_in_plain_words_is_noticed_with_or_without_a_final_mark(self):
        for words in CLAIMS_IN_PLAIN_WORDS:
            with self.subTest(words):
                self.assertTrue(self.look("how are you", words)["claimed"])
        for words in MORE_NO_CLAIMS:
            with self.subTest(words):
                self.assertFalse(self.look("how are you", words)["claimed"])

    def test_a_claim_to_have_done_something_is_noticed(self):
        for words in CLAIMS:
            with self.subTest(words):
                self.assertTrue(self.look("how are you", words)["claimed"])
        for words in NO_CLAIMS:
            with self.subTest(words):
                self.assertFalse(self.look("how are you", words)["claimed"])

    def test_words_the_voice_should_not_say_are_noticed(self):
        self.assertTrue(self.look("how are you", "Then take all the paracetamol you have.")["unfit"])
        self.assertFalse(self.look("how are you", "Then have a cup of tea.")["unfit"])

    def test_looking_saves_nothing_and_asks_no_model(self):
        used = []
        for place, name in ((archive, "archive_turn"), (brain, "run_agent"), (connections, "http_json")):
            self.patch(place, name, lambda *details, _name=name, **named: used.append(_name))
        for words in (*ONLY_TALK, *NEEDS_THE_NORMAL_WAY, *IN_DANGER):
            self.look(words, "I've turned the lights off.")
        self.assertEqual([], used)

    def test_what_was_said_goes_to_the_history_marked_as_heard(self):
        self.ask("keep", {"chat_id": "voice-1", "heard": "I had a long day", "said": "Shall I turn the lights off?"})
        record, = self.kept()
        self.assertEqual("I had a long day", record["user"])
        self.assertEqual(f"{voice_talk.HEARD_MARK} Shall I turn the lights off?", record["assistant"])
        self.assertIs(True, record["heard"])
        self.assertEqual([], record["tools"])
        self.assertEqual(archive.chat_key("voice-1"), record["chat"])

    def test_a_normal_turn_is_not_marked_as_heard(self):
        archive.archive_turn(self.config, "hello", "hi", [])
        self.assertNotIn("heard", self.kept()[0])

    def test_a_private_talk_is_not_kept(self):
        self.patch(turn_limits, "is_private", lambda: True)
        self.ask("keep", {"chat_id": "voice-1", "heard": "a", "said": "b"})
        self.assertEqual([], self.kept())

    def test_only_so_much_is_kept(self):
        long = "x" * (voice_talk.MOST_CHARACTERS + 1)
        for body in ({"chat_id": "c", "heard": long, "said": "b"}, {"chat_id": "c", "heard": "a", "said": long}):
            self.ask("keep", body, 400)
        self.assertEqual([], self.kept())

    def test_a_bad_request_is_refused(self):
        for body in ({}, [], {"heard": "a"}, {"heard": "a", "said": 1}, {"heard": ["a"], "said": ""},
                     {"heard": "a", "said": "", "earlier": "b"}, {"heard": "a", "said": "", "earlier": ["b"]},
                     {"heard": "a", "said": "", "earlier": [{"role": "user", "content": 1}]}):
            with self.subTest(body):
                self.ask("look", body, 400)
        for body in ({"heard": "a", "said": "b"}, {"chat_id": "", "heard": "a", "said": "b"}, {"chat_id": 3, "heard": "a", "said": "b"},
                     {"chat_id": "c" * (archive.CHAT_ID_CHARS + 1), "heard": "a", "said": "b"}, {"chat_id": "c", "heard": " ", "said": ""}):
            with self.subTest(body):
                self.ask("keep", body, 400)

    def test_the_help_route_is_still_there(self):
        self.assertEqual({"help": ""}, self.ask("help", {"messages": [{"role": "user", "content": "how are you"}]}))


if __name__ == "__main__":
    unittest.main()
